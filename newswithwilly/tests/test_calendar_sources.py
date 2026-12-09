from datetime import datetime, timezone
from uuid import uuid4

from newswithwilly.calendar_sources import (
    CalendarEvent,
    CalendarSourceError,
    CalendarSourceManager,
    FairEconomyJsonCalendarSource,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


def test_faireconomy_maps_only_us_medium_high_events_and_timezone_offsets():
    session = FakeSession(
        [
            {
                "title": "Nonfarm Payrolls",
                "country": "USD",
                "date": "2026-12-11T08:30:00-05:00",
                "impact": "High",
                "previous": "100K",
                "forecast": "110K",
                "actual": "120K",
            },
            {
                "title": "Low impact event",
                "country": "USD",
                "date": "2026-12-11T09:00:00-05:00",
                "impact": "Low",
            },
            {
                "title": "EUR event",
                "country": "EUR",
                "date": "2026-12-11T10:00:00-05:00",
                "impact": "High",
            },
        ]
    )
    source = FairEconomyJsonCalendarSource(session=session)

    events = source.fetch_week()

    assert len(events) == 1
    assert events[0].name == "Nonfarm Payrolls"
    assert events[0].timestamp == datetime(2026, 12, 11, 13, 30, tzinfo=timezone.utc)
    assert events[0].actual == "120K"
    assert events[0].source == "FairEconomy JSON"
    assert session.calls[0][0] == source.URL


def make_calendar_event(source):
    return CalendarEvent(
        id=uuid4(),
        name="CPI",
        timestamp=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
        currency="USD",
        impact_level="high",
        previous=None,
        forecast=None,
        actual=None,
        url=None,
        source=source,
    )


def test_calendar_source_manager_uses_fallback_when_primary_fails():
    event = make_calendar_event("Free fallback")

    class FailedPrimary:
        name = "FairEconomy JSON"

        def fetch_week(self):
            raise CalendarSourceError("request failed.")

    class WorkingFallback:
        name = "Free fallback"

        def fetch_week(self):
            return [event]

    result = CalendarSourceManager([FailedPrimary(), WorkingFallback()]).fetch_week()

    assert result.source == "Free fallback"
    assert result.events == [event]
    assert result.warning == "FairEconomy JSON: request failed."


def test_calendar_source_manager_falls_back_when_source_has_no_events():
    event = make_calendar_event("Secondary source")

    class EmptyPrimary:
        name = "FairEconomy JSON"

        def fetch_week(self):
            return []

    class WorkingFallback:
        name = "Secondary source"

        def fetch_week(self):
            return [event]

    result = CalendarSourceManager([EmptyPrimary(), WorkingFallback()]).fetch_week()

    assert result.source == "Secondary source"
    assert result.events == [event]
    assert "FairEconomy JSON" in result.warning


def test_calendar_source_manager_accepts_an_empty_calendar():
    class EmptySource:
        name = "Free source"

        def fetch_week(self):
            return []

    result = CalendarSourceManager([EmptySource()]).fetch_week()

    assert result.events == []
    assert result.source == "Free source"
    assert result.warning is None


def test_calendar_source_manager_raises_if_every_source_fails():
    class FailedSource:
        name = "Free source"

        def fetch_week(self):
            raise CalendarSourceError("request failed.")

    try:
        CalendarSourceManager([FailedSource()]).fetch_week()
    except CalendarSourceError as exc:
        assert str(exc) == "Free source: request failed."
    else:
        raise AssertionError("Expected failure when every provider is unavailable")
