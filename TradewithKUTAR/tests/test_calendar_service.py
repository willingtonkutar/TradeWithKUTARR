import unittest
from datetime import date
from unittest.mock import Mock, patch

from backend.calendar_service import (
    _fetch_biquote,
    _fetch_fair_economy,
    _match_event,
    _merge_biquote_matches,
)


class CalendarServiceTests(unittest.TestCase):
    def test_biquote_normalizes_zero_actual_and_revised_previous(self):
        response = Mock()
        response.json.return_value = [
            {
                "countryCode": "US",
                "currency": "USD",
                "importance": "high",
                "name": "Core CPI m/m",
                "time": "2026-01-05T13:30:00Z",
                "previous": "0.3%",
                "revisedPrevious": "0.4%",
                "forecast": "0.2%",
                "actual": 0,
            }
        ]
        session = Mock()
        session.get.return_value = response

        events = _fetch_biquote(session=session, week_start=date(2026, 1, 5))

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["actual"], "0")
        self.assertEqual(events[0]["revised_previous"], "0.4%")
        self.assertEqual(events[0]["timestamp_utc"], "2026-01-05T13:30:00+00:00")

    def test_fair_economy_timestamp_is_normalized_to_utc(self):
        response = Mock()
        response.json.return_value = [
            {
                "country": "USD",
                "impact": "High",
                "title": "CPI m/m",
                "date": "2026-01-05T08:30:00-05:00",
                "actual": None,
                "forecast": "0.2%",
                "previous": "0.3%",
            }
        ]
        session = Mock()
        session.get.return_value = response

        events = _fetch_fair_economy(session=session, week_start=date(2026, 1, 5))

        self.assertEqual(events[0]["timestamp_utc"], "2026-01-05T13:30:00+00:00")

    def test_biquote_match_preserves_zero_actual_as_a_reported_value(self):
        target = {
            "name": "Core CPI m/m",
            "timestamp_utc": "2026-01-05T13:30:00+00:00",
            "currency": "USD",
            "impact_level": "high",
            "actual": None,
        }
        candidate = {
            **target,
            "event_key": "stored-event",
            "actual": "0",
            "revised_previous": "0.4%",
            "source": "BiQuote",
            "source_metadata": {"provider_id": "BiQuote"},
        }

        self.assertIs(_match_event(target, [candidate]), candidate)
        with patch("backend.calendar_service.storage.upsert_calendar_event") as upsert:
            updated = _merge_biquote_matches([target], [candidate])

        self.assertEqual(updated, 1)
        self.assertEqual(upsert.call_args.args[0]["actual"], "0")
        self.assertEqual(upsert.call_args.args[0]["revised_previous"], "0.4%")

    def test_biquote_does_not_match_events_outside_the_time_window(self):
        event = {
            "name": "Core CPI m/m",
            "timestamp_utc": "2026-01-05T13:30:00+00:00",
            "currency": "USD",
        }
        candidate = {
            **event,
            "timestamp_utc": "2026-01-05T13:46:00+00:00",
        }

        self.assertIsNone(_match_event(event, [candidate]))


if __name__ == "__main__":
    unittest.main()
