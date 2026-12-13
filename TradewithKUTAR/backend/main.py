from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from contextlib import asynccontextmanager, suppress
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel, Field, field_validator

from backend import config, storage
from backend.calendar_service import (
    CalendarServiceError,
    calendar_poll_loop,
    get_calendar_report,
    refresh_calendar_report,
)
from backend.intelligence_context import build_unified_evidence_report
from backend.macro_context import (
    build_macro_snapshot as build_persisted_macro_snapshot,
    get_saved_macro_snapshot,
)
from backend.macro_feeds import collect_macro_source_data
from backend.market_news import MARKETAUX_CACHE_KEY
from backend.market_data import get_completed_m15_candles
from backend.market_state import summarize_market
from backend.market_structure import analyze_structure
from backend.mentor import (
    MentorConfigurationError,
    MentorProviderError,
    answer_macro_question,
    answer_question,
)
from backend.mt5_connection import MT5ConnectionError
from backend.market_news import MarketNewsError, market_news_service
from backend.telegram_alerts import TelegramAlertError, send_alert
from backend.volume_analysis import analyze_tick_volume


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.initialize_database()
    migrated_events = storage.migrate_legacy_calendar_database()
    if migrated_events:
        logger.info("Migrated %d saved calendar events from the legacy database.", migrated_events)
    poll_task = asyncio.create_task(calendar_poll_loop())
    try:
        yield
    finally:
        poll_task.cancel()
        with suppress(asyncio.CancelledError):
            await poll_task


app = FastAPI(
    title="TradeWithKUTAR — Gold Macro Mentor",
    description="Local macro observations and a macro-only XAUUSD mentor.",
    version="0.1.0",
    lifespan=lifespan,
)


class ConversationTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class MentorQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=8)
    conversation_id: UUID | None = None

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be blank.")
        return value


class MacroMentorQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    conversation_id: UUID | None = None

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be blank.")
        return value


class TelegramAlert(BaseModel):
    message: str = Field(min_length=1, max_length=3900)


class LatestIntelligenceResponse(BaseModel):
    status: Literal["available", "partial", "unavailable", "unknown"]
    data_quality_status: Literal["complete", "partial", "unavailable", "unknown"]
    freshness: Literal["fresh", "stale", "unknown"]
    report: dict[str, Any] | None
    generated_at_utc: str | None
    captured_at_utc: str | None
    retrieved_at_utc: str
    reason: str | None


class SystemSourceStatus(BaseModel):
    source_id: str
    availability_status: Literal[
        "available", "unavailable", "stale", "unknown", "not_configured"
    ]
    status_observed_at_utc: str | None
    last_successful_retrieval_utc: str | None
    latest_observation_timestamp_utc: str | None
    latest_observation_period: str | None
    freshness: Literal[
        "fresh", "stale", "unknown", "unavailable", "not_applicable"
    ]
    error: str | None
    reason: str | None


class SystemStatusResponse(BaseModel):
    checked_at_utc: str
    latest_report_captured_at_utc: str | None
    sources: dict[str, SystemSourceStatus]


class ConversationEvidenceResponse(BaseModel):
    status: Literal["available", "unavailable"]
    conversation_id: str
    reports: list[dict[str, Any]]
    available_count: int
    missing_report_count: int
    reason: str | None


class ConversationArchiveItem(BaseModel):
    conversation_id: str
    created_at_utc: str
    updated_at_utc: str
    first_user_message: str | None
    message_count: int
    assistant_message_count: int
    evidence_report_count: int
    has_evidence_reports: bool


class ConversationArchiveResponse(BaseModel):
    items: list[ConversationArchiveItem]
    limit: int
    offset: int
    has_more: bool


class ConversationHistoryMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at_utc: str
    evidence_available: bool


class ConversationMessagesResponse(BaseModel):
    conversation_id: str
    messages: list[ConversationHistoryMessage]
    has_more: bool
    next_before_message_id: int | None


class HistoricalMessageEvidenceResponse(BaseModel):
    status: Literal["available", "unavailable"]
    conversation_id: str
    assistant_message_id: int
    response_created_at_utc: str
    captured_at_utc: str | None
    report: dict[str, Any] | None
    reason: str | None


LATEST_REPORT_STALE_AFTER = timedelta(hours=24)
_SOURCE_ERROR_REDACTED = "Source error detail withheld."
_UNTRUSTED_ERROR_FIELDS = {"last_error", "stale_reason", "warning"}


def _parse_aware_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _utc_timestamp(value: Any) -> str | None:
    parsed = _parse_aware_timestamp(value)
    return parsed.isoformat() if parsed is not None else None


def _public_report(report: dict[str, Any]) -> dict[str, Any]:
    private_error_texts: set[str] = set()

    def collect_error_texts(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in _UNTRUSTED_ERROR_FIELDS and isinstance(item, str) and item:
                    private_error_texts.add(item)
                collect_error_texts(item)
        elif isinstance(value, list):
            for item in value:
                collect_error_texts(item)

    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: (
                    _SOURCE_ERROR_REDACTED
                    if key in _UNTRUSTED_ERROR_FIELDS
                    and isinstance(item, str)
                    and item
                    else redact(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, str) and value in private_error_texts:
            return _SOURCE_ERROR_REDACTED
        return value

    collect_error_texts(report)
    return redact(deepcopy(report))


def _latest_intelligence_payload(
    record: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    current_time = now or datetime.now(timezone.utc)
    current_time = current_time.astimezone(timezone.utc)
    retrieved_at = current_time.isoformat()
    if record is None:
        return {
            "status": "unavailable",
            "data_quality_status": "unknown",
            "freshness": "unknown",
            "report": None,
            "generated_at_utc": None,
            "captured_at_utc": None,
            "retrieved_at_utc": retrieved_at,
            "reason": "No unified intelligence report has been saved with an assistant response.",
        }

    report = record["report"]
    quality = report.get("data_quality")
    quality_value = quality.get("status") if isinstance(quality, dict) else None
    quality_status = (
        quality_value
        if isinstance(quality_value, str)
        and quality_value in {"complete", "partial", "unavailable"}
        else "unknown"
    )
    response_status = {
        "complete": "available",
        "partial": "partial",
        "unavailable": "unavailable",
    }.get(quality_status, "unknown")
    generated_at = _utc_timestamp(report.get("generated_at"))
    generated_time = _parse_aware_timestamp(generated_at)
    reason = None
    if generated_time is None:
        freshness = "unknown"
        reason = "The saved report has no valid timezone-aware generation timestamp."
    else:
        age = current_time - generated_time
        if age < timedelta(0):
            freshness = "unknown"
            reason = "The saved report generation timestamp is later than the current time."
        elif age > LATEST_REPORT_STALE_AFTER:
            freshness = "stale"
            reason = "The latest saved report is older than 24 hours; this endpoint did not refresh its sources."
        else:
            freshness = "fresh"
    if reason is None and response_status == "partial":
        reason = "The saved report contains partial source evidence."
    elif reason is None and response_status == "unavailable":
        reason = "The saved report records unavailable source evidence."
    elif reason is None and response_status == "unknown":
        reason = "The saved report does not include a recognized overall data-quality status."

    return {
        "status": response_status,
        "data_quality_status": quality_status,
        "freshness": freshness,
        "report": _public_report(report),
        "generated_at_utc": generated_at,
        "captured_at_utc": _utc_timestamp(record.get("captured_at_utc")),
        "retrieved_at_utc": retrieved_at,
        "reason": reason,
    }


def _availability(value: Any) -> str:
    if not isinstance(value, str):
        return "unknown"
    if value in {"available", "complete"}:
        return "available"
    if value == "partial":
        return "available"
    if value == "stale":
        return "stale"
    if value == "unavailable":
        return "unavailable"
    return "unknown"


def _unknown_source(source_id: str, reason: str) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "availability_status": "unknown",
        "status_observed_at_utc": None,
        "last_successful_retrieval_utc": None,
        "latest_observation_timestamp_utc": None,
        "latest_observation_period": None,
        "freshness": "unknown",
        "error": None,
        "reason": reason,
    }


def _macro_source_status(
    report: dict[str, Any] | None,
    *,
    source_id: str,
    source_name: str,
    provider_id: str,
    missing_reason: str,
) -> dict[str, Any]:
    if report is None:
        return _unknown_source(source_id, missing_reason)

    macro = report.get("macro_context")
    if not isinstance(macro, dict):
        return _unknown_source(source_id, "The saved report has no Macro Brain context.")
    data_quality = macro.get("data_quality")
    analysis_quality = (
        data_quality.get("analysis_data_quality")
        if isinstance(data_quality, dict)
        else None
    )
    provider_statuses = (
        analysis_quality.get("provider_status")
        if isinstance(analysis_quality, dict)
        else None
    )
    raw_status = (
        provider_statuses.get(provider_id)
        if isinstance(provider_statuses, dict)
        else None
    )
    if not isinstance(raw_status, str) or raw_status not in {
        "available",
        "stale",
        "unavailable",
    }:
        return _unknown_source(
            source_id,
            "The saved report does not contain a verified provider status.",
        )

    metric_records = macro.get("metric_observations")
    metric_records = metric_records if isinstance(metric_records, list) else []
    observations: list[dict[str, Any]] = []
    for metric in metric_records:
        if not isinstance(metric, dict) or metric.get("source") != source_name:
            continue
        entries = metric.get("observations")
        if isinstance(entries, list):
            observations.extend(item for item in entries if isinstance(item, dict))

    retrieved_times = [
        parsed
        for item in observations
        if (parsed := _parse_aware_timestamp(item.get("retrieved_at"))) is not None
    ]
    periods = [
        item["observation_period"]
        for item in observations
        if isinstance(item.get("observation_period"), str)
    ]
    latest_period = max(periods) if periods else None
    latest_period_observations = [
        item for item in observations
        if item.get("observation_period") == latest_period
    ]
    freshness_values = {
        item["freshness"]
        for item in latest_period_observations
        if isinstance(item.get("freshness"), str)
    }
    if raw_status == "unavailable":
        freshness = "unavailable"
    elif raw_status == "stale" or "stale" in freshness_values:
        freshness = "stale"
    elif "fresh" in freshness_values:
        freshness = "fresh"
    else:
        freshness = "unknown"

    successful_retrieval = (
        max(retrieved_times).isoformat()
        if retrieved_times and raw_status in {"available", "stale"}
        else None
    )
    return {
        "source_id": source_id,
        "availability_status": _availability(raw_status),
        "status_observed_at_utc": _utc_timestamp(
            macro.get("source_report_generated_at")
        ),
        "last_successful_retrieval_utc": successful_retrieval,
        "latest_observation_timestamp_utc": None,
        "latest_observation_period": latest_period,
        "freshness": freshness,
        "error": (
            "The latest saved report records a source refresh failure."
            if raw_status in {"stale", "unavailable"}
            else None
        ),
        "reason": (
            "Status reflects the last saved report; this endpoint does not contact the provider."
        ),
    }


def _calendar_source_status(report: dict[str, Any] | None) -> dict[str, Any]:
    if report is None:
        return _unknown_source(
            "economic_calendar",
            "No saved report is available; the calendar providers are not probed by this endpoint.",
        )
    calendar = report.get("upcoming_events")
    if not isinstance(calendar, dict):
        return _unknown_source(
            "economic_calendar",
            "The saved report has no calendar evidence.",
        )
    raw_status = calendar.get("status")
    fetched_at = _utc_timestamp(calendar.get("fetched_at_utc"))
    is_stale = calendar.get("is_stale") is True
    if not isinstance(raw_status, str) or raw_status not in {
        "available",
        "partial",
        "stale",
        "unavailable",
    }:
        return _unknown_source(
            "economic_calendar",
            "The saved report does not contain a recognized calendar status.",
        )
    freshness = (
        "stale"
        if is_stale or raw_status == "stale"
        else "fresh"
        if fetched_at is not None
        else "unknown"
    )
    return {
        "source_id": "economic_calendar",
        "availability_status": _availability(raw_status),
        "status_observed_at_utc": _utc_timestamp(report.get("generated_at")),
        "last_successful_retrieval_utc": fetched_at,
        "latest_observation_timestamp_utc": None,
        "latest_observation_period": None,
        "freshness": freshness,
        "error": (
            "The latest saved report records the calendar as unavailable or stale."
            if raw_status in {"unavailable", "stale"}
            else None
        ),
        "reason": "Status reflects the last saved report; this endpoint does not contact calendar providers.",
    }


def _gold_news_source_status(
    cache: dict[str, Any] | None,
    *,
    now: datetime,
    storage_available: bool,
    cache_invalid: bool,
) -> dict[str, Any]:
    if not storage_available:
        return _unknown_source(
            "gold_news",
            "The SQLite cache could not be read, so Gold News status is unknown.",
        )
    if cache_invalid:
        return _unknown_source(
            "gold_news",
            "The persisted Gold News cache has an invalid response shape.",
        )
    if cache is None:
        status = "unknown" if config.MARKETAUX_API_TOKEN else "not_configured"
        reason = (
            "The provider is configured but has no saved result; this endpoint does not contact it."
            if status == "unknown"
            else "No Marketaux token is configured."
        )
        return {
            **_unknown_source("gold_news", reason),
            "availability_status": status,
            "freshness": "unavailable",
        }
    items = cache.get("items")
    if not isinstance(items, list):
        return _unknown_source(
            "gold_news",
            "The persisted Gold News cache has an invalid response shape.",
        )

    cached_at = _parse_aware_timestamp(cache.get("cached_at_utc"))
    fetched_at = _utc_timestamp(cache.get("fetched_at_utc"))
    if cached_at is None or cached_at > now:
        freshness = "unknown"
    elif (now - cached_at).total_seconds() > config.MARKETAUX_CACHE_TTL_SECONDS:
        freshness = "stale"
    else:
        freshness = "fresh"

    published_times = [
        parsed
        for item in items
        if isinstance(item, dict)
        and (parsed := _parse_aware_timestamp(item.get("published_at_utc"))) is not None
    ]
    if not config.MARKETAUX_API_TOKEN:
        availability = "not_configured"
        reason = "No Marketaux token is configured; the persisted cache may still be available."
    elif freshness == "stale":
        availability = "stale"
        reason = "The persisted cache is older than its configured TTL; this endpoint did not refresh it."
    elif freshness == "fresh":
        availability = "available"
        reason = "Status is based on the persisted Marketaux cache; the provider was not contacted."
    else:
        availability = "unknown"
        reason = "The persisted cache has no valid timezone-aware retrieval timestamp."

    return {
        "source_id": "gold_news",
        "availability_status": availability,
        "status_observed_at_utc": cached_at.isoformat() if cached_at else None,
        "last_successful_retrieval_utc": fetched_at,
        "latest_observation_timestamp_utc": (
            max(published_times).isoformat() if published_times else None
        ),
        "latest_observation_period": None,
        "freshness": freshness,
        "error": None,
        "reason": reason,
    }


def build_market_snapshot() -> dict:
    candles = get_completed_m15_candles()
    structure = analyze_structure(candles)
    volume = analyze_tick_volume(candles)
    state = summarize_market(candles, structure, volume)
    snapshot = {
        "symbol": config.LEGACY_MARKET_SYMBOL,
        "timeframe": "M15",
        "candles_used": len(candles),
        "latest_completed_candle_utc": candles[-1]["time_utc"],
        "latest_candles": candles[-5:],
        "market_state": state,
    }
    storage.save_snapshot(snapshot)
    return snapshot


@app.get(
    "/api/intelligence/latest",
    response_model=LatestIntelligenceResponse,
)
def latest_intelligence() -> dict[str, Any]:
    """Return the most recent persisted report without collecting sources."""
    try:
        record = storage.get_latest_unified_evidence_report()
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Stored intelligence report is unavailable.",
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Stored intelligence report is malformed.",
        ) from exc
    return _latest_intelligence_payload(record)


@app.get("/api/system/status", response_model=SystemStatusResponse)
def system_status() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    now_utc = now.isoformat()
    storage_available = True
    storage_error: str | None = None
    report_record: dict[str, Any] | None = None
    cached_news: dict[str, Any] | None = None
    report_invalid = False
    news_cache_invalid = False

    try:
        storage.check_storage()
    except sqlite3.Error:
        storage_available = False
        storage_error = "SQLite read-only health check failed."

    if storage_available:
        try:
            report_record = storage.get_latest_unified_evidence_report()
        except sqlite3.Error:
            storage_available = False
            storage_error = "SQLite report lookup failed."
        except (json.JSONDecodeError, ValueError):
            report_invalid = True

    if storage_available:
        try:
            cached_news = storage.get_news_cache(MARKETAUX_CACHE_KEY)
        except sqlite3.Error:
            storage_available = False
            storage_error = "SQLite cache lookup failed."
        except (json.JSONDecodeError, ValueError, TypeError):
            news_cache_invalid = True

    report = report_record.get("report") if report_record else None
    if report_invalid:
        report = None
    mt5_status = {
        "source_id": "mt5",
        "availability_status": "unavailable",
        "status_observed_at_utc": now_utc,
        "last_successful_retrieval_utc": None,
        "latest_observation_timestamp_utc": None,
        "latest_observation_period": None,
        "freshness": "unknown",
        "error": "MT5 integration is disabled.",
        "reason": "Legacy MT5 code is retained but cannot connect to a terminal or retrieve new data.",
    }

    treasury_status = _macro_source_status(
        report,
        source_id="us_treasury",
        source_name="U.S. Treasury",
        provider_id="us_treasury",
        missing_reason=(
            "No saved report is available; Treasury is not contacted by this endpoint."
        ),
    )
    bls_status = _macro_source_status(
        report,
        source_id="bls",
        source_name="U.S. Bureau of Labor Statistics",
        provider_id="bls",
        missing_reason=(
            "No saved report is available; BLS is not contacted by this endpoint."
        ),
    )
    calendar_status = _calendar_source_status(report)

    if not storage_available:
        news_status = _unknown_source(
            "gold_news",
            "SQLite is unavailable, so the persisted Gold News cache cannot be checked.",
        )
    else:
        news_status = _gold_news_source_status(
            cached_news,
            now=now,
            storage_available=True,
            cache_invalid=news_cache_invalid,
        )

    if config.ENABLE_CLAUDE and config.CLAUDE_API_KEY:
        claude_status = {
            "source_id": "claude_api",
            "availability_status": "unknown",
            "status_observed_at_utc": now_utc,
            "last_successful_retrieval_utc": None,
            "latest_observation_timestamp_utc": None,
            "latest_observation_period": None,
            "freshness": "not_applicable",
            "error": None,
            "reason": "Claude is enabled and configured; this endpoint does not contact the API.",
        }
    else:
        claude_status = {
            "source_id": "claude_api",
            "availability_status": "not_configured",
            "status_observed_at_utc": now_utc,
            "last_successful_retrieval_utc": None,
            "latest_observation_timestamp_utc": None,
            "latest_observation_period": None,
            "freshness": "not_applicable",
            "error": None,
            "reason": "Claude is disabled or its API key is not configured.",
        }

    sqlite_status = {
        "source_id": "sqlite",
        "availability_status": "available" if storage_available else "unavailable",
        "status_observed_at_utc": now_utc,
        "last_successful_retrieval_utc": None,
        "latest_observation_timestamp_utc": None,
        "latest_observation_period": None,
        "freshness": "not_applicable",
        "error": storage_error,
        "reason": (
            "A read-only SELECT 1 succeeded; report payload integrity is not checked."
            if storage_available
            else "The database file could not be read."
        ),
    }

    report_captured_at = (
        _utc_timestamp(report_record.get("captured_at_utc"))
        if report_record
        else None
    )
    if report_invalid:
        report_captured_at = None
        report_reason = "The stored unified report is malformed; source status from it is unknown."
        treasury_status = _unknown_source("us_treasury", report_reason)
        bls_status = _unknown_source("bls", report_reason)
        calendar_status = _unknown_source("economic_calendar", report_reason)

    return {
        "checked_at_utc": now_utc,
        "latest_report_captured_at_utc": report_captured_at,
        "sources": {
            "mt5": mt5_status,
            "us_treasury": treasury_status,
            "bls": bls_status,
            "economic_calendar": calendar_status,
            "gold_news": news_status,
            "sqlite": sqlite_status,
            "claude_api": claude_status,
        },
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/status")
def service_status() -> dict:
    return {
        "claude": {
            "enabled": config.ENABLE_CLAUDE,
            "configured": bool(config.CLAUDE_API_KEY),
            "model": (
                config.CLAUDE_MODEL
                if config.ENABLE_CLAUDE and config.CLAUDE_API_KEY
                else None
            ),
        },
        "market_news": {
            "provider": "Marketaux",
            "configured": bool(config.MARKETAUX_API_TOKEN),
        },
        "telegram": {
            "enabled": config.TELEGRAM_ALERTS_ENABLED,
            "configured": bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID),
            "ready": bool(
                config.TELEGRAM_ALERTS_ENABLED
                and config.TELEGRAM_BOT_TOKEN
                and config.TELEGRAM_CHAT_ID
            ),
        },
    }


@app.get("/api/calendar")
def economic_calendar(
    limit: int = Query(default=60, ge=1, le=100),
    week: date | None = Query(default=None),
) -> dict[str, Any]:
    if week is not None and week.weekday() != 0:
        raise HTTPException(
            status_code=422,
            detail="The week parameter must be a Monday.",
        )
    try:
        return get_calendar_report(limit=limit, week=week)
    except CalendarServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/macro/snapshot")
@app.post("/api/macro/snapshot")
def macro_snapshot() -> dict[str, Any]:
    """Collect and persist macro context without connecting to MT5."""
    collected = collect_macro_source_data(refresh_tier_one_calendar=True)
    try:
        return build_persisted_macro_snapshot(collected)
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not persist the macro snapshot to local SQLite.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail="Macro source data could not be normalized for storage.",
        ) from exc


@app.get("/api/macro/latest")
def latest_macro_snapshot() -> dict[str, Any]:
    """Return the latest persisted macro context without refreshing providers."""
    try:
        return get_saved_macro_snapshot()
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not read the macro snapshot from local SQLite.",
        ) from exc


@app.post("/api/macro/ask")
def ask_macro_mentor(request: MacroMentorQuestion) -> dict[str, Any]:
    try:
        macro_context = get_saved_macro_snapshot()
        if not macro_context.get("captured_at_utc"):
            raise HTTPException(
                status_code=409,
                detail="No macro snapshot is saved yet. Refresh macro data first.",
            )
        conversation_id = str(request.conversation_id or uuid4())
        history = storage.get_macro_mentor_context(conversation_id)
        answer = answer_macro_question(
            request.question,
            macro_context,
            history,
        )
        storage.save_macro_mentor_turns(
            conversation_id,
            request.question,
            answer,
            macro_context,
        )
    except HTTPException:
        raise
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Macro mentor history or evidence is unavailable in local SQLite.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=503,
            detail="The saved macro snapshot or mentor history is malformed.",
        ) from exc
    except MentorConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except MentorProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "answer": answer,
        "conversation_id": conversation_id,
        "macro_context": macro_context,
    }


@app.get("/api/macro/conversations/{conversation_id}")
def read_macro_mentor_conversation(
    conversation_id: UUID,
    limit: int = Query(default=100, ge=1, le=storage.MAX_HISTORY_LIMIT),
) -> dict[str, Any]:
    identifier = str(conversation_id)
    try:
        messages = storage.get_macro_mentor_conversation(identifier, limit)
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Macro mentor conversation history is unavailable.",
        ) from exc
    return {"conversation_id": identifier, "messages": messages}


@app.get(
    "/api/macro/conversations/{conversation_id}/messages/{assistant_message_id}/context"
)
def read_macro_mentor_message_context(
    conversation_id: UUID,
    assistant_message_id: int = Path(ge=1),
) -> dict[str, Any]:
    try:
        context = storage.get_macro_mentor_message_context(
            str(conversation_id),
            assistant_message_id,
        )
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Saved macro mentor evidence is unavailable.",
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Saved macro mentor evidence is malformed.",
        ) from exc
    if context is None:
        raise HTTPException(
            status_code=404,
            detail="Macro mentor response not found in this conversation.",
        )
    return context


@app.get("/api/macro/sources")
def macro_source_snapshot() -> dict[str, Any]:
    """Fetch the added free macro feeds; this endpoint does not persist snapshots."""
    return collect_macro_source_data()


@app.post("/api/calendar/refresh")
def refresh_economic_calendar(
    limit: int = Query(default=60, ge=1, le=100),
) -> dict[str, Any]:
    try:
        return refresh_calendar_report(limit=limit)
    except CalendarServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/market/snapshot")
def market_snapshot() -> dict:
    try:
        return build_market_snapshot()
    except MT5ConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/history/snapshots")
def market_history(limit: int = Query(default=50, ge=1, le=storage.MAX_HISTORY_LIMIT)) -> dict:
    return {"items": storage.get_recent_snapshots(limit)}


@app.get(
    "/api/conversations",
    response_model=ConversationArchiveResponse,
)
def conversation_archive(
    limit: int = Query(default=20, ge=1, le=storage.MAX_CONVERSATION_ARCHIVE_LIMIT),
    offset: int = Query(default=0, ge=0, le=storage.MAX_CONVERSATION_ARCHIVE_OFFSET),
) -> dict[str, Any]:
    try:
        return storage.get_conversation_archive(limit, offset)
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Conversation archive is unavailable.",
        ) from exc


@app.get(
    "/api/conversations/{conversation_id}/messages",
    response_model=ConversationMessagesResponse,
)
def read_conversation_messages(
    conversation_id: UUID,
    limit: int = Query(default=50, ge=1, le=storage.MAX_HISTORY_LIMIT),
    before_message_id: int | None = Query(default=None, ge=1),
) -> dict[str, Any]:
    identifier = str(conversation_id)
    try:
        page = storage.get_conversation_message_page(
            identifier,
            limit,
            before_message_id,
        )
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Conversation messages are unavailable.",
        ) from exc
    if page is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return page


@app.get(
    "/api/conversations/{conversation_id}/messages/{assistant_message_id}/evidence",
    response_model=HistoricalMessageEvidenceResponse,
)
def read_assistant_message_evidence(
    conversation_id: UUID,
    assistant_message_id: int = Path(ge=1),
) -> dict[str, Any]:
    identifier = str(conversation_id)
    try:
        evidence = storage.get_assistant_message_evidence(
            identifier,
            assistant_message_id,
        )
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Historical evidence is unavailable.",
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Stored historical evidence is malformed.",
        ) from exc
    if evidence is None:
        raise HTTPException(
            status_code=404,
            detail="Assistant message not found in this conversation.",
        )
    if isinstance(evidence.get("report"), dict):
        evidence["report"] = _public_report(evidence["report"])
    return evidence


@app.get("/api/news/feed")
def market_news(limit: int = Query(default=3, ge=1, le=3)) -> dict:
    try:
        return market_news_service.feed(limit)
    except MarketNewsError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}")
def read_conversation(
    conversation_id: UUID,
    limit: int = Query(default=100, ge=1, le=storage.MAX_HISTORY_LIMIT),
) -> dict:
    identifier = str(conversation_id)
    return {
        "conversation_id": identifier,
        "messages": storage.get_conversation(identifier, limit),
    }


@app.get(
    "/api/conversations/{conversation_id}/evidence",
    response_model=ConversationEvidenceResponse,
)
def read_conversation_evidence(
    conversation_id: UUID,
    limit: int = Query(default=2, ge=1, le=storage.MAX_TOOL_EVIDENCE_REPORTS),
) -> dict[str, Any]:
    identifier = str(conversation_id)
    try:
        history = storage.get_recent_conversation_evidence(identifier, limit)
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Conversation evidence is unavailable.",
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Stored conversation evidence is malformed.",
        ) from exc
    history["reports"] = [
        {
            **item,
            "report": (
                _public_report(item["report"])
                if isinstance(item.get("report"), dict)
                else None
            ),
        }
        for item in history["reports"]
    ]
    return history


@app.post("/api/mentor/ask")
def ask_mentor(request: MentorQuestion) -> dict:
    try:
        snapshot = build_market_snapshot()
        intelligence_report = build_unified_evidence_report()
        conversation_id = str(request.conversation_id or uuid4())
        history = (
            storage.get_conversation_context(conversation_id)
            if request.conversation_id
            else [turn.model_dump() for turn in request.history]
        )
        answer = answer_question(
            request.question,
            snapshot,
            history,
            intelligence_report=intelligence_report,
            conversation_id=conversation_id,
        )
        storage.save_conversation_turns(
            conversation_id,
            request.question,
            answer,
            evidence_report=intelligence_report,
        )
    except MT5ConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except MentorConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except MentorProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "answer": answer,
        "market_snapshot": snapshot,
        "conversation_id": conversation_id,
    }


@app.post("/api/alerts/telegram")
def send_telegram_alert(request: TelegramAlert) -> dict[str, str]:
    try:
        send_alert(request.message)
    except TelegramAlertError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"status": "sent"}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
