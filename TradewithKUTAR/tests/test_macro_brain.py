import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from backend.macro_analysis import analyze_macro_data
from backend.macro_brain import build_macro_brain_report
from test_macro_analysis import FIXED_NOW, make_macro_input


def build_analysis(collected=None):
    with patch("backend.macro_analysis._utc_now", return_value=FIXED_NOW):
        return analyze_macro_data(collected or make_macro_input())


class MacroBrainTests(unittest.TestCase):
    def test_complete_macro_environment_has_expected_sections_and_evidence(self):
        report = build_macro_brain_report(build_analysis())

        self.assertEqual(
            set(report),
            {
                "generated_at",
                "interest_rate_environment",
                "inflation_environment",
                "employment_environment",
                "cross_category_relationships",
                "overall_assessment",
                "supporting_evidence",
                "data_quality",
                "limitations",
            },
        )
        self.assertEqual(report["data_quality"]["status"], "complete")
        self.assertEqual(
            report["interest_rate_environment"]["yield_relationship"][
                "classification"
            ],
            "nominal_rising_real_falling",
        )
        self.assertEqual(report["inflation_environment"]["classification"], "increasing")
        self.assertEqual(report["employment_environment"]["classification"], "mixed")
        self.assertEqual(len(report["supporting_evidence"]), 7)

    def test_yield_relationships_cover_rising_and_divergent_movements(self):
        collected = make_macro_input()
        for item in collected["observations"]:
            if (
                item["metric"] == "real_10_year_treasury_yield"
                and item["freshness"] == "fresh"
            ):
                item["value"] = 2.0
        falling_real = build_macro_brain_report(build_analysis(collected))
        self.assertEqual(
            falling_real["interest_rate_environment"]["yield_relationship"][
                "classification"
            ],
            "nominal_rising_real_falling",
        )

        collected = make_macro_input()
        for item in collected["observations"]:
            if item["metric"] == "nominal_10_year_treasury_yield":
                item["value"] = 4.25 if item["freshness"] == "fresh" else 4.3
        falling_nominal = build_macro_brain_report(build_analysis(collected))
        self.assertEqual(
            falling_nominal["interest_rate_environment"]["yield_relationship"][
                "classification"
            ],
            "both_falling",
        )

    def test_headline_and_core_inflation_differences_are_period_aligned(self):
        collected = make_macro_input()
        for item in collected["observations"]:
            if item["metric"] == "core_cpi_seasonally_adjusted":
                index = (
                    int(item["observation_period"][:4]) - 2024
                ) * 12 + int(item["observation_period"][5:]) - 1
                item["value"] = 300 + index if index < 23 else 250

        report = build_macro_brain_report(build_analysis(collected))
        inflation = report["inflation_environment"]
        comparison = inflation["headline_core_monthly_comparison"]

        self.assertEqual(inflation["classification"], "mixed")
        self.assertEqual(comparison["classification"], "different_directions")
        self.assertEqual(
            comparison["observation_periods"],
            {"from": "2025-11", "to": "2025-12"},
        )
        self.assertEqual(
            inflation["momentum_classification"], "insufficient_evidence"
        )

    def test_employment_classification_detects_strengthening_and_weakening(self):
        for payroll_latest, unemployment_latest, expected in (
            (162250, 3.7, "strengthening"),
            (162150, 4.1, "weakening"),
        ):
            collected = make_macro_input()
            for item in collected["observations"]:
                period = item["observation_period"]
                if (
                    item["metric"] == "total_nonfarm_payrolls_seasonally_adjusted"
                    and period == "2025-12"
                ):
                    item["value"] = payroll_latest
                if (
                    item["metric"] == "unemployment_rate_seasonally_adjusted"
                    and period == "2025-12"
                ):
                    item["value"] = unemployment_latest

            report = build_macro_brain_report(build_analysis(collected))
            self.assertEqual(
                report["employment_environment"]["classification"], expected
            )

    def test_cross_category_conflict_is_reported_without_causal_language(self):
        collected = make_macro_input()
        for item in collected["observations"]:
            if (
                item["metric"] == "total_nonfarm_payrolls_seasonally_adjusted"
                and item["observation_period"] == "2025-12"
            ):
                item["value"] = 162150
            if (
                item["metric"] == "unemployment_rate_seasonally_adjusted"
                and item["observation_period"] == "2025-12"
            ):
                item["value"] = 4.1

        report = build_macro_brain_report(build_analysis(collected))
        relationship = next(
            item
            for item in report["cross_category_relationships"]
            if item["relationship"] == "inflation_and_employment_measurements"
        )

        self.assertEqual(
            relationship["classification"], "different_directional_evidence"
        )
        self.assertIn("does not assert a causal", relationship["description"])
        self.assertEqual(len(relationship["evidence"]), 4)

    def test_missing_entire_category_is_explicit_and_does_not_hide_other_results(self):
        collected = make_macro_input()
        collected["observations"] = [
            item
            for item in collected["observations"]
            if item["category"] != "inflation"
        ]

        report = build_macro_brain_report(build_analysis(collected))

        self.assertEqual(
            report["inflation_environment"]["classification"],
            "insufficient_evidence",
        )
        self.assertEqual(
            report["inflation_environment"]["data_quality"]["status"],
            "unavailable",
        )
        self.assertEqual(
            report["interest_rate_environment"]["data_quality"]["status"],
            "complete",
        )
        self.assertEqual(report["data_quality"]["status"], "partial")

    def test_stale_data_is_retained_as_evidence_but_not_used_for_current_classification(self):
        collected = make_macro_input()
        for item in collected["observations"]:
            if (
                item["metric"] == "nominal_10_year_treasury_yield"
                and item["freshness"] == "fresh"
            ):
                item["freshness"] = "stale"

        report = build_macro_brain_report(build_analysis(collected))
        rates = report["interest_rate_environment"]
        nominal = rates["nominal_10_year_yield"]

        self.assertEqual(nominal["status"], "stale")
        self.assertEqual(nominal["classification"], "insufficient_evidence")
        self.assertEqual(
            rates["yield_relationship"]["classification"], "insufficient_evidence"
        )
        stale_evidence = next(
            item
            for item in report["supporting_evidence"]
            if item["metric"] == "nominal_10_year_treasury_yield"
        )
        self.assertTrue(
            any(
                item["freshness"] == "stale"
                for item in stale_evidence["observations"]
            )
        )
        self.assertEqual(
            rates["data_quality"]["stale_metrics"],
            ["nominal_10_year_treasury_yield"],
        )

    def test_insufficient_history_is_explicit_for_inflation_momentum(self):
        collected = make_macro_input()
        collected["observations"] = [
            item
            for item in collected["observations"]
            if item["metric"] not in {
                "cpi_all_items_seasonally_adjusted",
                "core_cpi_seasonally_adjusted",
            }
            or item["observation_period"] in {"2025-11", "2025-12"}
        ]

        report = build_macro_brain_report(build_analysis(collected))
        inflation = report["inflation_environment"]

        self.assertEqual(inflation["classification"], "increasing")
        self.assertEqual(inflation["momentum_classification"], "insufficient_evidence")
        self.assertTrue(
            any("preceding month's monthly change" in item for item in report["limitations"])
        )
        self.assertEqual(
            inflation["data_quality"]["status"],
            "partial",
        )

    def test_conclusions_include_traceable_values_periods_source_and_freshness(self):
        report = build_macro_brain_report(build_analysis())
        relationship = report["interest_rate_environment"]["yield_relationship"]
        evidence = relationship["evidence"][0]
        observation = evidence["observations"][0]

        self.assertEqual(evidence["metric"], "nominal_10_year_treasury_yield")
        self.assertEqual(evidence["source"], "U.S. Treasury")
        self.assertEqual(evidence["series_id"], "BC_10YEAR")
        self.assertTrue(observation["observation_period"])
        self.assertIsInstance(observation["value"], float)
        self.assertEqual(observation["freshness"], "fresh")
        self.assertIn("previous_observation", evidence["calculated_changes"])

    def test_report_is_json_serializable_and_deterministic(self):
        analysis = build_analysis()
        first = build_macro_brain_report(analysis)
        second = build_macro_brain_report(deepcopy(analysis))

        self.assertEqual(first, second)
        self.assertEqual(first["generated_at"], analysis["generated_at"])
        self.assertIsInstance(json.dumps(first), str)

    def test_rejects_input_outside_macro_analysis_contract(self):
        with self.assertRaisesRegex(ValueError, "metric_analysis mapping"):
            build_macro_brain_report({"observations": []})


if __name__ == "__main__":
    unittest.main()
