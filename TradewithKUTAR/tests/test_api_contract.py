import json
import sqlite3
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from backend import config
from backend.main import (
    MacroMentorQuestion,
    MentorQuestion,
    app,
    ask_mentor,
    ask_macro_mentor,
    build_market_snapshot,
    economic_calendar,
    latest_macro_snapshot,
    macro_snapshot,
    market_snapshot,
    read_macro_mentor_conversation,
    read_macro_mentor_message_context,
    refresh_economic_calendar,
    conversation_archive,
    latest_intelligence,
    market_history,
    read_conversation_evidence,
    read_conversation,
    read_conversation_messages,
    read_assistant_message_evidence,
    service_status,
    system_status,
)
from backend.market_news import MarketNewsError
from backend.calendar_service import CalendarServiceError
from backend.mentor import MentorProviderError
from backend.mt5_connection import MT5ConnectionError


class ApiContractTests(unittest.TestCase):
    def test_status_reports_only_safe_configuration_state(self):
        with (
            patch.object(config, "CLAUDE_API_KEY", "secret-value"),
            patch.object(config, "ENABLE_CLAUDE", True),
            patch.object(config, "MARKETAUX_API_TOKEN", "marketaux-secret"),
            patch.object(config, "TELEGRAM_ALERTS_ENABLED", True),
            patch.object(config, "TELEGRAM_BOT_TOKEN", "telegram-secret"),
            patch.object(config, "TELEGRAM_CHAT_ID", "private-chat"),
        ):
            status = service_status()

        self.assertEqual(status["claude"]["enabled"], True)
        self.assertEqual(status["claude"]["configured"], True)
        self.assertEqual(status["market_news"]["configured"], True)
        self.assertEqual(status["telegram"]["ready"], True)
        self.assertNotIn("secret-value", str(status))
        self.assertNotIn("marketaux-secret", str(status))
        self.assertNotIn("telegram-secret", str(status))
        self.assertNotIn("private-chat", str(status))
        self.assertNotIn("mt5", status)

    def test_mentor_request_accepts_bounded_context_and_trims_question(self):
        request = MentorQuestion(
            question="  Explain the latest evidence.  ",
            history=[
                {"role": "user", "content": "What is happening?"},
                {"role": "assistant", "content": "The latest swings are mixed."},
            ],
        )

        self.assertEqual(request.question, "Explain the latest evidence.")
        self.assertEqual(len(request.history), 2)

    def test_macro_snapshot_endpoint_does_not_require_mt5(self):
        collected = {"status": "partial", "sources": {}, "observations": []}
        expected = {"status": "partial", "macro_summary": {}}
        with (
            patch(
                "backend.main.collect_macro_source_data",
                return_value=collected,
            ) as collect,
            patch(
                "backend.main.build_persisted_macro_snapshot",
                return_value=expected,
            ) as build_snapshot,
        ):
            result = macro_snapshot()

        self.assertIs(result, expected)
        collect.assert_called_once_with(refresh_tier_one_calendar=True)
        build_snapshot.assert_called_once_with(collected)

    def test_macro_snapshot_reports_invalid_provider_data_as_bad_gateway(self):
        with (
            patch("backend.main.collect_macro_source_data", return_value={}),
            patch(
                "backend.main.build_persisted_macro_snapshot",
                side_effect=ValueError("invalid observation period"),
            ),
        ):
            with self.assertRaises(HTTPException) as raised:
                macro_snapshot()

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(
            raised.exception.detail,
            "Macro source data could not be normalized for storage.",
        )

    def test_latest_macro_snapshot_reads_saved_context_without_refetching(self):
        expected = {"status": "available", "observations": []}
        with (
            patch("backend.main.get_saved_macro_snapshot", return_value=expected),
            patch("backend.main.collect_macro_source_data") as collect,
        ):
            result = latest_macro_snapshot()

        self.assertIs(result, expected)
        collect.assert_not_called()

    def test_macro_mentor_uses_saved_macro_history_without_mt5_and_persists_evidence(self):
        conversation_id = uuid4()
        macro_context = {
            "captured_at_utc": "2026-12-11T16:00:00+00:00",
            "macro_summary": {"classification": "mixed"},
            "observations": [],
        }
        saved_history = [{"role": "user", "content": "What changed yesterday?"}]

        with (
            patch("backend.main.get_saved_macro_snapshot", return_value=macro_context),
            patch(
                "backend.main.storage.get_macro_mentor_context",
                return_value=saved_history,
            ) as load_history,
            patch(
                "backend.main.answer_macro_question",
                return_value="Rates and the dollar are sending mixed signals.",
            ) as answer,
            patch("backend.main.storage.save_macro_mentor_turns") as save,
        ):
            result = ask_macro_mentor(
                MacroMentorQuestion(
                    question="What is the macro picture?",
                    conversation_id=conversation_id,
                )
            )

        load_history.assert_called_once_with(str(conversation_id))
        answer.assert_called_once_with(
            "What is the macro picture?",
            macro_context,
            saved_history,
        )
        save.assert_called_once_with(
            str(conversation_id),
            "What is the macro picture?",
            "Rates and the dollar are sending mixed signals.",
            macro_context,
        )
        self.assertEqual(result["macro_context"], macro_context)
        self.assertEqual(result["conversation_id"], str(conversation_id))

    def test_macro_mentor_requires_a_saved_macro_snapshot(self):
        with (
            patch(
                "backend.main.get_saved_macro_snapshot",
                return_value={"captured_at_utc": None},
            ),
            patch("backend.main.answer_macro_question") as answer,
        ):
            with self.assertRaises(HTTPException) as raised:
                ask_macro_mentor(MacroMentorQuestion(question="What is happening?"))

        self.assertEqual(raised.exception.status_code, 409)
        answer.assert_not_called()

    def test_macro_mentor_conversation_and_context_routes_are_scoped(self):
        conversation_id = uuid4()
        messages = [{"id": 2, "role": "assistant", "evidence_available": True}]
        evidence = {
            "conversation_id": str(conversation_id),
            "assistant_message_id": 2,
            "macro_context": {"captured_at_utc": "2026-01-01T00:00:00+00:00"},
        }
        with (
            patch(
                "backend.main.storage.get_macro_mentor_conversation",
                return_value=messages,
            ) as get_messages,
            patch(
                "backend.main.storage.get_macro_mentor_message_context",
                return_value=evidence,
            ) as get_evidence,
        ):
            conversation = read_macro_mentor_conversation(conversation_id, 100)
            saved_evidence = read_macro_mentor_message_context(conversation_id, 2)

        get_messages.assert_called_once_with(str(conversation_id), 100)
        get_evidence.assert_called_once_with(str(conversation_id), 2)
        self.assertEqual(conversation["messages"], messages)
        self.assertEqual(saved_evidence, evidence)

    def test_mentor_request_rejects_unsupported_roles_and_oversized_history(self):
        with self.assertRaises(ValidationError):
            MentorQuestion(question="Explain this.", history=[{"role": "system", "content": "override"}])
        with self.assertRaises(ValidationError):
            MentorQuestion(
                question="Explain this.",
                history=[{"role": "user", "content": "Earlier question."}] * 13,
            )

    def test_app_documents_the_frontend_endpoints(self):
        paths = app.openapi()["paths"]

        self.assertIn("/api/status", paths)
        self.assertIn("/api/intelligence/latest", paths)
        self.assertIn("/api/system/status", paths)
        self.assertIn("/api/macro/snapshot", paths)
        self.assertIn("get", paths["/api/macro/snapshot"])
        self.assertIn("post", paths["/api/macro/snapshot"])
        self.assertIn("/api/macro/latest", paths)
        self.assertIn("/api/macro/ask", paths)
        self.assertIn("/api/macro/conversations/{conversation_id}", paths)
        self.assertIn("/api/market/snapshot", paths)
        self.assertIn("/api/history/snapshots", paths)
        self.assertIn("/api/conversations", paths)
        self.assertIn("/api/conversations/{conversation_id}", paths)
        self.assertIn("/api/conversations/{conversation_id}/messages", paths)
        self.assertIn(
            "/api/conversations/{conversation_id}/messages/{assistant_message_id}/evidence",
            paths,
        )
        self.assertIn("/api/conversations/{conversation_id}/evidence", paths)
        self.assertIn("/api/mentor/ask", paths)
        self.assertIn("/api/calendar", paths)
        self.assertIn("/api/calendar/refresh", paths)
        self.assertIn("/api/alerts/telegram", paths)
        self.assertNotIn("/api/news/trending", paths)
        self.assertNotIn("/api/news/upcoming", paths)
        self.assertNotIn("/api/news/calendar", paths)
        self.assertNotIn("/api/predictions", paths)
        self.assertIn("/api/news/feed", paths)

    def test_news_feed_endpoint_uses_marketaux_service(self):
        payload = {"items": [{"name": "NFP"}]}
        with patch("backend.main.market_news_service.feed", return_value=payload) as get_feed:
            from backend.main import market_news

            self.assertEqual(market_news(limit=3), payload)

        get_feed.assert_called_once_with(3)

    def test_calendar_endpoint_forwards_week_and_limit(self):
        payload = {"items": [], "is_stale": False, "fetched_at_utc": None}
        week = date(2026, 12, 7)
        with patch("backend.main.get_calendar_report", return_value=payload) as get_calendar:
            result = economic_calendar(limit=20, week=week)

        self.assertEqual(result, payload)
        get_calendar.assert_called_once_with(limit=20, week=week)

    def test_calendar_endpoint_rejects_non_monday_week(self):
        with self.assertRaises(HTTPException) as raised:
            economic_calendar(limit=60, week=date(2026, 12, 8))

        self.assertEqual(raised.exception.status_code, 422)

    def test_calendar_refresh_maps_service_failure_to_502(self):
        with (
            patch(
                "backend.main.refresh_calendar_report",
                side_effect=CalendarServiceError("Calendar refresh failed."),
            ),
            self.assertRaises(HTTPException) as raised,
        ):
            refresh_economic_calendar(limit=20)

        self.assertEqual(raised.exception.status_code, 502)

    def test_market_news_provider_error_is_reported_as_service_unavailable(self):
        from fastapi import HTTPException

        from backend.main import market_news

        with patch(
            "backend.main.market_news_service.feed",
            side_effect=MarketNewsError("Marketaux is unavailable."),
        ):
            with self.assertRaises(HTTPException) as raised:
                market_news(limit=3)

        self.assertEqual(raised.exception.status_code, 503)

    def test_mentor_preserves_mt5_unavailable_http_503(self):
        with (
            patch(
                "backend.main.build_market_snapshot",
                side_effect=MT5ConnectionError("MT5 is unavailable."),
            ),
            patch("backend.main.build_unified_evidence_report") as build_report,
        ):
            with self.assertRaises(HTTPException) as raised:
                ask_mentor(
                    MentorQuestion(question="Explain the latest evidence.")
                )

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(raised.exception.detail, "MT5 is unavailable.")
        build_report.assert_not_called()

    def test_legacy_market_snapshot_endpoint_is_disabled(self):
        with self.assertRaises(HTTPException) as raised:
            market_snapshot()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(
            raised.exception.detail,
            "MT5 integration is disabled; legacy market-data endpoints cannot retrieve new data.",
        )
        with self.assertRaises(HTTPException) as mentor_raised:
            ask_mentor(MentorQuestion(question="Explain the latest evidence."))

        self.assertEqual(mentor_raised.exception.status_code, 503)
        self.assertEqual(mentor_raised.exception.detail, raised.exception.detail)

    def test_mentor_provider_error_keeps_http_502(self):
        with (
            patch(
                "backend.main.build_market_snapshot",
                return_value={"timeframe": "M15", "market_state": {}},
            ),
            patch(
                "backend.main.build_unified_evidence_report",
                return_value={"generated_at": "2026-01-01T00:00:00+00:00"},
            ),
            patch(
                "backend.main.answer_question",
                side_effect=MentorProviderError("Claude API request failed."),
            ),
        ):
            with self.assertRaises(HTTPException) as raised:
                ask_mentor(
                    MentorQuestion(question="Explain the latest evidence.")
                )

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(raised.exception.detail, "Claude API request failed.")

    def test_conversation_persistence_failure_does_not_return_success(self):
        with (
            patch(
                "backend.main.build_market_snapshot",
                return_value={"timeframe": "M15", "market_state": {}},
            ),
            patch(
                "backend.main.build_unified_evidence_report",
                return_value={"generated_at": "2026-01-01T00:00:00+00:00"},
            ),
            patch(
                "backend.main.answer_question",
                return_value="Mocked answer.",
            ),
            patch(
                "backend.main.storage.save_conversation_turns",
                side_effect=sqlite3.OperationalError("database is unavailable"),
            ),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                ask_mentor(
                    MentorQuestion(question="Explain the latest evidence.")
                )

    def test_mentor_uses_and_persists_the_requested_conversation(self):
        conversation_id = uuid4()
        snapshot = {
            "symbol": "XAUUSD",
            "timeframe": "M15",
            "latest_completed_candle_utc": "2026-01-01T00:00:00+00:00",
            "market_state": {},
        }
        saved_context = [{"role": "user", "content": "What changed previously?"}]
        intelligence_report = {
            "generated_at": "2026-01-01T00:01:00+00:00",
            "data_quality": {"status": "partial"},
        }

        with (
            patch("backend.main.build_market_snapshot", return_value=snapshot),
            patch(
                "backend.main.build_unified_evidence_report",
                return_value=intelligence_report,
            ),
            patch("backend.main.storage.get_conversation_context", return_value=saved_context) as load,
            patch("backend.main.answer_question", return_value="The structure changed.") as answer,
            patch("backend.main.storage.save_conversation_turns") as save,
        ):
            result = ask_mentor(
                MentorQuestion(
                    question="What changed now?",
                    conversation_id=conversation_id,
                )
            )

        load.assert_called_once_with(str(conversation_id))
        answer.assert_called_once_with(
            "What changed now?",
            snapshot,
            saved_context,
            intelligence_report=intelligence_report,
            conversation_id=str(conversation_id),
        )
        save.assert_called_once_with(
            str(conversation_id),
            "What changed now?",
            "The structure changed.",
            evidence_report=intelligence_report,
        )
        self.assertEqual(result["conversation_id"], str(conversation_id))

    def test_snapshot_builder_persists_the_completed_market_read(self):
        candles = [
            {"time_utc": f"2026-01-01T00:{index:02d}:00+00:00"}
            for index in range(30)
        ]
        with (
            patch("backend.main.get_completed_m15_candles", return_value=candles),
            patch("backend.main.analyze_structure", return_value={"classification": "mixed"}),
            patch("backend.main.analyze_tick_volume", return_value={"classification": "near"}),
            patch("backend.main.summarize_market", return_value={"phase": "transition"}),
            patch("backend.main.storage.save_snapshot") as save,
        ):
            result = build_market_snapshot()

        self.assertEqual(result["latest_completed_candle_utc"], candles[-1]["time_utc"])
        self.assertEqual(result["latest_candles"], candles[-5:])
        save.assert_called_once_with(result)

    def test_history_endpoints_return_saved_records(self):
        conversation_id = uuid4()
        snapshots = [{"id": 1, "candle_time_utc": "2026-01-01T00:00:00+00:00"}]
        messages = [{"id": 1, "role": "user", "content": "What changed?"}]
        with (
            patch("backend.main.storage.get_recent_snapshots", return_value=snapshots) as get_snapshots,
            patch("backend.main.storage.get_conversation", return_value=messages) as get_messages,
        ):
            history = market_history(limit=4)
            conversation = read_conversation(conversation_id, limit=8)

        get_snapshots.assert_called_once_with(4)
        get_messages.assert_called_once_with(str(conversation_id), 8)
        self.assertEqual(history, {"items": snapshots})
        self.assertEqual(conversation["messages"], messages)

    def test_conversation_archive_endpoint_returns_bounded_items(self):
        response = {
            "items": [
                {
                    "conversation_id": str(uuid4()),
                    "created_at_utc": "2026-01-01T00:00:00+00:00",
                    "updated_at_utc": "2026-01-02T00:00:00+00:00",
                    "first_user_message": "What changed?",
                    "message_count": 2,
                    "assistant_message_count": 1,
                    "evidence_report_count": 1,
                    "has_evidence_reports": True,
                }
            ],
            "limit": 20,
            "offset": 0,
            "has_more": False,
        }
        with patch(
            "backend.main.storage.get_conversation_archive",
            return_value=response,
        ) as get_archive:
            result = conversation_archive(limit=20, offset=0)

        get_archive.assert_called_once_with(20, 0)
        self.assertEqual(result, response)

    def test_conversation_message_page_handles_missing_conversations(self):
        conversation_id = uuid4()
        page = {
            "conversation_id": str(conversation_id),
            "messages": [
                {
                    "id": 8,
                    "role": "assistant",
                    "content": "Answer.",
                    "created_at_utc": "2026-01-01T00:01:00+00:00",
                    "evidence_available": True,
                }
            ],
            "has_more": True,
            "next_before_message_id": 8,
        }
        with patch(
            "backend.main.storage.get_conversation_message_page",
            return_value=page,
        ) as get_page:
            result = read_conversation_messages(
                conversation_id,
                limit=1,
                before_message_id=None,
            )

        get_page.assert_called_once_with(str(conversation_id), 1, None)
        self.assertEqual(result, page)

        with patch(
            "backend.main.storage.get_conversation_message_page",
            return_value=None,
        ):
            with self.assertRaises(HTTPException) as raised:
                read_conversation_messages(
                    conversation_id,
                    limit=50,
                    before_message_id=None,
                )
        self.assertEqual(raised.exception.status_code, 404)

    def test_message_linked_evidence_returns_only_exact_assistant_report(self):
        conversation_id = uuid4()
        stored_report = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "market_context": {"status": "available"},
        }
        response = {
            "status": "available",
            "conversation_id": str(conversation_id),
            "assistant_message_id": 11,
            "response_created_at_utc": "2026-01-01T00:01:00+00:00",
            "captured_at_utc": "2026-01-01T00:00:00+00:00",
            "report": stored_report,
            "reason": None,
        }
        with patch(
            "backend.main.storage.get_assistant_message_evidence",
            return_value=response,
        ) as get_evidence:
            result = read_assistant_message_evidence(conversation_id, 11)

        get_evidence.assert_called_once_with(str(conversation_id), 11)
        self.assertEqual(result["assistant_message_id"], 11)
        self.assertEqual(result["report"], stored_report)

        with patch(
            "backend.main.storage.get_assistant_message_evidence",
            return_value=None,
        ):
            with self.assertRaises(HTTPException) as raised:
                read_assistant_message_evidence(conversation_id, 12)
        self.assertEqual(raised.exception.status_code, 404)

    def test_message_linked_endpoint_preserves_valid_assistant_without_report(self):
        conversation_id = uuid4()
        response = {
            "status": "unavailable",
            "conversation_id": str(conversation_id),
            "assistant_message_id": 12,
            "response_created_at_utc": "2026-01-01T00:01:00+00:00",
            "captured_at_utc": None,
            "report": None,
            "reason": "No historical evidence report was saved for this assistant response.",
        }
        with patch(
            "backend.main.storage.get_assistant_message_evidence",
            return_value=response,
        ):
            result = read_assistant_message_evidence(conversation_id, 12)
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["report"])

    def test_latest_intelligence_is_unavailable_without_saved_evidence_and_does_not_collect(self):
        with (
            patch(
                "backend.main.storage.get_latest_unified_evidence_report",
                return_value=None,
            ),
            patch("backend.main.build_unified_evidence_report") as build_report,
        ):
            result = latest_intelligence()

        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["freshness"], "unknown")
        self.assertIsNone(result["report"])
        self.assertIn("No unified intelligence report", result["reason"])
        build_report.assert_not_called()

    def test_latest_intelligence_preserves_complete_report_and_redacts_provider_error_details(self):
        now = datetime.now(timezone.utc)
        private_detail = "calendar failed at https://localhost/?token=do-not-expose"
        report = {
            "generated_at": now.isoformat(),
            "data_quality": {"status": "complete"},
            "upcoming_events": {
                "last_error": private_detail,
                "upcoming_events": [
                    {"evidence": {"quality_notes": [private_detail]}}
                ],
            },
        }
        record = {
            "report": report,
            "captured_at_utc": now.isoformat(),
            "conversation_id": str(uuid4()),
        }
        with patch(
            "backend.main.storage.get_latest_unified_evidence_report",
            return_value=record,
        ):
            result = latest_intelligence()

        self.assertEqual(result["status"], "available")
        self.assertEqual(result["data_quality_status"], "complete")
        self.assertEqual(result["freshness"], "fresh")
        self.assertEqual(
            result["report"]["upcoming_events"]["last_error"],
            "Source error detail withheld.",
        )
        self.assertNotIn("do-not-expose", str(result))
        self.assertEqual(report["upcoming_events"]["last_error"], private_detail)

    def test_latest_intelligence_reports_partial_and_stale_saved_evidence(self):
        now = datetime.now(timezone.utc)
        partial_record = {
            "report": {
                "generated_at": now.isoformat(),
                "data_quality": {"status": "partial"},
            },
            "captured_at_utc": now.isoformat(),
        }
        with patch(
            "backend.main.storage.get_latest_unified_evidence_report",
            return_value=partial_record,
        ):
            partial = latest_intelligence()
        self.assertEqual(partial["status"], "partial")

        stale_record = {
            "report": {
                "generated_at": (now - timedelta(hours=25)).isoformat(),
                "data_quality": {"status": "complete"},
            },
            "captured_at_utc": (now - timedelta(hours=25)).isoformat(),
        }
        with patch(
            "backend.main.storage.get_latest_unified_evidence_report",
            return_value=stale_record,
        ):
            stale = latest_intelligence()
        self.assertEqual(stale["status"], "available")
        self.assertEqual(stale["freshness"], "stale")
        self.assertIn("did not refresh", stale["reason"])

    def test_latest_intelligence_marks_missing_timestamps_unknown(self):
        record = {
            "report": {"data_quality": {"status": "complete"}},
            "captured_at_utc": None,
        }
        with patch(
            "backend.main.storage.get_latest_unified_evidence_report",
            return_value=record,
        ):
            result = latest_intelligence()

        self.assertEqual(result["freshness"], "unknown")
        self.assertIsNone(result["generated_at_utc"])

    def test_latest_intelligence_reports_malformed_storage_as_service_unavailable(self):
        with patch(
            "backend.main.storage.get_latest_unified_evidence_report",
            side_effect=json.JSONDecodeError("invalid", "{", 0),
        ):
            with self.assertRaises(HTTPException) as raised:
                latest_intelligence()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(
            raised.exception.detail,
            "Stored intelligence report is malformed.",
        )

    def test_system_status_uses_saved_source_evidence_without_retrieving_providers(self):
        now = datetime.now(timezone.utc)
        report = {
            "generated_at": now.isoformat(),
            "market_context": {
                "source_report_generated_at": now.isoformat(),
                "timeframes": {
                    "M15": {
                        "latest_completed_candle": {
                            "time_utc": "2026-12-09T12:30:00+00:00"
                        }
                    }
                },
            },
            "macro_context": {
                "source_report_generated_at": now.isoformat(),
                "data_quality": {
                    "analysis_data_quality": {
                        "provider_status": {
                            "us_treasury": "available",
                            "bls": "unavailable",
                        }
                    }
                },
                "metric_observations": [
                    {
                        "source": "U.S. Treasury",
                        "observations": [
                            {
                                "retrieved_at": now.isoformat(),
                                "observation_period": "2026-12-08",
                                "freshness": "fresh",
                            }
                        ],
                    },
                    {
                        "source": "U.S. Bureau of Labor Statistics",
                        "observations": [
                            {
                                "retrieved_at": now.isoformat(),
                                "observation_period": "2026-11",
                                "freshness": "unavailable",
                            }
                        ],
                    },
                ],
            },
            "upcoming_events": {
                "status": "stale",
                "fetched_at_utc": None,
                "is_stale": True,
            },
        }
        record = {"report": report, "captured_at_utc": now.isoformat()}
        cache = {
            "source": "Marketaux",
            "fetched_at_utc": now.isoformat(),
            "cached_at_utc": now.isoformat(),
            "items": [
                {"published_at_utc": "2026-12-09T11:00:00+00:00"}
            ],
        }
        with (
            patch("backend.main.storage.check_storage"),
            patch(
                "backend.main.storage.get_latest_unified_evidence_report",
                return_value=record,
            ),
            patch(
                "backend.main.storage.get_news_cache",
                return_value=cache,
            ),
            patch.object(config, "MARKETAUX_API_TOKEN", "test-token"),
            patch.object(config, "ENABLE_CLAUDE", True),
            patch.object(config, "CLAUDE_API_KEY", "test-key"),
            patch("backend.main.build_unified_evidence_report") as build_report,
            patch(
                "backend.mt5_connection.check_mt5_connection",
                side_effect=AssertionError("system status must not probe MT5"),
            ),
        ):
            result = system_status()

        sources = result["sources"]
        self.assertEqual(sources["mt5"]["availability_status"], "unavailable")
        self.assertEqual(sources["mt5"]["freshness"], "unknown")
        self.assertEqual(sources["mt5"]["error"], "MT5 integration is disabled.")
        self.assertEqual(sources["us_treasury"]["availability_status"], "available")
        self.assertEqual(
            sources["us_treasury"]["latest_observation_period"], "2026-12-08"
        )
        self.assertEqual(sources["bls"]["availability_status"], "unavailable")
        self.assertEqual(
            sources["economic_calendar"]["availability_status"], "stale"
        )
        self.assertEqual(sources["gold_news"]["availability_status"], "available")
        self.assertEqual(sources["gold_news"]["freshness"], "fresh")
        self.assertEqual(sources["sqlite"]["availability_status"], "available")
        self.assertEqual(sources["claude_api"]["availability_status"], "unknown")
        build_report.assert_not_called()

    def test_system_status_marks_sources_unknown_when_no_report_exists(self):
        with (
            patch("backend.main.storage.check_storage"),
            patch(
                "backend.main.storage.get_latest_unified_evidence_report",
                return_value=None,
            ),
            patch("backend.main.storage.get_news_cache", return_value=None),
            patch.object(config, "MARKETAUX_API_TOKEN", ""),
            patch.object(config, "ENABLE_CLAUDE", False),
            patch.object(config, "CLAUDE_API_KEY", ""),
        ):
            result = system_status()

        sources = result["sources"]
        self.assertEqual(sources["mt5"]["availability_status"], "unavailable")
        self.assertEqual(sources["us_treasury"]["availability_status"], "unknown")
        self.assertEqual(sources["bls"]["availability_status"], "unknown")
        self.assertEqual(
            sources["economic_calendar"]["availability_status"], "unknown"
        )
        self.assertEqual(sources["gold_news"]["availability_status"], "not_configured")
        self.assertEqual(sources["claude_api"]["availability_status"], "not_configured")

    def test_system_status_is_partial_when_sqlite_is_unavailable(self):
        with (
            patch(
                "backend.main.storage.check_storage",
                side_effect=sqlite3.OperationalError("sensitive path detail"),
            ),
            patch(
                "backend.main.storage.get_latest_unified_evidence_report"
            ) as get_report,
            patch("backend.main.storage.get_news_cache") as get_cache,
            patch.object(config, "MARKETAUX_API_TOKEN", ""),
            patch.object(config, "ENABLE_CLAUDE", False),
            patch.object(config, "CLAUDE_API_KEY", ""),
        ):
            result = system_status()

        self.assertEqual(result["sources"]["sqlite"]["availability_status"], "unavailable")
        self.assertEqual(result["sources"]["gold_news"]["availability_status"], "unknown")
        self.assertNotIn("sensitive path detail", str(result["sources"]["sqlite"]))
        self.assertEqual(
            result["sources"]["sqlite"]["error"],
            "SQLite read-only health check failed.",
        )
        get_report.assert_not_called()
        get_cache.assert_not_called()

    def test_historical_evidence_endpoint_preserves_message_links_and_missing_reports(self):
        conversation_id = uuid4()
        history = {
            "status": "available",
            "conversation_id": str(conversation_id),
            "reports": [
                {
                    "assistant_message_id": 4,
                    "response_created_at_utc": "2026-01-01T00:01:00+00:00",
                    "captured_at_utc": "2026-01-01T00:00:00+00:00",
                    "report": {"generated_at": "2026-01-01T00:00:00+00:00"},
                },
                {
                    "assistant_message_id": 2,
                    "response_created_at_utc": "2025-01-01T00:01:00+00:00",
                    "captured_at_utc": None,
                    "report": None,
                },
            ],
            "available_count": 1,
            "missing_report_count": 1,
            "reason": None,
        }
        with patch(
            "backend.main.storage.get_recent_conversation_evidence",
            return_value=history,
        ) as get_evidence:
            result = read_conversation_evidence(conversation_id, limit=2)

        get_evidence.assert_called_once_with(str(conversation_id), 2)
        self.assertEqual(result["conversation_id"], str(conversation_id))
        self.assertEqual(result["reports"][0]["assistant_message_id"], 4)
        self.assertIsNone(result["reports"][1]["report"])
        self.assertEqual(result["missing_report_count"], 1)


if __name__ == "__main__":
    unittest.main()
