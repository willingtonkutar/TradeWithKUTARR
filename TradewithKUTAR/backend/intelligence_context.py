from __future__ import annotations

import logging
from typing import Any

from backend.calendar_service import CalendarServiceError, get_calendar_report
from backend.intelligence_engine import build_intelligence_report
from backend.macro_analysis import analyze_macro_data
from backend.macro_brain import build_macro_brain_report
from backend.macro_data import collect_macro_data
from backend.market_news import MarketNewsError, market_news_service
from backend.market_structure_brain import build_market_structure_report

logger = logging.getLogger(__name__)


def _calendar_report() -> dict[str, Any] | None:
    try:
        return get_calendar_report()
    except CalendarServiceError as exc:
        logger.warning(
            "Economic calendar is unavailable (%s).",
            type(exc).__name__,
        )
        return None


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
