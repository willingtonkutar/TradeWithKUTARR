from __future__ import annotations

import logging
from typing import Any

import requests

from backend import config
from backend.intelligence_engine import build_intelligence_report
from backend.macro_analysis import analyze_macro_data
from backend.macro_brain import build_macro_brain_report
from backend.macro_data import collect_macro_data
from backend.market_news import MarketNewsError, market_news_service
from backend.market_structure_brain import build_market_structure_report

logger = logging.getLogger(__name__)


def _calendar_report() -> dict[str, Any] | None:
    try:
        response = requests.get(
            config.NEWS_WITH_WILLY_CALENDAR_URL,
            timeout=config.NEWS_WITH_WILLY_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        report = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning(
            "NewsWithWilly calendar is unavailable (%s).",
            type(exc).__name__,
        )
        return None

    if (
        not isinstance(report, dict)
        or not isinstance(report.get("items"), list)
        or not isinstance(report.get("is_stale"), bool)
        or "fetched_at_utc" not in report
        or (
            report.get("fetched_at_utc") is not None
            and not isinstance(report.get("fetched_at_utc"), str)
        )
    ):
        logger.warning("NewsWithWilly calendar returned an invalid response shape.")
        return None
    return report


def _gold_news_report() -> dict[str, Any] | None:
    try:
        return market_news_service.feed()
    except MarketNewsError as exc:
        logger.warning("Gold News is unavailable: %s", exc)
        return None


def build_unified_evidence_report() -> dict[str, Any]:
    market_report = build_market_structure_report()
    collected_macro = collect_macro_data()
    macro_report = build_macro_brain_report(analyze_macro_data(collected_macro))
    return build_intelligence_report(
        market_report,
        macro_report,
        _calendar_report(),
        _gold_news_report(),
    )
