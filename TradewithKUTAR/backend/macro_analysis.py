from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from math import isfinite
from typing import Any

METRIC_DEFINITIONS = {
    "nominal_10_year_treasury_yield": {
        "category": "treasury_yield",
        "source": "U.S. Treasury",
        "series_id": "BC_10YEAR",
        "unit": "percent",
        "frequency": "daily",
        "seasonally_adjusted": None,
        "change_unit": "percentage_points",
        "percentage_change_meaningful": False,
    },
    "real_10_year_treasury_yield": {
        "category": "treasury_yield",
        "source": "U.S. Treasury",
        "series_id": "TC_10YEAR",
        "unit": "percent",
        "frequency": "daily",
        "seasonally_adjusted": None,
        "change_unit": "percentage_points",
        "percentage_change_meaningful": False,
    },
    "cpi_all_items_seasonally_adjusted": {
        "category": "inflation",
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": "CUSR0000SA0",
        "unit": "index_1982_84_100",
        "frequency": "monthly",
        "seasonally_adjusted": True,
        "change_unit": "index_points",
        "percentage_change_meaningful": True,
    },
    "core_cpi_seasonally_adjusted": {
        "category": "inflation",
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": "CUSR0000SA0L1E",
        "unit": "index_1982_84_100",
        "frequency": "monthly",
        "seasonally_adjusted": True,
        "change_unit": "index_points",
        "percentage_change_meaningful": True,
    },
    "total_nonfarm_payrolls_seasonally_adjusted": {
        "category": "employment",
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": "CES0000000001",
        "unit": "thousand_persons",
        "frequency": "monthly",
        "seasonally_adjusted": True,
        "change_unit": "thousand_persons",
        "percentage_change_meaningful": True,
    },
    "unemployment_rate_seasonally_adjusted": {
        "category": "employment",
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": "LNS14000000",
        "unit": "percent",
        "frequency": "monthly",
        "seasonally_adjusted": True,
        "change_unit": "percentage_points",
        "percentage_change_meaningful": False,
    },
    "average_hourly_earnings_total_private_seasonally_adjusted": {
        "category": "employment",
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": "CES0500000003",
        "unit": "usd_per_hour",
        "frequency": "monthly",
        "seasonally_adjusted": True,
        "change_unit": "usd_per_hour",
        "percentage_change_meaningful": True,
    },
}

TREASURY_HISTORICAL_OBSERVATION_HORIZONS = (5, 20)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _period_date(period: Any, frequency: str) -> date | None:
    if not isinstance(period, str):
        return None
    try:
        if frequency == "daily":
            return date.fromisoformat(period)
        if frequency == "monthly":
            year_text, month_text = period.split("-", maxsplit=1)
            year, month = int(year_text), int(month_text)
            if len(year_text) != 4 or not 1 <= month <= 12:
                return None
            return date(year, month, 1)
    except (TypeError, ValueError):
        return None
    return None


def _period_index(period: str, frequency: str) -> int | date:
    if frequency == "daily":
        return date.fromisoformat(period)
    year, month = (int(part) for part in period.split("-"))
    return year * 12 + month


def _period_end(period: str, frequency: str) -> date:
    parsed = _period_date(period, frequency)
    if parsed is None:
        raise ValueError(f"Invalid {frequency} observation period: {period!r}")
    if frequency == "daily":
        return parsed
    final_day = calendar.monthrange(parsed.year, parsed.month)[1]
    return parsed.replace(day=final_day)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if isfinite(number) else None


def _observation_ref(
    observation: dict[str, Any],
    definition: dict[str, Any],
    as_of: date,
) -> dict[str, Any]:
    period = observation["observation_period"]
    period_end = _period_end(period, definition["frequency"])
    return {
        "source": observation["source"],
        "series_id": observation["series_id"],
        "value": observation["value"],
        "unit": observation["unit"],
        "observation_period": period,
        "published_at": observation.get("published_at"),
        "retrieved_at": observation.get("retrieved_at"),
        "freshness": observation.get("freshness", "unknown"),
        "data_age_days": (as_of - period_end).days,
        "source_url": observation.get("source_url"),
        "quality_notes": list(observation.get("quality_notes") or []),
        "footnotes": list(observation.get("footnotes") or []),
    }


def _direction(change: float | None) -> str:
    if change is None:
        return "unavailable"
    if change > 0:
        return "rising"
    if change < 0:
        return "falling"
    return "unchanged"


def _change_result(
    latest: dict[str, Any] | None,
    comparison: dict[str, Any] | None,
    definition: dict[str, Any],
    as_of: date,
    *,
    comparison_kind: str,
    periods_apart: int | None,
) -> dict[str, Any]:
    latest_ref = (
        _observation_ref(latest, definition, as_of) if latest is not None else None
    )
    comparison_ref = (
        _observation_ref(comparison, definition, as_of)
        if comparison is not None
        else None
    )
    result: dict[str, Any] = {
        "status": "available" if latest is not None and comparison is not None else "insufficient_history",
        "comparison_kind": comparison_kind,
        "from_observation": comparison_ref,
        "to_observation": latest_ref,
        "periods_apart": periods_apart,
        "absolute_change": None,
        "absolute_change_unit": definition["change_unit"],
        "percentage_change": None,
        "basis_point_change": None,
        "direction": "unavailable",
        "stale_inputs": [],
    }
    if latest is None or comparison is None:
        return result

    latest_value = float(latest["value"])
    comparison_value = float(comparison["value"])
    absolute_change = latest_value - comparison_value
    result["absolute_change"] = round(absolute_change, 6)
    result["direction"] = _direction(absolute_change)
    if definition["percentage_change_meaningful"] and comparison_value != 0:
        result["percentage_change"] = round(
            (absolute_change / comparison_value) * 100, 6
        )
    if definition["category"] == "treasury_yield":
        result["basis_point_change"] = round(absolute_change * 100, 4)
    result["stale_inputs"] = [
        observation["observation_period"]
        for observation in (comparison, latest)
        if observation.get("freshness") == "stale"
    ]
    if result["stale_inputs"]:
        result["status"] = "stale"
    return result


def _next_month(period: str, months: int) -> str:
    year, month = (int(part) for part in period.split("-"))
    month_index = year * 12 + month - 1 + months
    return f"{month_index // 12:04d}-{month_index % 12 + 1:02d}"


def _collect_metric_observations(
    metric: str,
    definition: dict[str, Any],
    observations: list[Any],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    usable: list[dict[str, Any]] = []
    limitations: list[str] = []
    invalid: list[str] = []

    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            invalid.append(f"Observation at index {index} is not an object.")
            continue
        if observation.get("metric") != metric:
            continue
        if observation.get("series_id") != definition["series_id"]:
            limitations.append(
                f"Ignored {metric} observation with unexpected series_id "
                f"{observation.get('series_id')!r}."
            )
            continue
        if observation.get("source") != definition["source"]:
            limitations.append(
                f"Ignored {metric} observation from unexpected source "
                f"{observation.get('source')!r}."
            )
            continue
        if observation.get("unit") != definition["unit"]:
            limitations.append(
                f"Ignored {metric} observation with incompatible unit "
                f"{observation.get('unit')!r}; expected {definition['unit']!r}."
            )
            continue

        period = observation.get("observation_period")
        if _period_date(period, definition["frequency"]) is None:
            limitations.append(
                f"Ignored {metric} observation with invalid "
                f"{definition['frequency']} period {period!r}."
            )
            continue
        value = _number(observation.get("value"))
        if value is None:
            limitations.append(
                f"{metric} has no numeric value for observation period {period}."
            )
            continue
        if _period_end(period, definition["frequency"]) > _utc_now().date():
            limitations.append(
                f"Ignored {metric} observation from future period {period}."
            )
            continue
        usable.append(observation)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for observation in usable:
        grouped.setdefault(observation["observation_period"], []).append(observation)
    duplicates = {
        period
        for period, matches in grouped.items()
        if len({float(item["value"]) for item in matches}) > 1
    }
    for period in sorted(duplicates):
        limitations.append(
            f"{metric} has conflicting values for {period}; that period was excluded."
        )
    usable = [item for item in usable if item["observation_period"] not in duplicates]

    unique_by_period: dict[str, dict[str, Any]] = {}
    for observation in usable:
        period = observation["observation_period"]
        existing = unique_by_period.get(period)
        if existing is None or str(observation.get("retrieved_at", "")) > str(
            existing.get("retrieved_at", "")
        ):
            unique_by_period[period] = observation

    return (
        sorted(
            unique_by_period.values(),
            key=lambda item: _period_index(
                item["observation_period"], definition["frequency"]
            ),
        ),
        limitations,
        invalid,
    )


def _analyze_metric(
    metric: str,
    definition: dict[str, Any],
    raw_observations: list[Any],
    as_of: date,
) -> tuple[dict[str, Any], list[str]]:
    observations, limitations, invalid = _collect_metric_observations(
        metric, definition, raw_observations
    )
    latest = observations[-1] if observations else None
    previous = observations[-2] if len(observations) >= 2 else None
    latest_ref = (
        _observation_ref(latest, definition, as_of) if latest is not None else None
    )
    previous_ref = (
        _observation_ref(previous, definition, as_of)
        if previous is not None
        else None
    )
    frequency = definition["frequency"]
    previous_distance: int | None = None
    if latest is not None and previous is not None:
        latest_index = _period_index(latest["observation_period"], frequency)
        previous_index = _period_index(previous["observation_period"], frequency)
        previous_distance = (
            (latest_index - previous_index).days
            if isinstance(latest_index, date) and isinstance(previous_index, date)
            else int(latest_index) - int(previous_index)
        )
    previous_change = _change_result(
        latest,
        previous,
        definition,
        as_of,
        comparison_kind=(
            "previous_available_daily_observation"
            if frequency == "daily"
            else "previous_available_monthly_observation"
        ),
        periods_apart=previous_distance,
    )

    changes: dict[str, Any] = {"previous_observation": previous_change}
    if frequency == "monthly":
        latest_period = latest["observation_period"] if latest is not None else None
        previous_month = (
            next(
                (
                    item
                    for item in observations
                    if item["observation_period"] == _next_month(latest_period, -1)
                ),
                None,
            )
            if latest_period
            else None
        )
        yoy_observation = (
            next(
                (
                    item
                    for item in observations
                    if item["observation_period"] == _next_month(latest_period, -12)
                ),
                None,
            )
            if latest_period
            else None
        )
        changes["month_over_month"] = _change_result(
            latest,
            previous_month,
            definition,
            as_of,
            comparison_kind="month_over_month",
            periods_apart=1 if previous_month is not None else None,
        )
        changes["year_over_year"] = _change_result(
            latest,
            yoy_observation,
            definition,
            as_of,
            comparison_kind="year_over_year_same_month",
            periods_apart=12 if yoy_observation is not None else None,
        )
        if previous_month is None and latest is not None:
            limitations.append(
                f"{metric} lacks the immediately preceding month required for a "
                "month-over-month comparison."
            )
        if yoy_observation is None and latest is not None:
            limitations.append(
                f"{metric} lacks the same month one year earlier required for a "
                "year-over-year comparison."
            )

    historical: list[dict[str, Any]] = []
    if frequency == "daily":
        for horizon in TREASURY_HISTORICAL_OBSERVATION_HORIZONS:
            comparison = (
                observations[-(horizon + 1)]
                if len(observations) > horizon
                else None
            )
            comparison_result = _change_result(
                latest,
                comparison,
                definition,
                as_of,
                comparison_kind=f"{horizon}_observation_horizon",
                periods_apart=horizon if comparison is not None else None,
            )
            historical.append(comparison_result)
            if comparison is None and latest is not None:
                limitations.append(
                    f"{metric} lacks {horizon} prior observations for that "
                    "historical comparison."
                )

    freshness = latest.get("freshness", "unknown") if latest is not None else "unavailable"
    status = "unavailable" if latest is None else (
        "stale" if freshness == "stale" else "available"
    )
    if freshness == "stale" and latest is not None:
        limitations.append(
            f"Latest {metric} observation ({latest['observation_period']}) is stale."
        )

    report = {
        "category": definition["category"],
        "metric": metric,
        "source": definition["source"],
        "series_id": definition["series_id"],
        "unit": definition["unit"],
        "seasonally_adjusted": definition["seasonally_adjusted"],
        "status": status,
        "freshness": freshness,
        "data_age_days": latest_ref["data_age_days"] if latest_ref else None,
        "latest_observation": latest_ref,
        "comparison_observation": previous_ref,
        "calculation_period": (
            {
                "frequency": frequency,
                "from": previous["observation_period"],
                "to": latest["observation_period"],
            }
            if latest is not None and previous is not None
            else None
        ),
        "calculated_changes": changes,
        "historical_comparisons": historical,
        "limitations": limitations,
    }
    return report, invalid


def _aligned_change(
    first: dict[str, Any],
    second: dict[str, Any],
    change_name: str,
) -> tuple[dict[str, Any] | None, str | None]:
    first_change = first["calculated_changes"].get(change_name)
    second_change = second["calculated_changes"].get(change_name)
    if not first_change or not second_change:
        return None, "A required comparison is not available."
    if first_change["status"] not in ("available", "stale") or second_change[
        "status"
    ] not in ("available", "stale"):
        return None, "A required comparison lacks sufficient history."
    first_inputs = (first_change["from_observation"], first_change["to_observation"])
    second_inputs = (second_change["from_observation"], second_change["to_observation"])
    first_periods = tuple(item["observation_period"] for item in first_inputs)
    second_periods = tuple(item["observation_period"] for item in second_inputs)
    if first_periods != second_periods:
        return None, "Comparison periods do not align."
    return {
        "from_period": first_periods[0],
        "to_period": first_periods[1],
        "first_metric_change": first_change["absolute_change"],
        "first_metric_unit": first_change["absolute_change_unit"],
        "first_metric_direction": first_change["direction"],
        "second_metric_change": second_change["absolute_change"],
        "second_metric_unit": second_change["absolute_change_unit"],
        "second_metric_direction": second_change["direction"],
    }, None


def _cross_metric_observations(
    metric_analysis: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []

    for left_name, right_name in (
        ("nominal_10_year_treasury_yield", "real_10_year_treasury_yield"),
        ("cpi_all_items_seasonally_adjusted", "core_cpi_seasonally_adjusted"),
        (
            "total_nonfarm_payrolls_seasonally_adjusted",
            "unemployment_rate_seasonally_adjusted",
        ),
        (
            "average_hourly_earnings_total_private_seasonally_adjusted",
            "cpi_all_items_seasonally_adjusted",
        ),
    ):
        left, right = metric_analysis[left_name], metric_analysis[right_name]
        change_name = (
            "previous_observation"
            if left["category"] == "treasury_yield"
            else "month_over_month"
            if left_name != "average_hourly_earnings_total_private_seasonally_adjusted"
            else "year_over_year"
        )
        aligned, reason = _aligned_change(left, right, change_name)
        if aligned is None:
            continue

        left_direction = aligned["first_metric_direction"]
        right_direction = aligned["second_metric_direction"]
        if left_direction == right_direction:
            description = (
                f"{left_name} and {right_name} both changed {left_direction} "
                f"over the aligned period."
            )
        else:
            description = (
                f"{left_name} changed {left_direction} while {right_name} changed "
                f"{right_direction} over the aligned period."
            )
        item = {
            "metrics": [left_name, right_name],
            "comparison_period": {
                "from": aligned["from_period"],
                "to": aligned["to_period"],
            },
            "measurements": aligned,
            "description": description,
        }
        if reason:
            item["quality_note"] = reason
        observations.append(item)

    cpi = metric_analysis["cpi_all_items_seasonally_adjusted"]
    core = metric_analysis["core_cpi_seasonally_adjusted"]
    cpi_yoy = cpi["calculated_changes"].get("year_over_year")
    core_yoy = core["calculated_changes"].get("year_over_year")
    if (
        cpi_yoy
        and core_yoy
        and cpi_yoy["status"] in ("available", "stale")
        and core_yoy["status"] in ("available", "stale")
        and cpi_yoy["from_observation"]["observation_period"]
        == core_yoy["from_observation"]["observation_period"]
        and cpi_yoy["to_observation"]["observation_period"]
        == core_yoy["to_observation"]["observation_period"]
    ):
        cpi_rate = cpi_yoy["percentage_change"]
        core_rate = core_yoy["percentage_change"]
        if cpi_rate is not None and core_rate is not None:
            relative = (
                "more slowly"
                if core_rate < cpi_rate
                else "more quickly"
                if core_rate > cpi_rate
                else "at the same rate"
            )
            observations.append(
                {
                    "metrics": [
                        "cpi_all_items_seasonally_adjusted",
                        "core_cpi_seasonally_adjusted",
                    ],
                    "comparison_period": {
                        "from": cpi_yoy["from_observation"]["observation_period"],
                        "to": cpi_yoy["to_observation"]["observation_period"],
                    },
                    "measurements": {
                        "cpi_year_over_year_percent": cpi_rate,
                        "core_cpi_year_over_year_percent": core_rate,
                    },
                    "description": (
                        f"CPI changed {cpi_rate:+.3f}% year over year and core CPI "
                        f"changed {core_rate:+.3f}% over the same period; core CPI "
                        f"changed {relative}."
                    ),
                }
            )
    return observations


def analyze_macro_data(collected: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(collected, dict) or not isinstance(
        collected.get("observations"), list
    ):
        raise ValueError(
            "Macro input must be the macro_data collector result with an observations list."
        )

    as_of = _utc_now().date()
    metric_analysis: dict[str, dict[str, Any]] = {}
    invalid_observations: list[str] = []
    for metric, definition in METRIC_DEFINITIONS.items():
        report, invalid = _analyze_metric(
            metric, definition, collected["observations"], as_of
        )
        metric_analysis[metric] = report
        invalid_observations.extend(invalid)

    provider_status = {
        source: result.get("status", "unknown")
        for source, result in (collected.get("sources") or {}).items()
        if isinstance(result, dict)
    }
    unavailable_metrics = [
        metric
        for metric, report in metric_analysis.items()
        if report["status"] == "unavailable"
    ]
    stale_metrics = [
        metric
        for metric, report in metric_analysis.items()
        if report["status"] == "stale"
    ]
    provider_failures = {
        source: result.get("error")
        for source, result in (collected.get("sources") or {}).items()
        if isinstance(result, dict) and result.get("status") == "unavailable"
    }
    limitations = [
        f"{metric}: {limitation}"
        for metric, report in metric_analysis.items()
        for limitation in report["limitations"]
    ]
    limitations.extend(
        f"{source}: {error}" for source, error in provider_failures.items() if error
    )
    limitations.extend(invalid_observations)

    usable_count = len(metric_analysis) - len(unavailable_metrics)
    if usable_count == 0:
        data_status = "unavailable"
    elif unavailable_metrics or stale_metrics or limitations:
        data_status = "partial"
    else:
        data_status = "complete"

    return {
        "generated_at": _utc_now().isoformat(),
        "metric_analysis": metric_analysis,
        "cross_metric_observations": _cross_metric_observations(metric_analysis),
        "data_quality": {
            "status": data_status,
            "provider_status": provider_status,
            "unavailable_metrics": unavailable_metrics,
            "stale_metrics": stale_metrics,
            "invalid_observations": invalid_observations,
        },
        "limitations": limitations,
    }
