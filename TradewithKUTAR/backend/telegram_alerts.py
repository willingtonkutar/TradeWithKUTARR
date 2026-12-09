from __future__ import annotations

import html

import requests

from backend import config


class TelegramAlertError(RuntimeError):
    """Raised when a market observation cannot be delivered to Telegram."""


def send_alert(message: str) -> None:
    if not config.TELEGRAM_ALERTS_ENABLED:
        raise TelegramAlertError("Telegram alerts are disabled in the local configuration.")
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        raise TelegramAlertError(
            "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in the local .env file."
        )
    if not message.strip():
        raise ValueError("Telegram alert message cannot be empty.")
    if len(message) > 3900:
        raise ValueError("Telegram alert message must be 3900 characters or fewer.")

    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        response = requests.post(
            url,
            json={
                "chat_id": config.TELEGRAM_CHAT_ID,
                "text": html.escape(message, quote=False)
                if config.TELEGRAM_PARSE_MODE.upper() == "HTML"
                else message,
                "parse_mode": config.TELEGRAM_PARSE_MODE,
                "disable_web_page_preview": config.TELEGRAM_DISABLE_WEB_PAGE_PREVIEW,
            },
            timeout=config.TELEGRAM_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        result = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise TelegramAlertError("Telegram alert delivery failed.") from exc

    if not isinstance(result, dict) or result.get("ok") is not True:
        raise TelegramAlertError("Telegram rejected the alert.")
