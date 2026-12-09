import pytest

from newswithwilly.config import Settings
from newswithwilly.errors import ConfigurationError


def test_settings_parse_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "app.log"))
    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "15")
    monkeypatch.setenv("TIMEZONE_NAME", "Africa/Nairobi")

    settings = Settings.from_environment(env_file=None)

    assert settings.log_file == tmp_path / "app.log"
    assert settings.request_timeout_seconds == 15
    assert settings.timezone_name == "Africa/Nairobi"


def test_settings_reject_invalid_request_timeout(monkeypatch):
    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "0")

    with pytest.raises(ConfigurationError, match="REQUEST_TIMEOUT_SECONDS"):
        Settings.from_environment(env_file=None)


def test_legacy_keyword_settings_do_not_block_calendar_startup(monkeypatch):
    monkeypatch.setenv("KEYWORDS", "")
    monkeypatch.setenv("ENABLE_FOREX_NEWS", "not-a-boolean")

    settings = Settings.from_environment(env_file=None)

    assert settings.request_timeout_seconds > 0
