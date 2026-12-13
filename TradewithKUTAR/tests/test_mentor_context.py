import unittest
from unittest.mock import Mock, patch

from backend import config
from backend.mentor import (
    MentorConfigurationError,
    MentorProviderError,
    _tool_result,
    answer_macro_question,
    answer_question,
)


class MentorContextTests(unittest.TestCase):
    def test_macro_mentor_sends_only_saved_macro_context_without_history_tools(self):
        macro_context = {
            "captured_at_utc": "2026-12-11T16:00:00+00:00",
            "macro_summary": {
                "classification": "tailwind",
                "rates": {"classification": "tailwind"},
                "dollar": {"classification": "mixed"},
            },
            "observations": [
                {"metric": "real_10_year_treasury_yield", "value": 1.8}
            ],
            "release_events": [
                {"name": "CPI", "status": "pending", "forecast": "3.1%"}
            ],
        }
        response = Mock()
        response.json.return_value = {
            "content": [
                {"type": "text", "text": "Easing real yields are supporting gold."}
            ]
        }
        history = [
            {"role": "user", "content": "What changed?"},
            {"role": "assistant", "content": "The dollar was mixed."},
        ]

        with (
            patch.object(config, "ENABLE_CLAUDE", True),
            patch.object(config, "CLAUDE_API_KEY", "macro-test-key"),
            patch("backend.mentor.requests.post", return_value=response) as post,
        ):
            answer = answer_macro_question(
                "What is the macro picture now?",
                macro_context,
                history,
            )

        payload = post.call_args.kwargs["json"]
        self.assertEqual(answer, "Easing real yields are supporting gold.")
        self.assertIn("gold macro mentor", payload["system"].lower())
        self.assertIn("not a disclaimer", payload["system"])
        self.assertNotIn("tools", payload)
        self.assertIn('"macro_summary"', payload["messages"][-1]["content"])
        self.assertIn('"release_events"', payload["messages"][-1]["content"])
        self.assertNotIn("M15", payload["messages"][-1]["content"])
        self.assertEqual(payload["messages"][:2], history)
        self.assertNotIn("macro-test-key", str(payload))

    def test_latest_snapshot_and_recent_conversation_are_sent_to_claude(self):
        response = Mock()
        response.json.return_value = {
            "content": [{"type": "text", "text": "The latest M15 evidence shows ..."}]
        }
        snapshot = {
            "symbol": "XAUUSD",
            "timeframe": "M15",
            "market_state": {"phase": "transition_or_uncertain"},
        }
        history = [
            {"role": "user", "content": "What does this phase mean?"},
            {"role": "assistant", "content": "The current evidence is mixed."},
        ]

        with patch.object(config, "ENABLE_CLAUDE", True), patch.object(
            config, "CLAUDE_API_KEY", "test-key"
        ), patch(
            "backend.mentor.requests.post", return_value=response
        ) as post:
            answer = answer_question("Has anything changed?", snapshot, history)

        self.assertIn("latest M15 evidence", answer)
        payload = post.call_args.kwargs["json"]
        self.assertIn("Unified Intelligence Engine report", payload["system"])
        self.assertIn("get_recent_market_observations", [tool["name"] for tool in payload["tools"]])
        self.assertEqual(payload["messages"][0]["role"], "user")
        self.assertEqual(payload["messages"][1]["role"], "assistant")
        self.assertIn("Has anything changed?", payload["messages"][2]["content"])
        self.assertIn('"phase":"transition_or_uncertain"', payload["messages"][2]["content"])
        self.assertNotIn("test-key", str(payload))

    def test_unified_report_with_macro_events_and_stale_news_is_sent_to_claude(self):
        response = Mock()
        response.json.return_value = {
            "content": [{"type": "text", "text": "The supplied evidence shows consolidation ahead of CPI."}]
        }
        report = {
            "generated_at": "2026-02-01T12:00:00+00:00",
            "market_context": {
                "timeframes": {
                    "D1": {"structure": {"trend": "rising"}},
                    "H4": {"structure": {"trend": "rising"}},
                    "M15": {
                        "price_behavior": {
                            "phase": "overlapping_or_consolidating",
                            "volatility": {"classification": "contracting"},
                        }
                    },
                }
            },
            "macro_context": {
                "interest_rate_environment": {
                    "nominal_10_year_yield": {"classification": "rising"}
                },
                "inflation_environment": {
                    "headline_cpi": {"latest_observation": {"value": 326.1}},
                    "core_cpi": {"latest_observation": {"value": 328.2}},
                },
                "employment_environment": {
                    "nonfarm_payrolls": {"latest_observation": {"value": 120.0}}
                },
            },
            "upcoming_events": {
                "upcoming_events": [
                    {"name": "CPI", "impact_level": "High", "time_until_hours": 6.0}
                ]
            },
            "recent_news": {
                "status": "stale",
                "articles": [{"title": "Gold market update", "freshness": "stale"}],
            },
            "cross_system_relationships": [],
            "evidence_conflicts": [
                {
                    "description": "Higher-timeframe and lower-timeframe observations differ.",
                    "supporting_evidence": ["H4 structure", "M15 structure"],
                }
            ],
            "data_quality": {"systems": {"gold_news": "stale"}},
            "limitations": ["Stale news must not be treated as current."],
        }

        with patch.object(config, "ENABLE_CLAUDE", True), patch.object(
            config, "CLAUDE_API_KEY", "test-key"
        ), patch("backend.mentor.requests.post", return_value=response) as post:
            answer_question(
                "How did yields, CPI, employment, and conflicting evidence change, and why is gold consolidating before CPI?",
                {"symbol": "XAUUSD", "timeframe": "M15"},
                intelligence_report=report,
            )

        payload = post.call_args.kwargs["json"]
        submitted = payload["messages"][-1]["content"]
        self.assertIn('"macro_context"', submitted)
        self.assertIn('"latest_observation":{"value":326.1}', submitted)
        self.assertIn('"impact_level":"High"', submitted)
        self.assertIn('"freshness":"stale"', submitted)
        self.assertIn('"evidence_conflicts"', submitted)
        self.assertIn('"classification":"rising"', submitted)
        self.assertIn("scheduled future", payload["system"])
        self.assertIn("never present today's evidence as historical", payload["system"])
        self.assertIn("correlation as proof of causation", payload["system"])

    def test_missing_macro_and_calendar_data_remain_explicit_alongside_stale_news(self):
        response = Mock()
        response.json.return_value = {
            "content": [{"type": "text", "text": "The missing sources limit this answer."}]
        }
        report = {
            "generated_at": "2026-02-01T12:00:00+00:00",
            "market_context": {"status": "available", "timeframes": {}},
            "macro_context": {
                "status": "unavailable",
                "interest_rate_environment": {},
                "inflation_environment": {},
                "employment_environment": {},
            },
            "upcoming_events": {"status": "unavailable", "upcoming_events": []},
            "recent_news": {"status": "stale", "articles": []},
            "missing_evidence": [
                {"system": "macro_brain", "reason": "Macro report was not supplied."},
                {
                    "system": "economic_calendar",
                    "reason": "Calendar report was not supplied.",
                },
            ],
            "data_quality": {
                "systems": {
                    "macro_brain": "unavailable",
                    "economic_calendar": "unavailable",
                    "gold_news": "stale",
                }
            },
            "limitations": [
                "Macro evidence unavailable.",
                "Calendar evidence unavailable.",
                "Gold News is stale.",
            ],
        }

        with patch.object(config, "ENABLE_CLAUDE", True), patch.object(
            config, "CLAUDE_API_KEY", "test-key"
        ), patch("backend.mentor.requests.post", return_value=response) as post:
            answer_question(
                "What information is missing?",
                {"timeframe": "M15"},
                intelligence_report=report,
            )

        submitted = post.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertIn('"macro_brain":"unavailable"', submitted)
        self.assertIn('"economic_calendar":"unavailable"', submitted)
        self.assertIn('"gold_news":"stale"', submitted)
        self.assertIn("Calendar evidence unavailable.", submitted)

    def test_historical_tool_results_are_returned_to_claude_before_answering(self):
        tool_response = Mock()
        tool_response.json.return_value = {
            "stop_reason": "tool_use",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_history",
                    "name": "get_recent_market_observations",
                    "input": {"limit": 4},
                }
            ],
        }
        final_response = Mock()
        final_response.json.return_value = {
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "The stored evidence shows a change."}],
        }
        history = {"count": 1, "observations": [{"phase": "range_expansion"}]}

        with (
            patch.object(config, "ENABLE_CLAUDE", True),
            patch.object(config, "CLAUDE_API_KEY", "test-key"),
            patch("backend.mentor.storage.get_recent_market_observations", return_value=history) as retrieve,
            patch(
                "backend.mentor.requests.post",
                side_effect=[tool_response, final_response],
            ) as post,
        ):
            answer = answer_question(
                "What changed recently?",
                {"symbol": "XAUUSD", "timeframe": "M15"},
            )

        self.assertEqual(answer, "The stored evidence shows a change.")
        retrieve.assert_called_once_with(4)
        follow_up_messages = post.call_args_list[1].kwargs["json"]["messages"]
        self.assertEqual(follow_up_messages[-1]["role"], "user")
        self.assertIn("range_expansion", follow_up_messages[-1]["content"][0]["content"])

    def test_historical_evidence_tool_uses_the_current_conversation_scope(self):
        evidence = {
            "status": "available",
            "reports": [
                {
                    "captured_at_utc": "2026-01-31T12:00:00+00:00",
                    "report": {"generated_at": "2026-01-31T12:00:00+00:00"},
                }
            ],
        }
        response = Mock()
        response.json.return_value = {
            "stop_reason": "tool_use",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_evidence",
                    "name": "get_recent_unified_evidence_reports",
                    "input": {"limit": 1},
                }
            ],
        }
        final_response = Mock()
        final_response.json.return_value = {
            "content": [{"type": "text", "text": "The prior report recorded the evidence at noon."}]
        }

        with (
            patch.object(config, "ENABLE_CLAUDE", True),
            patch.object(config, "CLAUDE_API_KEY", "test-key"),
            patch(
                "backend.mentor.storage.get_recent_conversation_evidence",
                return_value=evidence,
            ) as retrieve,
            patch(
                "backend.mentor.requests.post",
                side_effect=[response, final_response],
            ) as post,
        ):
            answer = answer_question(
                "What did the evidence show yesterday?",
                {"timeframe": "M15"},
                intelligence_report={"generated_at": "2026-02-01T12:00:00+00:00"},
                conversation_id="conversation-123",
            )

        self.assertIn("prior report", answer)
        retrieve.assert_called_once_with("conversation-123", 1)
        tool_messages = post.call_args_list[1].kwargs["json"]["messages"]
        self.assertIn(
            "2026-01-31T12:00:00+00:00",
            tool_messages[-1]["content"][0]["content"],
        )

    def test_historical_evidence_tool_reports_unavailable_without_conversation_id(self):
        result = _tool_result(
            {
                "id": "toolu_evidence",
                "name": "get_recent_unified_evidence_reports",
                "input": {"limit": 1},
            }
        )

        self.assertNotIn("is_error", result)
        self.assertIn("unavailable", result["content"])

    def test_claude_provider_errors_remain_explicit(self):
        import requests

        with patch.object(config, "ENABLE_CLAUDE", True), patch.object(
            config, "CLAUDE_API_KEY", "test-key"
        ), patch(
            "backend.mentor.requests.post",
            side_effect=requests.ConnectionError("provider unavailable"),
        ):
            with self.assertRaises(MentorProviderError):
                answer_question("What does the report show?", {})

    def test_unsupported_historical_tool_returns_an_error_result(self):
        result = _tool_result(
            {"id": "toolu_unsupported", "name": "run_arbitrary_code", "input": {}}
        )

        self.assertTrue(result["is_error"])
        self.assertIn("not available", result["content"])

    def test_disabled_claude_does_not_call_provider(self):
        with patch.object(config, "ENABLE_CLAUDE", False), patch.object(
            config, "CLAUDE_API_KEY", "test-key"
        ), patch("backend.mentor.requests.post") as post:
            with self.assertRaises(MentorConfigurationError):
                answer_question("Explain this snapshot.", {"timeframe": "M15"})

        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
