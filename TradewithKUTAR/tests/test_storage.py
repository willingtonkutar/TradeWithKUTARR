import tempfile
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config, storage


def snapshot(index, direction="upward", expansion=1.0, volume=1.0):
    return {
        "symbol": "XAUUSD",
        "timeframe": "M15",
        "latest_completed_candle_utc": f"2026-01-01T00:{index:02d}:00+00:00",
        "latest_candles": [],
        "market_state": {
            "phase": "directional_structure",
            "evidence": ["Measured observation."],
            "structural_direction": {
                "direction": direction,
                "classification": "higher_highs_higher_lows",
                "evidence": ["Confirmed swings are higher."],
            },
            "immediate_behavior": {
                "classification": "upward_progress",
                "evidence": ["Recent closes progressed upward."],
            },
            "volatility": {
                "classification": "stable",
                "expansion_ratio": expansion,
                "evidence": ["Recent range compared with baseline."],
            },
            "price_progress": {"direction": direction, "net_change": 0.25},
            "evidence_alignment": {
                "classification": "aligned",
                "evidence": ["Directions agree."],
            },
            "volume": {"relative_to_baseline": volume},
        },
    }


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "mentor.sqlite3"
        self.database_patch = patch.object(config, "DATABASE_PATH", self.database_path)
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)

    def test_snapshot_and_observations_are_saved_once_per_completed_candle(self):
        item = snapshot(1)

        first_id = storage.save_snapshot(item)
        changed_same_candle = snapshot(1, direction="downward")
        changed_same_candle["market_state"]["evidence"] = ["Conflicting replacement."]
        second_id = storage.save_snapshot(changed_same_candle)
        history = storage.get_recent_snapshots()

        self.assertEqual(first_id, second_id)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["snapshot"], item)
        self.assertEqual(
            [entry["content"] for entry in history[0]["observations"]],
            ["Measured observation.", "Confirmed swings are higher.", "Recent closes progressed upward.",
             "Recent range compared with baseline.", "Directions agree."],
        )

    def test_comparison_reports_recent_and_baseline_snapshot_groups(self):
        for index in range(4):
            storage.save_snapshot(
                snapshot(index, direction="downward" if index >= 2 else "upward", expansion=1 + index)
            )

        comparison = storage.compare_recent_market_periods(period_candles=2)

        self.assertEqual(comparison["status"], "compared")
        self.assertEqual(comparison["baseline"]["snapshot_count"], 2)
        self.assertEqual(comparison["recent"]["snapshot_count"], 2)
        self.assertEqual(
            comparison["baseline"]["classification_counts"]["structural_direction"],
            {"upward": 2},
        )
        self.assertEqual(
            comparison["recent"]["classification_counts"]["structural_direction"],
            {"downward": 2},
        )

    def test_comparison_reports_insufficient_history_without_inventing_data(self):
        storage.save_snapshot(snapshot(1))

        comparison = storage.compare_recent_market_periods(period_candles=2)

        self.assertEqual(comparison, {
            "status": "insufficient_history",
            "required_snapshots": 4,
            "available_snapshots": 1,
        })

    def test_conversation_turns_persist_and_restore_in_order(self):
        storage.save_conversation_turns("conversation-1", "What changed?", "Structure is still rising.")

        messages = storage.get_conversation("conversation-1")
        context = storage.get_conversation_context("conversation-1")

        self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
        self.assertEqual(messages[0]["content"], "What changed?")
        self.assertEqual(messages[1]["content"], "Structure is still rising.")
        self.assertEqual(context, [
            {"role": "user", "content": "What changed?"},
            {"role": "assistant", "content": "Structure is still rising."},
        ])

    def test_unified_evidence_is_persisted_with_its_assistant_response(self):
        report = {
            "generated_at": "2026-02-01T12:00:00+00:00",
            "macro_context": {"nominal_yield": {"classification": "rising"}},
        }
        storage.save_conversation_turns(
            "conversation-evidence",
            "What changed?",
            "The supplied report shows rising yields.",
            evidence_report=report,
        )

        history = storage.get_recent_conversation_evidence("conversation-evidence")

        self.assertEqual(history["status"], "available")
        self.assertEqual(history["available_count"], 1)
        self.assertEqual(history["reports"][0]["report"], report)
        self.assertIsNotNone(history["reports"][0]["response_created_at_utc"])

    def test_old_conversation_turn_without_report_is_explicitly_missing(self):
        storage.save_conversation_turns(
            "conversation-old", "What happened?", "No historical evidence was stored."
        )

        history = storage.get_recent_conversation_evidence("conversation-old")

        self.assertEqual(history["status"], "unavailable")
        self.assertEqual(history["missing_report_count"], 1)
        self.assertIsNone(history["reports"][0]["report"])
        self.assertIn("No stored unified evidence", history["reason"])

    def test_conversation_archive_includes_derived_title_counts_and_bounded_pages(self):
        storage.save_conversation_turns(
            "conversation-a",
            "First archived question",
            "First answer",
            evidence_report={"generated_at": "2026-02-01T12:00:00+00:00"},
        )
        storage.save_conversation_turns(
            "conversation-a",
            "Follow-up question",
            "Follow-up answer",
        )
        storage.save_conversation_turns(
            "conversation-b",
            "Another question",
            "Another answer",
        )

        archive = storage.get_conversation_archive(limit=1)
        next_page = storage.get_conversation_archive(limit=1, offset=1)
        all_items = archive["items"] + next_page["items"]
        first = next(item for item in all_items if item["conversation_id"] == "conversation-a")

        self.assertTrue(archive["has_more"])
        self.assertFalse(next_page["has_more"])
        self.assertEqual(len(all_items), 2)
        self.assertEqual(first["first_user_message"], "First archived question")
        self.assertEqual(first["message_count"], 4)
        self.assertEqual(first["assistant_message_count"], 2)
        self.assertEqual(first["evidence_report_count"], 1)
        self.assertTrue(first["has_evidence_reports"])

    def test_conversation_message_pages_are_chronological_and_report_linked(self):
        reports = [
            {"generated_at": "2026-02-01T12:00:00+00:00"},
            None,
            {"generated_at": "2026-02-03T12:00:00+00:00"},
        ]
        for index, report in enumerate(reports, start=1):
            storage.save_conversation_turns(
                "conversation-pages",
                f"Question {index}",
                f"Answer {index}",
                evidence_report=report,
            )

        latest_page = storage.get_conversation_message_page(
            "conversation-pages",
            limit=2,
        )
        middle_page = storage.get_conversation_message_page(
            "conversation-pages",
            limit=2,
            before_message_id=latest_page["next_before_message_id"],
        )
        first_page = storage.get_conversation_message_page(
            "conversation-pages",
            limit=2,
            before_message_id=middle_page["next_before_message_id"],
        )
        messages = first_page["messages"] + middle_page["messages"] + latest_page["messages"]
        assistant_messages = [message for message in messages if message["role"] == "assistant"]

        self.assertEqual([message["content"] for message in messages], [
            "Question 1", "Answer 1",
            "Question 2", "Answer 2",
            "Question 3", "Answer 3",
        ])
        self.assertTrue(latest_page["has_more"])
        self.assertTrue(middle_page["has_more"])
        self.assertFalse(first_page["has_more"])
        self.assertEqual(
            [message["evidence_available"] for message in assistant_messages],
            [True, False, True],
        )

        latest_evidence = storage.get_assistant_message_evidence(
            "conversation-pages",
            assistant_messages[-1]["id"],
        )
        missing_evidence = storage.get_assistant_message_evidence(
            "conversation-pages",
            assistant_messages[1]["id"],
        )
        self.assertEqual(latest_evidence["report"], reports[-1])
        self.assertEqual(
            latest_evidence["assistant_message_id"],
            assistant_messages[-1]["id"],
        )
        self.assertEqual(missing_evidence["status"], "unavailable")
        self.assertIsNone(missing_evidence["report"])
        self.assertIsNone(
            storage.get_assistant_message_evidence(
                "conversation-pages",
                messages[4]["id"],
            )
        )
        self.assertIsNone(
            storage.get_assistant_message_evidence(
                "another-conversation",
                assistant_messages[-1]["id"],
            )
        )
        self.assertIsNone(storage.get_conversation_message_page("missing-conversation"))

    def test_empty_conversation_archive_is_explicitly_empty(self):
        self.assertEqual(
            storage.get_conversation_archive(),
            {"items": [], "limit": 20, "offset": 0, "has_more": False},
        )

    def test_latest_unified_report_reuses_the_most_recent_assistant_association(self):
        first_report = {"generated_at": "2026-02-01T12:00:00+00:00"}
        latest_report = {"generated_at": "2026-02-02T12:00:00+00:00"}
        storage.save_conversation_turns(
            "conversation-first", "First question.", "First answer.", first_report
        )
        storage.save_conversation_turns(
            "conversation-latest", "Latest question.", "Latest answer.", latest_report
        )

        result = storage.get_latest_unified_evidence_report()

        self.assertEqual(result["conversation_id"], "conversation-latest")
        self.assertEqual(result["report"], latest_report)
        self.assertEqual(result["assistant_message_id"], 4)
        self.assertIsNotNone(result["captured_at_utc"])

    def test_latest_unified_report_returns_none_when_no_assistant_evidence_exists(self):
        self.assertIsNone(storage.get_latest_unified_evidence_report())

    def test_read_only_storage_check_requires_an_existing_readable_database(self):
        with self.assertRaises(sqlite3.OperationalError):
            storage.check_storage()

        storage.save_conversation_turns("conversation-status", "Question.", "Answer.")

        storage.check_storage()


if __name__ == "__main__":
    unittest.main()
