import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from backend import config, storage
from backend.main import MentorQuestion, ask_mentor
from backend.mentor import answer_question
from test_macro_analysis import FIXED_NOW, make_macro_input
from test_market_structure_brain import make_candles


class MentorIntegrationTests(unittest.TestCase):
    def test_real_context_builder_report_reaches_claude_and_is_retrievable(self):
        now = datetime.now(timezone.utc)
        calendar_report = {
            "source": "NewsWithWilly",
            "fetched_at_utc": now.isoformat(),
            "is_stale": False,
            "items": [
                {
                    "id": "calendar-cpi-1",
                    "name": "CPI",
                    "timestamp_utc": (now + timedelta(hours=6)).isoformat(),
                    "currency": "USD",
                    "impact_level": "high",
                    "previous": "3.0%",
                    "forecast": "3.1%",
                    "actual": None,
                    "url": "https://calendar.test/cpi",
                    "source": "NewsWithWilly",
                }
            ],
        }
        gold_news_report = {
            "source": "Marketaux",
            "fetched_at_utc": now.isoformat(),
            "is_stale": False,
            "items": [
                {
                    "id": "article-gold-1",
                    "title": "Published gold market report",
                    "description": "A published news report.",
                    "url": "https://news.test/gold-1",
                    "source": "Example News",
                    "published_at_utc": (now - timedelta(hours=1)).isoformat(),
                    "entities": [
                        {"symbol": "XAUUSD", "name": "Gold", "sentiment_score": 0.1}
                    ],
                }
            ],
        }
        calendar_response = Mock()
        calendar_response.json.return_value = calendar_report
        candles = make_candles("rising", count=40)
        snapshot = {
            "symbol": "XAUUSD",
            "timeframe": "M15",
            "latest_completed_candle_utc": candles[-1]["time_utc"],
            "market_state": {"phase": "directional_structure"},
        }
        claude_response = Mock()
        claude_response.json.return_value = {
            "content": [
                {
                    "type": "text",
                    "text": "Mocked answer based only on the supplied unified report.",
                }
            ]
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "integration.sqlite3"
            with (
                patch.object(config, "DATABASE_PATH", database_path),
                patch.object(config, "ENABLE_CLAUDE", True),
                patch.object(config, "CLAUDE_API_KEY", "test-key"),
                patch(
                    "backend.main.build_market_snapshot",
                    return_value=snapshot,
                ),
                patch(
                    "backend.market_structure_brain.get_completed_candles",
                    return_value=candles,
                ) as get_candles,
                patch(
                    "backend.intelligence_context.collect_macro_data",
                    return_value=make_macro_input(),
                ),
                patch(
                    "backend.macro_analysis._utc_now",
                    return_value=FIXED_NOW,
                ),
                patch(
                    "backend.intelligence_context.requests.get",
                    return_value=calendar_response,
                ) as get_calendar,
                patch(
                    "backend.intelligence_context.market_news_service.feed",
                    return_value=gold_news_report,
                ) as get_news,
                patch(
                    "backend.mentor.requests.post",
                    return_value=claude_response,
                ) as call_claude,
            ):
                result = ask_mentor(
                    MentorQuestion(
                        question="Summarize the available evidence and the upcoming CPI event."
                    )
                )

                self.assertEqual(get_candles.call_count, 3)
                self.assertEqual(
                    [call.args[0] for call in get_candles.call_args_list],
                    ["D1", "H4", "M15"],
                )
                get_calendar.assert_called_once_with(
                    config.NEWS_WITH_WILLY_CALENDAR_URL,
                    timeout=config.NEWS_WITH_WILLY_TIMEOUT_SECONDS,
                )
                get_news.assert_called_once_with()
                self.assertEqual(
                    set(result),
                    {"answer", "market_snapshot", "conversation_id"},
                )
                self.assertEqual(result["market_snapshot"], snapshot)
                self.assertEqual(
                    result["answer"],
                    "Mocked answer based only on the supplied unified report.",
                )

                prompt = call_claude.call_args.kwargs["json"]
                user_content = prompt["messages"][-1]["content"]
                report_marker = (
                    "Current Unified Intelligence Engine evidence report "
                    "(authoritative only for its own generated_at time):\n"
                )
                report_text = user_content.split(report_marker, maxsplit=1)[1]
                report_text = report_text.split(
                    "\n\nCurrent question:", maxsplit=1
                )[0]
                sent_report = json.loads(report_text)
                self.assertIn("D1", sent_report["market_context"]["timeframes"])
                self.assertIn("H4", sent_report["market_context"]["timeframes"])
                self.assertIn("M15", sent_report["market_context"]["timeframes"])
                market_evidence = sent_report["market_context"]["timeframes"]["M15"][
                    "evidence"
                ]
                self.assertEqual(market_evidence["source"], "MT5")
                self.assertIsNotNone(market_evidence["timestamp"])
                nominal_yield = next(
                    item
                    for item in sent_report["macro_context"]["metric_observations"]
                    if item["series_id"] == "BC_10YEAR"
                )
                self.assertEqual(nominal_yield["source"], "U.S. Treasury")
                self.assertTrue(nominal_yield["observations"][0]["observation_period"])
                self.assertTrue(nominal_yield["observations"][0]["freshness"])
                self.assertEqual(
                    sent_report["upcoming_events"]["upcoming_events"][0]["name"],
                    "CPI",
                )
                event = sent_report["upcoming_events"]["upcoming_events"][0]
                self.assertEqual(event["evidence"]["evidence_type"], "scheduled_economic_event")
                self.assertEqual(event["timestamp"], calendar_report["items"][0]["timestamp_utc"])
                self.assertEqual(
                    sent_report["recent_news"]["articles"][0]["id"],
                    "article-gold-1",
                )
                news_article = sent_report["recent_news"]["articles"][0]
                self.assertEqual(news_article["evidence"]["evidence_type"], "published_news")
                self.assertEqual(
                    news_article["published_at_utc"],
                    gold_news_report["items"][0]["published_at_utc"],
                )
                self.assertEqual(
                    news_article["evidence"]["freshness"], "recent"
                )
                self.assertIn("missing_evidence", sent_report)
                self.assertIn("limitations", sent_report)
                self.assertIn(
                    "Never treat temporal proximity or correlation as proof of causation",
                    prompt["system"],
                )

                stored = storage.get_recent_conversation_evidence(
                    result["conversation_id"]
                )
                self.assertEqual(stored["status"], "available")
                self.assertEqual(stored["reports"][0]["report"], sent_report)

                historical_tool_response = Mock()
                historical_tool_response.json.return_value = {
                    "stop_reason": "tool_use",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_evidence_history",
                            "name": "get_recent_unified_evidence_reports",
                            "input": {"limit": 1},
                        }
                    ],
                }
                historical_final_response = Mock()
                historical_final_response.json.return_value = {
                    "content": [
                        {
                            "type": "text",
                            "text": "The stored evidence report is available.",
                        }
                    ]
                }
                with patch(
                    "backend.mentor.requests.post",
                    side_effect=[
                        historical_tool_response,
                        historical_final_response,
                    ],
                ) as historical_claude:
                    answer_question(
                        "What evidence did the previous answer use?",
                        snapshot,
                        intelligence_report={"generated_at": "2099-01-01T00:00:00+00:00"},
                        conversation_id=result["conversation_id"],
                    )

                tool_content = historical_claude.call_args_list[1].kwargs["json"][
                    "messages"
                ][-1]["content"][0]["content"]
                historical_result = json.loads(tool_content)
                self.assertEqual(
                    historical_result["reports"][0]["report"],
                    sent_report,
                )
                self.assertNotEqual(
                    historical_result["reports"][0]["report"]["generated_at"],
                    "2099-01-01T00:00:00+00:00",
                )


if __name__ == "__main__":
    unittest.main()
