from pathlib import Path

from main import build_parser
from newswithwilly.config import Settings
from newswithwilly.main import (
    build_parser as package_build_parser,
    command_run,
    command_status,
)


def test_cli_commands_and_options_parse():
    args = build_parser().parse_args(["serve", "--config", "custom.env", "--log-level", "DEBUG"])

    assert args.command == "serve"
    assert str(args.config) == "custom.env"
    assert args.log_level == "DEBUG"


def test_package_cli_run_is_calendar_only_alias():
    args = package_build_parser().parse_args(["run"])

    assert args.command == "run"


def test_run_command_delegates_to_calendar_server(monkeypatch):
    called = []
    monkeypatch.setattr(
        "newswithwilly.main.command_serve",
        lambda args, settings: called.append((args, settings)) or 0,
    )
    args = package_build_parser().parse_args(["run"])
    settings = Settings(
        app_name="newswithwilly",
        log_level="INFO",
        log_file=Path("logs/newswithwilly.log"),
        request_timeout_seconds=10,
        timezone_name="Africa/Nairobi",
    )

    assert command_run(args, settings) == 0
    assert called == [(args, settings)]


def test_package_cli_rejects_removed_news_options():
    import pytest

    with pytest.raises(SystemExit):
        package_build_parser().parse_args(["serve", "--enable-telegram-alerts"])
    for args in (["analyze", "headline"], ["serve", "--dry-run"], ["run", "--once"]):
        with pytest.raises(SystemExit):
            build_parser().parse_args(args)


def test_status_command_reports_saved_calendar_snapshot(monkeypatch, capsys):
    class FakeStore:
        def calendar_refresh_state(self):
            return {
                "fetched_at_utc": "2026-12-07T00:00:00+00:00",
                "last_error": None,
                "provider": "FairEconomy JSON",
            }

    monkeypatch.setattr("newswithwilly.main.NewsStore", FakeStore)

    assert command_status(None) == 0
    output = capsys.readouterr().out
    assert "STATUS: GREEN" in output
    assert "FairEconomy JSON" in output
