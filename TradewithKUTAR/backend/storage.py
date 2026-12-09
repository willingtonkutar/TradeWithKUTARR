from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from backend import config

MAX_HISTORY_LIMIT = 100
MAX_TOOL_HISTORY_LIMIT = 24
MAX_COMPARISON_PERIOD = 24
MAX_TOOL_EVIDENCE_REPORTS = 2
MAX_CONVERSATION_ARCHIVE_LIMIT = 50
MAX_CONVERSATION_ARCHIVE_OFFSET = 10_000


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

        """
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
            (config.MT5_SYMBOL, "M15", limit),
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
            (config.MT5_SYMBOL, "M15", period_candles * 2),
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
