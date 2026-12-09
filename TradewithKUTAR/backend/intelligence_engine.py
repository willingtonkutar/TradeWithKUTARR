"""Deterministic evidence integration with 24-hour default context windows."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

DEFAULT_UPCOMING_EVENT_WINDOW = timedelta(hours=24)
DEFAULT_RECENT_NEWS_WINDOW = timedelta(hours=24)
DEFAULT_CROSS_SYSTEM_WINDOW = timedelta(hours=24)

_TIMEFRAMES = ("D1", "H4", "M15")
_MACRO_METRICS = (
    "nominal_10_year_treasury_yield",
    "real_10_year_treasury_yield",
    "cpi_all_items_seasonally_adjusted",
    "core_cpi_seasonally_adjusted",
    "total_nonfarm_payrolls_seasonally_adjusted",
    "unemployment_rate_seasonally_adjusted",
    "average_hourly_earnings_total_private_seasonally_adjusted",
)


def _validate_report(report: Any, name: str, required: tuple[str, ...]) -> None:
    if report is None:
        return
    if not isinstance(report, dict):
        raise ValueError(f"{name} input must be an object or None.")
    missing = [key for key in required if key not in report]
    if missing:
        raise ValueError(
            f"{name} input is missing required field(s): {', '.join(missing)}."
        )


def _parse_aware_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _original_timestamp(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    return value if isinstance(value, str) else None


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _window_hours(window: timedelta, name: str) -> float:
    if not isinstance(window, timedelta) or window.total_seconds() <= 0:
        raise ValueError(f"{name} must be a positive timedelta.")
    return window.total_seconds() / 3600


def _market_evidence(
    timeframe: str,
    timeframe_report: dict[str, Any],
    symbol: Any,
    now: datetime,
) -> dict[str, Any]:
    latest = timeframe_report.get("latest_completed_candle")
    latest = latest if isinstance(latest, dict) else {}
    timestamp = latest.get("time_utc")
    parsed_timestamp = _parse_aware_timestamp(timestamp)
    structure = timeframe_report.get("structure")
    structure = structure if isinstance(structure, dict) else {}
    behavior = timeframe_report.get("price_behavior")
    behavior = behavior if isinstance(behavior, dict) else {}
    volatility = behavior.get("volatility")
    volatility = volatility if isinstance(volatility, dict) else {}
    freshness = "unknown"
    timestamp_status = "valid" if parsed_timestamp is not None else "unavailable"
    if parsed_timestamp is not None and parsed_timestamp > now:
        freshness = "invalid_future_timestamp"
        timestamp_status = "invalid_future"

    quality = timeframe_report.get("data_quality")
    quality = quality if isinstance(quality, dict) else {}
    return {
        "system": "market_structure_brain",
        "evidence_type": "derived_market_observation",
        "source": "MT5",
        "identifier": symbol,
        "timeframe": timeframe,
        "timestamp": _original_timestamp(timestamp),
        "timestamp_status": timestamp_status,
        "observation_period": (
            parsed_timestamp.date().isoformat() if parsed_timestamp else None
        ),
        "age_seconds": (
            round((now - parsed_timestamp).total_seconds(), 3)
            if parsed_timestamp is not None
            else None
        ),
        "measurement": {
            "latest_close": latest.get("close"),
            "trend": structure.get("trend"),
            "structure_classification": structure.get("classification"),
            "phase": behavior.get("phase"),
            "volatility_classification": volatility.get("classification"),
            "volatility_expansion_ratio": volatility.get("expansion_ratio"),
        },
        "freshness": freshness,
        "quality_notes": list(quality.get("limitations") or []),
    }


def _market_context(
    report: dict[str, Any] | None,
    now: datetime,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    if report is None:
        return (
            {
                "status": "unavailable",
                "symbol": None,
                "source_report_generated_at": None,
                "timeframes": {},
                "multi_timeframe_comparison": None,
                "conditions": [],
            },
            [],
            ["Market Structure Brain report was not supplied."],
            [
                {
                    "system": "market_structure_brain",
                    "item": "market_structure",
                    "reason": "The full market-structure report is unavailable.",
                }
            ],
        )

    symbol = report.get("symbol")
    input_timeframes = report["timeframes"]
    timeframe_summaries: dict[str, Any] = {}
    conditions: list[dict[str, Any]] = []
    evidence_by_timeframe: dict[str, dict[str, Any]] = {}
    limitations = [
        str(item) for item in report.get("limitations", []) if isinstance(item, str)
    ]
    missing: list[dict[str, Any]] = []
    for timeframe in _TIMEFRAMES:
        timeframe_report = input_timeframes.get(timeframe)
        if not isinstance(timeframe_report, dict):
            missing.append(
                {
                    "system": "market_structure_brain",
                    "item": f"{timeframe}_timeframe",
                    "reason": "No timeframe report was supplied.",
                }
            )
            continue
        timeframe_status = timeframe_report.get("data_status", "unknown")
        if timeframe_status in {"unavailable", "insufficient", "unknown"}:
            missing.append(
                {
                    "system": "market_structure_brain",
                    "item": f"{timeframe}_timeframe",
                    "reason": f"Timeframe data status is {timeframe_status}.",
                }
            )
        evidence = _market_evidence(timeframe, timeframe_report, symbol, now)
        evidence_by_timeframe[timeframe] = evidence
        structure = timeframe_report.get("structure")
        structure = structure if isinstance(structure, dict) else {}
        behavior = timeframe_report.get("price_behavior")
        behavior = behavior if isinstance(behavior, dict) else {}
        volatility = behavior.get("volatility")
        volatility = volatility if isinstance(volatility, dict) else {}
        summary = {
            "data_status": timeframe_report.get("data_status", "unknown"),
            "latest_completed_candle": timeframe_report.get(
                "latest_completed_candle"
            ),
            "structure": structure,
            "price_behavior": behavior,
            "data_quality": timeframe_report.get("data_quality"),
            "evidence": evidence,
        }
        timeframe_summaries[timeframe] = summary
        trend = structure.get("trend")
        if trend in {"rising", "falling", "mixed"}:
            conditions.append(
                {
                    "kind": "market_structure",
                    "timeframe": timeframe,
                    "classification": trend,
                    "evidence": [evidence],
                }
            )
        phase = behavior.get("phase")
        if phase in {
            "overlapping_or_consolidating",
            "range_expansion",
            "directional_structure",
            "transition_or_uncertain",
        }:
            conditions.append(
                {
                    "kind": "price_phase",
                    "timeframe": timeframe,
                    "classification": phase,
                    "evidence": [evidence],
                }
            )
        volatility_class = volatility.get("classification")
        if volatility_class in {"expanding", "contracting", "stable"}:
            conditions.append(
                {
                    "kind": "volatility",
                    "timeframe": timeframe,
                    "classification": volatility_class,
                    "evidence": [evidence],
                }
            )
        if evidence["freshness"] == "invalid_future_timestamp":
            limitations.append(
                f"{timeframe} latest-candle timestamp is later than report generation time."
            )
        elif evidence["timestamp_status"] == "unavailable":
            limitations.append(
                f"{timeframe} has no usable timezone-aware latest-candle timestamp; freshness cannot be determined."
            )
            missing.append(
                {
                    "system": "market_structure_brain",
                    "item": f"{timeframe}_latest_candle_timestamp",
                    "reason": "A valid timezone-aware latest-candle timestamp was not supplied.",
                }
            )

    comparison = report.get("multi_timeframe_comparison")
    comparison = comparison if isinstance(comparison, dict) else None
    if comparison is None:
        missing.append(
            {
                "system": "market_structure_brain",
                "item": "multi_timeframe_comparison",
                "reason": "The report did not include a multi-timeframe comparison.",
            }
        )
    elif comparison.get("classification") == "insufficient_evidence":
        missing.append(
            {
                "system": "market_structure_brain",
                "item": "multi_timeframe_comparison",
                "reason": "The supplied multi-timeframe comparison reports insufficient evidence.",
            }
        )
    quality = report.get("data_quality")
    quality = quality if isinstance(quality, dict) else {}
    status = quality.get("status", "unknown")
    if not timeframe_summaries:
        status = "unavailable"
    elif status != "complete" or missing:
        status = "partial"

    return (
        {
            "status": status,
            "symbol": symbol,
            "source_report_generated_at": report.get("generated_at"),
            "timeframes": timeframe_summaries,
            "multi_timeframe_comparison": comparison,
            "conditions": conditions,
        },
        list(evidence_by_timeframe.values()),
        limitations,
        missing,
    )


def _macro_context(
    report: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    if report is None:
        return (
            {
                "status": "unavailable",
                "source_report_generated_at": None,
                "interest_rate_environment": None,
                "inflation_environment": None,
                "employment_environment": None,
                "metric_observations": [],
                "data_quality": None,
            },
            [],
            ["Macro Brain report was not supplied."],
            [
                {
                    "system": "macro_brain",
                    "item": "macro_measurements",
                    "reason": "The full Macro Brain report is unavailable.",
                }
            ],
        )

    quality = report.get("data_quality")
    quality = quality if isinstance(quality, dict) else {}
    metric_evidence = report["supporting_evidence"]
    by_metric = {
        item.get("metric"): item
        for item in metric_evidence
        if isinstance(item, dict) and isinstance(item.get("metric"), str)
    }
    missing: list[dict[str, Any]] = []
    stale_metrics: list[str] = []
    for metric in _MACRO_METRICS:
        item = by_metric.get(metric)
        if item is None or item.get("status") in {"unavailable", None}:
            missing.append(
                {
                    "system": "macro_brain",
                    "item": metric,
                    "reason": "No usable Macro Brain evidence record was supplied.",
                }
            )
        elif item.get("status") == "stale" or item.get("freshness") == "stale":
            stale_metrics.append(metric)
    status = quality.get("status", "unknown")
    if status == "complete" and (missing or stale_metrics):
        status = "partial"
    limitations = [
        str(item)
        for item in report.get("limitations", [])
        if isinstance(item, str)
    ]
    overall = report.get("overall_assessment")
    if isinstance(overall, dict):
        limitations.extend(
            str(item)
            for item in overall.get("limitations", [])
            if isinstance(item, str)
        )
    return (
        {
            "status": status,
            "source_report_generated_at": report.get("generated_at"),
            "interest_rate_environment": report.get("interest_rate_environment"),
            "inflation_environment": report.get("inflation_environment"),
            "employment_environment": report.get("employment_environment"),
            "metric_observations": metric_evidence,
            "data_quality": quality,
            "stale_metrics": stale_metrics,
        },
        metric_evidence,
        limitations,
        missing,
    )


def _calendar_context(
    report: dict[str, Any] | None,
    now: datetime,
    upcoming_window: timedelta,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    if report is None:
        return (
            {
                "status": "unavailable",
                "source": None,
                "fetched_at_utc": None,
                "fetched_age_seconds": None,
                "is_stale": None,
                "week_start": None,
                "current_week": None,
                "available_weeks": [],
                "warning": None,
                "last_error": None,
                "upcoming_events": [],
            },
            [],
            ["NewsWithWilly calendar report was not supplied."],
            [
                {
                    "system": "newswithwilly_calendar",
                    "item": "calendar_events",
                    "reason": "No calendar report was supplied.",
                }
            ],
        )

    source_stale = report.get("is_stale") is True
    fetched_at = report.get("fetched_at_utc")
    fetched = _parse_aware_timestamp(fetched_at)
    limitations: list[str] = []
    missing: list[dict[str, Any]] = []
    if source_stale:
        limitations.append("NewsWithWilly calendar snapshot is marked stale.")
    if fetched is None:
        limitations.append(
            "NewsWithWilly calendar has no usable timezone-aware fetched_at_utc timestamp."
        )
        missing.append(
            {
                "system": "newswithwilly_calendar",
                "item": "fetched_at_utc",
                "reason": "Calendar snapshot retrieval time is unavailable.",
            }
        )
    elif fetched > now:
        limitations.append(
            "NewsWithWilly calendar fetched_at_utc timestamp is later than report generation time."
        )

    upcoming: list[dict[str, Any]] = []
    event_evidence: list[dict[str, Any]] = []
    end = now + upcoming_window
    for index, event in enumerate(report["items"]):
        if not isinstance(event, dict):
            missing.append(
                {
                    "system": "newswithwilly_calendar",
                    "item": f"event_{index}",
                    "reason": "Calendar item is not an object.",
                }
            )
            continue
        name = event.get("name")
        currency = event.get("currency")
        impact = event.get("impact_level")
        if not isinstance(name, str) or not name.strip():
            missing.append(
                {
                    "system": "newswithwilly_calendar",
                    "item": f"event_{index}",
                    "reason": "Calendar item has no event name.",
                }
            )
            continue
        if not isinstance(currency, str) or not isinstance(impact, str):
            missing.append(
                {
                    "system": "newswithwilly_calendar",
                    "item": f"event_{index}",
                    "reason": "Calendar item is missing currency or impact_level.",
                }
            )
            continue
        if not isinstance(event.get("id"), str) or not event.get("id"):
            missing.append(
                {
                    "system": "newswithwilly_calendar",
                    "item": name,
                    "reason": "Calendar event has no stable identifier.",
                }
            )
        if currency.upper() != "USD" or impact.casefold() not in {"high", "medium"}:
            continue
        original_time = event.get("timestamp_utc")
        event_time = _parse_aware_timestamp(original_time)
        evidence = {
            "system": "newswithwilly_calendar",
            "evidence_type": "scheduled_economic_event",
            "source": event.get("source") or report.get("source"),
            "identifier": event.get("id"),
            "timestamp": _original_timestamp(original_time),
            "measurement": {
                "name": name,
                "currency": currency,
                "impact_level": impact,
                "actual": event.get("actual"),
                "forecast": event.get("forecast"),
                "previous": event.get("previous"),
                "url": event.get("url"),
            },
            "freshness": "stale" if source_stale else "fresh",
            "quality_notes": [
                note
                for note in (report.get("warning"), report.get("last_error"))
                if isinstance(note, str) and note
            ],
        }
        event_evidence.append(evidence)
        if event.get("actual") not in (None, ""):
            missing.append(
                {
                    "system": "newswithwilly_calendar",
                    "item": event.get("id") or name,
                    "reason": "The calendar provides no verified actual-publication timestamp; only the scheduled timestamp is available.",
                }
            )
        if event_time is None:
            missing.append(
                {
                    "system": "newswithwilly_calendar",
                    "item": event.get("id") or name,
                    "reason": "Event has no valid timezone-aware timestamp_utc.",
                }
            )
            continue
        if now <= event_time <= end:
            upcoming.append(
                {
                    **evidence["measurement"],
                    "identifier": evidence["identifier"],
                    "source": evidence["source"],
                    "timestamp": evidence["timestamp"],
                    "time_until_seconds": round((event_time - now).total_seconds(), 3),
                    "time_until_hours": round(
                        (event_time - now).total_seconds() / 3600, 3
                    ),
                    "freshness": evidence["freshness"],
                    "quality_notes": evidence["quality_notes"],
                    "evidence": evidence,
                }
            )
    upcoming.sort(
        key=lambda item: (
            item["time_until_seconds"],
            str(item.get("identifier") or ""),
        )
    )
    status = "stale" if source_stale else "partial" if missing else "available"
    return (
        {
            "status": status,
            "source": report.get("source"),
            "fetched_at_utc": fetched_at,
            "fetched_age_seconds": (
                round((now - fetched).total_seconds(), 3) if fetched else None
            ),
            "is_stale": source_stale,
            "week_start": report.get("week_start"),
            "current_week": report.get("current_week"),
            "available_weeks": report.get("available_weeks", []),
            "warning": report.get("warning"),
            "last_error": report.get("last_error"),
            "upcoming_events": upcoming,
        },
        event_evidence,
        limitations,
        missing,
    )


def _entity_relevance(entities: list[Any] | None) -> dict[str, Any]:
    if not entities:
        return {
            "gold": "unknown",
            "usd": "unknown",
            "matched_entities": [],
        }
    gold_matches: list[dict[str, Any]] = []
    usd_matches: list[dict[str, Any]] = []
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        name = entity.get("name")
        symbol = entity.get("symbol")
        name_text = name.casefold() if isinstance(name, str) else ""
        symbol_text = symbol.casefold() if isinstance(symbol, str) else ""
        if symbol_text in {"xau", "xauusd", "gold"} or "gold" in name_text:
            gold_matches.append(entity)
        if symbol_text == "usd" or "us dollar" in name_text or name_text == "dollar":
            usd_matches.append(entity)
    return {
        "gold": "matched" if gold_matches else "not_matched",
        "usd": "matched" if usd_matches else "not_matched",
        "matched_entities": gold_matches + usd_matches,
    }


def _news_context(
    report: dict[str, Any] | None,
    now: datetime,
    recent_window: timedelta,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    if report is None:
        return (
            {
                "status": "unavailable",
                "source": None,
                "fetched_at_utc": None,
                "fetched_age_seconds": None,
                "is_stale": None,
                "articles": [],
            },
            [],
            ["Gold News report was not supplied."],
            [
                {
                    "system": "gold_news",
                    "item": "news_articles",
                    "reason": "No Gold News report was supplied.",
                }
            ],
        )

    feed_stale = report.get("is_stale") is True
    fetched_at = report.get("fetched_at_utc")
    fetched = _parse_aware_timestamp(fetched_at)
    limitations: list[str] = []
    missing: list[dict[str, Any]] = []
    if feed_stale:
        limitations.append("Gold News feed is marked stale.")
    if fetched is None:
        limitations.append(
            "Gold News feed has no usable timezone-aware fetched_at_utc timestamp."
        )
        missing.append(
            {
                "system": "gold_news",
                "item": "fetched_at_utc",
                "reason": "Gold News feed retrieval time is unavailable.",
            }
        )
    elif fetched > now:
        limitations.append(
            "Gold News fetched_at_utc timestamp is later than report generation time."
        )
    articles: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    duplicates_removed = 0
    for index, article in enumerate(report["items"]):
        if not isinstance(article, dict):
            missing.append(
                {
                    "system": "gold_news",
                    "item": f"article_{index}",
                    "reason": "News item is not an object.",
                }
            )
            continue
        title = article.get("title")
        if not isinstance(title, str) or not title.strip():
            missing.append(
                {
                    "system": "gold_news",
                    "item": f"article_{index}",
                    "reason": "News item has no usable title.",
                }
            )
            continue
        identifier = article.get("id")
        if isinstance(identifier, str) and identifier:
            if identifier in seen_ids:
                duplicates_removed += 1
                continue
            seen_ids.add(identifier)
        else:
            missing.append(
                {
                    "system": "gold_news",
                    "item": title,
                    "reason": "News item has no reliable identifier; duplicate detection is unavailable.",
                }
            )
        if not isinstance(article.get("source"), str) or not article.get("source"):
            missing.append(
                {
                    "system": "gold_news",
                    "item": identifier or title,
                    "reason": "News article source name is unavailable.",
                }
            )
        original_published = article.get("published_at_utc")
        published_at = _parse_aware_timestamp(original_published)
        if published_at is None:
            freshness = "unknown"
            missing.append(
                {
                    "system": "gold_news",
                    "item": identifier or title,
                    "reason": "Publication timestamp is missing or lacks timezone information.",
                }
            )
        elif feed_stale or now - published_at > recent_window:
            freshness = "stale"
        elif published_at > now:
            freshness = "unknown"
            missing.append(
                {
                    "system": "gold_news",
                    "item": identifier or title,
                    "reason": "Publication timestamp is later than report generation time.",
                }
            )
        else:
            freshness = "recent"
        entities_value = article.get("entities")
        entities = entities_value if isinstance(entities_value, list) else None
        if entities is None:
            missing.append(
                {
                    "system": "gold_news",
                    "item": identifier or title,
                    "reason": "Gold/USD entity annotations are unavailable or invalid.",
                }
            )
        entity_list = entities or []
        relevance = _entity_relevance(entities)
        output = {
            "id": identifier,
            "title": title,
            "description": article.get("description"),
            "url": article.get("url"),
            "source": article.get("source"),
            "published_at_utc": _original_timestamp(original_published),
            "freshness": freshness,
            "source_stale": feed_stale,
            "age_seconds": (
                round((now - published_at).total_seconds(), 3)
                if published_at is not None
                else None
            ),
            "entity_relevance": relevance,
            "entities": entity_list,
            "evidence": {
                "system": "gold_news",
                "evidence_type": "published_news",
                "source": article.get("source") or report.get("source"),
                "identifier": identifier,
                "timestamp": _original_timestamp(original_published),
                "measurement": {
                    "headline": title,
                    "entities": entity_list,
                    "description": article.get("description"),
                },
                "freshness": freshness,
                "quality_notes": (
                    [report["stale_reason"]]
                    if isinstance(report.get("stale_reason"), str)
                    else []
                ),
            },
        }
        articles.append(output)
    status = "stale" if feed_stale else "available"
    if not feed_stale and (
        missing or any(article["freshness"] == "stale" for article in articles)
    ):
        status = "partial"
    return (
        {
            "status": status,
            "source": report.get("source"),
            "fetched_at_utc": fetched_at,
            "fetched_age_seconds": (
                round((now - fetched).total_seconds(), 3) if fetched else None
            ),
            "is_stale": feed_stale,
            "articles": articles,
            "duplicates_removed": duplicates_removed,
        },
        [article["evidence"] for article in articles],
        limitations,
        missing,
    )


def _macro_metric_map(macro_evidence: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        item["metric"]: item
        for item in macro_evidence
        if isinstance(item, dict) and isinstance(item.get("metric"), str)
    }


def _macro_yield_change(
    metric_record: dict[str, Any],
) -> tuple[str | None, dict[str, Any] | None]:
    changes = metric_record.get("calculated_changes")
    if not isinstance(changes, dict):
        return None, None
    change = changes.get("previous_observation")
    if not isinstance(change, dict) or change.get("status") != "available":
        return None, None
    direction = change.get("direction")
    if direction not in {"rising", "falling", "unchanged"}:
        return None, None
    return direction, change


def _relationship(
    relationship: str,
    classification: str,
    description: str,
    evidence: list[dict[str, Any]],
    *,
    timestamps: list[str] | None = None,
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "relationship": relationship,
        "classification": classification,
        "evidence_type": "derived_observation",
        "description": description,
        "supporting_evidence": evidence,
        "relevant_timestamps": timestamps or [],
        "limitations": limitations or [],
    }


def _build_relationships(
    market_context: dict[str, Any],
    market_evidence: list[dict[str, Any]],
    macro_context: dict[str, Any],
    macro_evidence: list[dict[str, Any]],
    calendar_report: dict[str, Any] | None,
    calendar_context: dict[str, Any],
    event_evidence: list[dict[str, Any]],
    upcoming_window: timedelta,
    cross_window: timedelta,
    now: datetime,
    missing_evidence: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    relationships: list[dict[str, Any]] = []
    phases = {
        timeframe: summary.get("price_behavior", {}).get("phase")
        for timeframe, summary in market_context["timeframes"].items()
    }
    upcoming_events = calendar_context["upcoming_events"]
    max_upcoming_seconds = upcoming_window.total_seconds()

    for event in upcoming_events:
        if (
            event["impact_level"].casefold() != "high"
            or "cpi" not in event["name"].casefold()
            or event["freshness"] == "stale"
        ):
            continue
        event_time = _parse_aware_timestamp(event["timestamp"])
        if event_time is None:
            continue
        for timeframe, phase in phases.items():
            if phase != "overlapping_or_consolidating":
                continue
            evidence = next(
                (item for item in market_evidence if item["timeframe"] == timeframe),
                None,
            )
            market_time = (
                _parse_aware_timestamp(evidence["timestamp"])
                if evidence is not None
                else None
            )
            if market_time is None or market_time > event_time:
                continue
            if event["time_until_seconds"] > max_upcoming_seconds:
                continue
            relationships.append(
                _relationship(
                    "consolidation_ahead_of_scheduled_cpi",
                    "temporal_proximity",
                    (
                        f"{timeframe} is classified as overlapping or consolidating "
                        "ahead of a scheduled high-impact CPI event; this describes "
                        "timing, not causation."
                    ),
                    [evidence, event["evidence"]],
                    timestamps=[evidence["timestamp"], event["timestamp"]],
                    limitations=[
                        "Temporal proximity does not establish that CPI expectations caused the market phase."
                    ],
                )
            )

    # A release is treated as completed only when the calendar has an actual value.
    if calendar_report is not None and calendar_context["status"] != "stale":
        recent_releases = []
        for evidence in event_evidence:
            measurement = evidence["measurement"]
            if (
                measurement.get("actual") in (None, "")
                or evidence["freshness"] == "stale"
            ):
                continue
            timestamp = _parse_aware_timestamp(evidence.get("timestamp"))
            if timestamp is None or timestamp > now:
                continue
            if now - timestamp <= cross_window:
                recent_releases.append((evidence, timestamp))
        for event_ref, scheduled_time in recent_releases:
            for market_ref in market_evidence:
                if (
                    market_ref["measurement"]["volatility_classification"]
                    != "expanding"
                ):
                    continue
                market_time = _parse_aware_timestamp(market_ref["timestamp"])
                if (
                    market_time is None
                    or abs((market_time - scheduled_time).total_seconds())
                    > cross_window.total_seconds()
                ):
                    continue
                relationships.append(
                    _relationship(
                        "volatility_expansion_near_scheduled_event_with_actual",
                        "temporal_proximity",
                        (
                            f"{market_ref['timeframe']} volatility was classified as expanding "
                            f"near the scheduled time of the calendar event "
                            f"{event_ref['measurement'].get('name')!r}; "
                            "no causal relationship is implied."
                        ),
                        [event_ref, market_ref],
                        timestamps=[
                            event_ref["timestamp"],
                            market_ref["timestamp"],
                        ],
                        limitations=[
                            "The calendar record has no verified actual-publication timestamp; proximity uses its scheduled timestamp only."
                        ],
                    )
                )

    macro_metrics = _macro_metric_map(macro_evidence)
    for metric in ("nominal_10_year_treasury_yield", "real_10_year_treasury_yield"):
        metric_record = macro_metrics.get(metric)
        if metric_record is None or metric_record.get("status") != "available":
            continue
        yield_direction, yield_change = _macro_yield_change(metric_record)
        if yield_change is None:
            continue
        yield_to = yield_change.get("to_observation")
        if not isinstance(yield_to, dict):
            continue
        yield_period = yield_to.get("observation_period")
        if not isinstance(yield_period, str) or len(yield_period) != 10:
            continue
        for market_ref in market_evidence:
            market_trend = market_ref["measurement"]["trend"]
            if market_trend not in {"rising", "falling"}:
                continue
            if market_ref.get("observation_period") != yield_period:
                continue
            macro_ref = {
                "system": "macro_brain",
                "evidence_type": "verified_macro_measurement",
                "source": metric_record.get("source"),
                "identifier": metric_record.get("series_id"),
                "timestamp": yield_to.get("observation_period"),
                "measurement": {
                    "metric": metric,
                    "value": yield_to.get("value"),
                    "unit": yield_to.get("unit"),
                    "direction": yield_direction,
                    "change": yield_change.get("absolute_change"),
                    "change_unit": yield_change.get("absolute_change_unit"),
                },
                "freshness": yield_to.get("freshness", metric_record.get("freshness")),
                "quality_notes": yield_to.get("quality_notes", []),
            }
            same_direction = market_trend == yield_direction
            relationships.append(
                _relationship(
                    "market_structure_and_treasury_yield_directions",
                    "same_observed_direction"
                    if same_direction
                    else "different_observed_directions",
                    (
                        f"{market_ref['timeframe']} structure is {market_trend} while "
                        f"{metric} is {yield_direction}; this is a descriptive sign "
                        "comparison and does not imply a causal or expected gold response."
                    ),
                    [market_ref, macro_ref],
                    timestamps=[market_ref["timestamp"]],
                    limitations=[
                        "Treasury supplies an observation date, not an intraday timestamp; only matching UTC calendar dates are compared. Market structure direction and yield direction are distinct measurements with no causal mapping."
                    ],
                )
            )

    for event in upcoming_events:
        if event["impact_level"].casefold() != "high":
            continue
        insufficient_systems = [
            system
            for system, status in (
                ("market_structure_brain", market_context["status"]),
                ("macro_brain", macro_context["status"]),
                ("newswithwilly_calendar", calendar_context["status"]),
            )
            if status in {"unavailable", "unknown", "partial", "stale"}
        ]
        if not insufficient_systems:
            continue
        missing_refs = [
            item
            for item in missing_evidence
            if item["system"] in insufficient_systems
        ]
        relationships.append(
            _relationship(
                "high_impact_event_with_incomplete_context",
                "insufficient_evidence",
                (
                    f"A high-impact {event['currency']} event is upcoming, while "
                    f"context from {', '.join(insufficient_systems)} is incomplete."
                ),
                [event["evidence"]],
                timestamps=[event["timestamp"]],
                limitations=[
                    f"Insufficient evidence from {system}."
                    for system in insufficient_systems
                ]
                + [item["reason"] for item in missing_refs],
            )
        )

    return relationships


def _aggregate_system_relationships(
    market_report: dict[str, Any] | None,
    macro_report: dict[str, Any] | None,
    relationships: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    agreements: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    if market_report is not None:
        comparison = market_report.get("multi_timeframe_comparison")
        if isinstance(comparison, dict):
            classification = comparison.get("classification")
            item = {
                "system": "market_structure_brain",
                "classification": classification,
                "description": comparison.get("summary"),
                "evidence": comparison.get("evidence", []),
            }
            if classification == "aligned":
                agreements.append(item)
            elif classification == "conflicting":
                conflicts.append(item)
    if macro_report is not None:
        overall = macro_report.get("overall_assessment")
        if isinstance(overall, dict):
            for record in overall.get("areas_of_agreement", []):
                if isinstance(record, dict):
                    agreements.append(
                        {"system": "macro_brain", **record}
                    )
            for record in overall.get("areas_of_conflict", []):
                if isinstance(record, dict):
                    conflicts.append(
                        {"system": "macro_brain", **record}
                    )
    for relationship in relationships:
        if relationship["classification"] == "same_observed_direction":
            agreements.append(relationship)
        elif relationship["classification"] == "different_observed_directions":
            conflicts.append(relationship)
    return agreements, conflicts


def build_intelligence_report(
    market_structure_report: dict[str, Any] | None,
    macro_brain_report: dict[str, Any] | None,
    calendar_report: dict[str, Any] | None,
    gold_news_report: dict[str, Any] | None,
    *,
    now: datetime | None = None,
    upcoming_event_window: timedelta = DEFAULT_UPCOMING_EVENT_WINDOW,
    recent_news_window: timedelta = DEFAULT_RECENT_NEWS_WINDOW,
    cross_system_window: timedelta = DEFAULT_CROSS_SYSTEM_WINDOW,
) -> dict[str, Any]:
    _validate_report(
        market_structure_report,
        "Market Structure Brain",
        ("timeframes", "data_quality", "multi_timeframe_comparison"),
    )
    _validate_report(
        macro_brain_report,
        "Macro Brain",
        (
            "interest_rate_environment",
            "inflation_environment",
            "employment_environment",
            "supporting_evidence",
            "data_quality",
        ),
    )
    _validate_report(
        calendar_report,
        "NewsWithWilly calendar",
        ("items", "is_stale", "fetched_at_utc"),
    )
    _validate_report(
        gold_news_report,
        "Gold News",
        ("items", "is_stale", "fetched_at_utc"),
    )
    if market_structure_report is not None and not isinstance(
        market_structure_report["timeframes"], dict
    ):
        raise ValueError("Market Structure Brain timeframes must be an object.")
    if market_structure_report is not None and not isinstance(
        market_structure_report["data_quality"], dict
    ):
        raise ValueError("Market Structure Brain data_quality must be an object.")
    if macro_brain_report is not None and not isinstance(
        macro_brain_report["supporting_evidence"], list
    ):
        raise ValueError("Macro Brain supporting_evidence must be a list.")
    if macro_brain_report is not None and not isinstance(
        macro_brain_report["data_quality"], dict
    ):
        raise ValueError("Macro Brain data_quality must be an object.")
    if macro_brain_report is not None:
        for section in (
            "interest_rate_environment",
            "inflation_environment",
            "employment_environment",
        ):
            if not isinstance(macro_brain_report[section], dict):
                raise ValueError(f"Macro Brain {section} must be an object.")
    for name, report in (
        ("NewsWithWilly calendar", calendar_report),
        ("Gold News", gold_news_report),
    ):
        if report is not None:
            if not isinstance(report["items"], list):
                raise ValueError(f"{name} items must be a list.")
            if not isinstance(report["is_stale"], bool):
                raise ValueError(f"{name} is_stale must be a boolean.")

    current_time = now or datetime.now(timezone.utc)
    if (
        not isinstance(current_time, datetime)
        or current_time.tzinfo is None
        or current_time.utcoffset() is None
    ):
        raise ValueError("now must be a timezone-aware datetime.")
    current_time = current_time.astimezone(timezone.utc)
    _window_hours(upcoming_event_window, "upcoming_event_window")
    _window_hours(recent_news_window, "recent_news_window")
    _window_hours(cross_system_window, "cross_system_window")

    market, market_evidence, market_limits, market_missing = _market_context(
        market_structure_report, current_time
    )
    macro, macro_evidence, macro_limits, macro_missing = _macro_context(
        macro_brain_report
    )
    calendar, event_evidence, calendar_limits, calendar_missing = _calendar_context(
        calendar_report, current_time, upcoming_event_window
    )
    news, _, news_limits, news_missing = _news_context(
        gold_news_report, current_time, recent_news_window
    )
    missing_evidence = (
        market_missing + macro_missing + calendar_missing + news_missing
    )
    limitations = list(
        dict.fromkeys(
            market_limits
            + macro_limits
            + calendar_limits
            + news_limits
            + [
                "Gold News exposes entity sentiment scores but no explicit geopolitical topic classification; geopolitical claims are not inferred."
            ]
        )
    )
    relationships = _build_relationships(
        market,
        market_evidence,
        macro,
        macro_evidence,
        calendar_report,
        calendar,
        event_evidence,
        upcoming_event_window,
        cross_system_window,
        current_time,
        missing_evidence,
    )
    agreements, conflicts = _aggregate_system_relationships(
        market_structure_report,
        macro_brain_report,
        relationships,
    )

    system_statuses = {
        "market_structure_brain": market["status"],
        "macro_brain": macro["status"],
        "newswithwilly_calendar": calendar["status"],
        "gold_news": news["status"],
    }
    unavailable_count = sum(
        status == "unavailable" for status in system_statuses.values()
    )
    partial_count = sum(
        status in {"partial", "stale", "unknown"}
        for status in system_statuses.values()
    )
    if unavailable_count == len(system_statuses):
        overall_status = "unavailable"
    elif unavailable_count or partial_count:
        overall_status = "partial"
    else:
        overall_status = "complete"

    return {
        "generated_at": _iso_utc(current_time),
        "market_context": market,
        "macro_context": macro,
        "upcoming_events": calendar,
        "recent_news": news,
        "cross_system_relationships": relationships,
        "evidence_agreements": agreements,
        "evidence_conflicts": conflicts,
        "missing_evidence": missing_evidence,
        "data_quality": {
            "status": overall_status,
            "systems": system_statuses,
            "market_data_freshness": "unknown"
            if market_evidence
            else "unavailable",
        },
        "limitations": limitations,
    }
