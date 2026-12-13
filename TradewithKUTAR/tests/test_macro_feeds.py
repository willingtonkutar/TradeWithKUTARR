import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import requests

from backend.calendar_service import CalendarServiceError
from backend.macro_feeds import (
    CFTC_COT_URL,
    FRED_OBSERVATIONS_URL,
    FRED_SERIES,
    YAHOO_SERIES,
    CftcCotDataProvider,
    FredDataProvider,
    MacroFeedError,
    YahooChartProvider,
    _collect_tier_one_calendar,
    collect_macro_source_data,
)


class MacroFeedTests(unittest.TestCase):
    def test_fred_normalizes_daily_values_and_keeps_api_key_in_request_only(self):
        response = Mock()
        response.json.return_value = {
            "observations": [
                {"date": "2026-12-10", "value": "4.25"},
                {"date": "2026-12-11", "value": "."},
            ]
        }
        session = Mock()
        session.get.return_value = response

        observations, failures = FredDataProvider(
            "private-key", session=session, timeout_seconds=3
        ).fetch()

        self.assertEqual(len(observations), len(FRED_SERIES) * 2)
        self.assertEqual(failures, {})
        first = observations[0]
        self.assertEqual(first["series_id"], "DGS2")
        self.assertEqual(first["metric"], "nominal_2_year_treasury_yield")
        self.assertEqual(first["value"], 4.25)
        self.assertEqual(first["unit"], "percent")
        self.assertEqual(first["observation_period"], "2026-12-10")
        self.assertEqual(first["freshness"], "fresh")
        missing = observations[1]
        self.assertIsNone(missing["value"])
        self.assertEqual(missing["freshness"], "unavailable")
        self.assertTrue(missing["quality_notes"])
        self.assertEqual(session.get.call_args.args[0], FRED_OBSERVATIONS_URL)
        self.assertEqual(session.get.call_args.kwargs["params"]["api_key"], "private-key")
        self.assertNotIn("private-key", repr(observations))

    def test_fred_without_key_does_not_make_a_request(self):
        session = Mock()

        with self.assertRaisesRegex(MacroFeedError, "FRED_API_KEY"):
            FredDataProvider("", session=session).fetch()

        session.get.assert_not_called()

    def test_fred_keeps_successful_series_when_another_series_fails(self):
        response = Mock()
        response.json.return_value = {
            "observations": [{"date": "2026-12-10", "value": "4.25"}]
        }

        def get(_url, *, params, **_kwargs):
            if params["series_id"] == "DGS2":
                return response
            raise requests.Timeout("request URL contained an API key")

        observations, failures = FredDataProvider(
            "private-key", session=Mock(get=Mock(side_effect=get))
        ).fetch()

        self.assertTrue(observations)
        self.assertEqual(list(failures), ["T10YIE"])
        self.assertNotIn("private-key", repr(failures))

    def test_yahoo_uses_utc_timestamps_and_records_ticker_errors_independently(self):
        timestamp = int(datetime.now(timezone.utc).timestamp())

        class YahooSession:
            def get(self, url, **_kwargs):
                response = Mock()
                if "XAUUSD=X" in url:
                    response.raise_for_status.side_effect = requests.HTTPError(
                        "spot reference unavailable"
                    )
                else:
                    response.json.return_value = {
                        "chart": {
                            "result": [
                                {
                                    "timestamp": [timestamp],
                                    "indicators": {
                                        "quote": [{"close": [100.5]}]
                                    },
                                }
                            ]
                        }
                    }
                return response

        result, errors = YahooChartProvider(
            session=YahooSession(), timeout_seconds=2
        ).fetch()

        self.assertIn("DX-Y.NYB", result)
        self.assertIn("JPY=X", result)
        self.assertEqual(list(errors), ["XAUUSD=X"])
        observation = result["DX-Y.NYB"][0]
        self.assertEqual(observation["metric"], "us_dollar_index")
        self.assertEqual(observation["value"], 100.5)
        self.assertTrue(observation["published_at"].endswith("+00:00"))
        self.assertEqual(len(YAHOO_SERIES), 3)

    def test_cftc_creates_managed_money_net_from_latest_report(self):
        response = Mock()
        response.json.return_value = [
            {
                "report_date_as_yyyy_mm_dd": "2026-12-08T00:00:00.000",
                "m_money_positions_long_all": "120000",
                "m_money_positions_short_all": "45000",
                "prod_merc_positions_long": "35000",
                "prod_merc_positions_short": "95000",
            }
        ]
        session = Mock()
        session.get.return_value = response

        observations = CftcCotDataProvider(session=session).fetch()

        self.assertEqual(session.get.call_args.args[0], CFTC_COT_URL)
        self.assertEqual(session.get.call_args.kwargs["params"]["$limit"], 60)
        self.assertEqual(len(observations), 6)
        net = next(
            item
            for item in observations
            if item["metric"] == "managed_money_net_positioning"
        )
        self.assertEqual(net["value"], 75000)
        self.assertEqual(net["unit"], "contracts")
        self.assertEqual(net["observation_period"], "2026-12-08")
        commercial_net = next(
            item
            for item in observations
            if item["metric"] == "producer_merchant_net_positioning"
        )
        self.assertEqual(commercial_net["value"], -60000)
        commercial_long = next(
            item
            for item in observations
            if item["metric"] == "producer_merchant_long"
        )
        self.assertEqual(commercial_long["value"], 35000)
        commercial_short = next(
            item
            for item in observations
            if item["metric"] == "producer_merchant_short"
        )
        self.assertEqual(commercial_short["value"], 95000)

    def test_calendar_keeps_only_high_impact_us_tier_one_releases(self):
        report = {
            "source": "FairEconomy JSON",
            "fetched_at_utc": "2026-12-13T10:00:00+00:00",
            "is_stale": False,
            "last_error": None,
            "items": [
                {
                    "id": "cpi",
                    "name": "Core CPI m/m",
                    "timestamp_utc": "2026-12-11T13:30:00Z",
                    "currency": "USD",
                    "impact_level": "high",
                    "actual": "0.2%",
                    "forecast": "0.3%",
                    "previous": "0.3%",
                },
                {
                    "id": "medium-nfp",
                    "name": "Nonfarm Payrolls",
                    "timestamp_utc": "2026-12-11T13:30:00Z",
                    "currency": "USD",
                    "impact_level": "medium",
                },
                {
                    "id": "eur-cpi",
                    "name": "CPI",
                    "timestamp_utc": "2026-12-11T13:30:00Z",
                    "currency": "EUR",
                    "impact_level": "high",
                },
                {
                    "id": "unrelated",
                    "name": "Crude Oil Inventories",
                    "timestamp_utc": "2026-12-11T15:00:00Z",
                    "currency": "USD",
                    "impact_level": "high",
                },
            ],
        }
        with patch("backend.macro_feeds.get_calendar_report", return_value=report):
            calendar = _collect_tier_one_calendar()

        self.assertEqual(calendar["status"], "available")
        self.assertEqual(len(calendar["events"]), 1)
        event = calendar["events"][0]
        self.assertEqual(event["category"], "CPI")
        self.assertEqual(event["release_status"], "reported")
        self.assertEqual(event["actual"], "0.2%")
        self.assertEqual(event["scheduled_at_utc"], "2026-12-11T13:30:00+00:00")
        self.assertIsNone(event["actual_published_at_utc"])

    def test_calendar_source_error_is_reported_as_unavailable(self):
        with patch(
            "backend.macro_feeds.get_calendar_report",
            side_effect=CalendarServiceError("calendar unavailable"),
        ):
            result = _collect_tier_one_calendar()

        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["events"], [])

    def test_calendar_refreshes_when_a_tier_one_release_is_past_and_pending(self):
        original = {
            "source": "FairEconomy JSON",
            "fetched_at_utc": "2026-01-02T10:00:00+00:00",
            "is_stale": False,
            "last_error": None,
            "items": [
                {
                    "id": "cpi",
                    "name": "Core CPI m/m",
                    "timestamp_utc": "2026-01-02T08:30:00Z",
                    "currency": "USD",
                    "impact_level": "high",
                    "actual": None,
                    "forecast": "0.2%",
                }
            ],
        }
        refreshed = {
            **original,
            "fetched_at_utc": "2026-01-02T10:10:00+00:00",
            "items": [
                {**original["items"][0], "actual": "0.3%"}
            ],
        }
        now = datetime(2026, 1, 2, 9, 0, tzinfo=timezone.utc)
        with (
            patch("backend.macro_feeds.get_calendar_report", return_value=original),
            patch(
                "backend.macro_feeds.refresh_calendar_report",
                return_value=refreshed,
            ) as refresh,
        ):
            result = _collect_tier_one_calendar(now=now)

        refresh.assert_called_once_with(limit=100)
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["events"][0]["actual"], "0.3%")

    def test_calendar_does_not_refresh_for_future_pending_release(self):
        report = {
            "source": "FairEconomy JSON",
            "fetched_at_utc": "2026-01-02T10:00:00+00:00",
            "is_stale": False,
            "last_error": None,
            "items": [
                {
                    "id": "cpi",
                    "name": "Core CPI m/m",
                    "timestamp_utc": "2026-01-02T10:30:00Z",
                    "currency": "USD",
                    "impact_level": "high",
                    "actual": None,
                }
            ],
        }
        now = datetime(2026, 1, 2, 9, 0, tzinfo=timezone.utc)
        with (
            patch("backend.macro_feeds.get_calendar_report", return_value=report),
            patch("backend.macro_feeds.refresh_calendar_report") as refresh,
        ):
            _collect_tier_one_calendar(now=now)

        refresh.assert_not_called()

    def test_collector_returns_per_source_status_and_a_combined_observation_list(self):
        observation = {"metric": "test_metric", "value": 1.0}
        calendar = {
            "source": "FairEconomy JSON",
            "fetched_at_utc": "2026-12-13T10:00:00+00:00",
            "is_stale": False,
            "last_error": None,
            "items": [],
        }
        with (
            patch(
                "backend.macro_feeds.collect_macro_data",
                return_value={
                    "sources": {
                        "us_treasury": {
                            "status": "available",
                            "observations": [],
                        },
                        "bls": {"status": "available", "observations": []},
                    },
                    "observations": [],
                },
            ),
            patch(
                "backend.macro_feeds.FredDataProvider.fetch",
                return_value=([observation], {}),
            ),
            patch(
                "backend.macro_feeds.YahooChartProvider.fetch",
                return_value=(
                    {"DX-Y.NYB": [observation], "JPY=X": [observation]},
                    {"XAUUSD=X": "optional spot not supplied"},
                ),
            ),
            patch(
                "backend.macro_feeds.CftcCotDataProvider.fetch",
                return_value=[observation],
            ),
            patch("backend.macro_feeds.get_calendar_report", return_value=calendar),
        ):
            result = collect_macro_source_data()

        self.assertEqual(result["status"], "available")
        self.assertEqual(
            set(result["sources"]),
            {
                "us_treasury",
                "bls",
                "fred",
                "yahoo_finance",
                "cftc_cot",
                "economic_calendar",
            },
        )
        self.assertEqual(len(result["observations"]), 4)
        self.assertEqual(
            result["sources"]["yahoo_finance"]["failed_tickers"], ["XAUUSD=X"]
        )


if __name__ == "__main__":
    unittest.main()
