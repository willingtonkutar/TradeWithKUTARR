import json
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from backend.macro_analysis import (
    METRIC_DEFINITIONS,
    analyze_macro_data,
)


FIXED_NOW = datetime(2025, 12, 31, 12, 0, tzinfo=timezone.utc)


def observation(metric, period, value, *, freshness="historical", unit=None):
    definition = METRIC_DEFINITIONS[metric]
    return {
        "category": definition["category"],
        "metric": metric,
        "source": definition["source"],
        "series_id": definition["series_id"],
        "value": value,
        "unit": unit or definition["unit"],
        "observation_period": period,
        "published_at": None,
        "retrieved_at": "2025-12-31T12:00:00+00:00",
        "freshness": freshness,
        "source_url": "https://example.test/source",
        "quality_notes": [],
        **({"footnotes": []} if definition["source"].startswith("U.S. Bureau") else {}),
    }


def make_macro_input():
    observations = []
    daily_dates = []
    current = date(2025, 11, 3)
    while len(daily_dates) < 25:
        if current.weekday() < 5:
            daily_dates.append(current)
        current += timedelta(days=1)

    nominal_values = [4.0 + index * 0.01 for index in range(24)] + [4.25]
    real_values = [2.2 - index * 0.005 for index in range(24)] + [2.08]
    for metric, values in (
        ("nominal_10_year_treasury_yield", nominal_values),
        ("real_10_year_treasury_yield", real_values),
    ):
        for index, (period, value) in enumerate(zip(daily_dates, values)):
            observations.append(
                observation(
                    metric,
                    period.isoformat(),
                    value,
                    freshness="fresh" if index == len(values) - 1 else "historical",
                )
            )

    monthly_metrics = {
        "cpi_all_items_seasonally_adjusted": lambda index: 300 + index,
        "core_cpi_seasonally_adjusted": lambda index: 250 + index * 0.8,
        "total_nonfarm_payrolls_seasonally_adjusted": lambda index: (
            160000 + index * 100 if index < 23 else 162250
        ),
        "unemployment_rate_seasonally_adjusted": lambda index: (
            3.8 if index < 23 else 4.0
        ),
        "average_hourly_earnings_total_private_seasonally_adjusted": (
            lambda index: 30 + index * 0.1
        ),
    }
    for metric, value_at in monthly_metrics.items():
        for index in range(24):
            year = 2024 + index // 12
            month = (index % 12) + 1
            period = f"{year:04d}-{month:02d}"
            observations.append(
                observation(
                    metric,
                    period,
                    value_at(index),
                    freshness="fresh" if index == 23 else "historical",
                )
            )
    return {
        "generated_at": "2025-12-31T12:00:00+00:00",
        "requested_period": {"start_year": 2024, "end_year": 2025},
        "sources": {
            "us_treasury": {"status": "available", "error": None},
            "bls": {"status": "available", "error": None},
        },
        "observations": observations,
    }


class MacroAnalysisTests(unittest.TestCase):
    def analyze(self, collected=None):
        with patch("backend.macro_analysis._utc_now", return_value=FIXED_NOW):
            return analyze_macro_data(collected or make_macro_input())

    def test_treasury_changes_convert_percentage_points_to_basis_points(self):
        result = self.analyze()
        nominal = result["metric_analysis"]["nominal_10_year_treasury_yield"]
        real = result["metric_analysis"]["real_10_year_treasury_yield"]
        nominal_change = nominal["calculated_changes"]["previous_observation"]
        real_change = real["calculated_changes"]["previous_observation"]

        self.assertAlmostEqual(nominal_change["absolute_change"], 0.02)
        self.assertAlmostEqual(nominal_change["basis_point_change"], 2.0)
        self.assertEqual(nominal_change["direction"], "rising")
        self.assertAlmostEqual(real_change["absolute_change"], -0.005)
        self.assertAlmostEqual(real_change["basis_point_change"], -0.5)
        self.assertEqual(real_change["direction"], "falling")
        self.assertNotEqual(nominal["series_id"], real["series_id"])
        self.assertEqual(nominal["latest_observation"]["unit"], "percent")

    def test_treasury_historical_comparisons_use_separate_observation_horizons(self):
        result = self.analyze()
        historical = result["metric_analysis"][
            "nominal_10_year_treasury_yield"
        ]["historical_comparisons"]

        self.assertEqual(
            [item["comparison_kind"] for item in historical],
            ["5_observation_horizon", "20_observation_horizon"],
        )
        self.assertEqual(historical[0]["periods_apart"], 5)
        self.assertEqual(historical[1]["periods_apart"], 20)
        self.assertEqual(
            historical[0]["to_observation"]["observation_period"],
            historical[1]["to_observation"]["observation_period"],
        )

    def test_cpi_monthly_and_year_over_year_changes_keep_index_points_distinct(self):
        result = self.analyze()
        cpi = result["metric_analysis"]["cpi_all_items_seasonally_adjusted"]
        monthly = cpi["calculated_changes"]["month_over_month"]
        yoy = cpi["calculated_changes"]["year_over_year"]

        self.assertTrue(cpi["seasonally_adjusted"])
        self.assertEqual(cpi["latest_observation"]["observation_period"], "2025-12")
        self.assertAlmostEqual(monthly["absolute_change"], 1.0)
        self.assertEqual(monthly["absolute_change_unit"], "index_points")
        self.assertAlmostEqual(monthly["percentage_change"], 1 / 322 * 100)
        self.assertEqual(yoy["from_observation"]["observation_period"], "2024-12")
        self.assertAlmostEqual(yoy["absolute_change"], 12.0)
        self.assertAlmostEqual(yoy["percentage_change"], 12 / 311 * 100, places=6)

    def test_employment_changes_preserve_units_and_series_separation(self):
        result = self.analyze()
        payrolls = result["metric_analysis"][
            "total_nonfarm_payrolls_seasonally_adjusted"
        ]
        unemployment = result["metric_analysis"][
            "unemployment_rate_seasonally_adjusted"
        ]
        earnings = result["metric_analysis"][
            "average_hourly_earnings_total_private_seasonally_adjusted"
        ]

        self.assertEqual(
            payrolls["calculated_changes"]["previous_observation"]["absolute_change_unit"],
            "thousand_persons",
        )
        self.assertAlmostEqual(
            payrolls["calculated_changes"]["previous_observation"]["absolute_change"],
            50,
        )
        self.assertEqual(
            unemployment["calculated_changes"]["previous_observation"][
                "absolute_change_unit"
            ],
            "percentage_points",
        )
        self.assertAlmostEqual(
            unemployment["calculated_changes"]["previous_observation"][
                "absolute_change"
            ],
            0.2,
        )
        self.assertIsNone(
            unemployment["calculated_changes"]["previous_observation"][
                "basis_point_change"
            ]
        )
        self.assertEqual(earnings["unit"], "usd_per_hour")
        self.assertAlmostEqual(
            earnings["calculated_changes"]["year_over_year"]["percentage_change"],
            (1.2 / 31.1) * 100,
            places=6,
        )

    def test_missing_month_and_year_history_are_explicit(self):
        collected = make_macro_input()
        collected["observations"] = [
            item
            for item in collected["observations"]
            if item["metric"] != "cpi_all_items_seasonally_adjusted"
            or item["observation_period"] in ("2024-01", "2025-12")
        ]

        result = self.analyze(collected)
        cpi = result["metric_analysis"]["cpi_all_items_seasonally_adjusted"]

        self.assertEqual(
            cpi["calculated_changes"]["month_over_month"]["status"],
            "insufficient_history",
        )
        self.assertEqual(
            cpi["calculated_changes"]["year_over_year"]["status"],
            "insufficient_history",
        )
        self.assertTrue(any("preceding month" in item for item in cpi["limitations"]))
        self.assertTrue(any("one year earlier" in item for item in cpi["limitations"]))

    def test_stale_latest_data_is_identified_without_discarding_measurable_change(self):
        collected = make_macro_input()
        for item in collected["observations"]:
            if (
                item["metric"] == "nominal_10_year_treasury_yield"
                and item["freshness"] == "fresh"
            ):
                item["freshness"] = "stale"

        result = self.analyze(collected)
        nominal = result["metric_analysis"]["nominal_10_year_treasury_yield"]

        self.assertEqual(nominal["status"], "stale")
        self.assertIn(
            "nominal_10_year_treasury_yield",
            result["data_quality"]["stale_metrics"],
        )
        self.assertEqual(
            nominal["calculated_changes"]["previous_observation"]["status"], "stale"
        )
        self.assertIsNotNone(
            nominal["calculated_changes"]["previous_observation"]["absolute_change"]
        )

    def test_incompatible_units_and_periods_are_not_compared_as_monthly_changes(self):
        collected = make_macro_input()
        cpi_metric = "cpi_all_items_seasonally_adjusted"
        for item in collected["observations"]:
            if item["metric"] == cpi_metric and item["observation_period"] == "2025-11":
                item["unit"] = "percent"

        result = self.analyze(collected)
        cpi = result["metric_analysis"][cpi_metric]

        self.assertEqual(cpi["latest_observation"]["observation_period"], "2025-12")
        self.assertEqual(
            cpi["calculated_changes"]["month_over_month"]["status"],
            "insufficient_history",
        )
        self.assertTrue(any("incompatible unit" in item for item in cpi["limitations"]))

        gap_input = make_macro_input()
        gap_input["observations"] = [
            item
            for item in gap_input["observations"]
            if item["metric"] != cpi_metric
            or item["observation_period"] != "2025-11"
        ]
        gap_result = self.analyze(gap_input)
        gap_cpi = gap_result["metric_analysis"][cpi_metric]
        self.assertEqual(
            gap_cpi["calculated_changes"]["previous_observation"]["periods_apart"],
            2,
        )
        self.assertEqual(
            gap_cpi["calculated_changes"]["month_over_month"]["status"],
            "insufficient_history",
        )

    def test_partial_provider_failure_does_not_hide_available_treasury_results(self):
        collected = make_macro_input()
        collected["sources"]["bls"] = {
            "status": "unavailable",
            "error": "BLS is unavailable",
        }
        treasury_metrics = {
            "nominal_10_year_treasury_yield",
            "real_10_year_treasury_yield",
        }
        collected["observations"] = [
            item
            for item in collected["observations"]
            if item["metric"] in treasury_metrics
        ]

        result = self.analyze(collected)

        self.assertEqual(
            result["metric_analysis"]["nominal_10_year_treasury_yield"]["status"],
            "available",
        )
        self.assertEqual(
            result["metric_analysis"]["cpi_all_items_seasonally_adjusted"]["status"],
            "unavailable",
        )
        self.assertEqual(result["data_quality"]["provider_status"]["bls"], "unavailable")
        self.assertTrue(any("BLS is unavailable" in item for item in result["limitations"]))

    def test_cross_metric_observations_require_aligned_periods(self):
        result = self.analyze()
        descriptions = [item["description"] for item in result["cross_metric_observations"]]

        self.assertTrue(any("nominal_10_year_treasury_yield" in item for item in descriptions))
        self.assertTrue(any("CPI changed" in item for item in descriptions))
        self.assertTrue(any("core CPI" in item for item in descriptions))
        self.assertTrue(any("total_nonfarm_payrolls" in item for item in descriptions))

        collected = make_macro_input()
        for item in collected["observations"]:
            if (
                item["metric"] == "real_10_year_treasury_yield"
                and item["freshness"] == "fresh"
            ):
                item["observation_period"] = "2025-12-30"
        unaligned = self.analyze(collected)
        self.assertFalse(
            any(
                item["metrics"]
                == [
                    "nominal_10_year_treasury_yield",
                    "real_10_year_treasury_yield",
                ]
                for item in unaligned["cross_metric_observations"]
            )
        )

    def test_output_is_json_serializable_and_deterministic_for_fixed_clock(self):
        collected = make_macro_input()
        first = self.analyze(collected)
        second = self.analyze(collected)

        self.assertEqual(first, second)
        self.assertEqual(
            set(first),
            {
                "generated_at",
                "metric_analysis",
                "cross_metric_observations",
                "data_quality",
                "limitations",
            },
        )
        self.assertIsInstance(json.dumps(first), str)

    def test_rejects_input_outside_macro_data_collector_contract(self):
        with self.assertRaisesRegex(ValueError, "collector result"):
            self.analyze({"items": []})


if __name__ == "__main__":
    unittest.main()
