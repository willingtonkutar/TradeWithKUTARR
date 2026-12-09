from __future__ import annotations

from typing import Any


def analyze_tick_volume(
    candles: list[dict[str, Any]], baseline_period: int = 20
) -> dict[str, Any]:
    if baseline_period < 2:
        raise ValueError("baseline_period must be at least 2.")
    if len(candles) < baseline_period + 1:
        return {
            "kind": "tick_volume",
            "classification": "insufficient_data",
            "latest": None,
            "baseline": None,
            "relative_to_baseline": None,
            "note": "MT5 did not provide enough completed candles for a tick-volume comparison.",
        }

    latest = float(candles[-1]["tick_volume"])
    baseline_values = [float(candle["tick_volume"]) for candle in candles[-baseline_period - 1 : -1]]
    baseline = sum(baseline_values) / len(baseline_values)
    ratio = latest / baseline if baseline > 0 else None

    if ratio is None:
        classification = "unavailable_baseline"
    elif ratio >= 1.5:
        classification = "above_recent_baseline"
    elif ratio <= 0.67:
        classification = "below_recent_baseline"
    else:
        classification = "near_recent_baseline"

    return {
        "kind": "tick_volume",
        "classification": classification,
        "latest": int(latest),
        "baseline": round(baseline, 2),
        "relative_to_baseline": round(ratio, 3) if ratio is not None else None,
        "note": "MT5 FX volume is broker-provided tick volume, not consolidated traded volume.",
    }
