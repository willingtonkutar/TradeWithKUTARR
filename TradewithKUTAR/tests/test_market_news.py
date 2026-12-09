import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from backend import config, storage
from backend.market_news import (
    MARKETAUX_CACHE_KEY,
    MAX_FREE_ARTICLES_PER_REQUEST,
    MarketNewsConfigurationError,
    MarketNewsProviderError,
    MarketNewsService,
    MarketauxNewsProvider,
)


ARTICLE = {
    "uuid": "article-1",
    "title": "Gold prices react to inflation data",
    "description": "A sample description.",
    "snippet": "A sample snippet.",
    "url": "https://example.test/gold-news",
    "source": "example.test",
    "published_at": "2026-12-07T08:30:00Z",
    "entities": [
        {
            "symbol": "USD",
            "name": "US Dollar",
            "sentiment_score": -0.25,
        }
    ],
}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append((url, params, timeout))
        return FakeResponse(self.payload)


class FakeProvider:
    def __init__(self, payload=None, error=None):
        self.payload = payload or {
            "source": "Marketaux",
            "fetched_at_utc": "2026-12-07T08:30:00+00:00",
            "is_stale": False,
            "items": [],
        }
        self.error = error
        self.calls = 0

    def fetch(self, limit):
        self.calls += 1
        if self.error:
            raise self.error
        return {**self.payload, "items": self.payload["items"][:limit]}


class MarketNewsTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "mentor.sqlite3"
        self.database_patch = patch.object(config, "DATABASE_PATH", self.database_path)
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)

    def test_marketaux_articles_are_normalized_with_entity_sentiment(self):
        session = FakeSession({"meta": {"returned": 1}, "data": [ARTICLE]})
        provider = MarketauxNewsProvider(api_token="test-token", session=session)

        payload = provider.fetch()
        article = payload["items"][0]

        self.assertEqual(payload["source"], "Marketaux")
        self.assertEqual(article["id"], "article-1")
        self.assertEqual(article["published_at_utc"], "2026-12-07T08:30:00+00:00")
        self.assertEqual(article["entities"][0]["symbol"], "USD")
        self.assertEqual(article["entities"][0]["sentiment_score"], -0.25)
        self.assertEqual(session.calls[0][1]["api_token"], "test-token")
        self.assertEqual(session.calls[0][1]["limit"], 3)
        self.assertEqual(session.calls[0][1]["search"], config.MARKETAUX_SEARCH)
        published_after = datetime.strptime(
            session.calls[0][1]["published_after"],
            "%Y-%m-%dT%H:%M",
        ).replace(tzinfo=timezone.utc)
        self.assertAlmostEqual(
            (published_after - (datetime.now(timezone.utc) - timedelta(days=7))).total_seconds(),
            0,
            delta=60,
        )

    def test_marketaux_articles_are_sorted_newest_first(self):
        older_article = {**ARTICLE, "uuid": "article-older", "published_at": "2026-12-06T08:30:00Z"}
        session = FakeSession({"data": [older_article, ARTICLE]})
        provider = MarketauxNewsProvider(api_token="test-token", session=session)

        payload = provider.fetch()

        self.assertEqual(
            [article["id"] for article in payload["items"]],
            ["article-1", "article-older"],
        )

    def test_marketaux_requires_token_and_enforces_free_tier_limit(self):
        with self.assertRaises(MarketNewsConfigurationError):
            MarketauxNewsProvider(api_token="").fetch()

        with self.assertRaises(ValueError):
            MarketauxNewsProvider(api_token="test-token").fetch(
                MAX_FREE_ARTICLES_PER_REQUEST + 1
            )

    def test_marketaux_rejects_malformed_response_and_unsafe_article_url(self):
        malformed = MarketauxNewsProvider(
            api_token="test-token",
            session=FakeSession({"items": []}),
        )
        with self.assertRaises(MarketNewsProviderError):
            malformed.fetch()

        unsafe_article = {**ARTICLE, "url": "javascript:alert(1)"}
        unsafe = MarketauxNewsProvider(
            api_token="test-token",
            session=FakeSession({"data": [unsafe_article]}),
        )
        with self.assertRaises(MarketNewsProviderError):
            unsafe.fetch()

    def test_service_reuses_persisted_cache_before_calling_provider(self):
        provider = FakeProvider(
            {
                "source": "Marketaux",
                "fetched_at_utc": "2026-12-07T08:30:00+00:00",
                "is_stale": False,
                "items": [{"id": "article-1"}, {"id": "article-2"}],
            }
        )
        first = MarketNewsService(provider).feed()
        second_provider = FakeProvider()
        second = MarketNewsService(second_provider).feed(limit=1)

        self.assertEqual(provider.calls, 1)
        self.assertEqual(second_provider.calls, 0)
        self.assertFalse(first["is_stale"])
        self.assertEqual(len(second["items"]), 1)

    def test_service_uses_marked_stale_cache_when_provider_fails(self):
        storage.save_news_cache(
            MARKETAUX_CACHE_KEY,
            {
                "source": "Marketaux",
                "fetched_at_utc": "2026-12-01T08:30:00+00:00",
                "is_stale": False,
                "items": [{"id": "cached-article"}],
            },
        )
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute(
                "UPDATE news_cache SET fetched_at_utc = ? WHERE endpoint = ?",
                ("2000-01-01T00:00:00+00:00", MARKETAUX_CACHE_KEY),
            )
            connection.commit()
        finally:
            connection.close()

        service = MarketNewsService(
            FakeProvider(error=MarketNewsProviderError("provider unavailable"))
        )
        payload = service.feed()

        self.assertTrue(payload["is_stale"])
        self.assertEqual(payload["stale_reason"], "provider unavailable")
        self.assertEqual(payload["items"][0]["id"], "cached-article")

    def test_service_reports_provider_error_when_no_cache_exists(self):
        service = MarketNewsService(
            FakeProvider(error=MarketNewsProviderError("provider unavailable"))
        )

        with self.assertRaises(MarketNewsProviderError):
            service.feed()


if __name__ == "__main__":
    unittest.main()
