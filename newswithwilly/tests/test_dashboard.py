from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from newswithwilly.calendar_sources import (
    CalendarEvent,
    CalendarFetchResult,
    CalendarSourceError,
)
from newswithwilly.dashboard import CalendarDashboardService, create_dashboard_app
from newswithwilly.store import NewsStore


class FakeCalendarSources:
    def __init__(self, events):
        self.events = events
        self.fetches = 0

    def fetch_week(self):
        self.fetches += 1
        return CalendarFetchResult(self.events, "Mock Calendar")


def make_calendar_event(name, timestamp, *, currency="USD", impact="high"):
    return CalendarEvent(
        id=uuid4(),
        name=name,
        timestamp=timestamp,
        currency=currency,
        impact_level=impact,
        previous="3.0%",
        forecast="3.1%",
        actual=None,
        url=None,
        source="Mock Calendar",
    )


def test_calendar_service_saves_only_medium_high_usd_events(tmp_path):
    now = datetime.now(timezone.utc)
    events = [
        make_calendar_event("High USD event", now + timedelta(hours=2)),
        make_calendar_event("Medium USD event", now + timedelta(hours=3), impact="medium"),
        make_calendar_event("Low USD event", now + timedelta(hours=4), impact="low"),
        make_calendar_event("High EUR event", now + timedelta(hours=5), currency="EUR"),
    ]
    sources = FakeCalendarSources(events)
    service = CalendarDashboardService(sources, store=NewsStore(tmp_path / "calendar.db"))

    assert service.refresh_calendar()
    response = service.calendar(30)

    assert [item["name"] for item in response["items"]] == [
        "High USD event",
        "Medium USD event",
    ]
    assert sources.fetches == 1
    assert response["source"] == "Mock Calendar"
    assert response["is_stale"] is False
    assert response["last_error"] is None


def test_calendar_api_fetches_once_and_uses_cached_week_for_later_visits(tmp_path):
    event = make_calendar_event("CPI", datetime.now(timezone.utc) + timedelta(hours=2))
    sources = FakeCalendarSources([event])
    database_path = tmp_path / "calendar.db"
    store = NewsStore(database_path)
    app = create_dashboard_app(lambda: sources, lambda: store)

    with TestClient(app) as client:
        page = client.get("/")
        initial = client.get("/api/calendar")

        assert page.status_code == 200
        assert "Economic Calendar" in page.text
        assert initial.status_code == 200
        assert [item["name"] for item in initial.json()["items"]] == ["CPI"]
        assert sources.fetches == 1

        cached = client.get("/api/calendar")

        assert cached.status_code == 200
        assert sources.fetches == 1
        assert cached.json()["week_start"] == store.current_week_start_date().isoformat()
        assert len(cached.json()["available_weeks"]) == 1

    restarted_sources = FakeCalendarSources([event])
    restarted_app = create_dashboard_app(
        lambda: restarted_sources,
        lambda: NewsStore(database_path),
    )
    with TestClient(restarted_app) as client:
        restored = client.get("/api/calendar")
        assert [item["name"] for item in restored.json()["items"]] == ["CPI"]
        assert restarted_sources.fetches == 0

        refreshed = client.post("/api/calendar/refresh")

        assert refreshed.status_code == 200
        assert restarted_sources.fetches == 1
        assert refreshed.json()["source"] == "Mock Calendar"
        assert client.get("/api/calendar").status_code == 200
        assert restarted_sources.fetches == 1
        assert client.get("/api/news/trending").status_code == 404
        assert client.get("/api/news/upcoming").status_code == 404


def test_failed_manual_refresh_reports_error_and_keeps_saved_calendar(tmp_path):
    event = make_calendar_event("Saved CPI", datetime.now(timezone.utc) + timedelta(hours=2))
    store = NewsStore(tmp_path / "calendar.db")
    service = CalendarDashboardService(FakeCalendarSources([event]), store=store)
    assert service.refresh_calendar()

    class FailedSources:
        def fetch_week(self):
            raise CalendarSourceError("FairEconomy JSON: request failed; Backup source: request failed.")

    app = create_dashboard_app(lambda: FailedSources(), lambda: store)

    with TestClient(app) as client:
        refresh = client.post("/api/calendar/refresh")
        calendar = client.get("/api/calendar").json()

    assert refresh.status_code == 502
    assert refresh.json()["detail"]["message"].startswith("FairEconomy JSON:")
    assert [item["name"] for item in refresh.json()["detail"]["calendar"]["items"]] == [
        "Saved CPI"
    ]
    assert [item["name"] for item in calendar["items"]] == ["Saved CPI"]
    assert calendar["is_stale"] is True
    assert calendar["last_error"].startswith("FairEconomy JSON:")


def test_empty_week_is_cached_and_invalid_week_parameter_is_rejected(tmp_path):
    sources = FakeCalendarSources([])
    app = create_dashboard_app(lambda: sources, lambda: NewsStore(tmp_path / "calendar.db"))

    with TestClient(app) as client:
        first = client.get("/api/calendar")
        second = client.get("/api/calendar")
        invalid_week = client.get("/api/calendar?week=2026-12-08")

    assert first.status_code == 200
    assert first.json()["fetched_at_utc"] is not None
    assert first.json()["is_stale"] is False
    assert first.json()["items"] == []
    assert second.status_code == 200
    assert sources.fetches == 1
    assert invalid_week.status_code == 422


def test_empty_source_response_does_not_erase_a_saved_week(tmp_path):
    event = make_calendar_event("Saved CPI", datetime.now(timezone.utc) + timedelta(hours=2))
    store = NewsStore(tmp_path / "calendar.db")
    assert CalendarDashboardService(FakeCalendarSources([event]), store=store).refresh_calendar()

    empty_sources = FakeCalendarSources([])
    service = CalendarDashboardService(empty_sources, store=store)

    assert service.refresh_calendar() is False
    response = service.calendar(30)
    assert [item["name"] for item in response["items"]] == ["Saved CPI"]
    assert response["last_error"] == "Calendar source returned no events; keeping the saved weekly snapshot."


def test_saved_week_can_be_loaded_without_fetching_a_new_calendar(tmp_path):
    store = NewsStore(tmp_path / "calendar.db")
    previous_week = store.current_week_start_date() - timedelta(days=7)
    event = make_calendar_event(
        "Previous week CPI",
        datetime.combine(previous_week + timedelta(days=2), datetime.min.time(), timezone.utc),
    )
    store.replace_calendar([event], previous_week)
    store.mark_calendar_refresh(
        success=True,
        source="Saved source",
        week_start_date=previous_week,
    )
    sources = FakeCalendarSources([])
    app = create_dashboard_app(lambda: sources, lambda: store)

    with TestClient(app) as client:
        response = client.get(f"/api/calendar?week={previous_week.isoformat()}")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["Previous week CPI"]
    assert response.json()["source"] == "Saved source"
    assert sources.fetches == 0
