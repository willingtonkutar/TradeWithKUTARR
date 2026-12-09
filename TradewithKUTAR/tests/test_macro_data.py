import json
import unittest
from unittest.mock import patch

import requests

from backend.macro_data import (
    BLSDataError,
    BLSDataProvider,
    BLS_SERIES,
    BLS_V1_URL,
    MacroDataService,
    TREASURY_SERIES,
    TREASURY_XML_URL,
    TreasuryDataError,
    TreasuryDataProvider,
)


def treasury_xml(curve, observations):
    series_id = TREASURY_SERIES[curve]["series_id"]
    entries = "".join(
        f"""
        <entry><content><m:properties>
          <d:NEW_DATE>{period}T00:00:00</d:NEW_DATE>
          <d:{series_id}>{value}</d:{series_id}>
        </m:properties></content></entry>
        """
        for period, value in observations
    )
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:d="urn:data" xmlns:m="urn:metadata">'
        f"{entries}</feed>"
    ).encode()


def bls_payload(overrides=None):
    overrides = overrides or {}
    series = []
    for series_id in BLS_SERIES:
        data = [
            {
                "year": "2025",
                "period": "M11",
                "periodName": "November",
                "value": overrides.get(series_id, "123.4"),
                "footnotes": [{"code": "", "text": None}],
            },
            {
                "year": "2025",
                "period": "M12",
                "periodName": "December",
                "value": "124.5",
                "footnotes": [{"code": "P", "text": "Preliminary"}],
            },
        ]
        series.append({"seriesID": series_id, "data": data})
    return {"status": "REQUEST_SUCCEEDED", "Results": {"series": series}}


class FakeResponse:
    def __init__(self, *, content=b"", payload=None, error=None):
        self.content = content
        self.payload = payload
        self.error = error

    def raise_for_status(self):
        if self.error:
            raise self.error

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    def __init__(self, *, get_responses=None, post_response=None):
        self.get_responses = get_responses or {}
        self.post_response = post_response
        self.get_calls = []
        self.post_calls = []

    def get(self, url, *, params, timeout):
        self.get_calls.append((url, params, timeout))
        return self.get_responses[params["data"]]

    def post(self, url, *, json, timeout):
        self.post_calls.append((url, json, timeout))
        if isinstance(self.post_response, Exception):
            raise self.post_response
        return self.post_response


class MacroDataTests(unittest.TestCase):
    def test_treasury_retrieves_nominal_and_real_series_with_dates_and_units(self):
        session = FakeSession(
            get_responses={
                "daily_treasury_yield_curve": FakeResponse(
                    content=treasury_xml(
                        "daily_treasury_yield_curve",
                        [("2025-01-02", "4.50"), ("2025-01-03", "N/A")],
                    )
                ),
                "daily_treasury_real_yield_curve": FakeResponse(
                    content=treasury_xml(
                        "daily_treasury_real_yield_curve",
                        [("2025-01-02", "1.80")],
                    )
                ),
            }
        )

        result = TreasuryDataProvider(session=session).fetch(2025, 2025)

        self.assertEqual(result["status"], "available")
        self.assertEqual(len(result["observations"]), 3)
        nominal = result["observations"][0]
        self.assertEqual(nominal["series_id"], "BC_10YEAR")
        self.assertEqual(nominal["value"], 4.5)
        self.assertEqual(nominal["unit"], "percent")
        self.assertEqual(nominal["observation_period"], "2025-01-02")
        self.assertIsNone(nominal["published_at"])
        self.assertIn(TREASURY_XML_URL, nominal["source_url"])

        missing = result["observations"][1]
        self.assertIsNone(missing["value"])
        self.assertEqual(missing["freshness"], "unavailable")
        self.assertTrue(missing["quality_notes"])
        self.assertEqual(result["observations"][2]["series_id"], "TC_10YEAR")

    def test_treasury_makes_one_request_per_curve_per_year(self):
        session = FakeSession(
            get_responses={
                curve: FakeResponse(content=treasury_xml(curve, []))
                for curve in TREASURY_SERIES
            }
        )

        TreasuryDataProvider(session=session).fetch(2024, 2025)

        self.assertEqual(len(session.get_calls), 4)
        self.assertTrue(all(call[0] == TREASURY_XML_URL for call in session.get_calls))
        self.assertEqual(
            [call[1]["field_tdr_date_value"] for call in session.get_calls],
            [2024, 2024, 2025, 2025],
        )
        self.assertTrue(all(call[2] == 15 for call in session.get_calls))

    def test_bls_batches_all_five_series_into_one_request_and_preserves_footnotes(self):
        session = FakeSession(
            post_response=FakeResponse(payload=bls_payload())
        )

        result = BLSDataProvider(session=session).fetch(2024, 2025)

        self.assertEqual(len(session.post_calls), 1)
        url, request_body, timeout = session.post_calls[0]
        self.assertEqual(url, BLS_V1_URL)
        self.assertEqual(request_body["seriesid"], list(BLS_SERIES))
        self.assertEqual(request_body["startyear"], "2024")
        self.assertEqual(request_body["endyear"], "2025")
        self.assertEqual(timeout, 15)
        self.assertEqual(len(result["observations"]), 10)

        cpi = result["observations"][0]
        self.assertEqual(cpi["series_id"], "CUSR0000SA0")
        self.assertEqual(cpi["value"], 123.4)
        self.assertEqual(cpi["unit"], "index_1982_84_100")
        self.assertEqual(cpi["observation_period"], "2025-11")
        self.assertIsNone(cpi["published_at"])
        self.assertEqual(cpi["footnotes"], [])
        self.assertEqual(result["observations"][1]["footnotes"][0]["text"], "Preliminary")

    def test_bls_missing_values_and_missing_series_are_explicit(self):
        payload = bls_payload({"CUSR0000SA0": "-"})
        payload["Results"]["series"] = [
            series
            for series in payload["Results"]["series"]
            if series["seriesID"] != "LNS14000000"
        ]
        session = FakeSession(post_response=FakeResponse(payload=payload))

        result = BLSDataProvider(session=session).fetch(2025, 2025)
        observations = result["observations"]
        missing_value = observations[0]
        missing_series = next(item for item in observations if item["series_id"] == "LNS14000000")

        self.assertIsNone(missing_value["value"])
        self.assertEqual(missing_value["freshness"], "unavailable")
        self.assertTrue(missing_value["quality_notes"])
        self.assertIsNone(missing_series["value"])
        self.assertIsNone(missing_series["observation_period"])
        self.assertIn("did not return requested series", missing_series["quality_notes"][0])

    def test_bls_excludes_annual_average_and_rejects_overlong_period(self):
        payload = bls_payload()
        payload["Results"]["series"][0]["data"].append(
            {
                "year": "2025",
                "period": "M13",
                "periodName": "Annual",
                "value": "999",
                "footnotes": [],
            }
        )
        session = FakeSession(post_response=FakeResponse(payload=payload))
        provider = BLSDataProvider(session=session)

        result = provider.fetch(2025, 2025)

        self.assertNotIn(
            "2025-13",
            [item["observation_period"] for item in result["observations"]],
        )
        with self.assertRaisesRegex(ValueError, "At most 10"):
            provider.fetch(2014, 2025)
        self.assertEqual(len(session.post_calls), 1)

    def test_malformed_treasury_xml_and_bls_responses_raise_provider_errors(self):
        malformed_treasury = FakeSession(
            get_responses={
                curve: FakeResponse(content=b"<not-closed>")
                for curve in TREASURY_SERIES
            }
        )
        with self.assertRaisesRegex(TreasuryDataError, "malformed XML"):
            TreasuryDataProvider(session=malformed_treasury).fetch(2025, 2025)

        malformed_bls = FakeSession(
            post_response=FakeResponse(payload={"status": "REQUEST_SUCCEEDED"})
        )
        with self.assertRaisesRegex(BLSDataError, "unexpected response shape"):
            BLSDataProvider(session=malformed_bls).fetch(2025, 2025)

    def test_http_errors_and_timeouts_are_reported_with_provider_context(self):
        treasury_http_error = requests.HTTPError(
            response=type("Response", (), {"status_code": 503})()
        )
        for error, expected in (
            (treasury_http_error, "HTTP 503"),
            (requests.Timeout(), "timed out"),
        ):
            with self.subTest(provider="treasury", expected=expected):
                session = FakeSession(
                    get_responses={
                        curve: FakeResponse(error=error)
                        for curve in TREASURY_SERIES
                    }
                )
                with self.assertRaisesRegex(TreasuryDataError, expected):
                    TreasuryDataProvider(session=session).fetch(2025, 2025)

        for error, expected in (
            (
                requests.HTTPError(
                    response=type("Response", (), {"status_code": 429})()
                ),
                "HTTP 429",
            ),
            (requests.Timeout(), "timed out"),
        ):
            with self.subTest(provider="BLS", expected=expected):
                session = FakeSession(post_response=error)
                with self.assertRaisesRegex(BLSDataError, expected):
                    BLSDataProvider(session=session).fetch(2025, 2025)

    def test_expired_cache_is_returned_as_stale_when_refresh_fails(self):
        session = FakeSession(post_response=FakeResponse(payload=bls_payload()))
        provider = BLSDataProvider(session=session, cache_ttl_seconds=0)

        first = provider.fetch(2025, 2025)
        session.post_response = requests.Timeout()
        second = provider.fetch(2025, 2025)
        third = provider.fetch(2025, 2025)

        self.assertEqual(first["status"], "available")
        self.assertEqual(second["status"], "stale")
        self.assertEqual(second["observations"][0]["freshness"], "stale")
        self.assertIn("cached data used", second["observations"][0]["quality_notes"][-1])
        self.assertEqual(third["status"], "stale")
        self.assertEqual(len(session.post_calls), 2)

    def test_failed_requests_are_throttled_when_no_cache_exists(self):
        session = FakeSession(post_response=requests.Timeout())
        provider = BLSDataProvider(session=session)

        with self.assertRaises(BLSDataError):
            provider.fetch(2025, 2025)
        with self.assertRaises(BLSDataError):
            provider.fetch(2025, 2025)

        self.assertEqual(len(session.post_calls), 1)

    def test_collection_marks_failed_sources_unavailable_and_is_json_serializable(self):
        treasury = TreasuryDataProvider(
            session=FakeSession(
                get_responses={
                    curve: FakeResponse(error=requests.Timeout())
                    for curve in TREASURY_SERIES
                }
            )
        )
        bls = BLSDataProvider(session=FakeSession(post_response=requests.Timeout()))

        result = MacroDataService(treasury, bls).collect(2025, 2025)

        self.assertEqual(result["sources"]["us_treasury"]["status"], "unavailable")
        self.assertEqual(result["sources"]["bls"]["status"], "unavailable")
        self.assertTrue(
            all(item["freshness"] == "unavailable" for item in result["observations"])
        )
        self.assertIsInstance(json.dumps(result), str)

    def test_collection_preserves_one_macro_provider_when_the_other_fails(self):
        failed_treasury = TreasuryDataProvider(
            session=FakeSession(
                get_responses={
                    curve: FakeResponse(error=requests.Timeout())
                    for curve in TREASURY_SERIES
                }
            )
        )
        working_bls = BLSDataProvider(
            session=FakeSession(
                post_response=FakeResponse(payload=bls_payload())
            )
        )
        treasury_failure = MacroDataService(failed_treasury, working_bls).collect(
            2025, 2025
        )

        self.assertEqual(
            treasury_failure["sources"]["us_treasury"]["status"], "unavailable"
        )
        self.assertEqual(treasury_failure["sources"]["bls"]["status"], "available")
        self.assertTrue(
            any(item["source"] == "U.S. Bureau of Labor Statistics"
                for item in treasury_failure["observations"])
        )

        working_treasury_session = FakeSession(
            get_responses={
                curve: FakeResponse(
                    content=treasury_xml(curve, [("2025-12-01", "4.25")])
                )
                for curve in TREASURY_SERIES
            }
        )
        working_treasury = TreasuryDataProvider(session=working_treasury_session)
        failed_bls = BLSDataProvider(
            session=FakeSession(post_response=requests.Timeout())
        )
        bls_failure = MacroDataService(working_treasury, failed_bls).collect(
            2025, 2025
        )

        self.assertEqual(bls_failure["sources"]["us_treasury"]["status"], "available")
        self.assertEqual(bls_failure["sources"]["bls"]["status"], "unavailable")
        self.assertTrue(
            any(item["source"] == "U.S. Treasury" for item in bls_failure["observations"])
        )


if __name__ == "__main__":
    unittest.main()
