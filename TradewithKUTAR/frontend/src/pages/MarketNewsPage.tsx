import { useCallback, useEffect, useState } from "react";

import type { MarketNewsArticle, MarketNewsResponse } from "../types";

interface Props {
  getMarketNews: () => Promise<MarketNewsResponse>;
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function MarketNewsPage({ getMarketNews }: Props) {
  const [data, setData] = useState<MarketNewsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    setError(null);
    try {
      setData(await getMarketNews());
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Could not load gold-related financial news.",
      );
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [getMarketNews]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3_900_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return (
    <section className="standard-page market-news-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> GOLD-RELATED HEADLINES</div>
          <h1>Gold News</h1>
        </div>
        <button className="quiet-button" onClick={() => void refresh()} type="button" disabled={refreshing}>
          <span className={refreshing ? "spin-mark" : ""}>↻</span>
          {refreshing ? "Refreshing" : "Refresh"}
        </button>
      </div>

      <p className="calendar-intro">
        Recent headlines about gold and key USD drivers. Entity sentiment is Marketaux’s article analysis, not an XAUUSD price forecast.
        Results cover the past week; the free plan returns up to three articles per request.
      </p>

      {error && <div className="inline-alert error-alert" role="alert">{error}</div>}
      {data?.is_stale && (
        <div className="inline-alert warning-alert" role="status">
          {data.stale_reason || "Showing saved headlines because Marketaux could not refresh."}
        </div>
      )}
      {loading && !data && (
        <div className="empty-panel"><div className="loading-ring" /><p>Loading gold-related headlines…</p></div>
      )}
      {!loading && !error && !data?.items.length && (
        <div className="calendar-empty content-card">No matching headlines were returned. Refresh later or adjust the search.</div>
      )}
      {data?.items.length ? (
        <div className="market-news-list">
          {data.items.map((article) => <NewsCard article={article} key={article.id} />)}
        </div>
      ) : null}
    </section>
  );
}

function NewsCard({ article }: { article: MarketNewsArticle }) {
  return (
    <article className="market-news-card content-card">
      <div className="market-news-meta">
        <span>{article.source}</span>
        <time dateTime={article.published_at_utc}>{formatTime(article.published_at_utc)}</time>
      </div>
      <a className="market-news-title" href={article.url} target="_blank" rel="noreferrer">
        {article.title}
      </a>
      {article.description && <p className="market-news-description">{article.description}</p>}
      {article.entities.length > 0 && (
        <div className="market-news-entities" aria-label="Article entity sentiment">
          {article.entities.map((entity) => {
            const score = entity.sentiment_score;
            const sentiment = score === null
              ? "sentiment unavailable"
              : score > 0
                ? `positive ${score.toFixed(2)}`
                : score < 0
                  ? `negative ${score.toFixed(2)}`
                  : "neutral 0.00";
            const sentimentClass = score === null ? "" : score > 0 ? "positive" : score < 0 ? "negative" : "neutral";
            return (
              <span className={`market-news-entity ${sentimentClass}`} key={`${entity.symbol}-${entity.name}`}>
                {entity.symbol || entity.name} · {sentiment}
              </span>
            );
          })}
        </div>
      )}
    </article>
  );
}

export default MarketNewsPage;
