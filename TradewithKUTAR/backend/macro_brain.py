from __future__ import annotations

from typing import Any

from backend.macro_analysis import METRIC_DEFINITIONS

_RATE_METRICS = (
    "nominal_10_year_treasury_yield",
    "real_10_year_treasury_yield",
)
_INFLATION_METRICS = (
    "cpi_all_items_seasonally_adjusted",
    "core_cpi_seasonally_adjusted",
)
_EMPLOYMENT_METRICS = (
    "total_nonfarm_payrolls_seasonally_adjusted",
    "unemployment_rate_seasonally_adjusted",
    "average_hourly_earnings_total_private_seasonally_adjusted",
)


def _report_for(metric: str, metric_analysis: dict[str, Any]) -> dict[str, Any]:
    report = metric_analysis.get(metric)
    return report if isinstance(report, dict) else {}


def _change_for(
    metric: str,
    metric_analysis: dict[str, Any],
    change_name: str,
) -> dict[str, Any] | None:
    report = _report_for(metric, metric_analysis)
    if report.get("status") != "available" or report.get("freshness") == "stale":
        return None
    changes = report.get("calculated_changes")
    if not isinstance(changes, dict):
        return None
    change = changes.get(change_name)
    if not isinstance(change, dict) or change.get("status") != "available":
        return None
    if change.get("direction") not in {"rising", "falling", "unchanged"}:
        return None
    if not isinstance(change.get("from_observation"), dict) or not isinstance(
        change.get("to_observation"), dict
    ):
        return None
    return change


def _aligned_changes(
    first: dict[str, Any] | None,
    second: dict[str, Any] | None,
) -> bool:
    if first is None or second is None:
        return False
    first_periods = (
        first["from_observation"].get("observation_period"),
        first["to_observation"].get("observation_period"),
    )
    second_periods = (
        second["from_observation"].get("observation_period"),
        second["to_observation"].get("observation_period"),
    )
    return first_periods == second_periods


def _evidence(
    metric: str,
    metric_analysis: dict[str, Any],
    change_names: tuple[str, ...] = (),
) -> dict[str, Any]:
    report = _report_for(metric, metric_analysis)
    changes = report.get("calculated_changes")
    if not isinstance(changes, dict):
        changes = {}
    selected_changes = {
        name: changes[name]
        for name in change_names
        if isinstance(changes.get(name), dict)
    }

    observations: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any, Any]] = set()
    candidates = [
        report.get("latest_observation"),
        report.get("comparison_observation"),
    ]
    for change in selected_changes.values():
        candidates.extend(
            (change.get("from_observation"), change.get("to_observation"))
        )
    for item in candidates:
        if not isinstance(item, dict):
            continue
        identity = (
            item.get("series_id"),
            item.get("observation_period"),
            item.get("value"),
        )
        if identity in seen:
            continue
        seen.add(identity)
        observations.append(
            {
                "source": item.get("source", report.get("source")),
                "series_id": item.get("series_id", report.get("series_id")),
                "observation_period": item.get("observation_period"),
                "value": item.get("value"),
                "unit": item.get("unit", report.get("unit")),
                "freshness": item.get("freshness", report.get("freshness", "unknown")),
                "published_at": item.get("published_at"),
                "retrieved_at": item.get("retrieved_at"),
                "source_url": item.get("source_url"),
                "quality_notes": item.get("quality_notes", []),
            }
        )

    return {
        "metric": metric,
        "source": report.get("source"),
        "series_id": report.get("series_id"),
        "status": report.get("status", "unavailable"),
        "freshness": report.get("freshness", "unavailable"),
        "observations": observations,
        "calculated_changes": selected_changes,
    }


def _metric_summary(
    metric: str,
    metric_analysis: dict[str, Any],
    change_names: tuple[str, ...],
) -> dict[str, Any]:
    report = _report_for(metric, metric_analysis)
    evidence = _evidence(metric, metric_analysis, change_names)
    changes = evidence["calculated_changes"]
    return {
        "metric": metric,
        "source": report.get("source"),
        "series_id": report.get("series_id"),
        "unit": report.get("unit"),
        "status": report.get("status", "unavailable"),
        "freshness": report.get("freshness", "unavailable"),
        "latest_observation": report.get("latest_observation"),
        "comparison_observation": report.get("comparison_observation"),
        "monthly_change": changes.get("month_over_month"),
        "year_over_year_change": changes.get("year_over_year"),
        "previous_observation_change": changes.get("previous_observation"),
        "evidence": evidence,
    }


def _aligned_pair_evidence(
    first_metric: str,
    second_metric: str,
    metric_analysis: dict[str, Any],
    change_name: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    first_change = _change_for(first_metric, metric_analysis, change_name)
    second_change = _change_for(second_metric, metric_analysis, change_name)
    if first_change is None or second_change is None:
        return None, None, "A required measurement is missing, stale, or insufficient."
    if not _aligned_changes(first_change, second_change):
        return None, None, "The measurements do not cover the same observation periods."
    return first_change, second_change, None


def _pair_direction(first: dict[str, Any], second: dict[str, Any]) -> str:
    first_direction = first["direction"]
    second_direction = second["direction"]
    if first_direction != second_direction:
        return "mixed"
    return {
        "rising": "increasing",
        "falling": "decreasing",
        "unchanged": "stable",
    }[first_direction]


def _rate_classification(
    metric: str, metric_analysis: dict[str, Any]
) -> dict[str, Any]:
    report = _report_for(metric, metric_analysis)
    change = _change_for(metric, metric_analysis, "previous_observation")
    if change is None:
        classification = "insufficient_evidence"
        reason = "A current, non-stale comparison is unavailable."
    else:
        classification = {
            "rising": "rising",
            "falling": "falling",
            "unchanged": "stable",
        }[change["direction"]]
        reason = (
            "Classification follows the exact direction of the latest available "
            "daily observation change; no threshold is applied."
        )
    return {
        **_metric_summary(metric, metric_analysis, ("previous_observation",)),
        "classification": classification,
        "classification_rule": reason,
        "limitations": list(report.get("limitations") or []),
    }


def _interest_rate_environment(
    metric_analysis: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    nominal_metric, real_metric = _RATE_METRICS
    nominal = _rate_classification(nominal_metric, metric_analysis)
    real = _rate_classification(real_metric, metric_analysis)
    nominal_change, real_change, issue = _aligned_pair_evidence(
        nominal_metric,
        real_metric,
        metric_analysis,
        "previous_observation",
    )
    if issue:
        relationship = {
            "classification": "insufficient_evidence",
            "description": issue,
            "evidence": [
                _evidence(nominal_metric, metric_analysis, ("previous_observation",)),
                _evidence(real_metric, metric_analysis, ("previous_observation",)),
            ],
        }
    else:
        assert nominal_change is not None and real_change is not None
        nominal_direction = nominal_change["direction"]
        real_direction = real_change["direction"]
        if nominal_direction == "rising" and real_direction == "rising":
            classification = "both_rising"
            description = "Nominal and real 10-year yields rose over the aligned observation period."
        elif nominal_direction == "falling" and real_direction == "falling":
            classification = "both_falling"
            description = "Nominal and real 10-year yields fell over the aligned observation period."
        elif nominal_direction == "rising" and real_direction == "falling":
            classification = "nominal_rising_real_falling"
            description = "Nominal yields rose while real yields fell over the aligned observation period."
        elif nominal_direction == "falling" and real_direction == "rising":
            classification = "nominal_falling_real_rising"
            description = "Nominal yields fell while real yields rose over the aligned observation period."
        elif nominal_direction == real_direction == "unchanged":
            classification = "both_stable"
            description = "Both yields were unchanged over the aligned observation period."
        else:
            classification = "mixed"
            description = "The yield movements were mixed over the aligned observation period."
        relationship = {
            "classification": classification,
            "description": description,
            "observation_periods": {
                "from": nominal_change["from_observation"]["observation_period"],
                "to": nominal_change["to_observation"]["observation_period"],
            },
            "evidence": [
                _evidence(nominal_metric, metric_analysis, ("previous_observation",)),
                _evidence(real_metric, metric_analysis, ("previous_observation",)),
            ],
        }
    limitations = nominal["limitations"] + real["limitations"]
    if issue:
        limitations.append(issue)
    return (
        {
            "nominal_10_year_yield": nominal,
            "real_10_year_yield": real,
            "yield_relationship": relationship,
        },
        limitations,
    )


def _inflation_environment(
    metric_analysis: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    headline_metric, core_metric = _INFLATION_METRICS
    headline = _metric_summary(
        headline_metric, metric_analysis, ("month_over_month", "year_over_year")
    )
    core = _metric_summary(
        core_metric, metric_analysis, ("month_over_month", "year_over_year")
    )
    headline_mom = _change_for(headline_metric, metric_analysis, "month_over_month")
    core_mom = _change_for(core_metric, metric_analysis, "month_over_month")
    headline_yoy = _change_for(headline_metric, metric_analysis, "year_over_year")
    core_yoy = _change_for(core_metric, metric_analysis, "year_over_year")
    limitations = (
        list(_report_for(headline_metric, metric_analysis).get("limitations") or [])
        + list(_report_for(core_metric, metric_analysis).get("limitations") or [])
    )

    if not _aligned_changes(headline_mom, core_mom):
        classification = "insufficient_evidence"
        momentum = "insufficient_evidence"
        comparison = {
            "classification": "insufficient_evidence",
            "description": "Headline and core monthly changes are not both available for the same periods.",
            "evidence": [
                _evidence(headline_metric, metric_analysis, ("month_over_month",)),
                _evidence(core_metric, metric_analysis, ("month_over_month",)),
            ],
        }
        limitations.append(
            "Comparable headline and core monthly changes are required to classify current inflation movement."
        )
    else:
        assert headline_mom is not None and core_mom is not None
        classification = _pair_direction(headline_mom, core_mom)
        momentum = "insufficient_evidence"
        comparison = {
            "classification": (
                "different_directions"
                if headline_mom["direction"] != core_mom["direction"]
                else "same_direction"
            ),
            "headline_monthly_percent_change": headline_mom.get("percentage_change"),
            "core_monthly_percent_change": core_mom.get("percentage_change"),
            "observation_periods": {
                "from": headline_mom["from_observation"]["observation_period"],
                "to": headline_mom["to_observation"]["observation_period"],
            },
            "description": (
                f"Headline CPI moved {headline_mom['direction']} and core CPI moved "
                f"{core_mom['direction']} over the same monthly period."
            ),
            "evidence": [
                _evidence(
                    headline_metric,
                    metric_analysis,
                    ("month_over_month", "year_over_year"),
                ),
                _evidence(
                    core_metric,
                    metric_analysis,
                    ("month_over_month", "year_over_year"),
                ),
            ],
        }
        limitations.append(
            "Acceleration or slowing cannot be classified: macro_analysis supplies the latest monthly change but not the preceding month's monthly change."
        )

    yoy_comparison: dict[str, Any]
    if _aligned_changes(headline_yoy, core_yoy):
        assert headline_yoy is not None and core_yoy is not None
        headline_rate = headline_yoy.get("percentage_change")
        core_rate = core_yoy.get("percentage_change")
        if headline_rate is None or core_rate is None:
            yoy_classification = "insufficient_evidence"
            description = "Comparable year-over-year inflation rates are unavailable."
        elif headline_rate > core_rate:
            yoy_classification = "headline_higher"
            description = "Headline CPI's year-over-year rate exceeded core CPI's for the same periods."
        elif headline_rate < core_rate:
            yoy_classification = "core_higher"
            description = "Core CPI's year-over-year rate exceeded headline CPI's for the same periods."
        else:
            yoy_classification = "equal"
            description = "Headline and core CPI had equal year-over-year rates for the same periods."
        yoy_comparison = {
            "classification": yoy_classification,
            "headline_percent_change": headline_rate,
            "core_percent_change": core_rate,
            "observation_periods": {
                "from": headline_yoy["from_observation"]["observation_period"],
                "to": headline_yoy["to_observation"]["observation_period"],
            },
            "description": description,
            "evidence": [
                _evidence(headline_metric, metric_analysis, ("year_over_year",)),
                _evidence(core_metric, metric_analysis, ("year_over_year",)),
            ],
        }
    else:
        yoy_comparison = {
            "classification": "insufficient_evidence",
            "description": "Comparable headline and core year-over-year rates are unavailable.",
            "evidence": [
                _evidence(headline_metric, metric_analysis, ("year_over_year",)),
                _evidence(core_metric, metric_analysis, ("year_over_year",)),
            ],
        }

    return (
        {
            "classification": classification,
            "classification_rule": (
                "Increasing/decreasing describes the direction of both latest "
                "month-over-month CPI index changes; it does not mean inflation "
                "is accelerating or slowing."
            ),
            "momentum_classification": momentum,
            "momentum_rule": (
                "Acceleration or slowing requires two comparable monthly inflation rates; "
                "the supplied analysis report exposes only the latest monthly rate."
            ),
            "headline_cpi": headline,
            "core_cpi": core,
            "headline_core_monthly_comparison": comparison,
            "headline_core_year_over_year_comparison": yoy_comparison,
        },
        limitations,
    )


def _employment_environment(
    metric_analysis: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    payroll_metric, unemployment_metric, earnings_metric = _EMPLOYMENT_METRICS
    payroll = _metric_summary(
        payroll_metric, metric_analysis, ("month_over_month", "year_over_year")
    )
    unemployment = _metric_summary(
        unemployment_metric, metric_analysis, ("month_over_month", "year_over_year")
    )
    earnings = _metric_summary(
        earnings_metric, metric_analysis, ("month_over_month", "year_over_year")
    )
    payroll_change, unemployment_change, issue = _aligned_pair_evidence(
        payroll_metric,
        unemployment_metric,
        metric_analysis,
        "month_over_month",
    )
    limitations = [
        *list(_report_for(payroll_metric, metric_analysis).get("limitations") or []),
        *list(_report_for(unemployment_metric, metric_analysis).get("limitations") or []),
        *list(_report_for(earnings_metric, metric_analysis).get("limitations") or []),
    ]

    if issue:
        classification = "insufficient_evidence"
        alignment = {
            "classification": "insufficient_evidence",
            "description": issue,
            "evidence": [
                _evidence(payroll_metric, metric_analysis, ("month_over_month",)),
                _evidence(unemployment_metric, metric_analysis, ("month_over_month",)),
            ],
        }
        limitations.append(issue)
    else:
        assert payroll_change is not None and unemployment_change is not None
        payroll_direction = payroll_change["direction"]
        unemployment_direction = unemployment_change["direction"]
        payroll_signal = {
            "rising": "strengthening",
            "falling": "weakening",
            "unchanged": "stable",
        }[payroll_direction]
        unemployment_signal = {
            "falling": "strengthening",
            "rising": "weakening",
            "unchanged": "stable",
        }[unemployment_direction]
        signals = {payroll_signal, unemployment_signal}
        if signals == {"strengthening"}:
            classification = "strengthening"
        elif signals == {"weakening"}:
            classification = "weakening"
        elif signals == {"stable"}:
            classification = "stable"
        elif "stable" in signals and len(signals) == 2:
            classification = next(signal for signal in signals if signal != "stable")
        else:
            classification = "mixed"
        alignment = {
            "classification": classification,
            "payroll_signal": payroll_signal,
            "unemployment_signal": unemployment_signal,
            "observation_periods": {
                "from": payroll_change["from_observation"]["observation_period"],
                "to": payroll_change["to_observation"]["observation_period"],
            },
            "description": (
                f"Payrolls indicate {payroll_signal}; the unemployment-rate movement "
                f"indicates {unemployment_signal} under the stated rule."
            ),
            "classification_rule": (
                "Payroll increases are classified as strengthening and decreases as weakening; "
                "a falling unemployment rate is classified as strengthening and a rising rate "
                "as weakening. Opposing signals are mixed; an unchanged measure does not "
                "override the other measure."
            ),
            "evidence": [
                _evidence(payroll_metric, metric_analysis, ("month_over_month",)),
                _evidence(unemployment_metric, metric_analysis, ("month_over_month",)),
            ],
        }

    earnings_change = _change_for(
        earnings_metric, metric_analysis, "month_over_month"
    )
    wage_movement = (
        earnings_change["direction"] if earnings_change is not None else "insufficient_evidence"
    )
    if earnings_change is None:
        limitations.append(
            "Average hourly earnings movement is unavailable or stale for the latest month."
        )

    return (
        {
            "classification": classification,
            "employment_alignment": alignment,
            "nonfarm_payrolls": payroll,
            "unemployment_rate": unemployment,
            "average_hourly_earnings": earnings,
            "wage_measurement_movement": {
                "classification": wage_movement,
                "evidence": _evidence(
                    earnings_metric, metric_analysis, ("month_over_month",)
                ),
            },
        },
        limitations,
    )


def _cross_category_relationships(
    metric_analysis: dict[str, Any],
    interest: dict[str, Any],
    inflation: dict[str, Any],
    employment: dict[str, Any],
) -> list[dict[str, Any]]:
    relationships: list[dict[str, Any]] = []
    yield_relationship = interest["yield_relationship"]
    if yield_relationship["classification"] != "insufficient_evidence":
        relationships.append(
            {
                "relationship": "nominal_and_real_yield_movements",
                "classification": yield_relationship["classification"],
                "description": yield_relationship["description"],
                "evidence": yield_relationship["evidence"],
            }
        )

    monthly_inflation = inflation["headline_core_monthly_comparison"]
    if monthly_inflation["classification"] != "insufficient_evidence":
        relationships.append(
            {
                "relationship": "headline_and_core_monthly_inflation",
                "classification": monthly_inflation["classification"],
                "description": monthly_inflation["description"],
                "evidence": monthly_inflation["evidence"],
            }
        )
    yoy_inflation = inflation["headline_core_year_over_year_comparison"]
    if yoy_inflation["classification"] != "insufficient_evidence":
        relationships.append(
            {
                "relationship": "headline_and_core_year_over_year_inflation",
                "classification": yoy_inflation["classification"],
                "description": yoy_inflation["description"],
                "evidence": yoy_inflation["evidence"],
            }
        )

    employment_alignment = employment["employment_alignment"]
    if employment_alignment["classification"] != "insufficient_evidence":
        relationships.append(
            {
                "relationship": "payrolls_and_unemployment",
                "classification": employment_alignment["classification"],
                "description": employment_alignment["description"],
                "evidence": employment_alignment["evidence"],
            }
        )

    inflation_month = _change_for(
        "cpi_all_items_seasonally_adjusted", metric_analysis, "month_over_month"
    )
    payroll_month = _change_for(
        "total_nonfarm_payrolls_seasonally_adjusted",
        metric_analysis,
        "month_over_month",
    )
    unemployment_month = _change_for(
        "unemployment_rate_seasonally_adjusted",
        metric_analysis,
        "month_over_month",
    )
    core_month = _change_for(
        "core_cpi_seasonally_adjusted", metric_analysis, "month_over_month"
    )
    if (
        _aligned_changes(inflation_month, payroll_month)
        and _aligned_changes(inflation_month, unemployment_month)
        and _aligned_changes(inflation_month, core_month)
    ):
        assert (
            inflation_month is not None
            and payroll_month is not None
            and unemployment_month is not None
            and core_month is not None
        )
        inflation_direction = _pair_direction(inflation_month, core_month)
        employment_classification = employment_alignment["classification"]
        if inflation_direction == "mixed" or employment_classification == "mixed":
            classification = "mixed_measurements"
        elif (
            inflation_direction == "increasing"
            and employment_classification == "weakening"
        ) or (
            inflation_direction == "decreasing"
            and employment_classification == "strengthening"
        ):
            classification = "different_directional_evidence"
        else:
            classification = "no_opposing_directional_evidence"
        relationships.append(
            {
                "relationship": "inflation_and_employment_measurements",
                "classification": classification,
                "description": (
                    "This records co-observed directions only; it does not assert a causal "
                    "relationship or explain asset-price movement."
                ),
                "observation_periods": {
                    "from": inflation_month["from_observation"]["observation_period"],
                    "to": inflation_month["to_observation"]["observation_period"],
                },
                "evidence": [
                    _evidence(
                        metric,
                        metric_analysis,
                        ("month_over_month",),
                    )
                    for metric in (
                        "cpi_all_items_seasonally_adjusted",
                        "core_cpi_seasonally_adjusted",
                        "total_nonfarm_payrolls_seasonally_adjusted",
                        "unemployment_rate_seasonally_adjusted",
                    )
                ],
            }
        )
    return relationships


def _category_quality(
    metrics: tuple[str, ...],
    metric_analysis: dict[str, Any],
    required_changes: dict[str, tuple[str, ...]],
) -> dict[str, Any]:
    unavailable = [
        metric
        for metric in metrics
        if _report_for(metric, metric_analysis).get("status")
        in {"unavailable", None}
    ]
    stale = [
        metric
        for metric in metrics
        if _report_for(metric, metric_analysis).get("status") == "stale"
        or _report_for(metric, metric_analysis).get("freshness") == "stale"
    ]
    insufficient = [
        f"{metric}.{change_name}"
        for metric in metrics
        for change_name in required_changes.get(metric, ())
        if _change_for(metric, metric_analysis, change_name) is None
    ]
    if len(unavailable) == len(metrics):
        status = "unavailable"
    elif unavailable or stale or insufficient:
        status = "partial"
    else:
        status = "complete"
    return {
        "status": status,
        "unavailable_metrics": unavailable,
        "stale_metrics": stale,
        "insufficient_comparisons": insufficient,
    }


def build_macro_brain_report(analysis: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(analysis, dict) or not isinstance(
        analysis.get("metric_analysis"), dict
    ):
        raise ValueError(
            "Macro Brain input must be the macro_analysis result with a metric_analysis mapping."
        )

    metric_analysis = analysis["metric_analysis"]
    interest, interest_limitations = _interest_rate_environment(metric_analysis)
    inflation, inflation_limitations = _inflation_environment(metric_analysis)
    employment, employment_limitations = _employment_environment(metric_analysis)
    relationships = _cross_category_relationships(
        metric_analysis, interest, inflation, employment
    )

    interest_quality = _category_quality(
        _RATE_METRICS,
        metric_analysis,
        {metric: ("previous_observation",) for metric in _RATE_METRICS},
    )
    inflation_quality = _category_quality(
        _INFLATION_METRICS,
        metric_analysis,
        {
            metric: ("month_over_month", "year_over_year")
            for metric in _INFLATION_METRICS
        },
    )
    employment_quality = _category_quality(
        _EMPLOYMENT_METRICS,
        metric_analysis,
        {metric: ("month_over_month",) for metric in _EMPLOYMENT_METRICS},
    )

    supporting_evidence = [
        _evidence(
            metric,
            metric_analysis,
            tuple(
                change_name
                for change_name in (
                    "previous_observation",
                    "month_over_month",
                    "year_over_year",
                )
                if isinstance(
                    _report_for(metric, metric_analysis).get(
                        "calculated_changes"
                    ),
                    dict,
                )
                and change_name
                in _report_for(metric, metric_analysis)["calculated_changes"]
            ),
        )
        for metric in METRIC_DEFINITIONS
    ]

    category_statuses = {
        "interest_rate_environment": interest_quality["status"],
        "inflation_environment": inflation_quality["status"],
        "employment_environment": employment_quality["status"],
    }
    all_statuses = list(category_statuses.values())
    input_quality = analysis.get("data_quality")
    input_quality_status = (
        input_quality.get("status")
        if isinstance(input_quality, dict)
        else None
    )
    if all(status == "unavailable" for status in all_statuses):
        overall_status = "unavailable"
    elif any(status != "complete" for status in all_statuses) or input_quality_status in {
        "partial",
        "unavailable",
    }:
        overall_status = "partial"
    else:
        overall_status = "complete"

    limitations: list[str] = []
    for name, entries in (
        ("interest rates", interest_limitations),
        ("inflation", inflation_limitations),
        ("employment", employment_limitations),
    ):
        limitations.extend(f"{name}: {item}" for item in entries)
    input_limitations = analysis.get("limitations")
    if isinstance(input_limitations, list):
        limitations.extend(
            str(item) for item in input_limitations if isinstance(item, str)
        )
    limitations = list(dict.fromkeys(limitations))

    agreeing = [
        item
        for item in relationships
        if item["classification"]
        in {
            "both_rising",
            "both_falling",
            "both_stable",
            "same_direction",
            "strengthening",
            "weakening",
            "stable",
            "no_opposing_directional_evidence",
        }
    ]
    conflicting = [
        item
        for item in relationships
        if item["classification"]
        in {
            "nominal_rising_real_falling",
            "nominal_falling_real_rising",
            "mixed",
            "different_directions",
            "different_directional_evidence",
            "mixed_measurements",
            "headline_higher",
            "core_higher",
        }
    ]
    insufficient = [
        section
        for section, status in category_statuses.items()
        if status != "complete"
    ]
    if input_quality_status in {"partial", "unavailable"} and not insufficient:
        insufficient.append("macro_analysis_data_quality")
    measured_changes = []
    for evidence in supporting_evidence:
        if evidence["status"] in {"available", "stale"}:
            measured_changes.append(
                {
                    "metric": evidence["metric"],
                    "source": evidence["source"],
                    "series_id": evidence["series_id"],
                    "freshness": evidence["freshness"],
                    "calculated_changes": evidence["calculated_changes"],
                }
            )

    return {
        "generated_at": analysis.get("generated_at"),
        "interest_rate_environment": {
            **interest,
            "data_quality": interest_quality,
        },
        "inflation_environment": {
            **inflation,
            "data_quality": inflation_quality,
        },
        "employment_environment": {
            **employment,
            "data_quality": employment_quality,
        },
        "cross_category_relationships": relationships,
        "overall_assessment": {
            "status": overall_status,
            "measured_observations": measured_changes,
            "areas_of_agreement": agreeing,
            "areas_of_conflict": conflicting,
            "areas_of_insufficient_evidence": insufficient,
            "limitations": limitations,
        },
        "supporting_evidence": supporting_evidence,
        "data_quality": {
            "status": overall_status,
            "analysis_data_quality": input_quality,
            "category_statuses": category_statuses,
        },
        "limitations": limitations,
    }
