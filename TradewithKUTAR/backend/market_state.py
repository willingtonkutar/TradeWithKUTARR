from __future__ import annotations

from typing import Any


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _price_progress(candles: list[dict[str, Any]], lookback: int = 10) -> dict[str, Any]:
    recent = candles[-lookback:]
    if len(recent) < 2:
        return {
            "direction": "insufficient_data",
            "lookback_candles": len(recent),
            "net_change": None,
            "directional_efficiency": None,
            "up_closes": 0,
            "down_closes": 0,
            "evidence": ["At least two completed candles are required to measure price progress."],
        }

    closes = [float(candle["close"]) for candle in recent]
    changes = [current - previous for previous, current in zip(closes, closes[1:])]
    net_change = closes[-1] - closes[0]
    path_length = sum(abs(change) for change in changes)
    efficiency = abs(net_change) / path_length if path_length else 0.0
    direction = "upward" if net_change > 0 else "downward" if net_change < 0 else "flat"
    up_closes = sum(change > 0 for change in changes)
    down_closes = sum(change < 0 for change in changes)

    return {
        "direction": direction,
        "lookback_candles": len(recent),
        "net_change": round(net_change, 5),
        "directional_efficiency": round(efficiency, 3),
        "up_closes": up_closes,
        "down_closes": down_closes,
        "evidence": [
            f"Close-to-close change across the latest {len(recent)} candles is {net_change:+.5f}.",
            f"{up_closes} closes rose and {down_closes} fell; directional efficiency is {efficiency:.0%}.",
        ],
    }


def _structural_direction(structure: dict[str, Any]) -> dict[str, Any]:
    classification = structure.get("classification", "insufficient_data")
    direction = {
        "higher_highs_higher_lows": "upward",
        "lower_highs_lower_lows": "downward",
        "mixed_structure": "mixed",
    }.get(classification, "uncertain")
    return {
        "direction": direction,
        "classification": classification,
        "evidence": structure.get("evidence", []),
    }


def _range_overlap(candles: list[dict[str, Any]]) -> float | None:
    overlaps: list[float] = []
    for previous, current in zip(candles, candles[1:]):
        shared_range = max(
            0.0,
            min(previous["high"], current["high"])
            - max(previous["low"], current["low"]),
        )
        smaller_range = min(
            previous["high"] - previous["low"],
            current["high"] - current["low"],
        )
        if smaller_range > 0:
            overlaps.append(shared_range / smaller_range)
    return _mean(overlaps) if overlaps else None


def summarize_market(
    candles: list[dict[str, Any]],
    structure: dict[str, Any],
    volume: dict[str, Any],
) -> dict[str, Any]:
    if len(candles) < 30:
        structural_direction = _structural_direction(structure)
        price_progress = _price_progress(candles)
        return {
            "phase": "insufficient_data",
            "evidence": ["At least 30 completed M15 candles are required."],
            "range_expansion_ratio": None,
            "range_overlap_ratio": None,
            "structure": structure,
            "volume": volume,
            "structural_direction": structural_direction,
            "immediate_behavior": {
                "classification": "insufficient_data",
                "evidence": ["At least 5 completed M15 candles are required."],
            },
            "volatility": {
                "classification": "insufficient_data",
                "expansion_ratio": None,
                "recent_mean_range": None,
                "baseline_mean_range": None,
                "evidence": ["At least 30 completed M15 candles are required."],
            },
            "price_progress": price_progress,
            "evidence_alignment": {
                "classification": "insufficient_data",
                "evidence": ["Not enough data to compare structural direction with price progress."],
            },
        }

    ranges = [max(0.0, candle["high"] - candle["low"]) for candle in candles]
    recent_range = _mean(ranges[-5:])
    prior_range = _mean(ranges[-25:-5])
    expansion_ratio = recent_range / prior_range if prior_range > 0 else None

    overlap_ratio = _range_overlap(candles[-11:])
    immediate_overlap_ratio = _range_overlap(candles[-5:])

    evidence: list[str] = []
    if expansion_ratio is not None:
        evidence.append(
            f"Mean range of the latest 5 candles is {expansion_ratio:.2f}x the previous 20-candle mean."
        )
    if overlap_ratio is not None:
        evidence.append(f"Mean adjacent-candle range overlap across the latest 10 pairs is {overlap_ratio:.0%}.")
    evidence.extend(structure.get("evidence", []))
    if volume.get("classification") not in (None, "insufficient_data"):
        evidence.append(
            f"Latest tick volume is {volume['classification'].replace('_', ' ')}."
        )

    structural_direction = _structural_direction(structure)
    price_progress = _price_progress(candles)
    recent_closes = [float(candle["close"]) for candle in candles[-5:]]
    close_changes = [
        current - previous
        for previous, current in zip(recent_closes, recent_closes[1:])
    ]
    up_closes = sum(change > 0 for change in close_changes)
    down_closes = sum(change < 0 for change in close_changes)
    if immediate_overlap_ratio is not None and immediate_overlap_ratio >= 0.65:
        immediate_classification = "overlapping"
    elif up_closes > down_closes:
        immediate_classification = "upward_progress"
    elif down_closes > up_closes:
        immediate_classification = "downward_progress"
    else:
        immediate_classification = "mixed"
    immediate_evidence = [
        f"Across the latest {len(recent_closes)} candles, {up_closes} close transitions rose and {down_closes} fell."
    ]
    if immediate_overlap_ratio is not None:
        immediate_evidence.append(
            f"Mean range overlap across the latest {len(recent_closes) - 1} candle pairs is {immediate_overlap_ratio:.0%}."
        )
    immediate_behavior = {
        "classification": immediate_classification,
        "lookback_candles": len(recent_closes),
        "range_overlap_ratio": (
            round(immediate_overlap_ratio, 3)
            if immediate_overlap_ratio is not None
            else None
        ),
        "up_closes": up_closes,
        "down_closes": down_closes,
        "evidence": immediate_evidence,
    }

    if expansion_ratio is None:
        volatility_classification = "unavailable"
    elif expansion_ratio >= 1.25:
        volatility_classification = "expanding"
    elif expansion_ratio <= 0.8:
        volatility_classification = "contracting"
    else:
        volatility_classification = "stable"
    volatility = {
        "classification": volatility_classification,
        "expansion_ratio": round(expansion_ratio, 3) if expansion_ratio is not None else None,
        "recent_mean_range": round(recent_range, 5),
        "baseline_mean_range": round(prior_range, 5),
        "evidence": (
            [
                f"Mean range of the latest 5 candles is {expansion_ratio:.2f}x the previous 20-candle mean."
            ]
            if expansion_ratio is not None
            else ["The previous 20-candle mean range is zero, so volatility cannot be compared."]
        ),
    }

    structure_direction = structural_direction["direction"]
    progress_direction = price_progress["direction"]
    if structure_direction in ("upward", "downward") and progress_direction in ("upward", "downward"):
        alignment = "aligned" if structure_direction == progress_direction else "conflicting"
        alignment_evidence = [
            f"Structural direction is {structure_direction}; recent price progress is {progress_direction}."
        ]
    elif structure_direction == "uncertain" or progress_direction == "insufficient_data":
        alignment = "insufficient_data"
        alignment_evidence = ["Not enough confirmed evidence to compare structure with recent price progress."]
    else:
        alignment = "mixed"
        alignment_evidence = [
            f"Structural direction is {structure_direction}; recent price progress is {progress_direction}."
        ]
    evidence_alignment = {
        "classification": alignment,
        "structural_direction": structure_direction,
        "price_progress_direction": progress_direction,
        "evidence": alignment_evidence,
    }

    if overlap_ratio is not None and overlap_ratio >= 0.65 and (expansion_ratio or 0) < 1.25:
        phase = "overlapping_or_consolidating"
    elif expansion_ratio is not None and expansion_ratio >= 1.5:
        phase = "range_expansion"
    elif structural_direction["direction"] in ("upward", "downward"):
        phase = "directional_structure"
    else:
        phase = "transition_or_uncertain"

    return {
        "phase": phase,
        "evidence": evidence,
        "range_expansion_ratio": round(expansion_ratio, 3) if expansion_ratio is not None else None,
        "range_overlap_ratio": round(overlap_ratio, 3) if overlap_ratio is not None else None,
        "structure": structure,
        "volume": volume,
        "structural_direction": structural_direction,
        "immediate_behavior": immediate_behavior,
        "volatility": volatility,
        "price_progress": price_progress,
        "evidence_alignment": evidence_alignment,
    }
