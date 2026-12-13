import unittest
from unittest.mock import patch

from backend.calendar_service import CalendarServiceError
from backend.intelligence_context import _calendar_report, build_unified_evidence_report
from backend.market_news import MarketNewsProviderError


class IntelligenceContextTests(unittest.TestCase):
    def test_existing_reports_are_composed_through_the_unified_engine(self):
        market_report = {"timeframes": {}}
        collected_macro = {"observations": []}
        macro_analysis = {"metric_analysis": {}}
        macro_report = {"interest_rate_environment": {}}
        calendar_report = {
            "source": "FairEconomy JSON",
            "fetched_at_utc": "2026-02-01T12:00:00+00:00",
            "is_stale": False,
            "items": [],
        }
        news_report = {
            "source": "Marketaux",
            "fetched_at_utc": "2026-02-01T12:00:00+00:00",
            "is_stale": False,
            "items": [],
        }
        unified = {"generated_at": "2026-02-01T12:00:00+00:00"}

        with (
            patch(
                "backend.intelligence_context.build_market_structure_report",
                return_value=market_report,
            ),
            patch(
                "backend.intelligence_context.collect_macro_data",
                return_value=collected_macro,
            ),
            patch(
                "backend.intelligence_context.analyze_macro_data",
                return_value=macro_analysis,
            ) as analyze,
            patch(
                "backend.intelligence_context.build_macro_brain_report",
                return_value=macro_report,
            ) as build_macro,
            patch(
                "backend.intelligence_context.get_calendar_report",
                return_value=calendar_report,
            ) as get_calendar,
            patch(
                "backend.intelligence_context.market_news_service.feed",
                return_value=news_report,
            ),
            patch(
                "backend.intelligence_context.build_intelligence_report",
                return_value=unified,
            ) as build_unified,
        ):
            result = build_unified_evidence_report()

        self.assertEqual(result, unified)
        analyze.assert_called_once_with(collected_macro)
        build_macro.assert_called_once_with(macro_analysis)
        get_calendar.assert_called_once_with()
        build_unified.assert_called_once_with(
            market_report, macro_report, calendar_report, news_report
        )

    def test_calendar_and_news_failures_still_produce_partial_input_reports(self):
        market_report = {"timeframes": {}}
        macro_report = {"interest_rate_environment": {}}

        with (
            patch(
                "backend.intelligence_context.build_market_structure_report",
                return_value=market_report,
            ),
            patch(
                "backend.intelligence_context.collect_macro_data",
                return_value={"observations": []},
            ),
            patch(
                "backend.intelligence_context.analyze_macro_data",
                return_value={"metric_analysis": {}},
            ),
            patch(
                "backend.intelligence_context.build_macro_brain_report",
                return_value=macro_report,
            ),
            patch(
                "backend.intelligence_context.get_calendar_report",
                side_effect=CalendarServiceError("provider unavailable"),
            ),
            patch(
                "backend.intelligence_context.market_news_service.feed",
                side_effect=MarketNewsProviderError("news unavailable"),
            ),
            patch(
                "backend.intelligence_context.build_intelligence_report",
                return_value={"data_quality": {"status": "partial"}},
            ) as build_unified,
        ):
            result = build_unified_evidence_report()

        self.assertEqual(result["data_quality"]["status"], "partial")
        self.assertEqual(
            build_unified.call_args.args,
            (market_report, macro_report, None, None),
        )

    def test_calendar_failure_log_does_not_expose_provider_details(self):
        private_marker = "private-query-token"
        error = CalendarServiceError(
            f"Provider URL contains private token {private_marker}"
        )
        with (
            patch(
                "backend.intelligence_context.get_calendar_report",
                side_effect=error,
            ),
            self.assertLogs("backend.intelligence_context", level="WARNING") as logs,
        ):
            self.assertIsNone(_calendar_report())

        self.assertNotIn(private_marker, "\n".join(logs.output))

    def test_saved_calendar_report_is_returned_without_an_http_adapter(self):
        report = {
            "source": "FairEconomy JSON",
            "fetched_at_utc": None,
            "is_stale": True,
            "last_error": "No calendar snapshot has been fetched.",
            "warning": None,
            "week_start": "2026-12-07",
            "current_week": "2026-12-07",
            "available_weeks": [],
            "items": [],
        }
        with patch(
            "backend.intelligence_context.get_calendar_report",
            return_value=report,
        ) as get_calendar:
            result = _calendar_report()

        self.assertEqual(result, report)
        get_calendar.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
