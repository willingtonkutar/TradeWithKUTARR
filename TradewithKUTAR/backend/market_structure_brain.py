from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend import config
from backend.market_data import Timeframe, get_completed_candles
from backend.market_state import summarize_market
from backend.market_structure import analyze_structure
from backend.mt5_connection import MT5ConnectionError

TIMEFRAMES: tuple[Timeframe, ...] = ("D1", "H4", "M15")
SWING_WINDOW = 2
MINIMUM_ANALYSIS_CANDLES = 30
COMMON_ANALYSIS_LOOKBACKS = {
    "structure_swing_window_each_side": SWING_WINDOW,
    "structure_comparison_pivots": 2,
    "price_progress_candles": 10,
    "immediate_behavior_candles": 5,
    "volatility_recent_candles": 5,
    "volatility_baseline_candles": 20,
    "minimum_candles_for_full_market_summary": MINIMUM_ANALYSIS_CANDLES,
}
ANALYSIS_LOOKBACKS = {
    timeframe: dict(COMMON_ANALYSIS_LOOKBACKS) for timeframe in TIMEFRAMES
}

_STRUCTURE_TRENDS = {
    "higher_highs_higher_lows": "rising",
    "lower_highs_lower_lows": "falling",
    "mixed_structure": "mixed",
}


def _timeframe_evidence(evidence: list[str], timeframe: str) -> list[str]:
    return [item.replace("M15", timeframe) for item in evidence]


def _recent_sequence(structure: dict[str, Any]) -> dict[str, str | None]:
    highs = structure["swing_highs"]
    lows = structure["swing_lows"]

    def compare(last: list[dict[str, Any]], field: str, rising: str, falling: str) -> str | None:
        if len(last) < 2:
            return None
        previous_value = last[-2][field]
        latest_value = last[-1][field]
        if latest_value > previous_value:
            return rising
        if latest_value < previous_value:
            return falling
        return "equal"

    return {
        "highs": compare(highs, "price", "HH", "LH"),
        "lows": compare(lows, "price", "HL", "LL"),
    }


def _empty_timeframe_report(
    timeframe: Timeframe, status: str, limitation: str
) -> dict[str, Any]:
    return {
        "timeframe": timeframe,
        "data_status": status,
        "candles_used": 0,
        "lookbacks": ANALYSIS_LOOKBACKS[timeframe],
        "latest_completed_candle": None,
        "structure": {
            "trend": "not_established",
            "classification": "insufficient_data",
            "recent_sequence": {"highs": None, "lows": None},
            "swing_highs": [],
            "swing_lows": [],
            "evidence": [],
        },
        "price_behavior": {
            "phase": "insufficient_data",
            "price_progress": None,
            "immediate_behavior": None,
            "volatility": None,
            "range_expansion_ratio": None,
            "range_overlap_ratio": None,
            "evidence_alignment": None,
            "evidence": [],
        },
        "data_quality": {"status": status, "limitations": [limitation]},
    }


def _analyze_timeframe(
    timeframe: Timeframe, candles: list[dict[str, Any]]
) -> dict[str, Any]:
    if not candles:
        return _empty_timeframe_report(
            timeframe, "unavailable", "No completed candles were returned."
        )

    structure = analyze_structure(candles, swing_window=SWING_WINDOW)
    trend = _STRUCTURE_TRENDS.get(structure["classification"], "not_established")
    market_state = summarize_market(
        candles,
        structure,
        {"classification": None},
    )
    latest = candles[-1]
    timestamp = latest["time_utc"]
    source = {
        "timeframe": timeframe,
        "latest_completed_candle_utc": timestamp,
    }

    limitations: list[str] = []
    if len(candles) < MINIMUM_ANALYSIS_CANDLES:
        limitations.append(
            f"Only {len(candles)} completed candles are available; "
            f"{MINIMUM_ANALYSIS_CANDLES} are required for the full market summary."
        )
    if market_state["price_progress"]["direction"] == "insufficient_data":
        limitations.append("Price progress is not established from the available candles.")
    if market_state["immediate_behavior"]["classification"] == "insufficient_data":
        limitations.append("Immediate candle behavior is not established from the available candles.")
    if market_state["volatility"]["classification"] == "insufficient_data":
        limitations.append("Volatility comparison is not available from the available candles.")
    if trend == "not_established":
        limitations.extend(_timeframe_evidence(structure["evidence"], timeframe))

    state_status = "sufficient" if len(candles) >= MINIMUM_ANALYSIS_CANDLES else "insufficient"
    return {
        "timeframe": timeframe,
        "data_status": state_status,
        "candles_used": len(candles),
        "lookbacks": ANALYSIS_LOOKBACKS[timeframe],
        "latest_completed_candle": {
            "time_utc": timestamp,
            "close": float(latest["close"]),
        },
        "structure": {
            **source,
            "trend": trend,
            "classification": structure["classification"],
            "recent_sequence": _recent_sequence(structure),
            "swing_highs": structure["swing_highs"],
            "swing_lows": structure["swing_lows"],
            "evidence": _timeframe_evidence(structure["evidence"], timeframe),
        },
        "price_behavior": {
            **source,
            "phase": market_state["phase"],
            "price_progress": market_state["price_progress"],
            "immediate_behavior": market_state["immediate_behavior"],
            "volatility": market_state["volatility"],
            "range_expansion_ratio": market_state["range_expansion_ratio"],
            "range_overlap_ratio": market_state["range_overlap_ratio"],
            "evidence_alignment": market_state["evidence_alignment"],
            "evidence": _timeframe_evidence(market_state["evidence"], timeframe),
        },
        "data_quality": {"status": state_status, "limitations": limitations},
    }


def _compare_timeframes(
    reports: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    trends = {
        timeframe: reports[timeframe]["structure"]["trend"]
        for timeframe in TIMEFRAMES
    }
    d1_trend, h4_trend, m15_trend = (
        trends["D1"],
        trends["H4"],
        trends["M15"],
    )

    if any(trend == "not_established" for trend in trends.values()):
        classification = "insufficient_evidence"
        summary = "At least one timeframe lacks an established structural sequence."
    elif d1_trend == h4_trend and d1_trend in ("rising", "falling"):
        if m15_trend == d1_trend:
            classification = "aligned"
            summary = "D1, H4 and M15 have matching recent structural behaviour."
        elif m15_trend in ("rising", "falling"):
            classification = "lower_timeframe_divergence"
            summary = (
                f"M15 is {m15_trend} while D1 and H4 are {d1_trend}; "
                "this lower-timeframe difference alone does not establish a higher-timeframe reversal."
            )
        else:
            classification = "transitioning"
            summary = (
                f"D1 and H4 are {d1_trend}, while M15 structure is mixed."
            )
    elif d1_trend in ("rising", "falling") and h4_trend in ("rising", "falling"):
        classification = "conflicting"
        summary = f"D1 is {d1_trend} while H4 is {h4_trend}."
    else:
        classification = "transitioning"
        summary = "At least one timeframe has mixed structure; the combined picture is transitioning."

    evidence = [
        {
            "timeframe": timeframe,
            "latest_completed_candle_utc": reports[timeframe][
                "latest_completed_candle"
            ]["time_utc"]
            if reports[timeframe]["latest_completed_candle"]
            else None,
            "trend": trends[timeframe],
            "classification": reports[timeframe]["structure"]["classification"],
            "recent_sequence": reports[timeframe]["structure"]["recent_sequence"],
        }
        for timeframe in TIMEFRAMES
    ]

    candidates = [
        reports[timeframe]
        for timeframe in TIMEFRAMES
        if reports[timeframe]["structure"]["classification"] in _STRUCTURE_TRENDS
    ]
    clearest = None
    if candidates:
        priority = {"D1": 0, "H4": 1, "M15": 2}

        def clarity_score(report: dict[str, Any]) -> tuple[int, int, int]:
            structure = report["structure"]
            confirmed_pivots = min(
                len(structure["swing_highs"]), len(structure["swing_lows"])
            )
            directional = int(structure["trend"] in ("rising", "falling"))
            return (
                confirmed_pivots,
                directional,
                -priority[report["timeframe"]],
            )

        selected = max(candidates, key=clarity_score)
        structure = selected["structure"]
        clearest = {
            "timeframe": selected["timeframe"],
            "trend": structure["trend"],
            "classification": structure["classification"],
            "confirmed_swing_highs": len(structure["swing_highs"]),
            "confirmed_swing_lows": len(structure["swing_lows"]),
            "latest_completed_candle_utc": structure[
                "latest_completed_candle_utc"
            ],
            "reason": (
                "Selected by the number of retained confirmed swing pairs; "
                "ties prefer directional sequences, then the higher timeframe."
            ),
        }

    return {
        "classification": classification,
        "summary": summary,
        "timeframe_trends": trends,
        "clearest_structural_evidence": clearest,
        "evidence": evidence,
    }


def build_market_structure_report() -> dict[str, Any]:
    reports: dict[str, dict[str, Any]] = {}
    for timeframe in TIMEFRAMES:
        try:
            candles = get_completed_candles(timeframe)
        except (MT5ConnectionError, ValueError) as exc:
            reports[timeframe] = _empty_timeframe_report(
                timeframe, "unavailable", str(exc)
            )
            continue
        reports[timeframe] = _analyze_timeframe(timeframe, candles)

    unavailable = [
        timeframe
        for timeframe, report in reports.items()
        if report["data_status"] == "unavailable"
    ]
    insufficient = [
        timeframe
        for timeframe, report in reports.items()
        if report["data_status"] == "insufficient"
    ]
    if len(unavailable) == len(TIMEFRAMES):
        overall_status = "unavailable"
    elif unavailable or insufficient:
        overall_status = "partial"
    else:
        overall_status = "complete"

    limitations = [
        f"{timeframe}: {limitation}"
        for timeframe, report in reports.items()
        for limitation in report["data_quality"]["limitations"]
    ]
    return {
        "symbol": config.LEGACY_MARKET_SYMBOL,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "timeframes": reports,
        "multi_timeframe_comparison": _compare_timeframes(reports),
        "data_quality": {
            "status": overall_status,
            "requested_candles_per_timeframe": config.LEGACY_MARKET_CANDLE_COUNT,
            "unavailable_timeframes": unavailable,
            "insufficient_timeframes": insufficient,
        },
        "limitations": limitations,
    }
