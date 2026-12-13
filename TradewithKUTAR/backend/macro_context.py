from __future__ import annotations

from typing import Any

from backend import storage

_GOLD_RATE_METRICS = (
    "real_10_year_treasury_yield",
    "nominal_2_year_treasury_yield",
    "nominal_10_year_treasury_yield",
)
_USD_METRICS = ("us_dollar_index", "usd_jpy")
COT_REPORTS_REQUIRED = 52


def _cot_flow_label(
    net_position: float | None,
    long_change: float | None,
    short_change: float | None,
) -> str:
    if net_position is None or long_change is None or short_change is None:
        return "COT Flow — Waiting for a Prior Weekly Report"

    if net_position > 0:
        if long_change > 0 and short_change < 0:
            if abs(short_change) > long_change:
                return "Buyers in Control — Short Covering Rally"
            return "Buyers in Control — Adding Fresh Longs"
        if long_change > 0 and short_change >= 0:
            if long_change > short_change:
                return "Buyers in Control — Adding Fresh Longs"
            return "Mixed Positioning — Longs and Shorts Added"
        if long_change < 0:
            return "Buyers Trimming — Closing Long Positions"
        if short_change < 0:
            return "Buyers in Control — Short Covering Rally"
        return "Buyers in Control — Positioning Steady"

    if net_position < 0:
        if short_change > 0:
            return "Sellers in Control — Adding Fresh Shorts"
        if short_change < 0:
            return "Sellers Trimming — Covering Short Positions"
        if long_change < 0:
            return "Sellers in Control — Long Liquidation"
        return "Sellers in Control — Positioning Steady"

    return "Positioning Balanced — No Net Bias"


def _crowding_context(reports: list[dict[str, Any]]) -> dict[str, Any]:
    valid_nets = [
        float(report["managed_money_net_positioning"])
        for report in reports
        if isinstance(report.get("managed_money_net_positioning"), (int, float))
        and not isinstance(report.get("managed_money_net_positioning"), bool)
    ][-COT_REPORTS_REQUIRED:]
    if len(valid_nets) < COT_REPORTS_REQUIRED:
        return {
            "status": "insufficient_history",
            "percentile": None,
            "classification": "Building 52-week history",
            "reports_used": len(valid_nets),
            "reports_required": COT_REPORTS_REQUIRED,
        }

    current = valid_nets[-1]
    lower_count = sum(value < current for value in valid_nets)
    equal_count = sum(value == current for value in valid_nets)
    percentile = (
        lower_count + (equal_count - 1) / 2
    ) / (len(valid_nets) - 1) * 100
    if percentile <= 10:
        classification = "Crowded Short"
    elif percentile <= 25:
        classification = "Under-positioned"
    elif percentile <= 75:
        classification = "Balanced"
    else:
        classification = "Crowded Long"
    return {
        "status": "available",
        "percentile": percentile,
        "classification": classification,
        "reports_used": COT_REPORTS_REQUIRED,
        "reports_required": COT_REPORTS_REQUIRED,
    }


def build_cot_positioning(history: list[dict[str, Any]]) -> dict[str, Any]:
    reports = [dict(report) for report in history]
    for report in reports:
        for prefix in ("managed_money", "producer_merchant"):
            net_key = f"{prefix}_net_positioning"
            long_value = report.get(f"{prefix}_long")
            short_value = report.get(f"{prefix}_short")
            if (
                report.get(net_key) is None
                and isinstance(long_value, (int, float))
                and isinstance(short_value, (int, float))
            ):
                report[net_key] = long_value - short_value

    for index, report in enumerate(reports):
        previous_report = reports[index - 1] if index > 0 else None
        long_change = (
            report.get("managed_money_long")
            - previous_report.get("managed_money_long")
            if previous_report
            and isinstance(report.get("managed_money_long"), (int, float))
            and isinstance(previous_report.get("managed_money_long"), (int, float))
            else None
        )
        short_change = (
            report.get("managed_money_short")
            - previous_report.get("managed_money_short")
            if previous_report
            and isinstance(report.get("managed_money_short"), (int, float))
            and isinstance(previous_report.get("managed_money_short"), (int, float))
            else None
        )
        report["long_change"] = long_change
        report["short_change"] = short_change
        report["net_change"] = (
            report.get("managed_money_net_positioning")
            - previous_report.get("managed_money_net_positioning")
            if previous_report
            and isinstance(
                report.get("managed_money_net_positioning"), (int, float)
            )
            and isinstance(
                previous_report.get("managed_money_net_positioning"),
                (int, float),
            )
            else None
        )
        report["action_label"] = _cot_flow_label(
            report.get("managed_money_net_positioning"),
            long_change,
            short_change,
        )

    latest = reports[-1] if reports else None
    long_change = latest.get("long_change") if latest else None
    short_change = latest.get("short_change") if latest else None
    latest_net = (
        latest.get("managed_money_net_positioning") if latest else None
    )
    net_change = (
        latest.get("net_change")
        if latest
        else None
    )
    action = (
        latest.get("action_label", "COT Flow — Waiting for a Prior Weekly Report")
        if latest
        else "COT Flow — Waiting for a Prior Weekly Report"
    )
    flow = {
        "action": action,
        "long_change": long_change,
        "short_change": short_change,
        "net_change": net_change,
        "longs_added": max(long_change, 0) if long_change is not None else None,
        "longs_closed": max(-long_change, 0) if long_change is not None else None,
        "shorts_added": max(short_change, 0) if short_change is not None else None,
        "shorts_covered": max(-short_change, 0) if short_change is not None else None,
    }
    crowding = _crowding_context(reports)

    if latest is None:
        summary = "Refresh macro data to load weekly COMEX gold positioning."
        headline = "COT Positioning Not Available"
        status = "unavailable"
    elif latest_net is None:
        summary = "The latest CFTC report does not include complete Managed Money positioning."
        headline = "COT Report Incomplete"
        status = "partial"
    else:
        net_description = (
            f"net long by {abs(latest_net):,.0f} contracts"
            if latest_net > 0
            else f"net short by {abs(latest_net):,.0f} contracts"
            if latest_net < 0
            else "near flat"
        )
        flow_description = (
            f"longs added {flow['longs_added']:,.0f}"
            if flow["longs_added"]
            else f"longs closed {flow['longs_closed']:,.0f}"
            if flow["longs_closed"]
            else "longs were unchanged"
        )
        flow_description += (
            f" and shorts added {flow['shorts_added']:,.0f}"
            if flow["shorts_added"]
            else f" and shorts covered {flow['shorts_covered']:,.0f}"
            if flow["shorts_covered"]
            else " while shorts were unchanged"
        )
        crowding_description = (
            f"crowding sits at {crowding['percentile']:.0f}th percentile ({crowding['classification'].lower()})"
            if crowding["percentile"] is not None
            else crowding["classification"].lower()
        )
        summary = (
            f"Managed Money is {net_description}; this week, {flow_description}; "
            f"{crowding_description}."
        )
        headline = action
        status = "available" if latest.get("status") == "available" else "partial"

    return {
        "status": status,
        "headline": headline,
        "summary": summary,
        "report_count": len(reports),
        "latest": latest,
        "weekly_flow": flow,
        "crowding": crowding,
        "history": reports[-COT_REPORTS_REQUIRED:],
    }


def _metric_by_name(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        observation["metric"]: observation
        for observation in snapshot["observations"]
        if isinstance(observation, dict) and isinstance(observation.get("metric"), str)
    }


def _factor(
    metrics: dict[str, dict[str, Any]],
    metric_names: tuple[str, ...],
    *,
    gold_effect: str,
    description: str,
) -> dict[str, Any]:
    available = [
        metrics[name]
        for name in metric_names
        if name in metrics
        and metrics[name]["changes"]["one_observation"]["status"] == "available"
    ]
    if not available:
        return {
            "status": "insufficient_history",
            "classification": "unknown",
            "description": description,
            "metrics": list(metric_names),
        }

    directions: set[str] = set()
    for observation in available:
        delta = observation["changes"]["one_observation"]["delta"]
        if delta is None or delta == 0:
            continue
        directions.add("rising" if delta > 0 else "falling")
    if not directions:
        classification = "neutral"
    elif len(directions) > 1:
        classification = "mixed"
    elif next(iter(directions)) == "rising":
        classification = gold_effect
    else:
        classification = "tailwind" if gold_effect == "headwind" else "headwind"

    return {
        "status": "available",
        "classification": classification,
        "description": description,
        "metrics": [
            {
                "metric": observation["metric"],
                "value": observation["current"]["value"],
                "unit": observation["current"]["unit"],
                "observation_period": observation["current"]["observation_period"],
                "one_observation_delta": observation["changes"][
                    "one_observation"
                ]["delta"],
                "freshness": observation["current"]["freshness"],
            }
            for observation in available
        ],
    }


def _macro_summary(snapshot: dict[str, Any]) -> dict[str, Any]:
    metrics = _metric_by_name(snapshot)
    rates = _factor(
        metrics,
        _GOLD_RATE_METRICS,
        gold_effect="headwind",
        description=(
            "Rising yields generally increase the opportunity cost of holding gold; "
            "falling yields can ease that pressure."
        ),
    )
    dollar = _factor(
        metrics,
        _USD_METRICS,
        gold_effect="headwind",
        description=(
            "A rising dollar proxy can pressure gold; DXY and USDJPY are treated as "
            "proxies, not proof of cause."
        ),
    )

    classifications = [
        factor["classification"]
        for factor in (rates, dollar)
        if factor["classification"] in {"headwind", "tailwind"}
    ]
    if not classifications:
        overall = "insufficient_evidence"
    elif "headwind" in classifications and "tailwind" in classifications:
        overall = "mixed"
    elif "headwind" in classifications:
        overall = "headwind"
    else:
        overall = "tailwind"

    quality = {
        "stale_metrics": [
            item["metric"]
            for item in snapshot["observations"]
            if item["current"]["freshness"] == "stale"
        ],
        "unavailable_metrics": [
            item["metric"]
            for item in snapshot["observations"]
            if item["current"]["status"] == "unavailable"
        ],
        "insufficient_comparisons": [
            item["metric"]
            for item in snapshot["observations"]
            if item["changes"]["one_observation"]["status"]
            != "available"
        ],
    }
    return {
        "classification": overall,
        "rates": rates,
        "dollar": dollar,
        "quality": quality,
        "notes": [
            "These are deterministic directional observations, not trading instructions.",
            "COT positioning is reported as net contracts; crowding thresholds are not inferred.",
            "Calendar surprises are numerical actual-minus-forecast differences; their market impact is not assumed.",
        ],
    }


def build_macro_snapshot(collected: dict[str, Any]) -> dict[str, Any]:
    """Persist newly collected evidence and build a macro-only mentor context."""
    collection_id = storage.save_macro_snapshot(collected)
    snapshot = storage.get_macro_snapshot()
    snapshot["collection_id"] = collection_id
    snapshot["macro_summary"] = _macro_summary(snapshot)
    snapshot["cot_positioning"] = build_cot_positioning(
        storage.get_cot_positioning_history()
    )
    return snapshot


def get_saved_macro_snapshot() -> dict[str, Any]:
    """Build the macro-only mentor context from local history without fetching feeds."""
    snapshot = storage.get_macro_snapshot()
    snapshot["macro_summary"] = _macro_summary(snapshot)
    snapshot["cot_positioning"] = build_cot_positioning(
        storage.get_cot_positioning_history()
    )
    return snapshot
