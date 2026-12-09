import unittest

from backend.market_structure import analyze_structure
from backend.market_state import summarize_market
from backend.volume_analysis import analyze_tick_volume


def candle(index, high, low, tick_volume=100):
    return {
        "time_utc": f"2026-01-01T00:{index:02d}:00+00:00",
        "open": (high + low) / 2,
        "high": high,
        "low": low,
        "close": (high + low) / 2,
        "tick_volume": tick_volume,
    }


class MarketAnalysisTests(unittest.TestCase):
    def test_structure_reports_confirmed_higher_highs_and_higher_lows(self):
        highs = [101, 102, 110, 103, 104, 105, 112, 109, 108, 107, 108]
        lows = [99, 98, 97, 96, 90, 95, 96, 94, 92, 95, 96]
        candles = [candle(i, high, low) for i, (high, low) in enumerate(zip(highs, lows))]

        result = analyze_structure(candles, swing_window=1)

        self.assertEqual(result["classification"], "higher_highs_higher_lows")
        self.assertEqual(result["swing_highs"][-2]["price"], 110)
        self.assertEqual(result["swing_highs"][-1]["price"], 112)

    def test_tick_volume_compares_latest_bar_to_prior_baseline(self):
        candles = [candle(i, 101, 99, tick_volume=100) for i in range(21)]
        candles[-1]["tick_volume"] = 200

        result = analyze_tick_volume(candles)

        self.assertEqual(result["classification"], "above_recent_baseline")
        self.assertEqual(result["relative_to_baseline"], 2.0)
        self.assertIn("tick volume", result["note"])

    def test_structure_marks_too_few_candles_as_insufficient(self):
        result = analyze_structure([candle(i, 101, 99) for i in range(5)])

        self.assertEqual(result["classification"], "insufficient_data")

    def test_market_state_identifies_overlapping_candles(self):
        candles = [candle(i, 101, 99) for i in range(30)]
        structure = {"classification": "insufficient_confirmed_swings", "evidence": []}
        volume = {"classification": "near_recent_baseline"}

        result = summarize_market(candles, structure, volume)

        self.assertEqual(result["phase"], "overlapping_or_consolidating")
        self.assertEqual(result["range_expansion_ratio"], 1.0)

    def test_market_state_identifies_range_expansion(self):
        candles = [candle(i, 100.5, 99.5) for i in range(25)]
        candles.extend(candle(i, 101, 99) for i in range(25, 30))
        structure = {"classification": "insufficient_confirmed_swings", "evidence": []}
        volume = {"classification": "near_recent_baseline"}

        result = summarize_market(candles, structure, volume)

        self.assertEqual(result["phase"], "range_expansion")
        self.assertGreaterEqual(result["range_expansion_ratio"], 1.5)

    def test_market_state_separates_structure_from_recent_price_progress(self):
        candles = [candle(i, 101, 99) for i in range(30)]
        for index, item in enumerate(candles):
            item["close"] = 100 - index * 0.02
        structure = {
            "classification": "higher_highs_higher_lows",
            "evidence": ["The latest confirmed swing highs and lows are both higher."],
        }
        volume = {"classification": "near_recent_baseline"}

        result = summarize_market(candles, structure, volume)

        self.assertEqual(result["structural_direction"]["direction"], "upward")
        self.assertEqual(result["price_progress"]["direction"], "downward")
        self.assertEqual(result["evidence_alignment"]["classification"], "conflicting")
        self.assertEqual(result["immediate_behavior"]["classification"], "overlapping")
        self.assertEqual(result["volatility"]["classification"], "stable")
        self.assertEqual(result["phase"], "overlapping_or_consolidating")


if __name__ == "__main__":
    unittest.main()
