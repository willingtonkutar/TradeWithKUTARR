"""Environment-backed application settings."""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

from .errors import ConfigurationError


@dataclass(frozen=True)
class Settings:
    app_name: str
    log_level: str
    log_file: Path
    request_timeout_seconds: int
    timezone_name: str

    @classmethod
    def from_environment(cls, env_file: str | Path | None = ".env") -> "Settings":
        if env_file is not None:
            load_dotenv(env_file)

        timeout = _read_int("REQUEST_TIMEOUT_SECONDS", 10, minimum=1)
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ConfigurationError(f"Unsupported LOG_LEVEL: {log_level}")

        return cls(
            app_name=os.getenv("APP_NAME", "newswithwilly"),
            log_level=log_level,
            log_file=Path(os.getenv("LOG_FILE", "logs/newswithwilly.log")),
            request_timeout_seconds=timeout,
            timezone_name=os.getenv("TIMEZONE_NAME", "Africa/Nairobi"),
        )


def _read_int(name: str, default: int, minimum: int, maximum: int | None = None) -> int:
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
    if value < minimum or (maximum is not None and value > maximum):
        bound = f"between {minimum} and {maximum}" if maximum else f"at least {minimum}"
        raise ConfigurationError(f"{name} must be {bound}")
    return value


