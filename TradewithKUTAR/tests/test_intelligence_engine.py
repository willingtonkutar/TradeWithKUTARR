import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend.macro_analysis import analyze_macro_data
from backend.macro_brain import build_macro_brain_report
from backend.intelligence_engine import (
    DEFAULT_UPCOMING_EVENT_WINDOW,
    build_intelligence_report,
)
from test_macro_analysis import FIXED_NOW, make_macro_input

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def build_macro_report():
    with patch("backend.macro_analysis._utc_now", return_value=NOW):
        return build_macro_brain_report(analyze_macro_data(make_macro_input()))


def make_market_report(
    *,
    phase="overlapping_or_consolidating",
    trend="rising",
    volatility="stable",
    latest_timestamp="2026-12-09T11:45:00+00:00",
):
    timeframes = {}
    for timeframe in ("D1", "H4", "M15"):
        timeframes[timeframe] = {
            "timeframe": timeframe,
            "data_status": "sufficient",
            "latest_completed_candle": {
                "time_utc": latest_timestamp,
                "close": 4200.5,
            },
            "structure": {
                "trend": trend,
                "classification": {
                    "rising": "higher_highs_higher_lows",
                    "falling": "lower_highs_lower_lows",
                    "mixed": "mixed_structure",
                }.get(trend, "insufficient_data"),
                "swing_highs": [],
                "swing_lows": [],
            },
            "price_behavior": {
                "phase": phase,
                "volatility": {
                    "classification": volatility,
                    "expansion_ratio": 1.4 if volatility == "expanding" else 1.0,
                    "evidence": [],
                },
                "range_overlap_ratio": 0.8 if phase == "overlapping_or_consolidating" else 0.4,
                "evidence": [],
            },
            "data_quality": {"status": "sufficient", "limitations": []},
        }
    return {
        "symbol": "XAUUSD",
        "generated_at": NOW.isoformat(),
        "timeframes": timeframes,
        "multi_timeframe_comparison": {
            "classification": "aligned" if trend in {"rising", "falling"} else "transitioning",
            "summary": f"All timeframe structure is {trend}.",
            "evidence": [
                {"timeframe": timeframe, "trend": trend}
                for timeframe in ("D1", "H4", "M15")
            ],
        },
        "data_quality": {
            "status": "complete",
            "unavailable_timeframes": [],
            "insufficient_timeframes": [],
        },
        "limitations": [],
    }


def make_macro_report():
    report = build_macro_report()
    report["generated_at"] = NOW.isoformat()
    for record in report["supporting_evidence"]:
        metric = record["metric"]
        record["status"] = "available"
        record["freshness"] = "fresh"
        if metric in {"nominal_10_year_treasury_yield", "real_10_year_treasury_yield"}:
            previous_value = 4.0 if metric.startswith("nominal") else 2.0
            latest_value = 4.1 if metric.startswith("nominal") else 2.1
            record["observations"] = [
                {
                    "source": record["source"],
                    "series_id": record["series_id"],
                    "observation_period": "2026-12-09",
                    "value": latest_value,
                    "unit": "percent",
                    "freshness": "fresh",
                    "quality_notes": [],
                },
                {
                    "source": record["source"],
                    "series_id": record["series_id"],
                    "observation_period": "2026-12-08",
                    "value": previous_value,
                    "unit": "percent",
                    "freshness": "historical",
                    "quality_notes": [],
                },
            ]
            record["calculated_changes"] = {
                "previous_observation": {
                    "status": "available",
                    "direction": "rising",
                    "from_observation": {
                        "source": record["source"],
                        "series_id": record["series_id"],
                        "observation_period": "2026-12-08",
                        "value": previous_value,
                        "unit": "percent",
                        "freshness": "historical",
                    },
                    "to_observation": {
                        "source": record["source"],
                        "series_id": record["series_id"],
                        "observation_period": "2026-12-09",
                        "value": latest_value,
                        "unit": "percent",
                        "freshness": "fresh",
                    },
                    "absolute_change": 0.1,
                    "absolute_change_unit": "percentage_points",
                }
            }
    report["data_quality"] = {"status": "complete"}
    report["overall_assessment"]["areas_of_agreement"] = [
        {"classification": "both_rising", "description": "Nominal and real yields rose."}
    ]
    report["overall_assessment"]["areas_of_conflict"] = []
    return report


def make_calendar_report(events=None, *, stale=False):
    return {
        "source": "FairEconomy JSON",
        "fetched_at_utc": NOW.isoformat(),
        "is_stale": stale,
        "last_error": "saved calendar used after refresh failure" if stale else None,
        "warning": None,
        "week_start": "2026-12-07",
        "current_week": "2026-12-07",
        "available_weeks": ["2026-12-07"],
        "items": list(events or []),
    }


def make_event(
    name="CPI",
    *,
    hours_from_now=6,
    impact="high",
    actual=None,
    timestamp=None,
):
    event_time = timestamp or (
        NOW + timedelta(hours=hours_from_now)
    ).astimezone(timezone(timedelta(hours=3))).isoformat()
    return {
        "id": f"event-{name}",
        "name": name,
        "timestamp_utc": event_time,
        "currency": "USD",
        "impact_level": impact,
        "previous": "3.0%",
        "forecast": "3.1%",
        "actual": actual,
        "url": "https://calendar.test/event",
        "source": "FairEconomy JSON",
    }


def make_news_report(*, stale=False, items=None):
    return {
        "source": "Marketaux",
        "fetched_at_utc": NOW.isoformat(),
        "is_stale": stale,
        "items": list(
            items
            if items is not None
            else [
                {
                    "id": "article-1",
                    "title": "Gold news headline",
                    "description": "Published report description.",
                    "url": "https://news.test/article-1",
                    "source": "Example News",
                    "published_at_utc": (NOW - timedelta(hours=1)).isoformat(),
                    "entities": [
                        {
                            "symbol": "XAUUSD",
                            "name": "Gold",
                            "sentiment_score": -0.25,
                        },
                        {
                            "symbol": "USD",
                            "name": "US Dollar",
                            "sentiment_score": 0.1,
                        },
                    ],
                }
            ]
        ),
    }


def build_report(
    *,
    market=...,
    macro=...,
    calendar=...,
    news=...,
    **kwargs,
):
    kwargs.setdefault("now", NOW)
    return build_intelligence_report(
        make_market_report() if market is ... else market,
        make_macro_report() if macro is ... else macro,
        make_calendar_report([make_event()]) if calendar is ... else calendar,
        make_news_report() if news is ... else news,
        **kwargs,
    )


class IntelligenceEngineTests(unittest.TestCase):
    def test_all_four_systems_produce_complete_traceable_context(self):
        report = build_report()

        self.assertEqual(report["data_quality"]["status"], "complete")
        self.assertEqual(
            set(report),
            {
                "generated_at",
                "market_context",
                "macro_context",
                "upcoming_events",
                "recent_news",
                "cross_system_relationships",
                "evidence_agreements",
                "evidence_conflicts",
                "missing_evidence",
                "data_quality",
                "limitations",
            },
        )
        self.assertEqual(report["market_context"]["symbol"], "XAUUSD")
        self.assertEqual(len(report["macro_context"]["metric_observations"]), 7)
        self.assertEqual(report["upcoming_events"]["upcoming_events"][0]["name"], "CPI")
        article = report["recent_news"]["articles"][0]
        self.assertEqual(article["entity_relevance"]["gold"], "matched")
        self.assertEqual(article["entity_relevance"]["usd"], "matched")
        self.assertEqual(article["entities"][0]["sentiment_score"], -0.25)
        self.assertTrue(report["evidence_agreements"])

    def test_consolidation_ahead_of_upcoming_cpi_is_temporal_not_causal(self):
        report = build_report()
        relationship = next(
            item
            for item in report["cross_system_relationships"]
            if item["relationship"] == "consolidation_ahead_of_scheduled_cpi"
        )

        self.assertEqual(relationship["classification"], "temporal_proximity")
        self.assertIn("not causation", relationship["description"])
        self.assertEqual(len(relationship["supporting_evidence"]), 2)
        event = report["upcoming_events"]["upcoming_events"][0]
        self.assertEqual(event["timestamp"], "2026-12-09T21:00:00+03:00")
        self.assertEqual(event["time_until_hours"], 6)

    def test_consolidation_without_upcoming_event_does_not_invent_a_catalyst(self):
        report = build_report(calendar=make_calendar_report([]))

        self.assertEqual(
            report["market_context"]["timeframes"]["M15"]["price_behavior"]["phase"],
            "overlapping_or_consolidating",
        )
        self.assertEqual(report["upcoming_events"]["upcoming_events"], [])
        self.assertFalse(
            any(
                item["relationship"] == "consolidation_ahead_of_scheduled_cpi"
                for item in report["cross_system_relationships"]
            )
        )

    def test_event_window_is_configurable_and_excludes_later_events(self):
        report = build_report(
            calendar=make_calendar_report([make_event(hours_from_now=25)]),
            upcoming_event_window=timedelta(hours=12),
        )

        self.assertEqual(report["upcoming_events"]["upcoming_events"], [])
        self.assertFalse(
            any(
                item["relationship"] == "consolidation_ahead_of_scheduled_cpi"
                for item in report["cross_system_relationships"]
            )
        )
        self.assertEqual(DEFAULT_UPCOMING_EVENT_WINDOW, timedelta(hours=24))

    def test_calendar_without_a_snapshot_preserves_stale_and_failure_status(self):
        calendar = {
            "source": "Not fetched",
            "fetched_at_utc": None,
            "is_stale": True,
            "last_error": "No calendar snapshot has been fetched.",
            "warning": None,
            "items": [],
        }

        report = build_report(calendar=calendar)

        self.assertEqual(report["upcoming_events"]["status"], "stale")
        self.assertIsNone(report["upcoming_events"]["fetched_at_utc"])
        self.assertEqual(
            report["upcoming_events"]["last_error"],
            "No calendar snapshot has been fetched.",
        )
        self.assertTrue(
            any(
                item["item"] == "fetched_at_utc"
                for item in report["missing_evidence"]
                if item["system"] == "newswithwilly_calendar"
            )
        )

    def test_recent_completed_release_near_volatility_expansion_is_reported(self):
        event_timestamp = NOW - timedelta(hours=2)
        market = make_market_report(
            phase="range_expansion",
            volatility="expanding",
            latest_timestamp=(NOW - timedelta(hours=1, minutes=30)).isoformat(),
        )
        calendar = make_calendar_report(
            [
                make_event(
                    "Nonfarm Payrolls",
                    timestamp=event_timestamp.isoformat(),
                    actual="150K",
                )
            ]
        )
        report = build_report(market=market, calendar=calendar)
        relationship = next(
            item
            for item in report["cross_system_relationships"]
            if item["relationship"] == "volatility_expansion_near_scheduled_event_with_actual"
        )

        self.assertEqual(relationship["classification"], "temporal_proximity")
        self.assertIn("no causal relationship", relationship["description"])

    def test_market_structure_and_yield_directions_are_compared_descriptively(self):
        macro = make_macro_report()
        for item in macro["supporting_evidence"]:
            if item["metric"] == "nominal_10_year_treasury_yield":
                change = item["calculated_changes"]["previous_observation"]
                change["direction"] = "falling"
                change["absolute_change"] = -0.1
        report = build_report(macro=macro)
        relationship = next(
            item
            for item in report["cross_system_relationships"]
            if item["relationship"] == "market_structure_and_treasury_yield_directions"
            and any(
                ref.get("measurement", {}).get("metric")
                == "nominal_10_year_treasury_yield"
                for ref in item["supporting_evidence"]
            )
        )

        self.assertEqual(
            relationship["classification"], "different_observed_directions"
        )
        self.assertIn("does not imply a causal", relationship["description"])
        self.assertTrue(report["evidence_conflicts"])

    def test_published_news_is_not_linked_causally_to_market_structure(self):
        market = make_market_report(
            phase="directional_structure",
            trend="rising",
            volatility="stable",
        )
        article = make_news_report()["items"][0]
        article["title"] = "Published geopolitical development"
        report = build_report(
            market=market,
            calendar=make_calendar_report([]),
            news=make_news_report(items=[article]),
        )

        self.assertEqual(
            report["recent_news"]["articles"][0]["evidence"]["evidence_type"],
            "published_news",
        )
        self.assertEqual(
            report["market_context"]["multi_timeframe_comparison"]["classification"],
            "aligned",
        )
        self.assertFalse(
            any(
                any(
                    evidence.get("system") == "gold_news"
                    for evidence in relationship["supporting_evidence"]
                )
                for relationship in report["cross_system_relationships"]
            )
        )

    def test_missing_each_input_system_produces_a_partial_report(self):
        for name in ("market", "macro", "calendar", "news"):
            with self.subTest(system=name):
                report = build_report(**{name: None})
                self.assertEqual(report["data_quality"]["status"], "partial")
                self.assertTrue(
                    any(item["system"] for item in report["missing_evidence"])
                )

    def test_upcoming_major_event_with_missing_macro_and_market_is_flagged(self):
        report = build_report(market=None, macro=None)
        relationship = next(
            item
            for item in report["cross_system_relationships"]
            if item["relationship"] == "high_impact_event_with_incomplete_context"
        )

        self.assertEqual(relationship["classification"], "insufficient_evidence")
        self.assertIn("market_structure_brain", relationship["description"])
        self.assertIn("macro_brain", relationship["description"])

    def test_stale_news_and_deduplication_by_reliable_article_id(self):
        article = make_news_report()["items"][0]
        duplicate = deepcopy(article)
        report = build_report(
            news=make_news_report(stale=True, items=[article, duplicate])
        )

        self.assertEqual(report["recent_news"]["status"], "stale")
        self.assertEqual(len(report["recent_news"]["articles"]), 1)
        self.assertEqual(report["recent_news"]["articles"][0]["freshness"], "stale")
        self.assertIn("Gold News feed is marked stale.", report["limitations"])

    def test_old_news_is_stale_even_when_feed_is_current(self):
        article = make_news_report()["items"][0]
        article["published_at_utc"] = (NOW - timedelta(hours=25)).isoformat()
        report = build_report(news=make_news_report(items=[article]))

        self.assertEqual(report["recent_news"]["articles"][0]["freshness"], "stale")
        self.assertEqual(report["recent_news"]["status"], "partial")

    def test_missing_timestamps_are_not_invented_or_used_for_time_comparisons(self):
        event = make_event()
        del event["timestamp_utc"]
        article = make_news_report()["items"][0]
        del article["published_at_utc"]
        report = build_report(
            calendar=make_calendar_report([event]),
            news=make_news_report(items=[article]),
        )

        self.assertEqual(report["upcoming_events"]["upcoming_events"], [])
        self.assertIsNone(report["recent_news"]["articles"][0]["age_seconds"])
        self.assertIsNone(report["recent_news"]["articles"][0]["published_at_utc"])
        self.assertTrue(
            any("timezone-aware timestamp_utc" in item["reason"] for item in report["missing_evidence"])
        )
        self.assertTrue(
            any("Publication timestamp is missing" in item["reason"] for item in report["missing_evidence"])
        )

    def test_naive_calendar_and_market_timestamps_are_not_assigned_a_timezone(self):
        event = make_event(timestamp="2026-12-09T18:00:00")
        market = make_market_report(latest_timestamp="2026-12-09T11:45:00")
        report = build_report(
            calendar=make_calendar_report([event]),
            market=market,
        )

        self.assertEqual(report["upcoming_events"]["upcoming_events"], [])
        self.assertFalse(
            any(
                item["relationship"] == "consolidation_ahead_of_scheduled_cpi"
                for item in report["cross_system_relationships"]
            )
        )
        self.assertIn(
            "M15 has no usable timezone-aware latest-candle timestamp; freshness cannot be determined.",
            report["limitations"],
        )

    def test_market_report_without_geopolitical_topic_metadata_does_not_infer_topic(self):
        report = build_report()

        self.assertTrue(
            any(
                "no explicit geopolitical topic classification" in item
                for item in report["limitations"]
            )
        )
        self.assertFalse(
            any(
                item["relationship"] == "geopolitical_news_with_unchanged_structure"
                for item in report["cross_system_relationships"]
            )
        )

    def test_invalid_root_structures_and_event_windows_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "timeframes"):
            build_report(market={"data_quality": {}})
        with self.assertRaisesRegex(ValueError, "items"):
            build_report(calendar={"is_stale": False, "fetched_at_utc": None})
        with self.assertRaisesRegex(ValueError, "positive timedelta"):
            build_report(upcoming_event_window=timedelta(0))
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            build_report(now=datetime(2026, 12, 9, 12))

    def test_output_is_json_serializable_and_deterministic(self):
        args = (
            make_market_report(),
            make_macro_report(),
            make_calendar_report([make_event()]),
            make_news_report(),
        )
        first = build_intelligence_report(*args, now=NOW)
        second = build_intelligence_report(*deepcopy(args), now=NOW)

        self.assertEqual(first, second)
        self.assertEqual(first["generated_at"], NOW.isoformat())
        self.assertIsInstance(json.dumps(first), str)


if __name__ == "__main__":
    unittest.main()
