from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

MT5_SYMBOL = os.getenv("MT5_SYMBOL", "XAUUSD").strip() or "XAUUSD"
MT5_PATH = os.getenv("MT5_PATH", "").strip()
MT5_LOGIN = os.getenv("MT5_LOGIN", "").strip()
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "").strip()
MT5_CANDLE_COUNT = int(os.getenv("MT5_CANDLE_COUNT", "300"))

DATABASE_PATH_VALUE = os.getenv("DATABASE_PATH", "").strip()
DATABASE_PATH = (
    Path(DATABASE_PATH_VALUE).expanduser()
    if DATABASE_PATH_VALUE
    else PROJECT_ROOT / "database" / "mentor.sqlite3"
)
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = PROJECT_ROOT / DATABASE_PATH

CLAUDE_API_KEY = os.getenv("CLAUDE_API_KEY", "").strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6").strip()
ENABLE_CLAUDE = os.getenv("ENABLE_CLAUDE", "false").lower() == "true"
CLAUDE_TIMEOUT_SECONDS = int(os.getenv("CLAUDE_TIMEOUT_SECONDS", "30"))

MARKETAUX_API_TOKEN = os.getenv("MARKETAUX_API_TOKEN", "").strip()
MARKETAUX_SEARCH = os.getenv(
    "MARKETAUX_SEARCH",
    'gold | XAUUSD | "Federal Reserve" | inflation | "Treasury yields" | dollar | FOMC',
).strip()
MARKETAUX_TIMEOUT_SECONDS = int(os.getenv("MARKETAUX_TIMEOUT_SECONDS", "15"))
MARKETAUX_CACHE_TTL_SECONDS = int(os.getenv("MARKETAUX_CACHE_TTL_SECONDS", "3900"))

NEWS_WITH_WILLY_CALENDAR_URL = os.getenv(
    "NEWS_WITH_WILLY_CALENDAR_URL",
    "http://127.0.0.1:8100/api/calendar",
).strip()
NEWS_WITH_WILLY_TIMEOUT_SECONDS = int(
    os.getenv("NEWS_WITH_WILLY_TIMEOUT_SECONDS", "5")
)

TELEGRAM_ALERTS_ENABLED = os.getenv(
    "TELEGRAM_ALERTS_ENABLED",
    os.getenv("TELEGRAM_SIGNAL_BOT_ENABLED", "false"),
).lower() == "true"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_PARSE_MODE = os.getenv("TELEGRAM_PARSE_MODE", "HTML").strip()
TELEGRAM_DISABLE_WEB_PAGE_PREVIEW = (
    os.getenv("TELEGRAM_DISABLE_WEB_PAGE_PREVIEW", "true").lower() == "true"
)
TELEGRAM_TIMEOUT_SECONDS = int(os.getenv("TELEGRAM_TIMEOUT_SECONDS", "15"))

if MT5_CANDLE_COUNT < 30:
    raise ValueError("MT5_CANDLE_COUNT must be at least 30.")
if MARKETAUX_TIMEOUT_SECONDS < 1:
    raise ValueError("MARKETAUX_TIMEOUT_SECONDS must be at least 1.")
if MARKETAUX_CACHE_TTL_SECONDS < 3900:
    raise ValueError("MARKETAUX_CACHE_TTL_SECONDS must be at least 3900 to protect the free-tier quota.")
if not MARKETAUX_SEARCH:
    raise ValueError("MARKETAUX_SEARCH must not be empty.")
if not NEWS_WITH_WILLY_CALENDAR_URL:
    raise ValueError("NEWS_WITH_WILLY_CALENDAR_URL must not be empty.")
if NEWS_WITH_WILLY_TIMEOUT_SECONDS < 1:
    raise ValueError("NEWS_WITH_WILLY_TIMEOUT_SECONDS must be at least 1.")
