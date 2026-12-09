"""Application entrypoint and orchestration boundary."""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from .calendar_sources import CalendarSourceManager, FairEconomyJsonCalendarSource
from .config import Settings
from .errors import NewsWithWillyError
from .logging_config import configure_logging
from .store import NewsStore

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="newswithwilly", description="Standalone economic calendar")
    parser.add_argument("command", choices=("run", "serve", "test", "status", "scrape"))
    parser.add_argument("--config", type=Path, help="Custom .env configuration file")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"), default=None)
    return parser


def load_settings(args: argparse.Namespace) -> Settings:
    settings = Settings.from_environment(env_file=args.config or ".env")
    return replace(settings, log_level=args.log_level or settings.log_level)


def command_run(args: argparse.Namespace, settings: Settings) -> int:
    return command_serve(args, settings)


def build_calendar_sources(settings: Settings) -> CalendarSourceManager:
    return CalendarSourceManager(
        [
            FairEconomyJsonCalendarSource(
                timeout_seconds=settings.request_timeout_seconds,
            ),
        ],
        timezone_name=settings.timezone_name,
    )


def command_serve(_args: argparse.Namespace, settings: Settings) -> int:
    import uvicorn

    from .dashboard import create_dashboard_app

    uvicorn.run(
        create_dashboard_app(lambda: build_calendar_sources(settings)),
        host="127.0.0.1",
        port=8100,
        log_level=settings.log_level.lower(),
    )
    return 0


def command_status(_settings: Settings) -> int:
    state = NewsStore().calendar_refresh_state()
    status = "GREEN" if state["fetched_at_utc"] and not state["last_error"] else "YELLOW"
    print(f"STATUS: {status}")
    if state["fetched_at_utc"]:
        print(f"Calendar snapshot: {state['provider'] or 'unknown'} at {state['fetched_at_utc']}")
    else:
        print("Calendar snapshot: not fetched")
    if state["last_error"]:
        print(f"Refresh status: {state['last_error']}")
    return 0


def command_scrape(_args: argparse.Namespace, settings: Settings) -> int:
    result = build_calendar_sources(settings).fetch_week()
    print(f"Found {len(result.events)} medium/high-impact USD events from {result.source}")
    if result.warning:
        print(f"Fallback note: {result.warning}")
    for event in result.events:
        print(f"{event.timestamp.isoformat()} {event.name} ({event.impact_level})")
    return 0


def command_test() -> int:
    import pytest

    return pytest.main(["-q"])


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint with user-safe handling for expected failures."""
    args = build_parser().parse_args(argv)
    if args.command == "test":
        return command_test()
    try:
        settings = load_settings(args)
        configure_logging(settings.log_level, settings.log_file)
        if args.command in {"run", "serve"}:
            return command_serve(args, settings)
        if args.command == "status":
            return command_status(settings)
        if args.command == "scrape":
            return command_scrape(args, settings)
        raise RuntimeError(f"Unsupported command: {args.command}")
    except NewsWithWillyError as exc:
        logger.error("Application error: %s", exc)
        return 2
    except Exception:
        logger.exception("Unexpected application failure")
        return 1
if __name__ == "__main__":
    raise SystemExit(main())
