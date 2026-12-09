from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any
from urllib.parse import urlsplit

import requests

from backend import config, storage

MARKETAUX_NEWS_URL = "https://api.marketaux.com/v1/news/all"
MARKETAUX_CACHE_KEY = f"marketaux_gold_news:v2:recent7d:{config.MARKETAUX_SEARCH}"
MAX_FREE_ARTICLES_PER_REQUEST = 3
RETRY_DELAY_SECONDS = 900


class MarketNewsError(RuntimeError):
    """Raised when Marketaux news cannot be provided."""


class MarketNewsConfigurationError(MarketNewsError):
    """Raised when the Marketaux API token is missing."""


class MarketNewsProviderError(MarketNewsError):
    """Raised when Marketaux is unavailable or returns invalid data."""


@dataclass(frozen=True)
class NewsEntity:
    symbol: str | None
    name: str
    sentiment_score: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "sentiment_score": self.sentiment_score,
        }


@dataclass(frozen=True)
class MarketNewsArticle:
    id: str
    title: str
    description: str | None
    url: str
    source: str
    published_at_utc: str
    entities: list[NewsEntity]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "url": self.url,
            "source": self.source,
            "published_at_utc": self.published_at_utc,
            "entities": [entity.to_dict() for entity in self.entities],
        }


def _published_at_utc(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MarketNewsProviderError("Marketaux returned an article without a publication time.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise MarketNewsProviderError(
            "Marketaux returned an invalid article publication time."
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _normalize_entity(value: Any) -> NewsEntity | None:
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    symbol = value.get("symbol")
    score = value.get("sentiment_score")
    if not isinstance(name, str) or not name.strip():
        return None
    if symbol is not None and not isinstance(symbol, str):
        return None
    if score is not None and (
        isinstance(score, bool)
        or not isinstance(score, (int, float))
        or not isfinite(score)
        or not -1 <= score <= 1
    ):
        return None
    return NewsEntity(
        symbol=symbol.strip() if isinstance(symbol, str) and symbol.strip() else None,
        name=name.strip(),
        sentiment_score=float(score) if score is not None else None,
    )


def _normalize_article(value: Any) -> MarketNewsArticle:
    if not isinstance(value, dict):
        raise MarketNewsProviderError("Marketaux returned an invalid news article.")
    article_id = value.get("uuid")
    title = value.get("title")
    url = value.get("url")
    source = value.get("source")
    if not isinstance(article_id, str) or not article_id.strip():
        raise MarketNewsProviderError("Marketaux returned an article without an ID.")
    if not isinstance(title, str) or not title.strip():
        raise MarketNewsProviderError("Marketaux returned an article without a title.")
    if not isinstance(url, str):
        raise MarketNewsProviderError("Marketaux returned an article without a URL.")
    parsed_url = urlsplit(url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        raise MarketNewsProviderError("Marketaux returned an invalid article URL.")
    if not isinstance(source, str) or not source.strip():
        raise MarketNewsProviderError("Marketaux returned an article without a source.")

    entities_raw = value.get("entities", [])
    if not isinstance(entities_raw, list):
        raise MarketNewsProviderError("Marketaux returned invalid article entities.")
    description = value.get("description") or value.get("snippet")
    entities = [
        entity
        for item in entities_raw
        if (entity := _normalize_entity(item)) is not None
    ]
    return MarketNewsArticle(
        id=article_id.strip(),
        title=title.strip(),
        description=description.strip() if isinstance(description, str) and description.strip() else None,
        url=url,
        source=source.strip(),
        published_at_utc=_published_at_utc(value.get("published_at")),
        entities=entities,
    )


class MarketauxNewsProvider:
    def __init__(self, *, api_token: str | None = None, session: Any = requests) -> None:
        self.api_token = config.MARKETAUX_API_TOKEN if api_token is None else api_token
        self.session = session

    def fetch(self, limit: int = MAX_FREE_ARTICLES_PER_REQUEST) -> dict[str, Any]:
        if not self.api_token:
            raise MarketNewsConfigurationError(
                "Marketaux is not configured. Add MARKETAUX_API_TOKEN to the local .env file."
            )
        if not 1 <= limit <= MAX_FREE_ARTICLES_PER_REQUEST:
            raise ValueError(
                f"Marketaux free tier allows at most {MAX_FREE_ARTICLES_PER_REQUEST} articles per request."
            )
        try:
            response = self.session.get(
                MARKETAUX_NEWS_URL,
                params={
                    "api_token": self.api_token,
                    "search": config.MARKETAUX_SEARCH,
                    "language": "en",
                    "group_similar": "true",
                    "published_after": (
                        datetime.now(timezone.utc) - timedelta(days=7)
                    ).strftime("%Y-%m-%dT%H:%M"),
                    "limit": limit,
                },
                timeout=config.MARKETAUX_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code is not None:
                raise MarketNewsProviderError(
                    f"Marketaux returned HTTP {status_code} for the news request."
                ) from exc
            raise MarketNewsProviderError("Marketaux news request failed.") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise MarketNewsProviderError("Marketaux returned invalid JSON.") from exc
        articles = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(articles, list):
            raise MarketNewsProviderError("Marketaux returned an unexpected response shape.")
        normalized = [_normalize_article(item).to_dict() for item in articles[:limit]]
        normalized.sort(key=lambda article: article["published_at_utc"], reverse=True)
        return {
            "source": "Marketaux",
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "is_stale": False,
            "items": normalized,
        }


class MarketNewsService:
    def __init__(self, provider: MarketauxNewsProvider | None = None) -> None:
        self.provider = provider or MarketauxNewsProvider()
        self._lock = threading.Lock()
        self._retry_after = 0.0
        self._last_error: str | None = None

    def feed(self, limit: int = MAX_FREE_ARTICLES_PER_REQUEST) -> dict[str, Any]:
        if not 1 <= limit <= MAX_FREE_ARTICLES_PER_REQUEST:
            raise ValueError(
                f"News limit must be between 1 and {MAX_FREE_ARTICLES_PER_REQUEST}."
            )
        with self._lock:
            cached = storage.get_news_cache(MARKETAUX_CACHE_KEY)
            now = datetime.now(timezone.utc)
            cached_at = None
            if cached:
                try:
                    cached_at = datetime.fromisoformat(
                        cached["cached_at_utc"].replace("Z", "+00:00")
                    )
                except (KeyError, TypeError, ValueError):
                    cached_at = None
                if cached_at and cached_at.tzinfo is None:
                    cached_at = cached_at.replace(tzinfo=timezone.utc)

            if (
                cached is not None
                and cached_at is not None
                and (now - cached_at).total_seconds() < config.MARKETAUX_CACHE_TTL_SECONDS
            ):
                return {
                    **cached,
                    "is_stale": False,
                    "items": cached.get("items", [])[:limit],
                }

            if self._last_error and time.monotonic() < self._retry_after:
                if cached is None:
                    raise MarketNewsProviderError(self._last_error)
                return {
                    **cached,
                    "is_stale": True,
                    "stale_reason": self._last_error,
                    "items": cached.get("items", [])[:limit],
                }

            try:
                payload = self.provider.fetch(limit)
            except MarketNewsError as exc:
                self._last_error = str(exc)
                self._retry_after = time.monotonic() + RETRY_DELAY_SECONDS
                if cached is None:
                    raise
                return {
                    **cached,
                    "is_stale": True,
                    "stale_reason": self._last_error,
                    "items": cached.get("items", [])[:limit],
                }

            self._last_error = None
            self._retry_after = 0.0
            storage.save_news_cache(MARKETAUX_CACHE_KEY, payload)
            return {**payload, "items": payload["items"][:limit]}


market_news_service = MarketNewsService()
