"""Calendar providers and ordered source failover."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)


class CalendarSourceError(RuntimeError):
    """A calendar provider could not return usable current-week events."""


@dataclass(frozen=True)
class CalendarEvent:
    id: UUID
    name: str
    timestamp: datetime
    currency: str
    impact_level: str
    previous: str | None
    forecast: str | None
    actual: str | None
    url: str | None
    source: str


@dataclass(frozen=True)
class CalendarFetchResult:
    events: list[CalendarEvent]
    source: str
    warning: str | None = None


class CalendarProvider(Protocol):
    name: str

    def fetch_week(self) -> list[CalendarEvent]:
        """Return this provider's medium/high-impact USD events for this week."""


def _parse_datetime(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("event date is missing")
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _calendar_id(provider: str, external_id: Any, title: str, timestamp: datetime) -> UUID:
    identity = _optional_text(external_id) or f"{title}:{timestamp.isoformat()}"
    return uuid5(NAMESPACE_URL, f"{provider}:{identity}")


def _current_week_bounds(timezone_name: str) -> tuple[datetime, datetime]:
    local_timezone = ZoneInfo(timezone_name)
    today = datetime.now(local_timezone).date()
    monday = today - timedelta(days=today.weekday())
    start_local = datetime.combine(monday, time.min, tzinfo=local_timezone)
    end_local = start_local + timedelta(days=7)
    return (
        start_local.astimezone(timezone.utc),
        end_local.astimezone(timezone.utc),
    )


class FairEconomyJsonCalendarSource:
    """Fetch the user-provided FairEconomy weekly JSON calendar feed."""

    name = "FairEconomy JSON"
    URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

    def __init__(
        self,
        *,
        timeout_seconds: int = 10,
        session: requests.Session | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self._session = session or requests.Session()

    def fetch_week(self) -> list[CalendarEvent]:
        try:
            response = self._session.get(self.URL, timeout=self.timeout_seconds)
            response.raise_for_status()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            raise CalendarSourceError(f"request returned HTTP {status}.") from None
        except requests.RequestException:
            raise CalendarSourceError("request failed.") from None

        try:
            rows = response.json()
        except ValueError:
            raise CalendarSourceError("response was not valid JSON.") from None
        if not isinstance(rows, list):
            raise CalendarSourceError("response did not contain an event list.")

        events: list[CalendarEvent] = []
        invalid_rows = 0
        for row in rows:
            if not isinstance(row, dict):
                invalid_rows += 1
                continue
            currency = _optional_text(row.get("country"))
            impact = (_optional_text(row.get("impact")) or "").casefold()
            if currency != "USD" or impact not in {"medium", "high"}:
                continue
            try:
                name = _optional_text(row.get("title"))
                timestamp = _parse_datetime(row.get("date"))
                if not name:
                    raise ValueError("event name is missing")
                events.append(
                    CalendarEvent(
                        id=_calendar_id(self.name, None, f"{currency}:{name}", timestamp),
                        name=name,
                        timestamp=timestamp,
                        currency=currency,
                        impact_level=impact,
                        previous=_optional_text(row.get("previous")),
                        forecast=_optional_text(row.get("forecast")),
                        actual=_optional_text(row.get("actual")),
                        url=_optional_text(row.get("url")),
                        source=self.name,
                    )
                )
            except (TypeError, ValueError):
                invalid_rows += 1

        if invalid_rows:
            logger.warning("Skipped %d invalid FairEconomy calendar row(s)", invalid_rows)
        return events


class CalendarSourceManager:
    """Try configured providers in order and fall back after errors or empty results."""

    def __init__(
        self,
        providers: list[CalendarProvider],
        *,
        timezone_name: str = "Africa/Nairobi",
    ) -> None:
        if not providers:
            raise ValueError("at least one calendar provider is required")
        self.providers = tuple(providers)
        self.timezone_name = timezone_name

    def fetch_week(self) -> CalendarFetchResult:
        failures: list[str] = []
        empty_sources: list[str] = []
        week_start, week_end = _current_week_bounds(self.timezone_name)
        for provider in self.providers:
            try:
                events = [
                    event
                    for event in provider.fetch_week()
                    if event.currency.upper() == "USD"
                    and event.impact_level.casefold() in {"medium", "high"}
                    and week_start <= event.timestamp.astimezone(timezone.utc) < week_end
                ]
            except CalendarSourceError as exc:
                failures.append(f"{provider.name}: {exc}")
                logger.warning("Calendar provider %s failed: %s", provider.name, exc)
                continue
            if events:
                return CalendarFetchResult(
                    events=events,
                    source=provider.name,
                    warning="; ".join(
                        [f"{name}: no medium/high-impact USD events returned." for name in empty_sources]
                        + failures
                    )
                    or None,
                )
            empty_sources.append(provider.name)

        if empty_sources and failures:
            empty_notes = [
                f"{name}: no medium/high-impact USD events returned." for name in empty_sources
            ]
            raise CalendarSourceError("; ".join(empty_notes + failures))
        if empty_sources:
            return CalendarFetchResult(
                events=[],
                source=empty_sources[-1],
                warning="; ".join(
                    f"{name}: no medium/high-impact USD events returned."
                    for name in empty_sources[:-1]
                )
                or None,
            )
        raise CalendarSourceError("; ".join(failures))
