"""Standalone calendar page and local API."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from collections.abc import Callable
from datetime import date
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse

from .calendar_sources import CalendarSourceError, CalendarSourceManager
from .store import NewsStore

logger = logging.getLogger(__name__)


class CalendarDashboardService:
    """Fetch and expose the saved current-week economic calendar."""

    def __init__(
        self,
        sources: CalendarSourceManager,
        *,
        store: NewsStore | None = None,
    ) -> None:
        self.sources = sources
        self.store = store or NewsStore()
        self._refresh_lock = Lock()

    def calendar(self, limit: int, week_start_date: date | None = None) -> dict[str, Any]:
        selected_week = week_start_date or self.store.current_week_start_date()
        events = self.store.list_calendar(limit=100, week_start_date=selected_week)
        calendar_state = self.store.calendar_refresh_state(selected_week)
        return {
            "source": calendar_state["provider"] or "Not fetched",
            "fetched_at_utc": calendar_state["fetched_at_utc"],
            "is_stale": calendar_state["is_stale"],
            "last_error": calendar_state["last_error"],
            "warning": calendar_state["warning"],
            "week_start": selected_week.isoformat(),
            "current_week": self.store.current_week_start_date().isoformat(),
            "available_weeks": self.store.recorded_calendar_weeks(),
            "items": events[:limit],
        }

    def refresh_calendar(self) -> bool:
        with self._refresh_lock:
            return self._refresh_calendar()

    def ensure_current_week(self) -> None:
        week_start = self.store.current_week_start_date()
        if not self.store.should_fetch_calendar_week(week_start):
            return
        with self._refresh_lock:
            if self.store.should_fetch_calendar_week(week_start):
                self._refresh_calendar()

    def _refresh_calendar(self) -> bool:
        week_start = self.store.current_week_start_date()
        try:
            result = self.sources.fetch_week()
            existing_events = self.store.list_calendar(
                limit=100,
                week_start_date=week_start,
            )
            if not result.events and existing_events:
                error = "Calendar source returned no events; keeping the saved weekly snapshot."
                self.store.mark_calendar_refresh(
                    success=False,
                    error=error,
                    week_start_date=week_start,
                )
                logger.warning("%s", error)
                return False
            saved_count = self.store.replace_calendar(result.events, week_start)
            if result.events and not saved_count:
                error = "Calendar sources returned no current-week medium/high-impact USD events."
                self.store.mark_calendar_refresh(
                    success=False,
                    error=error,
                    week_start_date=week_start,
                )
                logger.warning("%s", error)
                return False
            self.store.mark_calendar_refresh(
                success=True,
                source=result.source,
                warning=result.warning,
                week_start_date=week_start,
            )
            return True
        except CalendarSourceError as exc:
            self.store.mark_calendar_refresh(
                success=False,
                error=str(exc),
                week_start_date=week_start,
            )
            logger.warning("Calendar refresh failed; saved events remain available: %s", exc)
            return False


def create_dashboard_app(
    sources_factory: Callable[[], CalendarSourceManager],
    store_factory: Callable[[], NewsStore] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        dashboard = CalendarDashboardService(
            sources_factory(),
            store=store_factory() if store_factory else None,
        )
        app.state.dashboard = dashboard
        yield

    app = FastAPI(
        title="NewsWithWilly Economic Calendar",
        description="A local calendar of this week's medium- and high-impact USD events.",
        version="0.1.0",
        lifespan=lifespan,
    )

    def service(request: Request) -> CalendarDashboardService:
        dashboard = getattr(request.app.state, "dashboard", None)
        if dashboard is None:
            raise HTTPException(status_code=503, detail="NewsWithWilly dashboard is starting.")
        return dashboard

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def calendar_page() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    @app.get("/api/calendar")
    def calendar(
        request: Request,
        limit: int = Query(default=60, ge=1, le=100),
        week: date | None = Query(default=None),
    ) -> dict[str, Any]:
        try:
            dashboard = service(request)
            selected_week = week or dashboard.store.current_week_start_date()
            if selected_week.weekday() != 0:
                raise HTTPException(status_code=422, detail="The week parameter must be a Monday.")
            if selected_week == dashboard.store.current_week_start_date():
                dashboard.ensure_current_week()
            return dashboard.calendar(limit, selected_week)
        except HTTPException:
            raise
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail="Could not retrieve the economic calendar.") from exc

    @app.post("/api/calendar/refresh")
    def refresh_calendar(
        request: Request,
        limit: int = Query(default=60, ge=1, le=100),
    ) -> dict[str, Any]:
        dashboard = service(request)
        if not dashboard.refresh_calendar():
            state = dashboard.store.calendar_refresh_state()
            raise HTTPException(
                status_code=502,
                detail={
                    "message": state["last_error"] or "Calendar refresh failed.",
                    "calendar": dashboard.calendar(limit),
                },
            )
        return dashboard.calendar(limit)

    return app
