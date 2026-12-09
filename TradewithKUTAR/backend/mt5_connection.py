from __future__ import annotations

from contextlib import contextmanager
from threading import RLock
from typing import Iterator

import MetaTrader5 as mt5

from backend import config

_mt5_lock = RLock()


class MT5ConnectionError(RuntimeError):
    """Raised when the local MT5 terminal cannot provide market data."""


@contextmanager
def mt5_session() -> Iterator[object]:
    with _mt5_lock:
        if bool(config.MT5_LOGIN) != bool(config.MT5_PASSWORD) or bool(config.MT5_LOGIN) != bool(config.MT5_SERVER):
            raise MT5ConnectionError(
                "Set MT5_LOGIN, MT5_PASSWORD, and MT5_SERVER together, or leave all three blank."
            )

        initialize_options = {"path": config.MT5_PATH} if config.MT5_PATH else {}
        if not mt5.initialize(**initialize_options):
            raise MT5ConnectionError(f"Could not initialize MetaTrader 5: {mt5.last_error()}")

        try:
            if config.MT5_LOGIN:
                if not mt5.login(
                    int(config.MT5_LOGIN),
                    password=config.MT5_PASSWORD,
                    server=config.MT5_SERVER,
                ):
                    raise MT5ConnectionError(f"MetaTrader 5 login failed: {mt5.last_error()}")

            if mt5.account_info() is None:
                raise MT5ConnectionError(
                    "No MT5 account is logged in. Open the terminal or configure MT5 credentials."
                )

            symbol = mt5.symbol_info(config.MT5_SYMBOL)
            if symbol is None:
                raise MT5ConnectionError(f"MT5 symbol is unavailable: {config.MT5_SYMBOL}")
            if not symbol.visible and not mt5.symbol_select(config.MT5_SYMBOL, True):
                raise MT5ConnectionError(f"Could not select MT5 symbol: {config.MT5_SYMBOL}")

            yield mt5
        finally:
            mt5.shutdown()


def check_mt5_connection() -> bool:
    try:
        with mt5_session():
            return True
    except MT5ConnectionError:
        return False
