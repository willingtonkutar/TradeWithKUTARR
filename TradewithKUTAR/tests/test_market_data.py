import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from backend.market_data import (
    MINIMUM_CANDLES,
    get_completed_candles,
    get_completed_m15_candles,
)
from backend.mt5_connection import MT5ConnectionError, check_mt5_connection, mt5_session


class FakeRate(dict):
    dtype = SimpleNamespace(names=("spread",))


class FakeTerminal:
    TIMEFRAME_D1 = 1440
    TIMEFRAME_H4 = 240
    TIMEFRAME_M15 = 15

    def __init__(self, rates):
        self.rates = rates
        self.calls = []

    def copy_rates_from_pos(self, symbol, timeframe, start_position, count):
        self.calls.append((symbol, timeframe, start_position, count))
        return self.rates

    @staticmethod
    def last_error():
        return "no history"


def make_rates(count):
    rates = []
    start = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
    for index in range(count):
        price = 100.0 + index
        rates.append(
            FakeRate(
                time=start + index * 900,
                open=price,
                high=price + 1,
                low=price - 1,
                close=price + 0.5,
                tick_volume=100 + index,
                spread=2,
            )
        )
    return rates


class MarketDataTests(unittest.TestCase):
    def test_mt5_connection_is_permanently_disabled(self):
        with self.assertRaisesRegex(MT5ConnectionError, "MT5 integration is disabled"):
            mt5_session()

        self.assertFalse(check_mt5_connection())

    def test_supported_timeframes_use_correct_constants_and_exclude_forming_bar(self):
        timeframe_constants = {"D1": 1440, "H4": 240, "M15": 15}
        rates = make_rates(MINIMUM_CANDLES + 1)
        rates[-1]["close"] = 9999.0

        for timeframe, mt5_constant in timeframe_constants.items():
            with self.subTest(timeframe=timeframe):
                terminal = FakeTerminal(rates)

                @contextmanager
                def session():
                    yield terminal

                with patch("backend.market_data.mt5_session", session):
                    candles = get_completed_candles(
                        timeframe, count=MINIMUM_CANDLES
                    )

                self.assertEqual(len(candles), MINIMUM_CANDLES)
                self.assertEqual(candles[-1]["close"], rates[-2]["close"])
                self.assertNotEqual(candles[-1]["close"], 9999.0)
                self.assertEqual(
                    terminal.calls,
                    [("XAUUSD", mt5_constant, 0, MINIMUM_CANDLES + 1)],
                )

    def test_candle_timestamp_is_normalized_to_utc(self):
        terminal = FakeTerminal(make_rates(MINIMUM_CANDLES + 1))

        @contextmanager
        def session():
            yield terminal

        with patch("backend.market_data.mt5_session", session):
            candles = get_completed_candles("M15")

        self.assertEqual(candles[0]["time_utc"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(
            candles[0]["time"],
            int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()),
        )

    def test_unsupported_timeframe_is_rejected_without_opening_mt5_session(self):
        with patch("backend.market_data.mt5_session") as open_session:
            with self.assertRaisesRegex(ValueError, "Unsupported timeframe"):
                get_completed_candles("H1")

        open_session.assert_not_called()

    def test_insufficient_history_reports_mt5_connection_error(self):
        terminal = FakeTerminal(make_rates(MINIMUM_CANDLES))

        @contextmanager
        def session():
            yield terminal

        with patch("backend.market_data.mt5_session", session):
            with self.assertRaisesRegex(MT5ConnectionError, "at least 31"):
                get_completed_candles("H4")

    def test_m15_wrapper_delegates_to_generic_retriever(self):
        expected = [{"close": 1.0}]
        with patch(
            "backend.market_data.get_completed_candles", return_value=expected
        ) as retrieve:
            result = get_completed_m15_candles(count=45)

        retrieve.assert_called_once_with("M15", 45)
        self.assertIs(result, expected)


if __name__ == "__main__":
    unittest.main()
