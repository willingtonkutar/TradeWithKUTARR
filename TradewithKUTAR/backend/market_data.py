from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from backend import config
from backend.mt5_connection import MT5ConnectionError, mt5_session

MINIMUM_CANDLES = 30
Timeframe = Literal["D1", "H4", "M15"]
TIMEFRAME_CONSTANTS = {
    "D1": "TIMEFRAME_D1",
    "H4": "TIMEFRAME_H4",
    "M15": "TIMEFRAME_M15",
}
MINIMUM_CANDLES_BY_TIMEFRAME = {
    "D1": MINIMUM_CANDLES,
    "H4": MINIMUM_CANDLES,
    "M15": MINIMUM_CANDLES,
}


def get_completed_candles(
    timeframe: Timeframe, count: int | None = None
) -> list[dict[str, Any]]:
    if timeframe not in TIMEFRAME_CONSTANTS:
        raise ValueError(
            f"Unsupported timeframe {timeframe!r}. Use D1, H4, or M15."
        )

    requested_count = config.LEGACY_MARKET_CANDLE_COUNT if count is None else count
    minimum_candles = MINIMUM_CANDLES_BY_TIMEFRAME[timeframe]
    if requested_count < minimum_candles:
        raise ValueError(
            f"At least {minimum_candles} {timeframe} candles are required."
        )

    with mt5_session() as terminal:
        rates = terminal.copy_rates_from_pos(
            config.LEGACY_MARKET_SYMBOL,
            getattr(terminal, TIMEFRAME_CONSTANTS[timeframe]),
            0,
            requested_count + 1,
        )
        if rates is None:
            raise MT5ConnectionError(
                f"MT5 returned no {timeframe} history: {terminal.last_error()}"
            )

    if len(rates) < minimum_candles + 1:
        raise MT5ConnectionError(
            f"MT5 returned only {len(rates)} {timeframe} candles; "
            f"at least {minimum_candles + 1} "
            "are needed to exclude the forming candle and analyze the market."
        )

    completed_rates = rates[:-1]
    candles: list[dict[str, Any]] = []
    for row in completed_rates:
        candle = {
            "time": int(row["time"]),
            "time_utc": datetime.fromtimestamp(int(row["time"]), timezone.utc).isoformat(),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "tick_volume": int(row["tick_volume"]),
            "spread": int(row["spread"]) if "spread" in row.dtype.names else None,
        }
        if not all(
            value == value and abs(value) != float("inf")
            for value in (candle["open"], candle["high"], candle["low"], candle["close"])
        ):
            raise MT5ConnectionError("MT5 returned a candle with invalid OHLC values.")
        candles.append(candle)

    return candles


def get_completed_m15_candles(count: int | None = None) -> list[dict[str, Any]]:
    return get_completed_candles("M15", count)
