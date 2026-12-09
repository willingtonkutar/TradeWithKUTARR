from datetime import datetime, timedelta, timezone
import sqlite3
from uuid import uuid4

from newswithwilly.calendar_sources import CalendarEvent
from newswithwilly.store import NewsStore


def test_calendar_events_upsert_actual_values_without_duplicates(tmp_path):
    store = NewsStore(tmp_path / "calendar.db")
    event_id = uuid4()
    timestamp = datetime.now(timezone.utc) + timedelta(hours=2)
    planned = CalendarEvent(
        id=event_id,
        name="Consumer Price Index",
        timestamp=timestamp,
        currency="USD",
        impact_level="high",
        previous="3.0%",
        forecast="3.1%",
        actual=None,
        url=None,
        source="Test Calendar",
    )
    released = CalendarEvent(
        id=event_id,
        name="Consumer Price Index",
        timestamp=timestamp,
        currency="USD",
        impact_level="high",
        previous="3.0%",
        forecast="3.1%",
        actual="3.2%",
        url=None,
        source="Test Calendar",
    )

    store.save_calendar([planned])
    store.save_calendar([released])

    events = store.list_calendar()
    assert len([event for event in events if event["id"] == str(event_id)]) == 1
    assert next(event for event in events if event["id"] == str(event_id))["actual"] == "3.2%"
    assert next(event for event in events if event["id"] == str(event_id))["source"] == "Test Calendar"


def test_calendar_refresh_preserves_actual_value_when_provider_omits_it(tmp_path):
    store = NewsStore(tmp_path / "calendar.db")
    timestamp = datetime.now(timezone.utc) + timedelta(hours=2)
    released = CalendarEvent(
        id=uuid4(),
        name="Consumer Price Index",
        timestamp=timestamp,
        currency="USD",
        impact_level="high",
        previous="3.0%",
        forecast="3.1%",
        actual="3.2%",
        url=None,
        source="First source",
    )
    refreshed = CalendarEvent(
        id=uuid4(),
        name="Consumer Price Index",
        timestamp=timestamp,
        currency="USD",
        impact_level="high",
        previous="3.0%",
        forecast="3.1%",
        actual=None,
        url=None,
        source="Backup source",
    )

    store.save_calendar([released])
    store.replace_calendar([refreshed])

    event = store.list_calendar()[0]
    assert event["source"] == "Backup source"
    assert event["actual"] == "3.2%"


def test_existing_calendar_database_migrates_provider_metadata(tmp_path):
    database_path = tmp_path / "calendar.db"
    connection = sqlite3.connect(database_path)
    connection.executescript(
        """
        CREATE TABLE economic_events (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            timestamp_utc TEXT NOT NULL,
            currency TEXT NOT NULL,
            impact_level TEXT NOT NULL,
            previous TEXT,
            forecast TEXT,
            actual TEXT,
            url TEXT,
            source_fetched_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE data_sources (
            source TEXT PRIMARY KEY,
            fetched_at_utc TEXT,
            last_error TEXT
        );
        """
    )
    fetched_at = datetime.now(timezone.utc).isoformat()
    connection.execute(
        "INSERT INTO data_sources (source, fetched_at_utc) VALUES (?, ?)",
        ("economic_calendar", fetched_at),
    )
    connection.commit()
    connection.close()

    store = NewsStore(database_path)
    state = store.calendar_refresh_state()

    assert state["provider"] is None
    assert state["warning"] is None
    assert state["is_stale"] is False
    assert store.should_fetch_calendar_week() is False


def test_removed_provider_errors_are_removed_from_saved_calendar_status(tmp_path):
    database_path = tmp_path / "calendar.db"
    store = NewsStore(database_path)
    store.mark_calendar_refresh(
        success=True,
        source="FairEconomy JSON",
        warning="Trading Economics: API key is not configured.",
    )
    store.mark_calendar_refresh(
        success=False,
        error=(
            "Trading Economics: API key is not configured.; "
            "FairEconomy JSON: request returned HTTP 429."
        ),
    )

    state = NewsStore(database_path).calendar_refresh_state()

    assert state["last_error"] == "FairEconomy JSON: request returned HTTP 429."
    assert state["warning"] is None


def test_calendar_weeks_are_cached_and_previous_weeks_remain_available(tmp_path):
    store = NewsStore(tmp_path / "calendar.db")
    current_week = store.current_week_start_date()
    previous_week = current_week - timedelta(days=7)
    current_event = CalendarEvent(
        id=uuid4(),
        name="Current week CPI",
        timestamp=datetime.combine(current_week + timedelta(days=2), datetime.min.time(), timezone.utc),
        currency="USD",
        impact_level="high",
        previous=None,
        forecast=None,
        actual=None,
        url=None,
        source="Test Calendar",
    )
    previous_event = CalendarEvent(
        id=uuid4(),
        name="Previous week CPI",
        timestamp=datetime.combine(previous_week + timedelta(days=2), datetime.min.time(), timezone.utc),
        currency="USD",
        impact_level="high",
        previous=None,
        forecast=None,
        actual=None,
        url=None,
        source="Test Calendar",
    )

    store.replace_calendar([current_event], current_week)
    store.mark_calendar_refresh(success=True, source="Test Calendar", week_start_date=current_week)

    assert store.should_fetch_calendar_week(current_week) is False
    assert store.recorded_calendar_weeks() == [current_week.isoformat()]

    store.replace_calendar([previous_event], previous_week)
    store.mark_calendar_refresh(success=True, source="Test Calendar", week_start_date=previous_week)

    assert [row["name"] for row in store.list_calendar(week_start_date=current_week)] == [
        "Current week CPI"
    ]
    assert [row["name"] for row in store.list_calendar(week_start_date=previous_week)] == [
        "Previous week CPI"
    ]
    assert store.recorded_calendar_weeks() == [current_week.isoformat(), previous_week.isoformat()]


