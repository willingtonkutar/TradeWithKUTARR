from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any
from zoneinfo import ZoneInfo

import requests

from backend import config, storage

logger = logging.getLogger(__name__)

FAIR_ECONOMY_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
BIQUOTE_URL = "https://biquote.io/api/calendar"
BIQUOTE_PARAMS = {"countries": "US", "importance": "high", "limit": 100}
CALENDAR_LIMIT = 100
POLL_INTERVAL_SECONDS = 20
MAX_EVENT_MATCH_SECONDS = 15 * 60
MAX_POLL_AGE = timedelta(hours=2)
_REFRESH_LOCK = threading.Lock()


def _has_value(value: Any) -> bool:
    return value is not None and not (
        isinstance(value, str) and not value.strip()
    )


class CalendarServiceError(RuntimeError):
    """A configured public calendar provider returned unusable data."""


def _utc_datetime(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Calendar event time is missing.")
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.casefold() in {"", "-", "—", "–", "n/a", "na", "null", "none"}:
        return None
    return text


def _normalise_event(row: dict[str, Any], provider: str) -> dict[str, Any]:
    if provider == "FairEconomy JSON":
        name = _optional_text(row.get("title"))
        timestamp = row.get("date")
        currency = _optional_text(row.get("country"))
        impact = _optional_text(row.get("impact"))
        revised_previous = None
        url = row.get("url")
    else:
        name = _optional_text(row.get("name"))
        timestamp = row.get("time")
        currency = _optional_text(row.get("currency"))
        impact = _optional_text(row.get("importance"))
        revised_previous = row.get("revisedPrevious")
        url = row.get("sourceUrl")
    if not name or currency is None or impact is None:
        raise ValueError("Calendar event is missing its name, currency, or impact.")
    return {
        "name": name,
        "timestamp_utc": _utc_datetime(timestamp).isoformat(),
        "currency": currency.upper(),
        "impact_level": impact.casefold(),
        "previous": _optional_text(row.get("previous")),
        "revised_previous": _optional_text(revised_previous),
        "forecast": _optional_text(row.get("forecast")),
        "actual": _optional_text(row.get("actual")),
        "url": _optional_text(url),
        "source": provider,
        "source_metadata": {
            "provider_id": provider,
            "external_id": _optional_text(row.get("id") or row.get("eventId")),
            "period": _optional_text(row.get("period")),
            "unit": _optional_text(row.get("unit")),
        },
    }


def _filter_week(
    events: list[dict[str, Any]],
    week_start: date,
) -> list[dict[str, Any]]:
    timezone_info = ZoneInfo(config.CALENDAR_TIMEZONE_NAME)
    start_local = datetime.combine(
        week_start,
        datetime.min.time(),
        tzinfo=timezone_info,
    )
    end_local = start_local + timedelta(days=7)
    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)
    return [
        event
        for event in events
        if event["currency"] == "USD"
        and event["impact_level"] in {"medium", "high"}
        and start_utc
        <= datetime.fromisoformat(event["timestamp_utc"])
        < end_utc
    ]


def _fetch_fair_economy(
    *, session: Any = requests, week_start: date | None = None
) -> list[dict[str, Any]]:
    try:
        response = session.get(FAIR_ECONOMY_URL, timeout=config.CALENDAR_TIMEOUT_SECONDS)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        detail = f"HTTP {status}" if status is not None else "request failed"
        raise CalendarServiceError(f"FairEconomy calendar {detail}.") from exc
    if not isinstance(payload, list):
        raise CalendarServiceError("FairEconomy calendar returned an invalid response.")

    events: list[dict[str, Any]] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        if (
            str(row.get("country", "")).upper() != "USD"
            or str(row.get("impact", "")).casefold() not in {"medium", "high"}
        ):
            continue
        try:
            events.append(_normalise_event(row, "FairEconomy JSON"))
        except (TypeError, ValueError):
            logger.warning("Skipped an invalid FairEconomy event row.")
    return _filter_week(events, week_start or storage.calendar_week_start())


def _fetch_biquote(
    *, session: Any = requests, week_start: date | None = None
) -> list[dict[str, Any]]:
    try:
        response = session.get(
            BIQUOTE_URL,
            params=BIQUOTE_PARAMS,
            timeout=config.CALENDAR_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        detail = f"HTTP {status}" if status is not None else "request failed"
        raise CalendarServiceError(f"BiQuote calendar {detail}.") from exc
    if not isinstance(payload, list):
        raise CalendarServiceError("BiQuote calendar returned an invalid response.")

    events: list[dict[str, Any]] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        if (
            str(row.get("countryCode", "")).upper() != "US"
            or str(row.get("currency", "")).upper() != "USD"
            or str(row.get("importance", "")).casefold() != "high"
        ):
            continue
        try:
            events.append(_normalise_event(row, "BiQuote"))
        except (TypeError, ValueError):
            logger.warning("Skipped an invalid BiQuote event row.")
    return _filter_week(events, week_start or storage.calendar_week_start())


def _normalise_name(name: str) -> str:
    normalized = name.casefold().replace("non-farm", "nonfarm")
    normalized = normalized.replace("non farm", "nonfarm")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalized).split())


def _match_event(
    event: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    event_time = datetime.fromisoformat(event["timestamp_utc"]).astimezone(timezone.utc)
    event_name = _normalise_name(event["name"])
    matches: list[tuple[float, float, dict[str, Any]]] = []
    for candidate in candidates:
        if candidate["currency"] != event["currency"]:
            continue
        candidate_time = datetime.fromisoformat(
            candidate["timestamp_utc"]
        ).astimezone(timezone.utc)
        distance = abs((candidate_time - event_time).total_seconds())
        if distance > MAX_EVENT_MATCH_SECONDS:
            continue
        candidate_name = _normalise_name(candidate["name"])
        similarity = SequenceMatcher(None, event_name, candidate_name).ratio()
        if event_name == candidate_name:
            similarity = 1.0
        elif similarity < 0.92:
            continue
        matches.append((similarity, -distance, candidate))
    if not matches:
        return None
    matches.sort(key=lambda result: (result[0], result[1]), reverse=True)
    if (
        len(matches) > 1
        and matches[0][:2] == matches[1][:2]
        and matches[0][2]["name"] != matches[1][2]["name"]
    ):
        return None
    return matches[0][2]


def _merge_provider_event(
    stored: dict[str, Any],
    provider_event: dict[str, Any],
    *,
    event_key: str,
) -> dict[str, Any]:
    update = {
        "event_key": event_key,
        "name": stored["name"],
        "timestamp_utc": stored["timestamp_utc"],
        "currency": stored["currency"],
        "impact_level": stored["impact_level"],
        "source": provider_event["source"],
        "source_metadata": provider_event["source_metadata"],
    }
    for field in ("previous", "revised_previous", "forecast", "actual", "url"):
        update[field] = provider_event.get(field)
    return update


def _merge_biquote_matches(
    events: list[dict[str, Any]],
    biquote_events: list[dict[str, Any]],
    *,
    targets: list[dict[str, Any]] | None = None,
) -> int:
    saved_events = targets if targets is not None else events
    updated = 0
    for target in saved_events:
        if _has_value(target.get("actual")):
            continue
        match = _match_event(target, biquote_events)
        if match is None:
            continue
        event_key = target.get("event_key") or storage.calendar_event_key(
            target["name"],
            target["timestamp_utc"],
        )
        merged = _merge_provider_event(target, match, event_key=event_key)
        storage.upsert_calendar_event(merged, event_key=event_key)
        updated += 1
    return updated


def _refresh_week(week_start: date) -> dict[str, Any]:
    with _REFRESH_LOCK:
        primary_error: str | None = None
        try:
            primary_events = _fetch_fair_economy(week_start=week_start)
        except CalendarServiceError as exc:
            primary_error = str(exc)
            primary_events = []

        provider = "FairEconomy JSON"
        warning = primary_error
        events_to_save = primary_events
        if not primary_events:
            try:
                fallback_events = _fetch_biquote(week_start=week_start)
            except CalendarServiceError as exc:
                fallback_events = []
                fallback_error = str(exc)
            else:
                fallback_error = None
            if fallback_events:
                events_to_save = fallback_events
                provider = "BiQuote (fallback)"
                warning = primary_error or (
                    "FairEconomy returned no medium/high-impact USD events."
                )
            elif fallback_error:
                error = "; ".join(
                    item for item in (primary_error, fallback_error) if item
                )
                storage.record_calendar_refresh(
                    week_start=week_start,
                    success=False,
                    provider=provider,
                    error=error or "Calendar providers returned no events.",
                )
                if not storage.get_calendar_report(
                    limit=1,
                    week_start=week_start,
                )["items"]:
                    raise CalendarServiceError(error or "Calendar providers returned no events.")
                return storage.get_calendar_report(
                    limit=CALENDAR_LIMIT,
                    week_start=week_start,
                )
            else:
                error = primary_error or (
                    "Calendar providers returned no medium/high-impact USD events."
                )
                storage.record_calendar_refresh(
                    week_start=week_start,
                    success=False,
                    provider=provider,
                    error=error,
                )
                if not storage.get_calendar_report(
                    limit=1,
                    week_start=week_start,
                )["items"]:
                    raise CalendarServiceError(error)
                return storage.get_calendar_report(
                    limit=CALENDAR_LIMIT,
                    week_start=week_start,
                )

        saved = storage.save_calendar_week(
            events_to_save,
            week_start=week_start,
            provider=provider,
            warning=warning,
        )
        if not saved:
            raise CalendarServiceError("Calendar refresh contained no events to save.")

        current = datetime.now(timezone.utc)
        due_events = [
            event
            for event in storage.get_due_calendar_poll_events(current)
            if event["poll_offset_minutes"] >= 10
        ]
        if due_events:
            try:
                biquote_events = _fetch_biquote(week_start=week_start)
            except CalendarServiceError as exc:
                warning = "; ".join(
                    item for item in (warning, str(exc)) if item
                )
            else:
                _merge_biquote_matches(
                    events_to_save,
                    biquote_events,
                    targets=due_events,
                )
                provider = "FairEconomy JSON + BiQuote"
                storage.record_calendar_refresh(
                    week_start=week_start,
                    success=True,
                    provider=provider,
                    warning=warning,
                )
        return storage.get_calendar_report(
            limit=CALENDAR_LIMIT,
            week_start=week_start,
        )


def get_calendar_report(
    *,
    limit: int | None = None,
    week: date | None = None,
) -> dict[str, Any]:
    selected_week = week or storage.calendar_week_start()
    if selected_week.weekday() != 0:
        raise ValueError("Calendar week must start on a Monday.")
    state = storage.get_calendar_week_state(selected_week)
    if (
        selected_week == storage.calendar_week_start()
        and state["fetched_at_utc"] is None
    ):
        try:
            _refresh_week(selected_week)
        except CalendarServiceError:
            pass
    return storage.get_calendar_report(
        limit=limit or 60,
        week_start=selected_week,
    )


def refresh_calendar_report(*, limit: int = 60) -> dict[str, Any]:
    report = _refresh_week(storage.calendar_week_start())
    report["items"] = report["items"][:limit]
    return report


def run_due_calendar_poll_cycle(
    now: datetime | None = None,
) -> int:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with _REFRESH_LOCK:
        due_events = storage.get_due_calendar_poll_events(current)
        if not due_events:
            return 0

        week_start = storage.calendar_week_start(current)
        primary_error: str | None = None
        try:
            primary_events = _fetch_fair_economy(week_start=week_start)
        except CalendarServiceError as exc:
            primary_error = str(exc)
            primary_events = []

        if primary_events:
            storage.save_calendar_week(
                primary_events,
                week_start=week_start,
                provider="FairEconomy JSON",
            )

        needs_fallback = not primary_events or any(
            event["poll_offset_minutes"] >= 10 for event in due_events
        )
        biquote_events: list[dict[str, Any]] = []
        biquote_error: str | None = None
        if needs_fallback:
            try:
                biquote_events = _fetch_biquote(week_start=week_start)
            except CalendarServiceError as exc:
                biquote_error = str(exc)

        for event in due_events:
            for skipped_offset in event["skipped_offsets"]:
                storage.record_skipped_calendar_poll_attempts(
                    event_key=event["event_key"],
                    offsets=[skipped_offset],
                    attempted_at=current,
                )

            primary_match = _match_event(event, primary_events)
            if primary_match is not None:
                storage.upsert_calendar_event(
                    _merge_provider_event(
                        event,
                        primary_match,
                        event_key=event["event_key"],
                    ),
                    event_key=event["event_key"],
                )

            latest = storage.get_calendar_event(event["event_key"]) or event
            if (
                not _has_value(latest.get("actual"))
                and event["poll_offset_minutes"] >= 10
            ):
                fallback_match = _match_event(latest, biquote_events)
                if fallback_match is not None:
                    storage.upsert_calendar_event(
                        _merge_provider_event(
                            latest,
                            fallback_match,
                            event_key=event["event_key"],
                        ),
                        event_key=event["event_key"],
                    )

            latest = storage.get_calendar_event(event["event_key"]) or event
            actual_captured = _has_value(latest.get("actual"))
            outcome = (
                "reported"
                if actual_captured
                else "source_error"
                if primary_error or biquote_error
                else "pending"
            )
            used_sources = "; ".join(
                source
                for source, available in (
                    ("FairEconomy JSON", primary_match is not None),
                    ("BiQuote", bool(biquote_events)),
                )
                if available
            )
            storage.record_calendar_poll_attempt(
                event_key=event["event_key"],
                offset_minutes=event["poll_offset_minutes"],
                attempted_at=current,
                outcome=outcome,
                source=used_sources or None,
                detail="; ".join(
                    item for item in (primary_error, biquote_error) if item
                )
                or None,
            )

        if primary_events:
            storage.record_calendar_refresh(
                week_start=week_start,
                success=True,
                provider="FairEconomy JSON"
                + (" + BiQuote" if biquote_events else ""),
                warning=biquote_error,
            )
        elif primary_error:
            storage.record_calendar_refresh(
                week_start=week_start,
                success=False,
                provider="BiQuote" if biquote_events else None,
                error=primary_error if not biquote_events else None,
                warning=primary_error if biquote_events else biquote_error,
            )
            if biquote_events:
                storage.save_calendar_week(
                    biquote_events,
                    week_start=week_start,
                    provider="BiQuote (fallback)",
                    warning=primary_error,
                )
        return len(due_events)


async def calendar_poll_loop() -> None:
    while True:
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(run_due_calendar_poll_cycle)
        except (OSError, sqlite3.Error, ValueError) as exc:
            logger.exception("Calendar release polling failed: %s", exc)
