from __future__ import annotations

import json
import hashlib
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from backend import config
from zoneinfo import ZoneInfo

MAX_HISTORY_LIMIT = 100
MAX_TOOL_HISTORY_LIMIT = 24
MAX_COMPARISON_PERIOD = 24
MAX_TOOL_EVIDENCE_REPORTS = 2
MAX_CONVERSATION_ARCHIVE_LIMIT = 50
MAX_CONVERSATION_ARCHIVE_OFFSET = 10_000
MAX_MACRO_MENTOR_HISTORY = 8
COT_METRIC_FIELDS = {
    "managed_money_long",
    "managed_money_short",
    "managed_money_net_positioning",
    "producer_merchant_long",
    "producer_merchant_short",
    "producer_merchant_net_positioning",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _initialize_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            candle_time_utc TEXT NOT NULL,
            recorded_at_utc TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE (symbol, timeframe, candle_time_utc)
        );

        CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY,
            snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
            category TEXT NOT NULL,
            content TEXT NOT NULL,
            UNIQUE (snapshot_id, category, content)
        );

        CREATE INDEX IF NOT EXISTS idx_snapshots_time
            ON snapshots (symbol, timeframe, candle_time_utc DESC);

        CREATE INDEX IF NOT EXISTS idx_observations_snapshot
            ON observations (snapshot_id, id);

        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_conversations_updated
            ON conversations (updated_at_utc DESC, id DESC);

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_messages_conversation
            ON messages (conversation_id, id);

        CREATE TABLE IF NOT EXISTS mentor_evidence (
            assistant_message_id INTEGER PRIMARY KEY
                REFERENCES messages(id) ON DELETE CASCADE,
            captured_at_utc TEXT NOT NULL,
            report_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS news_cache (
            endpoint TEXT PRIMARY KEY,
            fetched_at_utc TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            is_stale INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS macro_collection_runs (
            id INTEGER PRIMARY KEY,
            captured_at_utc TEXT NOT NULL,
            status TEXT NOT NULL,
            sources_json TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_macro_collection_runs_captured
            ON macro_collection_runs (captured_at_utc DESC, id DESC);

        CREATE TABLE IF NOT EXISTS macro_observations (
            id INTEGER PRIMARY KEY,
            run_id INTEGER NOT NULL REFERENCES macro_collection_runs(id),
            metric TEXT NOT NULL,
            series_id TEXT NOT NULL,
            observation_period TEXT NOT NULL,
            value REAL,
            unit TEXT NOT NULL,
            status TEXT NOT NULL,
            freshness TEXT NOT NULL,
            source TEXT NOT NULL,
            retrieved_at_utc TEXT NOT NULL,
            published_at_utc TEXT,
            source_url TEXT,
            source_metadata_json TEXT NOT NULL,
            UNIQUE (metric, series_id, observation_period, source)
        );

        CREATE INDEX IF NOT EXISTS idx_macro_observations_history
            ON macro_observations (metric, series_id, source, observation_period DESC);

        CREATE TABLE IF NOT EXISTS macro_release_events (
            event_key TEXT PRIMARY KEY,
            event_id TEXT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            scheduled_at_utc TEXT NOT NULL,
            previous TEXT,
            forecast TEXT,
            actual TEXT,
            numeric_forecast REAL,
            numeric_actual REAL,
            surprise_delta REAL,
            surprise_percent REAL,
            surprise_unit TEXT,
            status TEXT NOT NULL,
            freshness TEXT NOT NULL,
            source TEXT NOT NULL,
            captured_at_utc TEXT NOT NULL,
            source_metadata_json TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_macro_release_events_scheduled
            ON macro_release_events (scheduled_at_utc DESC);

        CREATE TABLE IF NOT EXISTS calendar_events (
            event_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            timestamp_utc TEXT NOT NULL,
            currency TEXT NOT NULL,
            impact_level TEXT NOT NULL,
            previous TEXT,
            revised_previous TEXT,
            forecast TEXT,
            actual TEXT,
            actual_source TEXT,
            url TEXT,
            source TEXT NOT NULL,
            source_metadata_json TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            source_fetched_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_calendar_events_time
            ON calendar_events (timestamp_utc, currency, impact_level);

        CREATE TABLE IF NOT EXISTS calendar_week_fetches (
            week_start TEXT PRIMARY KEY,
            fetched_at_utc TEXT,
            last_attempted_at_utc TEXT,
            last_error TEXT,
            provider TEXT,
            warning TEXT
        );

        CREATE TABLE IF NOT EXISTS calendar_poll_attempts (
            event_key TEXT NOT NULL REFERENCES calendar_events(event_key) ON DELETE CASCADE,
            offset_minutes INTEGER NOT NULL,
            attempted_at_utc TEXT NOT NULL,
            outcome TEXT NOT NULL,
            source TEXT,
            detail TEXT,
            PRIMARY KEY (event_key, offset_minutes)
        );

        CREATE TABLE IF NOT EXISTS app_migrations (
            migration_key TEXT PRIMARY KEY,
            source_path TEXT NOT NULL,
            applied_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS macro_mentor_conversations (
            id TEXT PRIMARY KEY,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS macro_mentor_messages (
            id INTEGER PRIMARY KEY,
            conversation_id TEXT NOT NULL
                REFERENCES macro_mentor_conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_macro_mentor_messages_conversation
            ON macro_mentor_messages (conversation_id, id);

        CREATE TABLE IF NOT EXISTS macro_mentor_evidence (
            assistant_message_id INTEGER PRIMARY KEY
                REFERENCES macro_mentor_messages(id) ON DELETE CASCADE,
            captured_at_utc TEXT NOT NULL,
            context_json TEXT NOT NULL
        );

        """
    )
    existing_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(macro_release_events)")
    }
    if "revised_previous" not in existing_columns:
        connection.execute(
            "ALTER TABLE macro_release_events ADD COLUMN revised_previous TEXT"
        )
    if "release_status" not in existing_columns:
        connection.execute(
            "ALTER TABLE macro_release_events ADD COLUMN release_status TEXT NOT NULL DEFAULT 'awaiting_actual'"
        )


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    path = config.DATABASE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        _initialize_schema(connection)
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database() -> None:
    with _database():
        pass


def migrate_legacy_calendar_database(
    source_path: str | Path | None = None,
) -> int:
    legacy_path = Path(source_path or config.LEGACY_CALENDAR_DATABASE_PATH)
    if not legacy_path.is_file():
        return 0
    if legacy_path.resolve() == config.DATABASE_PATH.resolve():
        return 0

    migration_key = "newswithwilly_calendar_v1"
    with _database() as connection:
        if connection.execute(
            "SELECT 1 FROM app_migrations WHERE migration_key = ?",
            (migration_key,),
        ).fetchone():
            return 0

        legacy_uri = f"{legacy_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(legacy_uri, uri=True)) as legacy:
            legacy.row_factory = sqlite3.Row
            tables = {
                row["name"]
                for row in legacy.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "economic_events" not in tables:
                raise sqlite3.DatabaseError(
                    "Legacy NewsWithWilly database has no economic_events table."
                )
            columns = {
                row["name"]
                for row in legacy.execute("PRAGMA table_info(economic_events)")
            }
            migrated = 0
            for row in legacy.execute(
                "SELECT * FROM economic_events ORDER BY timestamp_utc"
            ):
                values = dict(row)
                event = {
                    "name": values["name"],
                    "timestamp_utc": values["timestamp_utc"],
                    "currency": values["currency"],
                    "impact_level": values["impact_level"],
                    "previous": values.get("previous"),
                    "revised_previous": values.get("revised_previous")
                    if "revised_previous" in columns
                    else None,
                    "forecast": values.get("forecast"),
                    "actual": values.get("actual"),
                    "url": values.get("url"),
                    "source": values.get("source") or "NewsWithWilly (migrated)",
                    "source_metadata": {
                        "migrated_from": str(legacy_path.resolve()),
                        "legacy_id": values.get("id"),
                        "source_fetched_at_utc": values.get(
                            "source_fetched_at_utc"
                        ),
                    },
                }
                _upsert_calendar_event(connection, event)
                migrated += 1

            if "calendar_week_fetches" in tables:
                for row in legacy.execute("SELECT * FROM calendar_week_fetches"):
                    state = dict(row)
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO calendar_week_fetches
                            (week_start, fetched_at_utc, last_attempted_at_utc,
                             last_error, provider, warning)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            state["week_start"],
                            state.get("fetched_at_utc"),
                            state.get("last_attempted_at_utc"),
                            state.get("last_error"),
                            state.get("provider"),
                            state.get("warning"),
                        ),
                    )

        connection.execute(
            """
            INSERT INTO app_migrations (migration_key, source_path, applied_at_utc)
            VALUES (?, ?, ?)
            """,
            (migration_key, str(legacy_path.resolve()), _utc_now()),
        )
    return migrated


CALENDAR_POLL_OFFSETS_MINUTES = (2, 10, 30, 60)


def _has_calendar_value(value: Any) -> bool:
    return value is not None and not (
        isinstance(value, str) and not value.strip()
    )


def _calendar_text(value: Any) -> str | None:
    if not _has_calendar_value(value):
        return None
    return str(value).strip()


def calendar_week_start(now: datetime | None = None) -> date:
    local_timezone = ZoneInfo(config.CALENDAR_TIMEZONE_NAME)
    today = (now or datetime.now(timezone.utc)).astimezone(local_timezone).date()
    return today - timedelta(days=today.weekday())


def _calendar_week_bounds(week_start: date) -> tuple[str, str]:
    local_timezone = ZoneInfo(config.CALENDAR_TIMEZONE_NAME)
    start_local = datetime.combine(week_start, time.min, tzinfo=local_timezone)
    end_local = start_local + timedelta(days=7)
    return (
        start_local.astimezone(timezone.utc).isoformat(),
        end_local.astimezone(timezone.utc).isoformat(),
    )


def calendar_event_key(name: str, timestamp_utc: str) -> str:
    normalized_name = " ".join(
        re.sub(r"[^a-z0-9]+", " ", name.casefold()).split()
    )
    scheduled = _utc_timestamp(timestamp_utc, "timestamp_utc")
    return hashlib.sha256(
        f"{normalized_name}:{scheduled}".encode("utf-8")
    ).hexdigest()


def _upsert_calendar_event(
    connection: sqlite3.Connection,
    event: dict[str, Any],
    *,
    event_key: str | None = None,
    is_active: bool = True,
) -> str:
    name = event.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Calendar events require a name.")
    timestamp = _utc_timestamp(event.get("timestamp_utc"), "timestamp_utc")
    identifier = event_key or event.get("event_key")
    if not isinstance(identifier, str) or not identifier:
        identifier = calendar_event_key(name, timestamp)

    existing = connection.execute(
        "SELECT * FROM calendar_events WHERE event_key = ?",
        (identifier,),
    ).fetchone()
    source = str(event.get("source") or "Unknown")
    incoming_actual = event.get("actual")
    actual = (
        _calendar_text(incoming_actual)
        if _has_calendar_value(incoming_actual)
        else existing["actual"] if existing else None
    )
    actual_source = (
        source
        if _has_calendar_value(incoming_actual)
        else existing["actual_source"] if existing else None
    )
    source_metadata = event.get("source_metadata")
    if not isinstance(source_metadata, dict):
        source_metadata = {}
    existing_metadata: dict[str, Any] = {}
    if existing is not None:
        decoded = json.loads(existing["source_metadata_json"])
        if isinstance(decoded, dict):
            existing_metadata = decoded
    existing_metadata.update(source_metadata)
    fetched_at = _utc_now()

    def preserve_if_missing(field: str) -> str | None:
        incoming = event.get(field)
        if _has_calendar_value(incoming):
            return _calendar_text(incoming)
        return existing[field] if existing is not None else None

    connection.execute(
        """
        INSERT INTO calendar_events
            (event_key, name, timestamp_utc, currency, impact_level, previous,
             revised_previous, forecast, actual, actual_source, url, source,
             source_metadata_json, is_active, source_fetched_at_utc, updated_at_utc)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_key) DO UPDATE SET
            name = excluded.name,
            timestamp_utc = excluded.timestamp_utc,
            currency = excluded.currency,
            impact_level = excluded.impact_level,
            previous = excluded.previous,
            revised_previous = excluded.revised_previous,
            forecast = excluded.forecast,
            actual = excluded.actual,
            actual_source = excluded.actual_source,
            url = excluded.url,
            source = excluded.source,
            source_metadata_json = excluded.source_metadata_json,
            is_active = excluded.is_active,
            source_fetched_at_utc = excluded.source_fetched_at_utc,
            updated_at_utc = excluded.updated_at_utc
        """,
        (
            identifier,
            name.strip(),
            timestamp,
            str(event.get("currency") or "USD").upper(),
            str(event.get("impact_level") or "unknown").lower(),
            preserve_if_missing("previous"),
            preserve_if_missing("revised_previous"),
            preserve_if_missing("forecast"),
            actual,
            actual_source,
            _calendar_text(event.get("url"))
            if _has_calendar_value(event.get("url"))
            else existing["url"] if existing else None,
            source,
            json.dumps(existing_metadata, ensure_ascii=True, separators=(",", ":")),
            int(is_active),
            fetched_at,
            fetched_at,
        ),
    )
    return identifier


def record_calendar_refresh(
    *,
    week_start: date,
    success: bool,
    provider: str | None = None,
    warning: str | None = None,
    error: str | None = None,
) -> None:
    attempted_at = _utc_now()
    with _database() as connection:
        connection.execute(
            """
            INSERT INTO calendar_week_fetches
                (week_start, fetched_at_utc, last_attempted_at_utc,
                 last_error, provider, warning)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(week_start) DO UPDATE SET
                fetched_at_utc = CASE
                    WHEN excluded.last_error IS NULL THEN excluded.fetched_at_utc
                    ELSE calendar_week_fetches.fetched_at_utc
                END,
                last_attempted_at_utc = excluded.last_attempted_at_utc,
                last_error = excluded.last_error,
                provider = COALESCE(excluded.provider, calendar_week_fetches.provider),
                warning = CASE
                    WHEN excluded.last_error IS NULL THEN excluded.warning
                    ELSE calendar_week_fetches.warning
                END
            """,
            (
                week_start.isoformat(),
                attempted_at if success else None,
                attempted_at,
                None if success else error or "Calendar refresh failed.",
                provider,
                warning,
            ),
        )


def save_calendar_week(
    events: list[dict[str, Any]],
    *,
    week_start: date,
    provider: str,
    warning: str | None = None,
) -> int:
    if week_start.weekday() != 0:
        raise ValueError("Calendar week must start on a Monday.")
    if not events:
        return 0
    start_utc, end_utc = _calendar_week_bounds(week_start)
    with _database() as connection:
        connection.execute(
            """
            UPDATE calendar_events SET is_active = 0
            WHERE timestamp_utc >= ? AND timestamp_utc < ?
            """,
            (start_utc, end_utc),
        )
        for event in events:
            event = {**event, "source": event.get("source") or provider}
            _upsert_calendar_event(connection, event, is_active=True)
        connection.execute(
            """
            INSERT INTO calendar_week_fetches
                (week_start, fetched_at_utc, last_attempted_at_utc,
                 last_error, provider, warning)
            VALUES (?, ?, ?, NULL, ?, ?)
            ON CONFLICT(week_start) DO UPDATE SET
                fetched_at_utc = excluded.fetched_at_utc,
                last_attempted_at_utc = excluded.last_attempted_at_utc,
                last_error = NULL,
                provider = excluded.provider,
                warning = excluded.warning
            """,
            (week_start.isoformat(), _utc_now(), _utc_now(), provider, warning),
        )
    return len(events)


def upsert_calendar_event(
    event: dict[str, Any],
    *,
    event_key: str | None = None,
) -> str:
    with _database() as connection:
        return _upsert_calendar_event(connection, event, event_key=event_key)


def get_calendar_event(event_key: str) -> dict[str, Any] | None:
    with _database() as connection:
        row = connection.execute(
            "SELECT * FROM calendar_events WHERE event_key = ?",
            (event_key,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
    result["source_metadata"] = json.loads(result.pop("source_metadata_json"))
    result["is_active"] = bool(result["is_active"])
    return result


def get_calendar_week_state(week_start: date) -> dict[str, Any]:
    with _database() as connection:
        row = connection.execute(
            "SELECT * FROM calendar_week_fetches WHERE week_start = ?",
            (week_start.isoformat(),),
        ).fetchone()
    if row is None:
        return {
            "week_start": week_start.isoformat(),
            "fetched_at_utc": None,
            "last_attempted_at_utc": None,
            "last_error": "Calendar has not been fetched yet.",
            "provider": None,
            "warning": None,
        }
    return dict(row)


def _calendar_event_status(
    event: dict[str, Any],
    now: datetime,
    attempts: list[dict[str, Any]],
) -> dict[str, Any]:
    scheduled = datetime.fromisoformat(event["timestamp_utc"])
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=timezone.utc)
    scheduled = scheduled.astimezone(timezone.utc)
    current = now.astimezone(timezone.utc)
    elapsed = (current - scheduled).total_seconds()
    attempted_offsets = {int(item["offset_minutes"]) for item in attempts}

    if _has_calendar_value(event.get("actual")):
        release_status = "reported"
        polling_status = "complete"
    elif elapsed < 0:
        release_status = "upcoming"
        polling_status = "not_started"
    elif elapsed <= 60 * 60:
        release_status = "awaiting_actual"
        polling_status = "scheduled"
    else:
        release_status = "not_reported"
        polling_status = "complete"

    next_attempt = None
    if polling_status == "scheduled":
        for offset in CALENDAR_POLL_OFFSETS_MINUTES:
            if offset not in attempted_offsets and elapsed < offset * 60:
                next_attempt = (scheduled + timedelta(minutes=offset)).isoformat()
                break

    result = {
        key: event[key]
        for key in (
            "event_key",
            "name",
            "timestamp_utc",
            "currency",
            "impact_level",
            "previous",
            "revised_previous",
            "forecast",
            "actual",
            "actual_source",
            "url",
            "source",
        )
    }
    result.update(
        {
            "id": event["event_key"],
            "release_status": release_status,
            "polling_status": polling_status,
            "poll_attempt_count": sum(
                item["outcome"] not in {"skipped", "missed"}
                for item in attempts
            ),
            "next_poll_at_utc": next_attempt,
        }
    )
    return result


def get_calendar_report(
    *,
    limit: int,
    week_start: date,
    now: datetime | None = None,
) -> dict[str, Any]:
    current_time = now or datetime.now(timezone.utc)
    current_week = calendar_week_start(current_time)
    start_utc, end_utc = _calendar_week_bounds(week_start)
    with _database() as connection:
        event_rows = connection.execute(
            """
            SELECT * FROM calendar_events
            WHERE is_active = 1 AND currency = 'USD'
              AND lower(impact_level) IN ('medium', 'high')
              AND timestamp_utc >= ? AND timestamp_utc < ?
            ORDER BY timestamp_utc
            LIMIT ?
            """,
            (start_utc, end_utc, limit),
        ).fetchall()
        state_row = connection.execute(
            "SELECT * FROM calendar_week_fetches WHERE week_start = ?",
            (week_start.isoformat(),),
        ).fetchone()
        week_rows = connection.execute(
            """
            SELECT week_start FROM calendar_week_fetches
            WHERE fetched_at_utc IS NOT NULL
            ORDER BY week_start DESC
            """
        ).fetchall()
        events: list[dict[str, Any]] = []
        for row in event_rows:
            event = dict(row)
            event["source_metadata"] = json.loads(event.pop("source_metadata_json"))
            attempts = connection.execute(
                """
                SELECT offset_minutes, outcome
                FROM calendar_poll_attempts
                WHERE event_key = ?
                """,
                (event["event_key"],),
            ).fetchall()
            events.append(
                _calendar_event_status(
                    event,
                    current_time,
                    [dict(attempt) for attempt in attempts],
                )
            )
    state = (
        dict(state_row)
        if state_row is not None
        else {
            "fetched_at_utc": None,
            "last_error": "Calendar has not been fetched yet.",
            "provider": None,
            "warning": None,
        }
    )
    return {
        "source": state["provider"] or "Not fetched",
        "fetched_at_utc": state["fetched_at_utc"],
        "is_stale": state["fetched_at_utc"] is None or state["last_error"] is not None,
        "last_error": state["last_error"],
        "warning": state["warning"],
        "week_start": week_start.isoformat(),
        "current_week": current_week.isoformat(),
        "available_weeks": [row["week_start"] for row in week_rows],
        "items": events,
    }


def get_due_calendar_poll_events(
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = (current - timedelta(hours=2)).isoformat()
    with _database() as connection:
        rows = connection.execute(
            """
            SELECT * FROM calendar_events
            WHERE is_active = 1 AND currency = 'USD'
              AND lower(impact_level) = 'high'
              AND (actual IS NULL OR trim(actual) = '')
              AND timestamp_utc <= ? AND timestamp_utc >= ?
            ORDER BY timestamp_utc
            """,
            (current.isoformat(), cutoff),
        ).fetchall()
        due_events: list[dict[str, Any]] = []
        for row in rows:
            event = dict(row)
            scheduled = datetime.fromisoformat(event["timestamp_utc"])
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=timezone.utc)
            elapsed = (current - scheduled.astimezone(timezone.utc)).total_seconds()
            due_offsets = [
                offset
                for offset in CALENDAR_POLL_OFFSETS_MINUTES
                if offset * 60 <= elapsed
            ]
            attempts = connection.execute(
                """
                SELECT offset_minutes FROM calendar_poll_attempts
                WHERE event_key = ?
                """,
                (event["event_key"],),
            ).fetchall()
            attempted = {int(attempt["offset_minutes"]) for attempt in attempts}
            unattempted = [offset for offset in due_offsets if offset not in attempted]
            if not unattempted:
                continue
            selected_offset = max(unattempted)
            event["poll_offset_minutes"] = selected_offset
            event["skipped_offsets"] = [
                offset for offset in unattempted if offset < selected_offset
            ]
            event["source_metadata"] = json.loads(event.pop("source_metadata_json"))
            due_events.append(event)
    return due_events


def record_calendar_poll_attempt(
    *,
    event_key: str,
    offset_minutes: int,
    attempted_at: datetime,
    outcome: str,
    source: str | None = None,
    detail: str | None = None,
) -> None:
    if offset_minutes not in CALENDAR_POLL_OFFSETS_MINUTES:
        raise ValueError("Unsupported calendar poll offset.")
    with _database() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO calendar_poll_attempts
                (event_key, offset_minutes, attempted_at_utc, outcome, source, detail)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event_key,
                offset_minutes,
                attempted_at.astimezone(timezone.utc).isoformat(),
                outcome,
                source,
                detail,
            ),
        )


def record_skipped_calendar_poll_attempts(
    *,
    event_key: str,
    offsets: list[int],
    attempted_at: datetime,
) -> None:
    with _database() as connection:
        connection.executemany(
            """
            INSERT OR IGNORE INTO calendar_poll_attempts
                (event_key, offset_minutes, attempted_at_utc, outcome, source, detail)
            VALUES (?, ?, ?, 'skipped', 'scheduler', 'Missed while the app was offline.')
            """,
            [
                (
                    event_key,
                    offset,
                    attempted_at.astimezone(timezone.utc).isoformat(),
                )
                for offset in offsets
            ],
        )


def save_news_cache(endpoint: str, payload: dict[str, Any]) -> None:
    with _database() as connection:
        connection.execute(
            """
            INSERT INTO news_cache (endpoint, fetched_at_utc, payload_json, is_stale)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(endpoint) DO UPDATE SET
                fetched_at_utc = excluded.fetched_at_utc,
                payload_json = excluded.payload_json,
                is_stale = 0
            """,
            (endpoint, _utc_now(), json.dumps(payload, ensure_ascii=True)),
        )


def get_news_cache(endpoint: str) -> dict[str, Any] | None:
    with _database() as connection:
        row = connection.execute(
            "SELECT payload_json, fetched_at_utc FROM news_cache WHERE endpoint = ?",
            (endpoint,),
        ).fetchone()
    if row is None:
        return None
    payload = json.loads(row["payload_json"])
    if isinstance(payload, dict):
        payload["is_stale"] = True
        payload["cached_at_utc"] = row["fetched_at_utc"]
    return payload


def check_storage() -> None:
    path = config.DATABASE_PATH
    if not path.is_file():
        raise sqlite3.OperationalError("The configured SQLite database does not exist.")

    connection = sqlite3.connect(
        f"{path.resolve().as_uri()}?mode=ro",
        uri=True,
        timeout=1,
    )
    try:
        result = connection.execute("SELECT 1").fetchone()
        if result is None or result[0] != 1:
            raise sqlite3.DatabaseError("SQLite read-only health query failed.")
    finally:
        connection.close()


def _observation_entries(snapshot: dict[str, Any]) -> list[tuple[str, str]]:
    state = snapshot.get("market_state", {})
    entries: list[tuple[str, str]] = []
    for category in (
        "evidence",
        "structural_direction",
        "immediate_behavior",
        "volatility",
        "price_progress",
        "evidence_alignment",
    ):
        value = state.get(category)
        evidence = value if isinstance(value, list) else value.get("evidence", []) if isinstance(value, dict) else []
        entries.extend(
            (category, item)
            for item in evidence
            if isinstance(item, str) and item.strip()
        )
    return entries


def save_snapshot(snapshot: dict[str, Any]) -> int:
    state = snapshot.get("market_state")
    candle_time = snapshot.get("latest_completed_candle_utc")
    if not isinstance(state, dict) or not isinstance(candle_time, str) or not candle_time:
        raise ValueError("A snapshot must include market_state and a completed candle timestamp.")

    with _database() as connection:
        insert = connection.execute(
            """
            INSERT OR IGNORE INTO snapshots
                (symbol, timeframe, candle_time_utc, recorded_at_utc, payload_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                snapshot["symbol"],
                snapshot["timeframe"],
                candle_time,
                _utc_now(),
                json.dumps(snapshot, ensure_ascii=True, separators=(",", ":")),
            ),
        )
        row = connection.execute(
            """
            SELECT id FROM snapshots
            WHERE symbol = ? AND timeframe = ? AND candle_time_utc = ?
            """,
            (snapshot["symbol"], snapshot["timeframe"], candle_time),
        ).fetchone()
        if row is None:
            raise RuntimeError("The saved market snapshot could not be retrieved.")

        snapshot_id = int(row["id"])
        if insert.rowcount:
            connection.executemany(
                """
                INSERT OR IGNORE INTO observations (snapshot_id, category, content)
                VALUES (?, ?, ?)
                """,
                [
                    (snapshot_id, category, content)
                    for category, content in _observation_entries(snapshot)
                ],
            )
        return snapshot_id


def _snapshot_history_item(
    row: sqlite3.Row, observations: list[dict[str, str]]
) -> dict[str, Any]:
    snapshot = json.loads(row["payload_json"])
    return {
        "id": int(row["id"]),
        "recorded_at_utc": row["recorded_at_utc"],
        "candle_time_utc": row["candle_time_utc"],
        "snapshot": snapshot,
        "observations": observations,
    }


def get_recent_snapshots(limit: int = 50) -> list[dict[str, Any]]:
    if not 1 <= limit <= MAX_HISTORY_LIMIT:
        raise ValueError(f"History limit must be between 1 and {MAX_HISTORY_LIMIT}.")

    with _database() as connection:
        rows = connection.execute(
            """
            SELECT id, recorded_at_utc, candle_time_utc, payload_json
            FROM snapshots
            WHERE symbol = ? AND timeframe = ?
            ORDER BY candle_time_utc DESC, id DESC
            LIMIT ?
            """,
            (config.LEGACY_MARKET_SYMBOL, "M15", limit),
        ).fetchall()
        items = []
        for row in rows:
            observations = connection.execute(
                """
                SELECT category, content FROM observations
                WHERE snapshot_id = ? ORDER BY id
                """,
                (row["id"],),
            ).fetchall()
            items.append(
                _snapshot_history_item(
                    row,
                    [{"category": item["category"], "content": item["content"]} for item in observations],
                )
            )
        return items


def get_recent_market_observations(limit: int = 10) -> dict[str, Any]:
    if not 1 <= limit <= MAX_TOOL_HISTORY_LIMIT:
        raise ValueError(
            f"Tool history limit must be between 1 and {MAX_TOOL_HISTORY_LIMIT}."
        )

    items = get_recent_snapshots(limit)
    observations = []
    for item in items:
        state = item["snapshot"]["market_state"]
        observations.append(
            {
                "candle_time_utc": item["candle_time_utc"],
                "phase": state.get("phase"),
                "structural_direction": state.get("structural_direction", {}).get("direction"),
                "immediate_behavior": state.get("immediate_behavior", {}).get("classification"),
                "volatility": state.get("volatility", {}).get("classification"),
                "price_progress": state.get("price_progress", {}).get("direction"),
                "evidence_alignment": state.get("evidence_alignment", {}).get("classification"),
                "observations": item["observations"],
            }
        )
    return {"count": len(observations), "observations": observations}


def _summarize_period(items: list[dict[str, Any]]) -> dict[str, Any]:
    states = [item["snapshot"]["market_state"] for item in items]
    range_ratios = [
        state["volatility"]["expansion_ratio"]
        for state in states
        if state.get("volatility", {}).get("expansion_ratio") is not None
    ]
    volume_ratios = [
        state["volume"]["relative_to_baseline"]
        for state in states
        if state.get("volume", {}).get("relative_to_baseline") is not None
    ]
    progress = [
        state["price_progress"]["net_change"]
        for state in states
        if state.get("price_progress", {}).get("net_change") is not None
    ]
    efficiencies = [
        state["price_progress"]["directional_efficiency"]
        for state in states
        if state.get("price_progress", {}).get("directional_efficiency") is not None
    ]
    immediate_overlaps = [
        state["immediate_behavior"]["range_overlap_ratio"]
        for state in states
        if state.get("immediate_behavior", {}).get("range_overlap_ratio") is not None
    ]
    classifications: dict[str, dict[str, int]] = {}
    for dimension in (
        "phase",
        "structural_direction",
        "immediate_behavior",
        "volatility",
        "price_progress",
        "evidence_alignment",
    ):
        values = []
        for state in states:
            value = state.get(dimension)
            if isinstance(value, dict):
                value = (
                    value.get("direction")
                    if dimension in ("structural_direction", "price_progress")
                    else value.get("classification")
                )
            if isinstance(value, str):
                values.append(value)
        counts: dict[str, int] = {}
        for value in values:
            counts[value] = counts.get(value, 0) + 1
        classifications[dimension] = counts

    def average(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    return {
        "snapshot_count": len(items),
        "from_candle_utc": items[0]["candle_time_utc"],
        "to_candle_utc": items[-1]["candle_time_utc"],
        "classification_counts": classifications,
        "average_range_expansion_ratio": average(range_ratios),
        "average_tick_volume_ratio": average(volume_ratios),
        "average_snapshot_close_progress": average(progress),
        "average_directional_efficiency": average(efficiencies),
        "average_immediate_range_overlap_ratio": average(immediate_overlaps),
    }


def compare_recent_market_periods(period_candles: int = 4) -> dict[str, Any]:
    if not 2 <= period_candles <= MAX_COMPARISON_PERIOD:
        raise ValueError(
            f"Each comparison period must contain 2 to {MAX_COMPARISON_PERIOD} snapshots."
        )

    with _database() as connection:
        rows = connection.execute(
            """
            SELECT id, recorded_at_utc, candle_time_utc, payload_json
            FROM snapshots
            WHERE symbol = ? AND timeframe = ?
            ORDER BY candle_time_utc DESC, id DESC
            LIMIT ?
            """,
            (config.LEGACY_MARKET_SYMBOL, "M15", period_candles * 2),
        ).fetchall()
    items = [
        _snapshot_history_item(row, [])
        for row in reversed(rows)
    ]
    if len(items) < period_candles * 2:
        return {
            "status": "insufficient_history",
            "required_snapshots": period_candles * 2,
            "available_snapshots": len(items),
        }

    baseline = items[:period_candles]
    recent = items[period_candles:]
    return {
        "status": "compared",
        "period_definition": (
            "Each period contains the requested number of most recently recorded completed-candle snapshots; "
            "gaps may exist when the application was not polling."
        ),
        "baseline": _summarize_period(baseline),
        "recent": _summarize_period(recent),
    }


def save_conversation_turns(
    conversation_id: str,
    user_content: str,
    assistant_content: str,
    evidence_report: dict[str, Any] | None = None,
) -> None:
    now = _utc_now()
    with _database() as connection:
        connection.execute(
            """
            INSERT INTO conversations (id, created_at_utc, updated_at_utc)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET updated_at_utc = excluded.updated_at_utc
            """,
            (conversation_id, now, now),
        )
        connection.execute(
            """
            INSERT INTO messages (conversation_id, role, content, created_at_utc)
            VALUES (?, ?, ?, ?)
            """,
            (conversation_id, "user", user_content, now),
        )
        assistant = connection.execute(
            """
            INSERT INTO messages (conversation_id, role, content, created_at_utc)
            VALUES (?, ?, ?, ?)
            """,
            (conversation_id, "assistant", assistant_content, _utc_now()),
        )
        if evidence_report is not None:
            connection.execute(
                """
                INSERT INTO mentor_evidence
                    (assistant_message_id, captured_at_utc, report_json)
                VALUES (?, ?, ?)
                """,
                (
                    assistant.lastrowid,
                    now,
                    json.dumps(
                        evidence_report,
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ),
                ),
            )


def get_conversation(
    conversation_id: str, limit: int = 100
) -> list[dict[str, Any]]:
    if not 1 <= limit <= MAX_HISTORY_LIMIT:
        raise ValueError(f"Conversation limit must be between 1 and {MAX_HISTORY_LIMIT}.")
    with _database() as connection:
        rows = connection.execute(
            """
            SELECT id, role, content, created_at_utc
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "role": row["role"],
            "content": row["content"],
            "created_at_utc": row["created_at_utc"],
        }
        for row in reversed(rows)
    ]


def get_conversation_archive(limit: int = 20, offset: int = 0) -> dict[str, Any]:
    if not 1 <= limit <= MAX_CONVERSATION_ARCHIVE_LIMIT:
        raise ValueError(
            "Conversation archive limit must be between 1 and "
            f"{MAX_CONVERSATION_ARCHIVE_LIMIT}."
        )
    if not 0 <= offset <= MAX_CONVERSATION_ARCHIVE_OFFSET:
        raise ValueError(
            "Conversation archive offset must be between 0 and "
            f"{MAX_CONVERSATION_ARCHIVE_OFFSET}."
        )

    with _database() as connection:
        rows = connection.execute(
            """
            SELECT
                conversations.id,
                conversations.created_at_utc,
                conversations.updated_at_utc,
                (
                    SELECT content
                    FROM messages
                    WHERE conversation_id = conversations.id AND role = 'user'
                    ORDER BY id ASC
                    LIMIT 1
                ) AS first_user_message,
                (
                    SELECT COUNT(*)
                    FROM messages
                    WHERE conversation_id = conversations.id
                ) AS message_count,
                (
                    SELECT COUNT(*)
                    FROM messages
                    WHERE conversation_id = conversations.id AND role = 'assistant'
                ) AS assistant_message_count,
                (
                    SELECT COUNT(*)
                    FROM mentor_evidence
                    JOIN messages
                        ON messages.id = mentor_evidence.assistant_message_id
                    WHERE messages.conversation_id = conversations.id
                        AND messages.role = 'assistant'
                ) AS evidence_report_count
            FROM conversations
            ORDER BY updated_at_utc DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (limit + 1, offset),
        ).fetchall()

    has_more = len(rows) > limit
    items = [
        {
            "conversation_id": row["id"],
            "created_at_utc": row["created_at_utc"],
            "updated_at_utc": row["updated_at_utc"],
            "first_user_message": row["first_user_message"],
            "message_count": int(row["message_count"]),
            "assistant_message_count": int(row["assistant_message_count"]),
            "evidence_report_count": int(row["evidence_report_count"]),
            "has_evidence_reports": int(row["evidence_report_count"]) > 0,
        }
        for row in rows[:limit]
    ]
    return {"items": items, "limit": limit, "offset": offset, "has_more": has_more}


def get_conversation_message_page(
    conversation_id: str,
    limit: int = 50,
    before_message_id: int | None = None,
) -> dict[str, Any] | None:
    if not 1 <= limit <= MAX_HISTORY_LIMIT:
        raise ValueError(f"Conversation message limit must be between 1 and {MAX_HISTORY_LIMIT}.")
    if before_message_id is not None and before_message_id < 1:
        raise ValueError("The message cursor must be a positive message ID.")

    with _database() as connection:
        conversation = connection.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if conversation is None:
            return None

        if before_message_id is None:
            rows = connection.execute(
                """
                SELECT
                    messages.id,
                    messages.role,
                    messages.content,
                    messages.created_at_utc,
                    mentor_evidence.assistant_message_id AS evidence_message_id
                FROM messages
                LEFT JOIN mentor_evidence
                    ON mentor_evidence.assistant_message_id = messages.id
                WHERE messages.conversation_id = ?
                ORDER BY messages.id DESC
                LIMIT ?
                """,
                (conversation_id, limit + 1),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT
                    messages.id,
                    messages.role,
                    messages.content,
                    messages.created_at_utc,
                    mentor_evidence.assistant_message_id AS evidence_message_id
                FROM messages
                LEFT JOIN mentor_evidence
                    ON mentor_evidence.assistant_message_id = messages.id
                WHERE messages.conversation_id = ? AND messages.id < ?
                ORDER BY messages.id DESC
                LIMIT ?
                """,
                (conversation_id, before_message_id, limit + 1),
            ).fetchall()

    has_more = len(rows) > limit
    messages = [
        {
            "id": int(row["id"]),
            "role": row["role"],
            "content": row["content"],
            "created_at_utc": row["created_at_utc"],
            "evidence_available": row["evidence_message_id"] is not None,
        }
        for row in reversed(rows[:limit])
    ]
    return {
        "conversation_id": conversation_id,
        "messages": messages,
        "has_more": has_more,
        "next_before_message_id": messages[0]["id"] if has_more and messages else None,
    }


def get_assistant_message_evidence(
    conversation_id: str,
    assistant_message_id: int,
) -> dict[str, Any] | None:
    if assistant_message_id < 1:
        raise ValueError("Assistant message ID must be positive.")

    with _database() as connection:
        row = connection.execute(
            """
            SELECT
                messages.id AS assistant_message_id,
                messages.created_at_utc AS response_created_at_utc,
                mentor_evidence.assistant_message_id AS evidence_message_id,
                mentor_evidence.captured_at_utc,
                mentor_evidence.report_json
            FROM messages
            LEFT JOIN mentor_evidence
                ON mentor_evidence.assistant_message_id = messages.id
            WHERE messages.conversation_id = ?
                AND messages.id = ?
                AND messages.role = 'assistant'
            """,
            (conversation_id, assistant_message_id),
        ).fetchone()

    if row is None:
        return None
    has_evidence = row["evidence_message_id"] is not None
    report = json.loads(row["report_json"]) if has_evidence else None
    if has_evidence and not isinstance(report, dict):
        raise ValueError("The stored unified evidence report is not an object.")
    available = has_evidence
    return {
        "status": "available" if available else "unavailable",
        "conversation_id": conversation_id,
        "assistant_message_id": int(row["assistant_message_id"]),
        "response_created_at_utc": row["response_created_at_utc"],
        "captured_at_utc": row["captured_at_utc"],
        "report": report,
        "reason": (
            None
            if available
            else "No historical evidence report was saved for this assistant response."
        ),
    }


def get_conversation_context(conversation_id: str, limit: int = 8) -> list[dict[str, str]]:
    if not 1 <= limit <= MAX_HISTORY_LIMIT:
        raise ValueError(f"Conversation context limit must be between 1 and {MAX_HISTORY_LIMIT}.")
    with _database() as connection:
        rows = connection.execute(
            """
            SELECT role, content FROM messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [
        {"role": row["role"], "content": row["content"]}
        for row in reversed(rows)
    ]


def get_recent_conversation_evidence(
    conversation_id: str, limit: int = 2
) -> dict[str, Any]:
    if not 1 <= limit <= MAX_TOOL_EVIDENCE_REPORTS:
        raise ValueError(
            "Evidence report limit must be between 1 and "
            f"{MAX_TOOL_EVIDENCE_REPORTS}."
        )
    with _database() as connection:
        rows = connection.execute(
            """
            SELECT
                messages.id AS assistant_message_id,
                messages.created_at_utc AS response_created_at_utc,
                mentor_evidence.captured_at_utc,
                mentor_evidence.report_json
            FROM messages
            LEFT JOIN mentor_evidence
                ON mentor_evidence.assistant_message_id = messages.id
            WHERE messages.conversation_id = ? AND messages.role = 'assistant'
            ORDER BY messages.id DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()

    reports = [
        {
            "assistant_message_id": int(row["assistant_message_id"]),
            "response_created_at_utc": row["response_created_at_utc"],
            "captured_at_utc": row["captured_at_utc"],
            "report": (
                json.loads(row["report_json"])
                if row["report_json"] is not None
                else None
            ),
        }
        for row in reversed(rows)
    ]
    available_count = sum(item["report"] is not None for item in reports)
    return {
        "status": "available" if available_count else "unavailable",
        "conversation_id": conversation_id,
        "reports": reports,
        "available_count": available_count,
        "missing_report_count": len(reports) - available_count,
        "reason": (
            None
            if available_count
            else "No stored unified evidence report is available for this conversation."
        ),
    }


def get_latest_unified_evidence_report() -> dict[str, Any] | None:
    with _database() as connection:
        row = connection.execute(
            """
            SELECT
                messages.id AS assistant_message_id,
                messages.conversation_id,
                messages.created_at_utc AS response_created_at_utc,
                mentor_evidence.captured_at_utc,
                mentor_evidence.report_json
            FROM mentor_evidence
            JOIN messages
                ON messages.id = mentor_evidence.assistant_message_id
            WHERE messages.role = 'assistant'
            ORDER BY messages.id DESC
            LIMIT 1
            """
        ).fetchone()

    if row is None:
        return None
    report = json.loads(row["report_json"])
    if not isinstance(report, dict):
        raise ValueError("The stored unified evidence report is not an object.")
    return {
        "assistant_message_id": int(row["assistant_message_id"]),
        "conversation_id": row["conversation_id"],
        "response_created_at_utc": row["response_created_at_utc"],
        "captured_at_utc": row["captured_at_utc"],
        "report": report,
    }


_RELEASE_NUMBER_PATTERN = re.compile(
    r"^\s*([$€£])?\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*([KMB])?\s*(%)?\s*$",
    re.IGNORECASE,
)
_RELEASE_MULTIPLIERS = {"K": 1_000.0, "M": 1_000_000.0, "B": 1_000_000_000.0}
_CURRENCY_UNITS = {"$": "USD", "€": "EUR", "£": "GBP"}


def _utc_timestamp(value: Any, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO timestamp.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _release_number(value: Any) -> tuple[float, str] | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        unit = "unspecified"
    elif isinstance(value, str):
        match = _RELEASE_NUMBER_PATTERN.fullmatch(value)
        if match is None:
            return None
        currency, number_text, multiplier, is_percent = match.groups()
        try:
            number = float(number_text.replace(",", ""))
        except ValueError:
            return None
        if multiplier:
            number *= _RELEASE_MULTIPLIERS[multiplier.upper()]
        if is_percent:
            unit = "percent"
        elif currency:
            unit = _CURRENCY_UNITS[currency]
        elif multiplier:
            unit = "scaled_number"
        else:
            unit = "unspecified"
    else:
        return None
    if not (number == number and abs(number) != float("inf")):
        return None
    return number, unit


def _event_surprise(
    forecast: Any, actual: Any
) -> tuple[float | None, float | None, float | None, str | None, str]:
    if actual is None or actual == "":
        return None, None, None, None, "pending"
    parsed_actual = _release_number(actual)
    if forecast is None or forecast == "":
        return (
            None,
            parsed_actual[0] if parsed_actual else None,
            None,
            parsed_actual[1] if parsed_actual else None,
            "forecast_unavailable",
        )
    parsed_forecast = _release_number(forecast)
    if parsed_actual is None or parsed_forecast is None:
        return None, None, None, None, "surprise_unavailable"
    numeric_actual, actual_unit = parsed_actual
    numeric_forecast, forecast_unit = parsed_forecast
    if actual_unit == "unspecified" and forecast_unit == "unspecified":
        actual_unit = forecast_unit = "number"
    elif actual_unit == "unspecified":
        actual_unit = forecast_unit
    elif forecast_unit == "unspecified":
        forecast_unit = actual_unit
    if actual_unit != forecast_unit:
        return (
            None,
            numeric_actual,
            numeric_forecast,
            None,
            "surprise_unavailable",
        )
    delta = numeric_actual - numeric_forecast
    return delta, numeric_actual, numeric_forecast, actual_unit, "available"


def _is_valid_observation_period(period: str) -> bool:
    if re.fullmatch(r"\d{4}-\d{2}", period):
        year, month = (int(part) for part in period.split("-"))
        return year > 0 and 1 <= month <= 12
    try:
        return date.fromisoformat(period).isoformat() == period
    except ValueError:
        return False


def save_macro_snapshot(snapshot: dict[str, Any]) -> int:
    if not isinstance(snapshot, dict):
        raise ValueError("A macro snapshot must be an object.")
    observations = snapshot.get("observations")
    sources = snapshot.get("sources")
    if not isinstance(observations, list) or not isinstance(sources, dict):
        raise ValueError("A macro snapshot must include sources and observations.")

    captured_at = _utc_timestamp(
        snapshot.get("generated_at_utc") or _utc_now().isoformat(),
        "generated_at_utc",
    )
    persisted_sources = {
        source_name: {
            key: value
            for key, value in source.items()
            if key not in {"observations", "events"}
        }
        for source_name, source in sources.items()
        if isinstance(source, dict)
    }
    source_metadata_by_observation: dict[
        tuple[str, str, str], dict[str, Any]
    ] = {}
    for source_name, source in sources.items():
        if not isinstance(source, dict):
            continue
        metadata = {
            key: value
            for key, value in source.items()
            if key not in {"observations", "events"}
        }
        for observation in source.get("observations", []):
            if not isinstance(observation, dict):
                continue
            key = (
                str(observation.get("metric", "")),
                str(observation.get("series_id", "")),
                str(observation.get("observation_period", "")),
            )
            source_metadata_by_observation[key] = {
                "provider_id": source_name,
                **metadata,
            }

    with _database() as connection:
        cursor = connection.execute(
            """
            INSERT INTO macro_collection_runs (captured_at_utc, status, sources_json)
            VALUES (?, ?, ?)
            """,
            (
                captured_at,
                str(snapshot.get("status", "unknown")),
                json.dumps(
                    persisted_sources,
                    ensure_ascii=True,
                    separators=(",", ":"),
                ),
            ),
        )
        run_id = int(cursor.lastrowid)

        for item in observations:
            if not isinstance(item, dict):
                raise ValueError("Macro observations must be objects.")
            metric = item.get("metric")
            series_id = item.get("series_id")
            period = item.get("observation_period")
            source = item.get("source")
            unit = item.get("unit")
            if not all(
                isinstance(value, str) and value
                for value in (metric, series_id, source, unit)
            ):
                raise ValueError(
                    "Each macro observation must identify its metric, series, source, and unit."
                )
            if period is None and item.get("value") is None:
                continue
            if not isinstance(period, str) or not period:
                raise ValueError("Available macro observations need an observation period.")
            if not _is_valid_observation_period(period):
                raise ValueError(
                    "Macro observation periods must be ISO dates or YYYY-MM months."
                )
            value = item.get("value")
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not abs(float(value)) < float("inf")
            ):
                raise ValueError("Macro observation values must be finite numbers or null.")
            retrieved_at = _utc_timestamp(
                item.get("retrieved_at") or captured_at,
                "retrieved_at",
            )
            published_at = _utc_timestamp(
                item.get("published_at"),
                "published_at",
                optional=True,
            )
            freshness = str(item.get("freshness", "unknown"))
            status = str(
                item.get(
                    "status",
                    "unavailable" if value is None else (
                        "stale" if freshness == "stale" else "available"
                    ),
                )
            )
            metadata = source_metadata_by_observation.get(
                (metric, series_id, period),
                {"provider_id": None},
            )
            connection.execute(
                """
                INSERT INTO macro_observations
                    (run_id, metric, series_id, observation_period, value, unit,
                     status, freshness, source, retrieved_at_utc, published_at_utc,
                     source_url, source_metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(metric, series_id, observation_period, source) DO UPDATE SET
                    run_id = excluded.run_id,
                    value = excluded.value,
                    unit = excluded.unit,
                    status = excluded.status,
                    freshness = excluded.freshness,
                    retrieved_at_utc = excluded.retrieved_at_utc,
                    published_at_utc = excluded.published_at_utc,
                    source_url = excluded.source_url,
                    source_metadata_json = excluded.source_metadata_json
                """,
                (
                    run_id,
                    metric,
                    series_id,
                    period,
                    value,
                    unit,
                    status,
                    freshness,
                    source,
                    retrieved_at,
                    published_at,
                    item.get("source_url"),
                    json.dumps(metadata, ensure_ascii=True, separators=(",", ":")),
                ),
            )

        calendar_source = sources.get("economic_calendar")
        if isinstance(calendar_source, dict):
            calendar_status = str(calendar_source.get("status", "unknown"))
            calendar_metadata = {
                key: value
                for key, value in calendar_source.items()
                if key != "events"
            }
            for event in calendar_source.get("events", []):
                if not isinstance(event, dict):
                    continue
                name = event.get("name")
                category = event.get("category")
                scheduled = _utc_timestamp(
                    event.get("scheduled_at_utc"),
                    "scheduled_at_utc",
                )
                if not isinstance(name, str) or not name.strip() or not isinstance(category, str):
                    raise ValueError("Macro release events need a name and category.")
                event_id = event.get("event_id")
                source = str(event.get("source") or "Economic Calendar")
                event_key = (
                    f"{source}:{event_id}"
                    if isinstance(event_id, str) and event_id
                    else hashlib.sha256(
                        f"{source}:{name}:{scheduled}".encode("utf-8")
                    ).hexdigest()
                )
                existing = connection.execute(
                    """
                    SELECT previous, revised_previous, forecast, actual, release_status
                    FROM macro_release_events
                    WHERE event_key = ?
                    """,
                    (event_key,),
                ).fetchone()
                previous = (
                    event.get("previous")
                    if _has_calendar_value(event.get("previous"))
                    else existing["previous"] if existing else None
                )
                revised_previous = (
                    event.get("revised_previous")
                    if _has_calendar_value(event.get("revised_previous"))
                    else existing["revised_previous"] if existing else None
                )
                forecast = (
                    event.get("forecast")
                    if _has_calendar_value(event.get("forecast"))
                    else existing["forecast"] if existing else None
                )
                actual = (
                    event.get("actual")
                    if _has_calendar_value(event.get("actual"))
                    else existing["actual"] if existing else None
                )
                release_status = event.get("release_status")
                if release_status not in {
                    "upcoming",
                    "awaiting_actual",
                    "reported",
                    "not_reported",
                }:
                    scheduled_at = datetime.fromisoformat(scheduled)
                    if _has_calendar_value(actual):
                        release_status = "reported"
                    elif scheduled_at > datetime.fromisoformat(captured_at):
                        release_status = "upcoming"
                    elif scheduled_at + timedelta(minutes=60) < datetime.fromisoformat(
                        captured_at
                    ):
                        release_status = "not_reported"
                    else:
                        release_status = "awaiting_actual"
                delta, numeric_actual, numeric_forecast, unit, event_status = _event_surprise(
                    forecast,
                    actual,
                )
                event_freshness = (
                    "stale" if calendar_status == "stale" else "fresh"
                )
                connection.execute(
                    """
                    INSERT INTO macro_release_events
                        (event_key, event_id, name, category, scheduled_at_utc,
                         previous, revised_previous, forecast, actual, numeric_forecast,
                         numeric_actual, surprise_delta, surprise_percent, surprise_unit,
                         status, release_status, freshness, source, captured_at_utc,
                         source_metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(event_key) DO UPDATE SET
                        name = excluded.name,
                        category = excluded.category,
                        scheduled_at_utc = excluded.scheduled_at_utc,
                        previous = excluded.previous,
                        revised_previous = excluded.revised_previous,
                        forecast = excluded.forecast,
                        actual = excluded.actual,
                        numeric_forecast = excluded.numeric_forecast,
                        numeric_actual = excluded.numeric_actual,
                        surprise_delta = excluded.surprise_delta,
                        surprise_percent = excluded.surprise_percent,
                        surprise_unit = excluded.surprise_unit,
                        status = excluded.status,
                        release_status = excluded.release_status,
                        freshness = excluded.freshness,
                        source = excluded.source,
                        captured_at_utc = excluded.captured_at_utc,
                        source_metadata_json = excluded.source_metadata_json
                    """,
                    (
                        event_key,
                        event_id if isinstance(event_id, str) else None,
                        name,
                        category,
                        scheduled,
                        previous,
                        revised_previous,
                        forecast,
                        actual,
                        numeric_forecast,
                        numeric_actual,
                        delta,
                        (
                            delta / abs(numeric_forecast) * 100
                            if delta is not None and numeric_forecast not in (None, 0)
                            else None
                        ),
                        unit,
                        event_status,
                        release_status,
                        event_freshness,
                        source,
                        captured_at,
                        json.dumps(
                            {
                                **calendar_metadata,
                                "provider_id": "economic_calendar",
                                "actual_published_at_utc": event.get(
                                    "actual_published_at_utc"
                                ),
                            },
                            ensure_ascii=True,
                            separators=(",", ":"),
                        ),
                    ),
                )
    return run_id


def _change_between(
    current: sqlite3.Row,
    reference: sqlite3.Row | None,
    *,
    observations_back: int,
) -> dict[str, Any]:
    if reference is None or current["value"] is None or reference["value"] is None:
        return {
            "status": "insufficient_history",
            "observations_back": observations_back,
            "delta": None,
            "percent_change": None,
            "from_period": reference["observation_period"] if reference else None,
        }
    delta = float(current["value"]) - float(reference["value"])
    baseline = float(reference["value"])
    return {
        "status": "available",
        "observations_back": observations_back,
        "delta": delta,
        "percent_change": delta / abs(baseline) * 100 if baseline else None,
        "from_period": reference["observation_period"],
    }


def get_macro_snapshot() -> dict[str, Any]:
    with _database() as connection:
        run = connection.execute(
            """
            SELECT id, captured_at_utc, status, sources_json
            FROM macro_collection_runs
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        if run is None:
            return {
                "status": "unavailable",
                "captured_at_utc": None,
                "sources": {},
                "observations": [],
                "release_events": [],
                "reason": "No macro snapshot has been collected yet.",
            }
        history_rows = connection.execute(
            """
            SELECT * FROM (
                SELECT macro_observations.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY metric, series_id, source
                           ORDER BY observation_period DESC, id DESC
                       ) AS history_rank
                FROM macro_observations
            )
            WHERE history_rank <= 6
            ORDER BY metric, series_id, source, observation_period DESC
            """
        ).fetchall()
        event_rows = connection.execute(
            """
            SELECT * FROM macro_release_events
            ORDER BY scheduled_at_utc DESC
            LIMIT 100
            """
        ).fetchall()

    grouped: dict[tuple[str, str, str], list[sqlite3.Row]] = {}
    for row in history_rows:
        key = (row["metric"], row["series_id"], row["source"])
        grouped.setdefault(key, []).append(row)

    observations: list[dict[str, Any]] = []
    for (metric, series_id, source), history in grouped.items():
        latest = history[0]
        observations.append(
            {
                "metric": metric,
                "series_id": series_id,
                "source": source,
                "current": {
                    "value": latest["value"],
                    "unit": latest["unit"],
                    "observation_period": latest["observation_period"],
                    "retrieved_at_utc": latest["retrieved_at_utc"],
                    "published_at_utc": latest["published_at_utc"],
                    "status": latest["status"],
                    "freshness": latest["freshness"],
                    "source_url": latest["source_url"],
                    "source_metadata": json.loads(latest["source_metadata_json"]),
                },
                "history_count": len(history),
                "changes": {
                    "one_observation": _change_between(
                        latest,
                        history[1] if len(history) > 1 else None,
                        observations_back=1,
                    ),
                    "five_observations": _change_between(
                        latest,
                        history[5] if len(history) > 5 else None,
                        observations_back=5,
                    ),
                },
            }
        )
    observations.sort(key=lambda item: (item["metric"], item["series_id"], item["source"]))

    release_events = [
        {
            "event_id": row["event_id"],
            "name": row["name"],
            "category": row["category"],
            "scheduled_at_utc": row["scheduled_at_utc"],
            "previous": row["previous"],
            "revised_previous": row["revised_previous"],
            "forecast": row["forecast"],
            "actual": row["actual"],
            "numeric_forecast": row["numeric_forecast"],
            "numeric_actual": row["numeric_actual"],
            "surprise_delta": row["surprise_delta"],
            "surprise_percent": row["surprise_percent"],
            "surprise_unit": row["surprise_unit"],
            "status": row["status"],
            "release_status": row["release_status"],
            "freshness": row["freshness"],
            "source": row["source"],
            "captured_at_utc": row["captured_at_utc"],
            "source_metadata": json.loads(row["source_metadata_json"]),
        }
        for row in event_rows
    ]
    return {
        "status": run["status"],
        "captured_at_utc": run["captured_at_utc"],
        "sources": json.loads(run["sources_json"]),
        "observations": observations,
        "release_events": release_events,
        "reason": None,
    }


def get_cot_positioning_history(limit: int = 60) -> list[dict[str, Any]]:
    if not 1 <= limit <= 104:
        raise ValueError("COT history limit must be between 1 and 104 reports.")
    metric_placeholders = ",".join("?" for _ in COT_METRIC_FIELDS)
    metric_values = tuple(sorted(COT_METRIC_FIELDS))
    with _database() as connection:
        periods = connection.execute(
            f"""
            SELECT DISTINCT observation_period
            FROM macro_observations
            WHERE series_id = '72hh-3qpy'
              AND metric IN ({metric_placeholders})
            ORDER BY observation_period DESC
            LIMIT ?
            """,
            (*metric_values, limit),
        ).fetchall()
        if not periods:
            return []
        period_values = tuple(row["observation_period"] for row in periods)
        period_placeholders = ",".join("?" for _ in period_values)
        rows = connection.execute(
            f"""
            SELECT metric, observation_period, value, status, freshness
            FROM macro_observations
            WHERE series_id = '72hh-3qpy'
              AND metric IN ({metric_placeholders})
              AND observation_period IN ({period_placeholders})
            ORDER BY observation_period, id
            """,
            (*metric_values, *period_values),
        ).fetchall()

    reports: dict[str, dict[str, Any]] = {}
    for row in rows:
        period = row["observation_period"]
        report = reports.setdefault(
            period,
            {
                "report_date": period,
                "status": "available",
                "freshness": "fresh",
                **{metric: None for metric in COT_METRIC_FIELDS},
            },
        )
        report[row["metric"]] = row["value"]
        if row["status"] != "available":
            report["status"] = "partial"
        if row["freshness"] != "fresh":
            report["freshness"] = row["freshness"]

    return [reports[period] for period in sorted(reports)]


def save_macro_mentor_turns(
    conversation_id: str,
    user_content: str,
    assistant_content: str,
    macro_context: dict[str, Any],
) -> int:
    if not conversation_id.strip():
        raise ValueError("A macro mentor conversation ID is required.")
    if not user_content.strip() or not assistant_content.strip():
        raise ValueError("Macro mentor messages must not be blank.")
    if not isinstance(macro_context, dict) or not macro_context.get("captured_at_utc"):
        raise ValueError("Macro mentor evidence must include its captured timestamp.")

    now = _utc_now()
    captured_at = _utc_timestamp(
        macro_context["captured_at_utc"],
        "macro_context.captured_at_utc",
    )
    with _database() as connection:
        connection.execute(
            """
            INSERT INTO macro_mentor_conversations (id, created_at_utc, updated_at_utc)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET updated_at_utc = excluded.updated_at_utc
            """,
            (conversation_id, now, now),
        )
        connection.execute(
            """
            INSERT INTO macro_mentor_messages
                (conversation_id, role, content, created_at_utc)
            VALUES (?, 'user', ?, ?)
            """,
            (conversation_id, user_content, now),
        )
        assistant = connection.execute(
            """
            INSERT INTO macro_mentor_messages
                (conversation_id, role, content, created_at_utc)
            VALUES (?, 'assistant', ?, ?)
            """,
            (conversation_id, assistant_content, now),
        )
        assistant_message_id = int(assistant.lastrowid)
        connection.execute(
            """
            INSERT INTO macro_mentor_evidence
                (assistant_message_id, captured_at_utc, context_json)
            VALUES (?, ?, ?)
            """,
            (
                assistant_message_id,
                captured_at,
                json.dumps(macro_context, ensure_ascii=True, separators=(",", ":")),
            ),
        )
    return assistant_message_id


def get_macro_mentor_context(
    conversation_id: str,
    limit: int = MAX_MACRO_MENTOR_HISTORY,
) -> list[dict[str, str]]:
    if not 1 <= limit <= MAX_MACRO_MENTOR_HISTORY:
        raise ValueError(
            f"Macro mentor history limit must be between 1 and {MAX_MACRO_MENTOR_HISTORY}."
        )
    with _database() as connection:
        rows = connection.execute(
            """
            SELECT role, content
            FROM macro_mentor_messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [
        {"role": row["role"], "content": row["content"]}
        for row in reversed(rows)
    ]


def get_macro_mentor_conversation(
    conversation_id: str,
    limit: int = MAX_HISTORY_LIMIT,
) -> list[dict[str, Any]]:
    if not 1 <= limit <= MAX_HISTORY_LIMIT:
        raise ValueError(f"Conversation limit must be between 1 and {MAX_HISTORY_LIMIT}.")
    with _database() as connection:
        rows = connection.execute(
            """
            SELECT
                messages.id,
                messages.role,
                messages.content,
                messages.created_at_utc,
                evidence.assistant_message_id AS evidence_message_id
            FROM macro_mentor_messages AS messages
            LEFT JOIN macro_mentor_evidence AS evidence
                ON evidence.assistant_message_id = messages.id
            WHERE messages.conversation_id = ?
            ORDER BY messages.id DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "role": row["role"],
            "content": row["content"],
            "created_at_utc": row["created_at_utc"],
            "evidence_available": row["evidence_message_id"] is not None,
        }
        for row in reversed(rows)
    ]


def get_macro_mentor_message_context(
    conversation_id: str,
    assistant_message_id: int,
) -> dict[str, Any] | None:
    with _database() as connection:
        row = connection.execute(
            """
            SELECT
                messages.id,
                messages.conversation_id,
                messages.created_at_utc AS response_created_at_utc,
                evidence.captured_at_utc,
                evidence.context_json
            FROM macro_mentor_evidence AS evidence
            JOIN macro_mentor_messages AS messages
                ON messages.id = evidence.assistant_message_id
            WHERE messages.id = ?
              AND messages.conversation_id = ?
              AND messages.role = 'assistant'
            """,
            (assistant_message_id, conversation_id),
        ).fetchone()
    if row is None:
        return None
    context = json.loads(row["context_json"])
    if not isinstance(context, dict):
        raise ValueError("The saved macro mentor context is malformed.")
    return {
        "conversation_id": row["conversation_id"],
        "assistant_message_id": int(row["id"]),
        "response_created_at_utc": row["response_created_at_utc"],
        "captured_at_utc": row["captured_at_utc"],
        "macro_context": context,
    }
