import tempfile
import sqlite3
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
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

    def test_macro_observations_are_persisted_with_utc_metadata_and_deltas(self):
        for index, value in enumerate((10, 11, 12, 13, 14, 15), start=1):
            period = f"2026-01-{index:02d}"
            observation = {
                "metric": "test_yield",
                "series_id": "TEST",
                "observation_period": period,
                "value": value,
                "unit": "percent",
                "source": "Test source",
                "retrieved_at": f"2026-01-{index:02d}T12:00:00+03:00",
                "published_at": None,
                "freshness": "fresh",
                "status": "available",
                "source_url": "https://example.test/series",
            }
            storage.save_macro_snapshot(
                {
                    "generated_at_utc": f"2026-01-{index:02d}T09:00:00Z",
                    "status": "available",
                    "sources": {
                        "test_feed": {
                            "status": "available",
                            "observations": [observation],
                        }
                    },
                    "observations": [observation],
                }
            )

        snapshot = storage.get_macro_snapshot()
        item = snapshot["observations"][0]

        self.assertEqual(snapshot["status"], "available")
        self.assertEqual(item["current"]["value"], 15)
        self.assertEqual(item["current"]["retrieved_at_utc"], "2026-01-06T09:00:00+00:00")
        self.assertEqual(item["current"]["source_metadata"]["provider_id"], "test_feed")
        self.assertEqual(item["current"]["status"], "available")
        self.assertEqual(item["current"]["freshness"], "fresh")
        self.assertEqual(item["changes"]["one_observation"]["delta"], 1)
        self.assertAlmostEqual(item["changes"]["one_observation"]["percent_change"], 100 / 14)
        self.assertEqual(item["changes"]["five_observations"]["delta"], 5)
        self.assertAlmostEqual(item["changes"]["five_observations"]["percent_change"], 50)

    def test_monthly_macro_periods_are_saved_and_used_for_deltas(self):
        for period, value in (("2026-10", 2.4), ("2026-11", 2.5)):
            observation = {
                "metric": "monthly_cpi",
                "series_id": "BLS-TEST",
                "observation_period": period,
                "value": value,
                "unit": "percent",
                "source": "Test BLS",
                "retrieved_at": f"{period}-15T12:00:00+00:00",
                "freshness": "fresh",
                "status": "available",
            }
            storage.save_macro_snapshot(
                {
                    "generated_at_utc": f"{period}-15T12:00:00+00:00",
                    "status": "available",
                    "sources": {
                        "bls": {
                            "status": "available",
                            "observations": [observation],
                        }
                    },
                    "observations": [observation],
                }
            )

        item = storage.get_macro_snapshot()["observations"][0]
        self.assertEqual(item["current"]["observation_period"], "2026-11")
        self.assertAlmostEqual(item["changes"]["one_observation"]["delta"], 0.1)

    def test_unavailable_metric_without_period_does_not_abort_snapshot(self):
        observation = {
            "metric": "monthly_cpi",
            "series_id": "BLS-TEST",
            "observation_period": None,
            "value": None,
            "unit": "percent",
            "source": "Test BLS",
            "retrieved_at": "2026-11-15T12:00:00+00:00",
            "freshness": "unavailable",
            "status": "unavailable",
        }
        storage.save_macro_snapshot(
            {
                "generated_at_utc": "2026-11-15T12:00:00+00:00",
                "status": "partial",
                "sources": {
                    "bls": {
                        "status": "unavailable",
                        "observations": [observation],
                    }
                },
                "observations": [observation],
            }
        )

        result = storage.get_macro_snapshot()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["sources"]["bls"]["status"], "unavailable")
        self.assertEqual(result["observations"], [])

    def test_cot_history_groups_all_positioning_sides_by_week(self):
        metrics = {
            "managed_money_long": 120_000,
            "managed_money_short": 45_000,
            "managed_money_net_positioning": 75_000,
            "producer_merchant_long": 35_000,
            "producer_merchant_short": 95_000,
            "producer_merchant_net_positioning": -60_000,
        }
        for week in range(1, 56):
            period = (date(2026, 1, 1) + timedelta(weeks=week - 1)).isoformat()
            observations = [
                {
                    "metric": metric,
                    "series_id": "72hh-3qpy",
                    "observation_period": period,
                    "value": value + week,
                    "unit": "contracts",
                    "source": "U.S. Commodity Futures Trading Commission",
                    "retrieved_at": f"{period}T12:00:00+00:00",
                    "freshness": "fresh",
                    "status": "available",
                }
                for metric, value in metrics.items()
            ]
            storage.save_macro_snapshot(
                {
                    "generated_at_utc": f"{period}T12:00:00+00:00",
                    "status": "available",
                    "sources": {"cftc_cot": {"status": "available", "observations": observations}},
                    "observations": observations,
                }
            )

        history = storage.get_cot_positioning_history(limit=52)
        self.assertEqual(len(history), 52)
        self.assertEqual(history[0]["report_date"], "2026-01-22")
        self.assertEqual(history[-1]["report_date"], "2027-01-14")
        self.assertEqual(history[-1]["managed_money_net_positioning"], 75_055)
        self.assertEqual(history[-1]["producer_merchant_net_positioning"], -59_945)

    def test_macro_release_pending_then_computes_actual_minus_forecast(self):
        event = {
            "event_id": "event-1",
            "name": "Nonfarm Payrolls",
            "category": "NFP",
            "scheduled_at_utc": "2026-01-06T13:30:00Z",
            "previous": "100K",
            "forecast": "150K",
            "actual": None,
            "source": "FairEconomy",
            "actual_published_at_utc": None,
        }

        def save_event(actual):
            storage.save_macro_snapshot(
                {
                    "generated_at_utc": "2026-01-06T14:00:00+00:00",
                    "status": "available",
                    "sources": {
                        "economic_calendar": {
                            "status": "available",
                            "fetched_at_utc": "2026-01-06T14:00:00Z",
                            "events": [{**event, "actual": actual}],
                        }
                    },
                    "observations": [],
                }
            )

        save_event(None)
        pending = storage.get_macro_snapshot()["release_events"][0]
        self.assertEqual(pending["status"], "pending")
        self.assertIsNone(pending["surprise_delta"])

        save_event("175K")
        surprise = storage.get_macro_snapshot()["release_events"][0]
        self.assertEqual(surprise["status"], "available")
        self.assertEqual(surprise["numeric_forecast"], 150_000)
        self.assertEqual(surprise["numeric_actual"], 175_000)
        self.assertEqual(surprise["surprise_delta"], 25_000)
        self.assertAlmostEqual(surprise["surprise_percent"], 100 / 6)
        self.assertEqual(surprise["surprise_unit"], "scaled_number")

        save_event(None)
        preserved = storage.get_macro_snapshot()["release_events"][0]
        self.assertEqual(preserved["actual"], "175K")
        self.assertEqual(preserved["surprise_delta"], 25_000)

    def test_macro_release_percentage_surprise_and_unavailable_consensus(self):
        def save_release(event_id, forecast, actual):
            storage.save_macro_snapshot(
                {
                    "generated_at_utc": "2026-01-06T14:00:00Z",
                    "status": "available",
                    "sources": {
                        "economic_calendar": {
                            "status": "available",
                            "events": [
                                {
                                    "event_id": event_id,
                                    "name": "Core CPI",
                                    "category": "CPI",
                                    "scheduled_at_utc": "2026-01-06T13:30:00Z",
                                    "forecast": forecast,
                                    "actual": actual,
                                    "source": "FairEconomy",
                                }
                            ],
                        }
                    },
                    "observations": [],
                }
            )

        save_release("cpi", "3.1%", "3.2%")
        cpi = next(
            event for event in storage.get_macro_snapshot()["release_events"]
            if event["event_id"] == "cpi"
        )
        self.assertAlmostEqual(cpi["surprise_delta"], 0.1)
        self.assertEqual(cpi["surprise_unit"], "percent")

        save_release("actual-only", None, "3.2%")
        actual_only = next(
            event for event in storage.get_macro_snapshot()["release_events"]
            if event["event_id"] == "actual-only"
        )
        self.assertEqual(actual_only["status"], "forecast_unavailable")
        self.assertIsNone(actual_only["surprise_delta"])

    def test_numeric_zero_actual_is_reported_and_surprise_is_computed(self):
        storage.save_macro_snapshot(
            {
                "generated_at_utc": "2026-01-06T14:00:00Z",
                "status": "available",
                "sources": {
                    "economic_calendar": {
                        "status": "available",
                        "events": [
                            {
                                "event_id": "zero-actual",
                                "name": "Core CPI",
                                "category": "CPI",
                                "scheduled_at_utc": "2026-01-06T13:30:00Z",
                                "forecast": "0.1%",
                                "actual": 0,
                                "source": "BiQuote",
                                "release_status": "reported",
                            }
                        ],
                    }
                },
                "observations": [],
            }
        )

        release = storage.get_macro_snapshot()["release_events"][0]

        self.assertEqual(release["release_status"], "reported")
        self.assertEqual(release["actual"], "0")
        self.assertEqual(release["surprise_delta"], -0.1)

    def test_calendar_actual_zero_and_revised_previous_are_preserved(self):
        week_start = date(2026, 1, 5)
        event = {
            "name": "Core CPI m/m",
            "timestamp_utc": "2026-01-06T13:30:00Z",
            "currency": "USD",
            "impact_level": "high",
            "previous": "0.3%",
            "revised_previous": "0.4%",
            "forecast": "0.2%",
            "actual": 0,
            "source": "BiQuote",
        }
        storage.save_calendar_week([event], week_start=week_start, provider="BiQuote")
        event_key = storage.calendar_event_key(event["name"], event["timestamp_utc"])

        storage.upsert_calendar_event(
            {**event, "actual": None, "revised_previous": None},
            event_key=event_key,
        )
        report = storage.get_calendar_report(limit=10, week_start=week_start)

        self.assertEqual(report["items"][0]["actual"], "0")
        self.assertEqual(report["items"][0]["release_status"], "reported")
        self.assertEqual(report["items"][0]["revised_previous"], "0.4%")

    def test_calendar_polling_tracks_each_release_offset_once(self):
        week_start = date(2026, 1, 5)
        event = {
            "name": "Core CPI m/m",
            "timestamp_utc": "2026-01-06T13:30:00+00:00",
            "currency": "USD",
            "impact_level": "high",
            "forecast": "0.2%",
            "actual": None,
            "source": "FairEconomy JSON",
        }
        storage.save_calendar_week([event], week_start=week_start, provider="FairEconomy JSON")

        due_at_two = storage.get_due_calendar_poll_events(
            datetime(2026, 1, 6, 13, 32, tzinfo=timezone.utc)
        )
        self.assertEqual(due_at_two[0]["poll_offset_minutes"], 2)
        storage.record_calendar_poll_attempt(
            event_key=due_at_two[0]["event_key"],
            offset_minutes=2,
            attempted_at=datetime(2026, 1, 6, 13, 32, tzinfo=timezone.utc),
            outcome="pending",
        )

        due_at_ten = storage.get_due_calendar_poll_events(
            datetime(2026, 1, 6, 13, 40, tzinfo=timezone.utc)
        )
        self.assertEqual(due_at_ten[0]["poll_offset_minutes"], 10)
        self.assertEqual(due_at_ten[0]["skipped_offsets"], [])

    def test_legacy_calendar_database_migration_is_idempotent(self):
        legacy_path = Path(self.temporary_directory.name) / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy_path)) as legacy:
            legacy.execute(
                """
                CREATE TABLE economic_events (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    impact_level TEXT NOT NULL,
                    previous TEXT,
                    forecast TEXT,
                    actual TEXT,
                    url TEXT,
                    source TEXT
                )
                """
            )
            legacy.execute(
                """
                INSERT INTO economic_events
                    (name, timestamp_utc, currency, impact_level, actual, source)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "Core CPI m/m",
                    "2026-01-06T13:30:00+00:00",
                    "USD",
                    "high",
                    "0",
                    "NewsWithWilly",
                ),
            )
            legacy.commit()

        self.assertEqual(storage.migrate_legacy_calendar_database(legacy_path), 1)
        self.assertEqual(storage.migrate_legacy_calendar_database(legacy_path), 0)
        migrated = storage.get_calendar_report(
            limit=10,
            week_start=date(2026, 1, 5),
        )
        self.assertEqual(len(migrated["items"]), 1)
        self.assertEqual(migrated["items"][0]["actual"], "0")
        self.assertEqual(migrated["items"][0]["release_status"], "reported")

    def test_macro_mentor_turns_save_and_restore_the_exact_context(self):
        context = {
            "captured_at_utc": "2026-01-06T14:00:00+00:00",
            "macro_summary": {"classification": "tailwind"},
            "observations": [{"metric": "real_yield", "value": 3.9}],
        }

        assistant_id = storage.save_macro_mentor_turns(
            "macro-conversation-1",
            "What is supporting gold?",
            "Real yields eased, which is a tailwind for gold.",
            context,
        )

        messages = storage.get_macro_mentor_conversation("macro-conversation-1")
        history = storage.get_macro_mentor_context("macro-conversation-1")
        evidence = storage.get_macro_mentor_message_context(
            "macro-conversation-1",
            assistant_id,
        )

        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertFalse(messages[0]["evidence_available"])
        self.assertTrue(messages[1]["evidence_available"])
        self.assertEqual(history, [
            {"role": "user", "content": "What is supporting gold?"},
            {
                "role": "assistant",
                "content": "Real yields eased, which is a tailwind for gold.",
            },
        ])
        self.assertEqual(evidence["macro_context"], context)
        self.assertEqual(evidence["assistant_message_id"], assistant_id)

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
