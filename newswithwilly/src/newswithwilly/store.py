from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator
from zoneinfo import ZoneInfo


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _without_removed_provider_messages(message: str | None) -> str | None:
    if not message:
        return message
    remaining = [
        part.strip()
        for part in message.split(";")
        if not part.strip().startswith("Trading Economics:")
    ]
    return "; ".join(remaining) or None


class NewsStore:
    """SQLite persistence for weekly calendar events and refresh state."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        if database_path is None:
            database_url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./newswithwilly.db")
            if database_url.startswith("sqlite"):
                raw_path = database_url.split(":///", 1)[1] if ":///" in database_url else "newswithwilly.db"
                database_path = Path(raw_path)
            else:
                database_path = Path("newswithwilly.db")
        self.database_path = Path(database_path)

    def save_calendar(self, events: Iterable[Any]) -> int:
        count = 0
        with self._database() as connection:
            for event in events:
                self._upsert_calendar_event(connection, event)
                count += 1
        return count

    def replace_calendar(self, events: Iterable[Any], week_start_date: date | None = None) -> int:
        week_start, week_end = self._week_bounds(week_start_date or self.current_week_start_date())
        supplied_events = list(events)
        current_events = [
            event
            for event in supplied_events
            if week_start <= event.timestamp.astimezone(timezone.utc) < week_end
        ]
        if supplied_events and not current_events:
            return 0
        with self._database() as connection:
            existing_rows = connection.execute(
                """
                SELECT id, name, timestamp_utc, previous, forecast, actual
                FROM economic_events
                WHERE timestamp_utc >= ? AND timestamp_utc < ?
                """,
                (week_start.isoformat(), week_end.isoformat()),
            ).fetchall()
            existing_by_id = {row["id"]: dict(row) for row in existing_rows}
            existing_by_event = {
                (row["name"].casefold(), row["timestamp_utc"]): dict(row)
                for row in existing_rows
            }
            connection.execute(
                """
                DELETE FROM economic_events
                WHERE timestamp_utc >= ? AND timestamp_utc < ?
                """,
                (week_start.isoformat(), week_end.isoformat()),
            )
            for event in current_events:
                timestamp = event.timestamp.astimezone(timezone.utc).isoformat()
                existing = existing_by_id.get(str(event.id)) or existing_by_event.get(
                    (event.name.casefold(), timestamp)
                )
                self._upsert_calendar_event(connection, event, existing=existing)
        return len(current_events)

    @staticmethod
    def _upsert_calendar_event(
        connection: sqlite3.Connection,
        event: Any,
        *,
        existing: dict[str, Any] | None = None,
    ) -> None:
        existing = existing or {}
        connection.execute(
            """
            INSERT INTO economic_events
                (id, name, timestamp_utc, currency, impact_level, previous,
                 forecast, actual, url, source, source_fetched_at_utc, updated_at_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                timestamp_utc = excluded.timestamp_utc,
                currency = excluded.currency,
                impact_level = excluded.impact_level,
                previous = excluded.previous,
                forecast = excluded.forecast,
                actual = excluded.actual,
                url = excluded.url,
                source = excluded.source,
                source_fetched_at_utc = excluded.source_fetched_at_utc,
                updated_at_utc = excluded.updated_at_utc
            """,
            (
                str(event.id),
                event.name,
                event.timestamp.astimezone(timezone.utc).isoformat(),
                event.currency,
                event.impact_level,
                event.previous if event.previous is not None else existing.get("previous"),
                event.forecast if event.forecast is not None else existing.get("forecast"),
                event.actual if event.actual is not None else existing.get("actual"),
                event.url,
                getattr(event, "source", "Legacy"),
                _utc_now(),
                _utc_now(),
            ),
        )

    def mark_calendar_refresh(
        self,
        *,
        success: bool,
        source: str | None = None,
        warning: str | None = None,
        error: str | None = None,
        week_start_date: date | None = None,
    ) -> None:
        now = _utc_now()
        with self._database() as connection:
            connection.execute(
                """
                INSERT INTO calendar_week_fetches
                    (week_start, fetched_at_utc, last_attempted_at_utc, last_error, provider, warning)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(week_start) DO UPDATE SET
                    fetched_at_utc = CASE
                        WHEN excluded.last_error IS NULL THEN excluded.fetched_at_utc
                        ELSE calendar_week_fetches.fetched_at_utc
                    END,
                    last_error = excluded.last_error,
                    last_attempted_at_utc = excluded.last_attempted_at_utc,
                    provider = COALESCE(excluded.provider, calendar_week_fetches.provider),
                    warning = CASE
                        WHEN excluded.last_error IS NULL THEN excluded.warning
                        ELSE calendar_week_fetches.warning
                    END
                """,
                (
                    (week_start_date or self.current_week_start_date()).isoformat(),
                    now if success else None,
                    now,
                    None if success else error or "Calendar refresh failed",
                    source,
                    warning,
                ),
            )

    def calendar_refresh_state(self, week_start_date: date | None = None) -> dict[str, Any]:
        week_start = (week_start_date or self.current_week_start_date()).isoformat()
        with self._database() as connection:
            row = connection.execute(
                """
                SELECT fetched_at_utc, last_attempted_at_utc, last_error, provider, warning
                FROM calendar_week_fetches WHERE week_start = ?
                """,
                (week_start,),
            ).fetchone()
        fetched_at = row["fetched_at_utc"] if row else None
        attempted_at = row["last_attempted_at_utc"] if row else None
        last_error = row["last_error"] if row else "Calendar has not been fetched yet"
        provider = row["provider"] if row else None
        warning = row["warning"] if row else None
        is_stale = fetched_at is None or last_error is not None
        return {
            "week_start": week_start,
            "fetched_at_utc": fetched_at,
            "last_attempted_at_utc": attempted_at,
            "last_error": last_error,
            "provider": provider,
            "warning": warning,
            "is_stale": is_stale,
        }

    def should_fetch_calendar_week(self, week_start_date: date | None = None) -> bool:
        state = self.calendar_refresh_state(week_start_date)
        if state["fetched_at_utc"] and not state["last_error"]:
            return False
        attempted_at = state["last_attempted_at_utc"]
        if attempted_at:
            attempted = datetime.fromisoformat(attempted_at).astimezone(timezone.utc)
            if (datetime.now(timezone.utc) - attempted).total_seconds() < 600:
                return False
        return True

    def recorded_calendar_weeks(self) -> list[str]:
        with self._database() as connection:
            rows = connection.execute(
                """
                SELECT week_start
                FROM calendar_week_fetches
                WHERE fetched_at_utc IS NOT NULL
                ORDER BY week_start DESC
                """
            ).fetchall()
        return [row["week_start"] for row in rows]

    def list_calendar(
        self,
        limit: int = 60,
        week_start_date: date | None = None,
    ) -> list[dict[str, Any]]:
        week_start, week_end = self._week_bounds(week_start_date or self.current_week_start_date())
        with self._database() as connection:
            rows = connection.execute(
                """
                SELECT id, name, timestamp_utc, currency, impact_level,
                       previous, forecast, actual, url, source
                FROM economic_events
                WHERE currency = 'USD'
                  AND lower(impact_level) IN ('medium', 'high')
                  AND timestamp_utc >= ? AND timestamp_utc < ?
                ORDER BY timestamp_utc
                LIMIT ?
                """,
                (week_start.isoformat(), week_end.isoformat(), limit),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def current_week_start_date() -> date:
        local_timezone = ZoneInfo(os.getenv("TIMEZONE_NAME", "Africa/Nairobi"))
        today = datetime.now(local_timezone).date()
        return today - timedelta(days=today.weekday())

    @staticmethod
    def _week_bounds(week_start_date: date) -> tuple[datetime, datetime]:
        local_timezone = ZoneInfo(os.getenv("TIMEZONE_NAME", "Africa/Nairobi"))
        week_start_local = datetime.combine(week_start_date, time.min, tzinfo=local_timezone)
        week_end_local = week_start_local + timedelta(days=7)
        return (
            week_start_local.astimezone(timezone.utc),
            week_end_local.astimezone(timezone.utc),
        )

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        with self._connection(self.database_path) as connection:
            connection.executescript(
                """
            CREATE TABLE IF NOT EXISTS economic_events (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                timestamp_utc TEXT NOT NULL,
                currency TEXT NOT NULL,
                impact_level TEXT NOT NULL,
                previous TEXT,
                forecast TEXT,
                actual TEXT,
                url TEXT,
                source TEXT NOT NULL DEFAULT 'Legacy',
                source_fetched_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS data_sources (
                source TEXT PRIMARY KEY,
                fetched_at_utc TEXT,
                last_error TEXT,
                provider TEXT,
                warning TEXT
            );
            CREATE TABLE IF NOT EXISTS calendar_week_fetches (
                week_start TEXT PRIMARY KEY,
                fetched_at_utc TEXT,
                last_attempted_at_utc TEXT,
                last_error TEXT,
                provider TEXT,
                warning TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_economic_events_time
                ON economic_events(timestamp_utc);
            """
            )
            event_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(economic_events)")
            }
            if "source" not in event_columns:
                connection.execute(
                    "ALTER TABLE economic_events ADD COLUMN source TEXT NOT NULL DEFAULT 'Legacy'"
                )
            source_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(data_sources)")
            }
            if "provider" not in source_columns:
                connection.execute("ALTER TABLE data_sources ADD COLUMN provider TEXT")
            if "warning" not in source_columns:
                connection.execute("ALTER TABLE data_sources ADD COLUMN warning TEXT")
            legacy_state = connection.execute(
                """
                SELECT fetched_at_utc, last_error, provider, warning
                FROM data_sources WHERE source = 'economic_calendar'
                """
            ).fetchone()
            if legacy_state and legacy_state["fetched_at_utc"]:
                week_start = self.current_week_start_date().isoformat()
                connection.execute(
                    """
                    INSERT OR IGNORE INTO calendar_week_fetches
                        (week_start, fetched_at_utc, last_attempted_at_utc,
                         last_error, provider, warning)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        week_start,
                        legacy_state["fetched_at_utc"],
                        legacy_state["fetched_at_utc"],
                        legacy_state["last_error"],
                        legacy_state["provider"],
                        legacy_state["warning"],
                    ),
                )
            obsolete_states = connection.execute(
                """
                SELECT week_start, last_error, warning
                FROM calendar_week_fetches
                WHERE last_error LIKE '%Trading Economics:%'
                   OR warning LIKE '%Trading Economics:%'
                """
            ).fetchall()
            for state in obsolete_states:
                connection.execute(
                    """
                    UPDATE calendar_week_fetches
                    SET last_error = ?, warning = ?
                    WHERE week_start = ?
                    """,
                    (
                        _without_removed_provider_messages(state["last_error"]),
                        _without_removed_provider_messages(state["warning"]),
                        state["week_start"],
                    ),
                )
            yield connection

    @staticmethod
    @contextmanager
    def _connection(path: Path) -> Iterator[sqlite3.Connection]:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()
