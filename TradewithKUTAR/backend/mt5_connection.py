from __future__ import annotations

from typing import NoReturn


class MT5ConnectionError(RuntimeError):
    """Raised when a legacy market-data path is explicitly disabled."""


def mt5_session() -> NoReturn:
    raise MT5ConnectionError(
        "MT5 integration is disabled; legacy market-data endpoints cannot retrieve new data."
    )


def check_mt5_connection() -> bool:
    return False
