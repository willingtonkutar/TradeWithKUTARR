from __future__ import annotations

import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from math import isfinite
from typing import Any
from urllib.parse import urlencode

import requests

TREASURY_XML_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/"
    "interest-rates/pages/xml"
)
BLS_V1_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
REQUEST_TIMEOUT_SECONDS = 15
MAX_HISTORY_YEARS = 10
TREASURY_CACHE_TTL_SECONDS = 900
BLS_CACHE_TTL_SECONDS = 21600
RETRY_DELAY_SECONDS = 900
TREASURY_FRESHNESS_DAYS = 7
BLS_FRESHNESS_DAYS = 75

TREASURY_SERIES = {
    "daily_treasury_yield_curve": {
        "series_id": "BC_10YEAR",
        "metric": "nominal_10_year_treasury_yield",
        "unit": "percent",
    },
    "daily_treasury_real_yield_curve": {
        "series_id": "TC_10YEAR",
        "metric": "real_10_year_treasury_yield",
        "unit": "percent",
    },
}

BLS_SERIES = {
    "CUSR0000SA0": {
        "category": "inflation",
        "metric": "cpi_all_items_seasonally_adjusted",
        "unit": "index_1982_84_100",
    },
    "CUSR0000SA0L1E": {
        "category": "inflation",
        "metric": "core_cpi_seasonally_adjusted",
        "unit": "index_1982_84_100",
    },
    "CES0000000001": {
        "category": "employment",
        "metric": "total_nonfarm_payrolls_seasonally_adjusted",
        "unit": "thousand_persons",
    },
    "LNS14000000": {
        "category": "employment",
        "metric": "unemployment_rate_seasonally_adjusted",
        "unit": "percent",
    },
    "CES0500000003": {
        "category": "employment",
        "metric": "average_hourly_earnings_total_private_seasonally_adjusted",
        "unit": "usd_per_hour",
    },
}


class MacroDataError(RuntimeError):
    """Base error for macroeconomic data providers."""


class TreasuryDataError(MacroDataError):
    """Raised when the U.S. Treasury feed cannot be read or validated."""


class BLSDataError(MacroDataError):
    """Raised when the BLS Public Data API cannot be read or validated."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _year_range(start_year: int | None, end_year: int | None) -> tuple[int, int]:
    current_year = _utc_now().year
    resolved_end = current_year if end_year is None else end_year
    resolved_start = (
        resolved_end - MAX_HISTORY_YEARS + 1
        if start_year is None
        else start_year
    )
    if (
        type(resolved_start) is not int
        or type(resolved_end) is not int
        or resolved_start < 1900
        or resolved_end > current_year
        or resolved_start > resolved_end
    ):
        raise ValueError("Years must be valid integers between 1900 and the current year.")
    if resolved_end - resolved_start + 1 > MAX_HISTORY_YEARS:
        raise ValueError(f"At most {MAX_HISTORY_YEARS} calendar years may be requested.")
    return resolved_start, resolved_end


def _parse_number(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.upper() in {"N/A", "NA", "-"}:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if isfinite(number) else None


def _period_date(period: str | None) -> date | None:
    if not period:
        return None
    try:
        return date.fromisoformat(period)
    except ValueError:
        return None


def _freshness(
    observation_period: str | None,
    latest_period: str | None,
    maximum_age_days: int,
) -> str:
    if observation_period is None:
        return "unavailable"
    if observation_period != latest_period:
        return "historical"
    period_date = _period_date(observation_period)
    if period_date is None:
        return "unavailable"
    age_days = (_utc_now().date() - period_date).days
    return "fresh" if age_days <= maximum_age_days else "stale"


def _normalise_stale(
    observations: list[dict[str, Any]], error: str
) -> list[dict[str, Any]]:
    stale: list[dict[str, Any]] = []
    for observation in observations:
        item = {**observation, "quality_notes": list(observation["quality_notes"])}
        if item["value"] is not None:
            item["freshness"] = "stale"
        item["quality_notes"].append(f"Provider refresh failed; cached data used: {error}")
        stale.append(item)
    return stale


def _treasury_observation(
    curve: str,
    definition: dict[str, str],
    period: str | None,
    value: float | None,
    retrieved_at: str,
    *,
    latest_period: str | None,
    quality_notes: list[str] | None = None,
) -> dict[str, Any]:
    params = {"data": curve}
    if period:
        params["field_tdr_date_value"] = period[:4]
    return {
        "category": "treasury_yield",
        "metric": definition["metric"],
        "source": "U.S. Treasury",
        "series_id": definition["series_id"],
        "value": value,
        "unit": definition["unit"],
        "observation_period": period,
        "published_at": None,
        "retrieved_at": retrieved_at,
        "freshness": (
            "unavailable"
            if value is None and period is None
            else _freshness(period, latest_period, TREASURY_FRESHNESS_DAYS)
            if value is not None
            else "unavailable"
        ),
        "source_url": f"{TREASURY_XML_URL}?{urlencode(params)}",
        "quality_notes": list(quality_notes or []),
    }


def _xml_properties(entry: ET.Element) -> dict[str, str]:
    properties: dict[str, str] = {}
    for element in entry.iter():
        name = element.tag.rsplit("}", 1)[-1]
        if element.text is not None:
            properties[name] = element.text.strip()
    return properties


class TreasuryDataProvider:
    def __init__(
        self,
        *,
        session: Any = requests,
        timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
        cache_ttl_seconds: int = TREASURY_CACHE_TTL_SECONDS,
        retry_delay_seconds: int = RETRY_DELAY_SECONDS,
    ) -> None:
        self.session = session
        self.timeout_seconds = timeout_seconds
        self.cache_ttl_seconds = cache_ttl_seconds
        self.retry_delay_seconds = retry_delay_seconds
        self._cache: dict[tuple[int, int], tuple[float, list[dict[str, Any]]]] = {}
        self._lock = threading.Lock()
        self._retry_after = 0.0
        self._last_error: str | None = None

    def fetch(
        self, start_year: int | None = None, end_year: int | None = None
    ) -> dict[str, Any]:
        start, end = _year_range(start_year, end_year)
        key = (start, end)
        with self._lock:
            cached = self._cache.get(key)
            if cached and time.monotonic() - cached[0] < self.cache_ttl_seconds:
                return {"status": "available", "observations": cached[1], "error": None}
            if self._last_error and time.monotonic() < self._retry_after:
                if cached:
                    return {
                        "status": "stale",
                        "observations": _normalise_stale(cached[1], self._last_error),
                        "error": self._last_error,
                    }
                raise TreasuryDataError(self._last_error)

            try:
                observations = self._retrieve(start, end)
            except TreasuryDataError as exc:
                self._last_error = str(exc)
                self._retry_after = time.monotonic() + self.retry_delay_seconds
                if cached:
                    return {
                        "status": "stale",
                        "observations": _normalise_stale(cached[1], str(exc)),
                        "error": str(exc),
                    }
                raise

            self._cache[key] = (time.monotonic(), observations)
            self._last_error = None
            self._retry_after = 0.0
            return {"status": "available", "observations": observations, "error": None}

    def _retrieve(self, start_year: int, end_year: int) -> list[dict[str, Any]]:
        retrieved_at = _utc_now().isoformat()
        raw: dict[str, list[tuple[str, Any]]] = {
            curve: [] for curve in TREASURY_SERIES
        }

        for year in range(start_year, end_year + 1):
            for curve in TREASURY_SERIES:
                try:
                    response = self.session.get(
                        TREASURY_XML_URL,
                        params={
                            "data": curve,
                            "field_tdr_date_value": year,
                        },
                        timeout=self.timeout_seconds,
                    )
                    response.raise_for_status()
                except requests.RequestException as exc:
                    status_code = getattr(
                        getattr(exc, "response", None), "status_code", None
                    )
                    detail = (
                        f"HTTP {status_code}"
                        if status_code is not None
                        else "request failed or timed out"
                    )
                    raise TreasuryDataError(
                        f"U.S. Treasury {curve} request {detail}."
                    ) from exc

                try:
                    root = ET.fromstring(response.content)
                except (ET.ParseError, TypeError, ValueError) as exc:
                    raise TreasuryDataError(
                        f"U.S. Treasury {curve} feed returned malformed XML."
                    ) from exc

                for entry in root.iter():
                    if entry.tag.rsplit("}", 1)[-1] != "entry":
                        continue
                    properties = _xml_properties(entry)
                    raw_date = properties.get("NEW_DATE")
                    try:
                        period = date.fromisoformat(raw_date[:10]).isoformat() if raw_date else None
                    except (TypeError, ValueError) as exc:
                        raise TreasuryDataError(
                            f"U.S. Treasury {curve} feed contained an invalid observation date."
                        ) from exc
                    if period is None or not period.startswith(str(year)):
                        continue
                    raw[curve].append((period, properties))

        latest_by_curve = {
            curve: max((period for period, _ in rows), default=None)
            for curve, rows in raw.items()
        }
        observations: list[dict[str, Any]] = []
        for curve, definition in TREASURY_SERIES.items():
            rows = raw[curve]
            if not rows:
                observations.append(
                    _treasury_observation(
                        curve,
                        definition,
                        None,
                        None,
                        retrieved_at,
                        latest_period=None,
                        quality_notes=["No Treasury observations were returned for the requested years."],
                    )
                )
                continue
            field_name = definition["series_id"]
            for period, properties in rows:
                raw_value = properties.get(field_name)
                value = _parse_number(raw_value)
                notes = (
                    [f"Treasury reported a missing or non-numeric value: {raw_value!r}."]
                    if value is None
                    else []
                )
                observations.append(
                    _treasury_observation(
                        curve,
                        definition,
                        period,
                        value,
                        retrieved_at,
                        latest_period=latest_by_curve[curve],
                        quality_notes=notes,
                    )
                )
        return observations


def _bls_observation(
    series_id: str,
    definition: dict[str, str],
    period: str | None,
    value: float | None,
    retrieved_at: str,
    *,
    latest_period: str | None,
    footnotes: list[dict[str, str | None]] | None = None,
    quality_notes: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "category": definition["category"],
        "metric": definition["metric"],
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": series_id,
        "value": value,
        "unit": definition["unit"],
        "observation_period": period,
        "published_at": None,
        "retrieved_at": retrieved_at,
        "freshness": (
            "unavailable"
            if value is None and period is None
            else _freshness(period, latest_period, BLS_FRESHNESS_DAYS)
            if value is not None
            else "unavailable"
        ),
        "source_url": BLS_V1_URL,
        "quality_notes": list(quality_notes or []),
        "footnotes": list(footnotes or []),
    }


def _normalise_bls_footnotes(value: Any) -> list[dict[str, str | None]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise BLSDataError("BLS returned malformed observation footnotes.")
    result: list[dict[str, str | None]] = []
    for footnote in value:
        if footnote is None:
            continue
        if not isinstance(footnote, dict):
            raise BLSDataError("BLS returned malformed observation footnotes.")
        code = footnote.get("code")
        text = footnote.get("text")
        if code in (None, "") and text in (None, ""):
            continue
        result.append(
            {
                "code": str(code) if code not in (None, "") else None,
                "text": str(text) if text not in (None, "") else None,
            }
        )
    return result


class BLSDataProvider:
    def __init__(
        self,
        *,
        session: Any = requests,
        timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
        cache_ttl_seconds: int = BLS_CACHE_TTL_SECONDS,
        retry_delay_seconds: int = RETRY_DELAY_SECONDS,
    ) -> None:
        self.session = session
        self.timeout_seconds = timeout_seconds
        self.cache_ttl_seconds = cache_ttl_seconds
        self.retry_delay_seconds = retry_delay_seconds
        self._cache: dict[tuple[int, int], tuple[float, list[dict[str, Any]]]] = {}
        self._lock = threading.Lock()
        self._retry_after = 0.0
        self._last_error: str | None = None

    def fetch(
        self, start_year: int | None = None, end_year: int | None = None
    ) -> dict[str, Any]:
        start, end = _year_range(start_year, end_year)
        key = (start, end)
        with self._lock:
            cached = self._cache.get(key)
            if cached and time.monotonic() - cached[0] < self.cache_ttl_seconds:
                return {"status": "available", "observations": cached[1], "error": None}
            if self._last_error and time.monotonic() < self._retry_after:
                if cached:
                    return {
                        "status": "stale",
                        "observations": _normalise_stale(cached[1], self._last_error),
                        "error": self._last_error,
                    }
                raise BLSDataError(self._last_error)

            try:
                observations = self._retrieve(start, end)
            except BLSDataError as exc:
                self._last_error = str(exc)
                self._retry_after = time.monotonic() + self.retry_delay_seconds
                if cached:
                    return {
                        "status": "stale",
                        "observations": _normalise_stale(cached[1], str(exc)),
                        "error": str(exc),
                    }
                raise

            self._cache[key] = (time.monotonic(), observations)
            self._last_error = None
            self._retry_after = 0.0
            return {"status": "available", "observations": observations, "error": None}

    def _retrieve(self, start_year: int, end_year: int) -> list[dict[str, Any]]:
        retrieved_at = _utc_now().isoformat()
        try:
            response = self.session.post(
                BLS_V1_URL,
                json={
                    "seriesid": list(BLS_SERIES),
                    "startyear": str(start_year),
                    "endyear": str(end_year),
                },
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            detail = (
                f"HTTP {status_code}"
                if status_code is not None
                else "request failed or timed out"
            )
            raise BLSDataError(f"BLS Public Data API v1 request {detail}.") from exc

        try:
            payload = response.json()
        except (ValueError, TypeError) as exc:
            raise BLSDataError("BLS Public Data API v1 returned invalid JSON.") from exc
        if not isinstance(payload, dict) or payload.get("status") != "REQUEST_SUCCEEDED":
            raise BLSDataError("BLS Public Data API v1 returned an unsuccessful response.")
        results = payload.get("Results")
        series_list = results.get("series") if isinstance(results, dict) else None
        if not isinstance(series_list, list):
            raise BLSDataError("BLS Public Data API v1 returned an unexpected response shape.")

        by_series: dict[str, list[dict[str, Any]]] = {}
        for series in series_list:
            if not isinstance(series, dict) or not isinstance(series.get("seriesID"), str):
                raise BLSDataError("BLS Public Data API v1 returned an invalid series record.")
            data = series.get("data")
            if not isinstance(data, list):
                raise BLSDataError("BLS Public Data API v1 returned invalid series observations.")
            by_series[series["seriesID"]] = data

        observations: list[dict[str, Any]] = []
        for series_id, definition in BLS_SERIES.items():
            data_points = by_series.get(series_id)
            valid_points: list[tuple[str, dict[str, Any]]] = []
            if data_points is not None:
                for point in data_points:
                    if not isinstance(point, dict):
                        raise BLSDataError(
                            f"BLS returned an invalid observation for {series_id}."
                        )
                    year = point.get("year")
                    period_code = point.get("period")
                    if (
                        not isinstance(year, str)
                        or not year.isdigit()
                        or not isinstance(period_code, str)
                        or not period_code.startswith("M")
                        or not period_code[1:].isdigit()
                    ):
                        raise BLSDataError(
                            f"BLS returned an invalid observation period for {series_id}."
                        )
                    month = int(period_code[1:])
                    if not 1 <= month <= 12 or not start_year <= int(year) <= end_year:
                        continue
                    period = f"{year}-{month:02d}"
                    valid_points.append((period, point))

            latest_period = max((period for period, _ in valid_points), default=None)
            if not valid_points:
                reason = (
                    f"BLS did not return requested series {series_id}."
                    if data_points is None
                    else f"BLS returned no monthly observations for {series_id} in the requested period."
                )
                observations.append(
                    _bls_observation(
                        series_id,
                        definition,
                        None,
                        None,
                        retrieved_at,
                        latest_period=None,
                        quality_notes=[reason],
                    )
                )
                continue

            for period, point in valid_points:
                value = _parse_number(point.get("value"))
                footnotes = _normalise_bls_footnotes(point.get("footnotes", []))
                notes = (
                    [f"BLS reported a missing or non-numeric value: {point.get('value')!r}."]
                    if value is None
                    else []
                )
                observations.append(
                    _bls_observation(
                        series_id,
                        definition,
                        period,
                        value,
                        retrieved_at,
                        latest_period=latest_period,
                        footnotes=footnotes,
                        quality_notes=notes,
                    )
                )
        return observations


def _unavailable_treasury(error: str, retrieved_at: str) -> list[dict[str, Any]]:
    return [
        _treasury_observation(
            curve,
            definition,
            None,
            None,
            retrieved_at,
            latest_period=None,
            quality_notes=[error],
        )
        for curve, definition in TREASURY_SERIES.items()
    ]


def _unavailable_bls(error: str, retrieved_at: str) -> list[dict[str, Any]]:
    return [
        _bls_observation(
            series_id,
            definition,
            None,
            None,
            retrieved_at,
            latest_period=None,
            quality_notes=[error],
        )
        for series_id, definition in BLS_SERIES.items()
    ]


class MacroDataService:
    def __init__(
        self,
        treasury_provider: TreasuryDataProvider | None = None,
        bls_provider: BLSDataProvider | None = None,
    ) -> None:
        self.treasury_provider = treasury_provider or TreasuryDataProvider()
        self.bls_provider = bls_provider or BLSDataProvider()

    def collect(
        self, start_year: int | None = None, end_year: int | None = None
    ) -> dict[str, Any]:
        start, end = _year_range(start_year, end_year)
        retrieved_at = _utc_now().isoformat()
        sources: dict[str, dict[str, Any]] = {}

        for source_name, provider, unavailable_observations in (
            (
                "us_treasury",
                self.treasury_provider,
                _unavailable_treasury,
            ),
            ("bls", self.bls_provider, _unavailable_bls),
        ):
            try:
                result = provider.fetch(start, end)
            except MacroDataError as exc:
                message = str(exc)
                sources[source_name] = {
                    "status": "unavailable",
                    "error": message,
                    "observations": unavailable_observations(message, retrieved_at),
                }
                continue
            sources[source_name] = result

        observations = [
            observation
            for source_result in sources.values()
            for observation in source_result["observations"]
        ]
        return {
            "generated_at": retrieved_at,
            "requested_period": {"start_year": start, "end_year": end},
            "sources": sources,
            "observations": observations,
        }


macro_data_service = MacroDataService()


def collect_macro_data(
    start_year: int | None = None, end_year: int | None = None
) -> dict[str, Any]:
    return macro_data_service.collect(start_year, end_year)
