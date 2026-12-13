from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Any

import requests

from backend import config
from backend.calendar_service import (
    CalendarServiceError,
    get_calendar_report,
    refresh_calendar_report,
)
from backend.macro_data import collect_macro_data

FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
CFTC_COT_URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
FRED_SERIES = {
    "DGS2": ("nominal_2_year_treasury_yield", "percent"),
    "T10YIE": ("10_year_breakeven_inflation_rate", "percent"),
}
YAHOO_SERIES = {
    "DX-Y.NYB": ("us_dollar_index", "index_points"),
    "JPY=X": ("usd_jpy", "jpy_per_usd"),
    "XAUUSD=X": ("spot_gold_reference", "usd_per_troy_ounce"),
}
COT_METRICS = (
    ("managed_money_long", "contracts"),
    ("managed_money_short", "contracts"),
    ("producer_merchant_long", "contracts"),
    ("producer_merchant_short", "contracts"),
)
COT_REPORT_LIMIT = 60
COT_NET_METRICS = (
    ("managed_money_long", "managed_money_short", "managed_money_net_positioning"),
    (
        "producer_merchant_long",
        "producer_merchant_short",
        "producer_merchant_net_positioning",
    ),
)
REQUEST_TIMEOUT_SECONDS = 15
FRED_FRESHNESS_DAYS = 7
YAHOO_FRESHNESS_DAYS = 3
COT_FRESHNESS_DAYS = 14
TIER_ONE_EVENT_TERMS = {
    "CPI": ("cpi", "consumer price index"),
    "NFP": (
        "nonfarm payroll",
        "non-farm payroll",
        "nonfarm employment change",
        "non-farm employment change",
        "unemployment rate",
        "average hourly earnings",
    ),
    "PCE": ("pce", "personal consumption expenditures"),
    "FOMC": (
        "fomc",
        "federal funds rate",
        "fed interest rate decision",
    ),
    "GDP": ("gdp", "gross domestic product"),
}


class MacroFeedError(RuntimeError):
    """A public macro data source could not provide valid observations."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _freshness(period: date | None, max_age_days: int) -> str:
    if period is None:
        return "unavailable"
    age = (_utc_now().date() - period).days
    if age < 0:
        return "unknown"
    return "fresh" if age <= max_age_days else "stale"


def _observation(
    *,
    metric: str,
    source: str,
    series_id: str,
    value: float | None,
    unit: str,
    period: str | None,
    retrieved_at: str,
    source_url: str,
    max_age_days: int,
    published_at: str | None = None,
) -> dict[str, Any]:
    return {
        "category": "market_macro",
        "metric": metric,
        "source": source,
        "series_id": series_id,
        "value": value,
        "unit": unit,
        "observation_period": period,
        "published_at": published_at,
        "status": (
            "unavailable"
            if value is None
            else "stale"
            if _freshness(_parse_date(period), max_age_days) == "stale"
            else "available"
        ),
        "retrieved_at": retrieved_at,
        "freshness": (
            _freshness(_parse_date(period), max_age_days)
            if value is not None
            else "unavailable"
        ),
        "source_url": source_url,
        "quality_notes": (
            ["Source returned no numeric value for this observation."]
            if value is None
            else []
        ),
    }


def _tier_one_category(name: str) -> str | None:
    lowered = name.casefold()
    return next(
        (
            category
            for category, terms in TIER_ONE_EVENT_TERMS.items()
            if any(term in lowered for term in terms)
        ),
        None,
    )


def _is_past_pending_tier_one_event(
    event: Any,
    *,
    now: datetime,
) -> bool:
    if not isinstance(event, dict):
        return False
    if (
        str(event.get("currency", "")).upper() != "USD"
        or str(event.get("impact_level", "")).casefold() != "high"
        or event.get("actual") not in (None, "")
    ):
        return False
    name = event.get("name")
    timestamp = event.get("timestamp_utc")
    if not isinstance(name, str) or _tier_one_category(name) is None:
        return False
    if not isinstance(timestamp, str):
        return False
    try:
        scheduled_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return False
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    return scheduled_at.astimezone(timezone.utc) <= now.astimezone(timezone.utc)


def _collect_tier_one_calendar(
    *,
    now: datetime | None = None,
    refresh_pending_actuals: bool = True,
) -> dict[str, Any]:
    try:
        report = get_calendar_report(limit=100)
    except CalendarServiceError as exc:
        return {
            "status": "unavailable",
            "error": str(exc),
            "fetched_at_utc": None,
            "events": [],
        }

    current_time = now or _utc_now()
    refresh_error: str | None = None
    if refresh_pending_actuals and any(
        _is_past_pending_tier_one_event(event, now=current_time)
        for event in report["items"]
    ):
        try:
            report = refresh_calendar_report(limit=100)
        except CalendarServiceError as exc:
            refresh_error = str(exc)

    events: list[dict[str, Any]] = []
    for event in report["items"]:
        if not isinstance(event, dict):
            continue
        if (
            str(event.get("currency", "")).upper() != "USD"
            or str(event.get("impact_level", "")).casefold() != "high"
        ):
            continue
        name = event.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        category = _tier_one_category(name)
        if category is None:
            continue
        timestamp = event.get("timestamp_utc")
        if not isinstance(timestamp, str):
            continue
        try:
            scheduled_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        scheduled_at = scheduled_at.astimezone(timezone.utc)
        actual = event.get("actual")
        release_status = event.get("release_status")
        if release_status not in {
            "upcoming",
            "awaiting_actual",
            "reported",
            "not_reported",
        }:
            if actual is not None and actual != "":
                release_status = "reported"
            elif scheduled_at > current_time.astimezone(timezone.utc):
                release_status = "upcoming"
            elif scheduled_at + timedelta(minutes=60) < current_time.astimezone(
                timezone.utc
            ):
                release_status = "not_reported"
            else:
                release_status = "awaiting_actual"
        events.append(
            {
                "event_id": event.get("id"),
                "category": category,
                "name": name,
                "scheduled_at_utc": scheduled_at.isoformat(),
                "previous": event.get("previous"),
                "revised_previous": event.get("revised_previous"),
                "forecast": event.get("forecast"),
                "actual": actual,
                "release_status": release_status,
                "source": event.get("source", report.get("source")),
                "actual_published_at_utc": None,
            }
        )
    return {
        "status": (
            "stale"
            if refresh_error or report["is_stale"]
            else "available"
        ),
        "error": refresh_error or report.get("last_error"),
        "fetched_at_utc": report.get("fetched_at_utc"),
        "events": events,
    }


class FredDataProvider:
    def __init__(
        self,
        api_key: str,
        *,
        session: Any = requests,
        timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.api_key = api_key.strip()
        self.session = session
        self.timeout_seconds = (
            config.MACRO_FEED_TIMEOUT_SECONDS
            if timeout_seconds == REQUEST_TIMEOUT_SECONDS
            else timeout_seconds
        )

    def fetch(self) -> tuple[list[dict[str, Any]], dict[str, str]]:
        if not self.api_key:
            raise MacroFeedError("FRED_API_KEY is not configured.")

        retrieved_at = _utc_now().isoformat()
        start = (_utc_now().date() - timedelta(days=60)).isoformat()
        observations: list[dict[str, Any]] = []
        failures: dict[str, str] = {}
        for series_id, (metric, unit) in FRED_SERIES.items():
            try:
                response = self.session.get(
                    FRED_OBSERVATIONS_URL,
                    params={
                        "api_key": self.api_key,
                        "file_type": "json",
                        "series_id": series_id,
                        "observation_start": start,
                        "sort_order": "asc",
                    },
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
            except (requests.RequestException, ValueError) as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                detail = f"HTTP {status}" if status is not None else "request failed"
                failures[series_id] = f"FRED {series_id} {detail}."
                continue

            if not isinstance(payload, dict) or not isinstance(
                payload.get("observations"), list
            ):
                failures[series_id] = f"FRED {series_id} returned an invalid response."
                continue
            if payload.get("error_message"):
                failures[series_id] = (
                    f"FRED {series_id} rejected the configured request."
                )
                continue

            for item in payload["observations"]:
                if not isinstance(item, dict):
                    continue
                period = _parse_date(item.get("date"))
                if period is None:
                    continue
                observations.append(
                    _observation(
                        metric=metric,
                        source="Federal Reserve Bank of St. Louis (FRED)",
                        series_id=series_id,
                        value=_parse_number(item.get("value")),
                        unit=unit,
                        period=period.isoformat(),
                        retrieved_at=retrieved_at,
                        source_url=FRED_OBSERVATIONS_URL,
                        max_age_days=FRED_FRESHNESS_DAYS,
                    )
                )
        if not observations:
            raise MacroFeedError(
                "; ".join(failures.values()) or "FRED returned no observations."
            )
        return observations, failures


class YahooChartProvider:
    def __init__(
        self,
        *,
        session: Any = requests,
        timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.session = session
        self.timeout_seconds = (
            config.MACRO_FEED_TIMEOUT_SECONDS
            if timeout_seconds == REQUEST_TIMEOUT_SECONDS
            else timeout_seconds
        )

    def fetch(
        self,
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
        retrieved_at = _utc_now().isoformat()
        results: dict[str, list[dict[str, Any]]] = {}
        failures: dict[str, str] = {}
        for ticker, (metric, unit) in YAHOO_SERIES.items():
            url = YAHOO_CHART_URL.format(ticker=ticker)
            try:
                response = self.session.get(
                    url,
                    params={"range": "5d", "interval": "1d"},
                    headers={"User-Agent": "TradeWithKUTAR/1.0"},
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
            except (requests.RequestException, ValueError) as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                detail = f"HTTP {status}" if status is not None else "request failed"
                failures[ticker] = f"Yahoo Finance {ticker} {detail}."
                continue

            try:
                result = payload["chart"]["result"][0]
                timestamps = result["timestamp"]
                closes = result["indicators"]["quote"][0]["close"]
            except (KeyError, IndexError, TypeError):
                failures[ticker] = (
                    f"Yahoo Finance {ticker} returned no usable chart data."
                )
                continue
            if not isinstance(timestamps, list) or not isinstance(closes, list):
                failures[ticker] = f"Yahoo Finance {ticker} returned invalid chart data."
                continue

            records: list[dict[str, Any]] = []
            for timestamp, close in zip(timestamps, closes):
                value = _parse_number(close)
                if type(timestamp) is not int or value is None:
                    continue
                observed_at = datetime.fromtimestamp(timestamp, timezone.utc)
                records.append(
                    _observation(
                        metric=metric,
                        source="Yahoo Finance",
                        series_id=ticker,
                        value=value,
                        unit=unit,
                        period=observed_at.date().isoformat(),
                        retrieved_at=retrieved_at,
                        source_url=url,
                        max_age_days=YAHOO_FRESHNESS_DAYS,
                        published_at=observed_at.isoformat(),
                    )
                )
            if not records:
                failures[ticker] = (
                    f"Yahoo Finance {ticker} returned no numeric closing prices."
                )
                continue
            results[ticker] = records
        return results, failures


class CftcCotDataProvider:
    def __init__(
        self,
        *,
        session: Any = requests,
        timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.session = session
        self.timeout_seconds = (
            config.MACRO_FEED_TIMEOUT_SECONDS
            if timeout_seconds == REQUEST_TIMEOUT_SECONDS
            else timeout_seconds
        )

    def fetch(self) -> list[dict[str, Any]]:
        try:
            response = self.session.get(
                CFTC_COT_URL,
                params={
                    "$where": "market_and_exchange_names = 'GOLD - COMMODITY EXCHANGE INC.'",
                    "$order": "report_date_as_yyyy_mm_dd DESC",
                    "$limit": COT_REPORT_LIMIT,
                },
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status}" if status is not None else "request failed"
            raise MacroFeedError(f"CFTC COT {detail}.") from None

        if not isinstance(payload, list):
            raise MacroFeedError("CFTC COT returned an invalid response.")
        retrieved_at = _utc_now().isoformat()
        observations: list[dict[str, Any]] = []
        for row in payload:
            if not isinstance(row, dict):
                continue
            period = _parse_date(row.get("report_date_as_yyyy_mm_dd"))
            if period is None:
                continue
            long_value = _parse_number(row.get("m_money_positions_long_all"))
            short_value = _parse_number(row.get("m_money_positions_short_all"))
            producer_long = _parse_number(row.get("prod_merc_positions_long"))
            producer_short = _parse_number(row.get("prod_merc_positions_short"))
            values = {
                "managed_money_long": long_value,
                "managed_money_short": short_value,
                "producer_merchant_long": producer_long,
                "producer_merchant_short": producer_short,
            }
            for metric, unit in COT_METRICS:
                observations.append(
                    _observation(
                        metric=metric,
                        source="U.S. Commodity Futures Trading Commission",
                        series_id="72hh-3qpy",
                        value=values[metric],
                        unit=unit,
                        period=period.isoformat(),
                        retrieved_at=retrieved_at,
                        source_url=CFTC_COT_URL,
                        max_age_days=COT_FRESHNESS_DAYS,
                    )
                )
            for long_metric, short_metric, net_metric in COT_NET_METRICS:
                net_value = values[long_metric]
                short = values[short_metric]
                observations.append(
                    _observation(
                        metric=net_metric,
                        source="U.S. Commodity Futures Trading Commission",
                        series_id="72hh-3qpy",
                        value=(
                            net_value - short
                            if net_value is not None and short is not None
                            else None
                        ),
                        unit="contracts",
                        period=period.isoformat(),
                        retrieved_at=retrieved_at,
                        source_url=CFTC_COT_URL,
                        max_age_days=COT_FRESHNESS_DAYS,
                    )
                )
        if not observations:
            raise MacroFeedError("CFTC COT returned no usable gold positioning rows.")
        return observations


def collect_macro_source_data(
    *, refresh_tier_one_calendar: bool = False
) -> dict[str, Any]:
    """Collect all supported macro feeds and tier-one events without requiring MT5."""
    sources: dict[str, dict[str, Any]] = {}
    observations: list[dict[str, Any]] = []

    existing_macro = collect_macro_data()
    for source_name, source_result in existing_macro["sources"].items():
        sources[source_name] = source_result
        observations.extend(source_result.get("observations", []))

    try:
        fred_observations, fred_failures = FredDataProvider(
            config.FRED_API_KEY
        ).fetch()
    except MacroFeedError as exc:
        sources["fred"] = {"status": "unavailable", "error": str(exc), "observations": []}
    else:
        sources["fred"] = {
            "status": "partial" if fred_failures else "available",
            "error": "; ".join(fred_failures.values()) or None,
            "observations": fred_observations,
            "failed_series": list(fred_failures),
        }
        observations.extend(fred_observations)

    try:
        yahoo_results, yahoo_failures = YahooChartProvider().fetch()
    except MacroFeedError as exc:
        sources["yahoo_finance"] = {
            "status": "unavailable",
            "error": str(exc),
            "observations": [],
        }
    else:
        yahoo_observations = [
            item for rows in yahoo_results.values() for item in rows
        ]
        required_tickers = ("DX-Y.NYB", "JPY=X")
        available_required = sum(
            ticker in yahoo_results for ticker in required_tickers
        )
        yahoo_status = (
            "available"
            if available_required == len(required_tickers)
            else "partial"
            if available_required
            else "unavailable"
        )
        sources["yahoo_finance"] = {
            "status": yahoo_status,
            "error": (
                "; ".join(
                    yahoo_failures[ticker]
                    for ticker in required_tickers
                    if ticker in yahoo_failures
                )
                or None
            ),
            "observations": yahoo_observations,
            "failed_tickers": list(yahoo_failures),
        }
        observations.extend(yahoo_observations)

    try:
        cot_observations = CftcCotDataProvider().fetch()
    except MacroFeedError as exc:
        sources["cftc_cot"] = {
            "status": "unavailable",
            "error": str(exc),
            "observations": [],
        }
    else:
        sources["cftc_cot"] = {
            "status": "available",
            "error": None,
            "observations": cot_observations,
        }
        observations.extend(cot_observations)

    calendar = _collect_tier_one_calendar(
        refresh_pending_actuals=refresh_tier_one_calendar
    )
    sources["economic_calendar"] = {
        "status": calendar["status"],
        "error": calendar["error"],
        "events": calendar["events"],
        "fetched_at_utc": calendar["fetched_at_utc"],
    }

    statuses = [source["status"] for source in sources.values()]
    if statuses and all(value == "unavailable" for value in statuses):
        status = "unavailable"
    elif any(value != "available" for value in statuses) or any(
        item.get(
            "status",
            "available" if item.get("value") is not None else "unavailable",
        )
        != "available"
        for item in observations
    ):
        status = "partial"
    else:
        status = "available"
    return {
        "status": status,
        "generated_at_utc": _utc_now().isoformat(),
        "sources": sources,
        "observations": observations,
    }
