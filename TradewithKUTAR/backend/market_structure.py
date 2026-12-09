from __future__ import annotations

from typing import Any


def analyze_structure(
    candles: list[dict[str, Any]], swing_window: int = 2
) -> dict[str, Any]:
    if swing_window < 1:
        raise ValueError("swing_window must be at least 1.")
    if len(candles) < (swing_window * 2) + 5:
        return {
            "classification": "insufficient_data",
            "swing_highs": [],
            "swing_lows": [],
            "evidence": ["Not enough completed M15 candles to confirm swing structure."],
        }

    swing_highs: list[dict[str, Any]] = []
    swing_lows: list[dict[str, Any]] = []
    for index in range(swing_window, len(candles) - swing_window):
        candle = candles[index]
        neighbors = candles[index - swing_window : index] + candles[index + 1 : index + swing_window + 1]
        if all(candle["high"] > other["high"] for other in neighbors):
            swing_highs.append({"time_utc": candle["time_utc"], "price": candle["high"]})
        if all(candle["low"] < other["low"] for other in neighbors):
            swing_lows.append({"time_utc": candle["time_utc"], "price": candle["low"]})

    if len(swing_highs) < 2 or len(swing_lows) < 2:
        classification = "insufficient_confirmed_swings"
        evidence = ["Fewer than two confirmed swing highs or lows are available."]
    else:
        higher_highs = swing_highs[-1]["price"] > swing_highs[-2]["price"]
        higher_lows = swing_lows[-1]["price"] > swing_lows[-2]["price"]
        lower_highs = swing_highs[-1]["price"] < swing_highs[-2]["price"]
        lower_lows = swing_lows[-1]["price"] < swing_lows[-2]["price"]

        if higher_highs and higher_lows:
            classification = "higher_highs_higher_lows"
            evidence = ["The two latest confirmed swing highs and lows are both higher."]
        elif lower_highs and lower_lows:
            classification = "lower_highs_lower_lows"
            evidence = ["The two latest confirmed swing highs and lows are both lower."]
        else:
            classification = "mixed_structure"
            evidence = ["The latest confirmed swing highs and lows do not form matching HH/HL or LH/LL sequences."]

    return {
        "classification": classification,
        "swing_highs": swing_highs[-4:],
        "swing_lows": swing_lows[-4:],
        "evidence": evidence,
    }
