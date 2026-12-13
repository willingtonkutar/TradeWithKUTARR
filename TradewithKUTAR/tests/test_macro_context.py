import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from backend import config
from backend.macro_context import (
    _cot_flow_label,
    build_cot_positioning,
    build_macro_snapshot,
    get_saved_macro_snapshot,
)


class MacroContextTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_patch = patch.object(
            config,
            "DATABASE_PATH",
            Path(self.temporary_directory.name) / "macro.sqlite3",
        )
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)

    @staticmethod
    def observation(period, value):
        return {
            "metric": "real_10_year_treasury_yield",
            "series_id": "TC_10YEAR",
            "observation_period": period,
            "value": value,
            "unit": "percent",
            "source": "U.S. Treasury",
            "retrieved_at": f"{period}T16:00:00+00:00",
            "published_at": None,
            "freshness": "fresh",
            "status": "available",
            "source_url": "https://example.test/real-yield",
        }

    def test_build_macro_snapshot_persists_data_and_summarizes_without_market_data(self):
        observations = [
            self.observation("2026-01-05", 4.0),
            self.observation("2026-01-06", 3.9),
        ]
        collected = {
            "generated_at_utc": "2026-01-06T17:00:00Z",
            "status": "available",
            "sources": {
                "us_treasury": {
                    "status": "available",
                    "observations": observations,
                }
            },
            "observations": observations,
        }

        result = build_macro_snapshot(collected)
        saved = get_saved_macro_snapshot()

        self.assertAlmostEqual(
            result["observations"][0]["changes"]["one_observation"]["delta"],
            -0.1,
        )
        self.assertEqual(result["macro_summary"]["rates"]["classification"], "tailwind")
        self.assertEqual(result["macro_summary"]["classification"], "tailwind")
        self.assertEqual(saved["observations"][0]["current"]["value"], 3.9)
        self.assertEqual(result["cot_positioning"]["status"], "unavailable")

    def test_cot_flow_classifier_uses_net_side_and_relative_weekly_changes(self):
        examples = (
            (100_000, 100, -150, "Buyers in Control — Short Covering Rally"),
            (100_000, 200, -20, "Buyers in Control — Adding Fresh Longs"),
            (100_000, -50, 20, "Buyers Trimming — Closing Long Positions"),
            (-100_000, 20, 200, "Sellers in Control — Adding Fresh Shorts"),
            (-100_000, 20, -200, "Sellers Trimming — Covering Short Positions"),
        )
        for net, long_change, short_change, expected in examples:
            with self.subTest(expected=expected):
                self.assertEqual(
                    _cot_flow_label(net, long_change, short_change),
                    expected,
                )

    def test_cot_crowding_uses_52_week_managed_money_net_percentile(self):
        values = list(range(52))
        values.remove(12)
        values.append(12)
        reports = [
            {
                "report_date": (
                    date(2025, 1, 1) + timedelta(weeks=index - 1)
                ).isoformat(),
                "managed_money_long": 10_000 + value,
                "managed_money_short": 10_000,
                "managed_money_net_positioning": value,
            }
            for index, value in enumerate(values, start=1)
        ]

        context = build_cot_positioning(reports)

        self.assertEqual(context["crowding"]["status"], "available")
        self.assertEqual(context["crowding"]["reports_used"], 52)
        self.assertAlmostEqual(context["crowding"]["percentile"], 12 / 51 * 100)
        self.assertEqual(context["crowding"]["classification"], "Under-positioned")
        self.assertEqual(context["weekly_flow"]["action"], "Buyers Trimming — Closing Long Positions")
        self.assertEqual(len(context["history"]), 52)


if __name__ == "__main__":
    unittest.main()
