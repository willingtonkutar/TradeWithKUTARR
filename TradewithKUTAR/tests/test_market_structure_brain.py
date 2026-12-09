import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend.market_structure_brain import (
    MINIMUM_ANALYSIS_CANDLES,
    TIMEFRAMES,
    build_market_structure_report,
)
from backend.mt5_connection import MT5ConnectionError


def make_candles(trend: str, count: int = 40) -> list[dict]:
    highs = [11.0, 12.0, 15.0, 12.0]
    lows = [9.0, 8.0, 6.0, 8.0]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    candles = []
    for index in range(count):
        cycle, phase = divmod(index, 4)
        if trend == "flat":
            high, low = 101.0, 99.0
        elif trend == "rising":
            high_offset = low_offset = float(cycle)
            high = highs[phase] + high_offset
            low = lows[phase] + low_offset
        elif trend == "falling":
            high_offset = low_offset = -float(cycle)
            high = highs[phase] + high_offset
            low = lows[phase] + low_offset
        elif trend == "mixed":
            high_offset = float(cycle)
            low_offset = -float(cycle)
            high = highs[phase] + high_offset
            low = lows[phase] + low_offset
        else:
            high_offset = low_offset = 0.0
            high = highs[phase] + high_offset
            low = lows[phase] + low_offset
        candles.append(
            {
                "time": int((start + timedelta(minutes=15 * index)).timestamp()),
                "time_utc": (start + timedelta(minutes=15 * index)).isoformat(),
                "open": (high + low) / 2,
                "high": high,
                "low": low,
                "close": (high + low) / 2,
                "tick_volume": 100,
                "spread": 1,
            }
        )
    return candles


class MarketStructureBrainTests(unittest.TestCase):
    def build_report(self, trends: dict[str, str]):
        candles = {timeframe: make_candles(trend) for timeframe, trend in trends.items()}

        def retrieve(timeframe):
            return candles[timeframe]

        with patch(
            "backend.market_structure_brain.get_completed_candles",
            side_effect=retrieve,
        ) as get_candles:
            report = build_market_structure_report()

        self.assertEqual(
            [call.args[0] for call in get_candles.call_args_list], list(TIMEFRAMES)
        )
        return report

    def test_analyzes_each_timeframe_from_completed_candles(self):
        report = self.build_report({timeframe: "rising" for timeframe in TIMEFRAMES})

        self.assertEqual(set(report["timeframes"]), {"D1", "H4", "M15"})
        for timeframe in TIMEFRAMES:
            with self.subTest(timeframe=timeframe):
                result = report["timeframes"][timeframe]
                candles = make_candles("rising")
                self.assertEqual(result["candles_used"], len(candles))
                self.assertEqual(result["data_status"], "sufficient")
                self.assertEqual(
                    result["latest_completed_candle"]["close"], candles[-1]["close"]
                )
                self.assertEqual(
                    result["structure"]["latest_completed_candle_utc"],
                    candles[-1]["time_utc"],
                )

    def test_reports_rising_falling_mixed_and_unestablished_structure(self):
        expected = {
            "rising": ("rising", "higher_highs_higher_lows", {"highs": "HH", "lows": "HL"}),
            "falling": ("falling", "lower_highs_lower_lows", {"highs": "LH", "lows": "LL"}),
            "mixed": ("mixed", "mixed_structure", {"highs": "HH", "lows": "LL"}),
            "flat": ("not_established", "insufficient_confirmed_swings", {"highs": None, "lows": None}),
        }

        for input_trend, (trend, classification, sequence) in expected.items():
            with self.subTest(trend=input_trend):
                report = self.build_report(
                    {"D1": input_trend, "H4": input_trend, "M15": input_trend}
                )
                structure = report["timeframes"]["D1"]["structure"]
                self.assertEqual(structure["trend"], trend)
                self.assertEqual(structure["classification"], classification)
                self.assertEqual(structure["recent_sequence"], sequence)

    def test_multi_timeframe_agreement_and_conflict(self):
        aligned = self.build_report({timeframe: "rising" for timeframe in TIMEFRAMES})
        self.assertEqual(
            aligned["multi_timeframe_comparison"]["classification"], "aligned"
        )
        self.assertEqual(
            aligned["multi_timeframe_comparison"]["clearest_structural_evidence"][
                "timeframe"
            ],
            "D1",
        )

        conflict = self.build_report({"D1": "rising", "H4": "falling", "M15": "rising"})
        self.assertEqual(
            conflict["multi_timeframe_comparison"]["classification"], "conflicting"
        )

    def test_lower_timeframe_divergence_does_not_claim_higher_timeframe_reversal(self):
        report = self.build_report(
            {"D1": "rising", "H4": "rising", "M15": "falling"}
        )
        comparison = report["multi_timeframe_comparison"]

        self.assertEqual(comparison["classification"], "lower_timeframe_divergence")
        self.assertIn("does not establish a higher-timeframe reversal", comparison["summary"])

    def test_missing_and_insufficient_timeframes_are_reported_without_hiding_others(self):
        candles = {
            "D1": make_candles("rising"),
            "M15": make_candles("falling"),
        }

        def retrieve(timeframe):
            if timeframe == "H4":
                raise MT5ConnectionError("H4 history unavailable")
            return candles[timeframe]

        with patch(
            "backend.market_structure_brain.get_completed_candles",
            side_effect=retrieve,
        ):
            missing = build_market_structure_report()
        self.assertEqual(missing["timeframes"]["H4"]["data_status"], "unavailable")
        self.assertEqual(missing["data_quality"]["status"], "partial")
        self.assertIn("H4", missing["data_quality"]["unavailable_timeframes"])
        self.assertEqual(missing["timeframes"]["D1"]["data_status"], "sufficient")

        candles["H4"] = make_candles("flat", MINIMUM_ANALYSIS_CANDLES - 1)
        with patch(
            "backend.market_structure_brain.get_completed_candles",
            side_effect=lambda timeframe: candles[timeframe],
        ):
            insufficient = build_market_structure_report()
        self.assertEqual(insufficient["timeframes"]["H4"]["data_status"], "insufficient")
        self.assertIn("H4", insufficient["data_quality"]["insufficient_timeframes"])

    def test_report_is_json_serializable_and_has_stable_top_level_shape(self):
        report = self.build_report({timeframe: "rising" for timeframe in TIMEFRAMES})

        self.assertEqual(
            set(report),
            {
                "symbol",
                "generated_at",
                "timeframes",
                "multi_timeframe_comparison",
                "data_quality",
                "limitations",
            },
        )
        self.assertIsInstance(json.dumps(report), str)


if __name__ == "__main__":
    unittest.main()
