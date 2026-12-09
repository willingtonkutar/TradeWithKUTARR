import type {
  LatestIntelligenceResponse,
  MacroMetricEvidence,
  MarketSnapshot,
  TimeframeIntelligence,
} from "../types";
import {
  StatePanel,
  WorkspaceHeader,
} from "../components/WorkspacePrimitives";

interface Props {
  snapshot: MarketSnapshot | null;
  loading: boolean;
  error: string | null;
  lastUpdated: string | null;
  onRefresh: () => void;
  onAskMentor: () => void;
  onOpenIntelligence: () => void;
  intelligence: LatestIntelligenceResponse | null;
  intelligenceLoading: boolean;
  intelligenceError: string | null;
  onRefreshIntelligence: () => void;
}

function label(value: string): string {
  return value.replaceAll("_", " ");
}

function Sparkline({ snapshot }: { snapshot: MarketSnapshot }) {
  const closes = snapshot.latest_candles.map((candle) => candle.close);
  if (closes.length < 2) return <div className="chart-empty">More candles are needed to draw a chart.</div>;
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const spread = max - min || 1;
  const points = closes
    .map((close, index) => {
      const x = 8 + (index / (closes.length - 1)) * 484;
      const y = 110 - ((close - min) / spread) * 92;
      return `${x},${y}`;
    })
    .join(" ");
  const rising = closes[closes.length - 1] >= closes[0];
  return (
    <svg className="sparkline" viewBox="0 0 500 124" role="img" aria-label="Recent completed M15 candle closes">
      <defs>
        <linearGradient id="chartFill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor={rising ? "#83d6bd" : "#e5a56d"} stopOpacity=".24" />
          <stop offset="100%" stopColor={rising ? "#83d6bd" : "#e5a56d"} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`M ${points} L 492,118 L 8,118 Z`} fill="url(#chartFill)" />
      <polyline
        points={points}
        fill="none"
        stroke={rising ? "#83d6bd" : "#e5a56d"}
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <line x1="8" x2="492" y1="118" y2="118" stroke="#242b35" />
    </svg>
  );
}

function OverviewPage({
  snapshot,
  loading,
  error,
  lastUpdated,
  onRefresh,
  onAskMentor,
  onOpenIntelligence,
  intelligence,
  intelligenceLoading,
  intelligenceError,
  onRefreshIntelligence,
}: Props) {
  if (!snapshot) {
    return (
      <section className="standard-page">
        <WorkspaceHeader
          eyebrow="WORKSPACE"
          title="Market Overview"
          actions={
            <button
              className="quiet-button"
              onClick={onRefresh}
              type="button"
              disabled={loading}
            >
              <span className={loading ? "spin-mark" : ""}>↻</span>
              {loading ? "Refreshing" : "Refresh"}
            </button>
          }
        />
        {error ? (
          <div className="empty-panel error-panel">
            <span className="empty-icon">!</span>
            <h2>Market data is not available</h2>
            <p>{error}</p>
            <button className="primary-button" onClick={onRefresh} type="button">Retry connection</button>
          </div>
        ) : (
          <div className="empty-panel"><div className="loading-ring" /><p>Loading completed M15 candles…</p></div>
        )}
        <OverviewIntelligenceSummary
          intelligence={intelligence}
          loading={intelligenceLoading}
          error={intelligenceError}
          onRefresh={onRefreshIntelligence}
          onOpenIntelligence={onOpenIntelligence}
        />
      </section>
    );
  }

  const state = snapshot.market_state;
  const volume = state.volume;
  const relativeVolume =
    volume.relative_to_baseline === null ? "—" : `${volume.relative_to_baseline.toFixed(2)}×`;
  const immediateOverlap = state.immediate_behavior.range_overlap_ratio;
  const immediateNote = `${state.immediate_behavior.up_closes ?? 0} rising · ${
    state.immediate_behavior.down_closes ?? 0
  } falling · ${
    immediateOverlap === null || immediateOverlap === undefined
      ? "no overlap read"
      : `${(immediateOverlap * 100).toFixed(0)}% overlap`
  }`;
  const expansion =
    state.range_expansion_ratio === null ? "—" : `${state.range_expansion_ratio.toFixed(2)}×`;
  const progress = state.price_progress.net_change;
  const evidence = [
    ...state.evidence,
    ...state.price_progress.evidence,
    ...state.evidence_alignment.evidence,
  ];

  return (
    <section className="standard-page">
      <WorkspaceHeader
        eyebrow="WORKSPACE"
        title="Market Overview"
        actions={
          <button
            className="quiet-button"
            onClick={onRefresh}
            type="button"
            disabled={loading}
          >
            <span className={loading ? "spin-mark" : ""}>↻</span>
            {loading ? "Refreshing" : "Refresh"}
          </button>
        }
      />
      {error && <div className="inline-alert warning-alert">Showing the last successful snapshot. Refresh failed: {error}</div>}

      <div className="overview-intro">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> MARKET SNAPSHOT</div>
          <h1>{snapshot.symbol}<span className="heading-timeframe">· M15</span></h1>
          <p>Phase: {label(state.phase)} · Completed candles only · No trade instructions.</p>
        </div>
        <div className="snapshot-freshness">
          <span className="status-bead good" />
          <span>Last completed candle</span>
          <strong>{lastUpdated ?? "—"}</strong>
        </div>
      </div>

      <div className="metric-grid">
        <MetricCard
          label="STRUCTURAL DIRECTION"
          value={label(state.structural_direction.direction)}
          note={label(state.structural_direction.classification)}
          mark="◉"
          accent="mint"
        />
        <MetricCard
          label="IMMEDIATE BEHAVIOUR"
          value={label(state.immediate_behavior.classification)}
          note={immediateNote}
          mark="⌁"
          accent="blue"
        />
        <MetricCard
          label="VOLATILITY"
          value={label(state.volatility.classification)}
          note={`${expansion} latest range vs previous 20`}
          mark="▥"
          accent="gold"
        />
        <MetricCard
          label="EVIDENCE ALIGNMENT"
          value={label(state.evidence_alignment.classification)}
          note={state.evidence_alignment.evidence[0] ?? "Not enough evidence to compare dimensions."}
          mark="↗"
          accent="lavender"
        />
      </div>

      <div className="overview-grid">
        <article className="content-card price-card">
          <div className="card-heading">
            <div>
              <span className="card-kicker">PRICE BEHAVIOUR</span>
              <h2>Recent M15 closes</h2>
            </div>
            <span className="chart-timeframe">COMPLETED BARS</span>
          </div>
          <Sparkline snapshot={snapshot} />
          <div className="chart-footer">
            <span>{snapshot.latest_candles.length} latest candles</span>
            <strong>{snapshot.latest_candles.at(-1)?.close.toFixed(2) ?? "—"}</strong>
          </div>
          <p className="progress-summary">
            Progress over {state.price_progress.lookback_candles} candles: {label(state.price_progress.direction)}
            {progress === null ? "" : ` · ${progress > 0 ? "+" : ""}${progress.toFixed(5)}`}
            {state.price_progress.directional_efficiency === null
              ? ""
              : ` · ${state.price_progress.directional_efficiency.toFixed(0)}% directional efficiency`}
          </p>
        </article>

        <article className="content-card observations-card">
          <div className="card-heading">
            <div>
              <span className="card-kicker">MEASUREMENTS & ALIGNMENT</span>
              <h2>What the evidence shows</h2>
            </div>
            <span className="observation-count">{evidence.length}</span>
          </div>
          {evidence.length > 0 ? (
            <ul className="overview-evidence">
              {evidence.map((item, index) => (
                <li key={`${index}-${item}`}>
                  <span className="evidence-index">{String(index + 1).padStart(2, "0")}</span>
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted-copy">No notable observations are available yet.</p>
          )}
        </article>
      </div>

      <div className="tick-volume-note">
        <span className="note-icon">i</span>
        <span>
          MT5 tick volume: {relativeVolume} of the recent baseline ({label(volume.classification)}). {volume.note}
        </span>
        <button className="text-button" onClick={onAskMentor} type="button">Ask about this <span>↗</span></button>
      </div>
      <OverviewIntelligenceSummary
        intelligence={intelligence}
        loading={intelligenceLoading}
        error={intelligenceError}
        onRefresh={onRefreshIntelligence}
        onOpenIntelligence={onOpenIntelligence}
      />
      <div className="overview-footnote">
        <span>Market context only · XAUUSD · M15</span>
        <span>{snapshot.candles_used} completed candles · Refreshed automatically every minute</span>
      </div>
    </section>
  );
}

function formatValue(value: number | null, unit: string | null): string {
  if (value === null) return "Unavailable";
  return `${value.toLocaleString()}${unit ? ` ${unit}` : ""}`;
}

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return "Timestamp unknown";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function timeframeSummary(
  timeframe: string,
  evidence: TimeframeIntelligence | undefined,
) {
  return (
    <div className="overview-timeframe-row" key={timeframe}>
      <strong>{timeframe}</strong>
      {evidence ? (
        <span>
          {label(evidence.structure.trend)} · {label(evidence.price_behavior.phase)}
        </span>
      ) : (
        <span>Evidence unavailable</span>
      )}
      <span className="overview-timeframe-status">
        {evidence ? label(evidence.data_status) : "not supplied"}
      </span>
    </div>
  );
}

function latestObservation(metric: MacroMetricEvidence | undefined): string {
  const observation = metric?.observations[0];
  if (!observation) return "No measurement supplied";
  return `${formatValue(observation.value, observation.unit)} · ${
    observation.observation_period ?? "period unknown"
  }`;
}

function OverviewIntelligenceSummary({
  intelligence,
  loading,
  error,
  onRefresh,
  onOpenIntelligence,
}: {
  intelligence: LatestIntelligenceResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onOpenIntelligence: () => void;
}) {
  const report = intelligence?.report;
  const metrics = report?.macro_context.metric_observations ?? [];
  const metric = (name: string) => metrics.find((item) => item.metric === name);
  const events = report?.upcoming_events.upcoming_events ?? [];
  const articles = report?.recent_news.articles ?? [];

  return (
    <section className="overview-intelligence-preview" aria-labelledby="overview-intelligence-title">
      <div className="overview-preview-heading">
        <div>
          <span className="card-kicker">LATEST SAVED EVIDENCE</span>
          <h2 id="overview-intelligence-title">Unified intelligence overview</h2>
        </div>
        <div className="overview-intelligence-actions">
          <button
            className="quiet-button"
            onClick={onRefresh}
            type="button"
            disabled={loading}
          >
            <span className={loading ? "spin-mark" : ""}>↻</span>
            {loading ? "Loading" : "Refresh"}
          </button>
          <button className="text-button" onClick={onOpenIntelligence} type="button">
            Open Intelligence <span>↗</span>
          </button>
        </div>
      </div>

      {error && (
        <StatePanel
          kind="error"
          title="Saved intelligence could not be loaded"
          description={error}
          action={
            <button className="quiet-button" onClick={onRefresh} type="button">
              Retry
            </button>
          }
        />
      )}
      {loading && !intelligence && (
        <StatePanel
          kind="loading"
          title="Loading saved report"
          description="This read-only request does not recollect market or macro sources."
        />
      )}
      {intelligence && !report && (
        <StatePanel
          kind="unavailable"
          title="No saved unified report"
          description={intelligence.reason ?? "A report is stored with a Mentor response."}
        />
      )}
      {report && (
        <>
          {(intelligence.status !== "available" || intelligence.freshness !== "fresh") && (
            <StatePanel
              kind={intelligence.freshness === "stale" ? "unavailable" : "empty"}
              title={
                intelligence.freshness === "stale"
                  ? "Saved evidence is stale"
                  : `Report status: ${label(intelligence.status)}`
              }
              description={
                intelligence.reason ??
                "Some source evidence may be incomplete or unavailable."
              }
            />
          )}
          <div className="overview-report-meta">
            <span>Generated {formatTimestamp(intelligence.generated_at_utc)}</span>
            <span>Saved {formatTimestamp(intelligence.captured_at_utc)}</span>
            <span>Retrieved {formatTimestamp(intelligence.retrieved_at_utc)}</span>
            <span>Freshness: {label(intelligence.freshness)}</span>
          </div>
          <div className="overview-preview-grid">
            <article className="overview-report-card content-card">
              <span className="card-kicker">MARKET STRUCTURE</span>
              <h3>{report.market_context.symbol ?? "Market symbol not reported"}</h3>
              {(["D1", "H4", "M15"] as const).map((frame) =>
                timeframeSummary(frame, report.market_context.timeframes[frame]),
              )}
              {report.market_context.multi_timeframe_comparison && (
                <p className="overview-report-description">
                  {report.market_context.multi_timeframe_comparison.summary}
                </p>
              )}
            </article>

            <article className="overview-report-card content-card">
              <span className="card-kicker">MACRO OBSERVATIONS</span>
              <h3>{label(report.macro_context.status)}</h3>
              <div className="overview-measurement-row">
                <span>Nominal 10-year Treasury</span>
                <strong>{latestObservation(metric("nominal_10_year_treasury_yield"))}</strong>
              </div>
              <div className="overview-measurement-row">
                <span>Real 10-year Treasury</span>
                <strong>{latestObservation(metric("real_10_year_treasury_yield"))}</strong>
              </div>
              <div className="overview-measurement-row">
                <span>Headline CPI</span>
                <strong>{latestObservation(metric("cpi_all_items_seasonally_adjusted"))}</strong>
              </div>
              <div className="overview-measurement-row">
                <span>Core CPI</span>
                <strong>{latestObservation(metric("core_cpi_seasonally_adjusted"))}</strong>
              </div>
              <div className="overview-measurement-row">
                <span>Nonfarm payrolls</span>
                <strong>
                  {latestObservation(metric("total_nonfarm_payrolls_seasonally_adjusted"))}
                </strong>
              </div>
              <div className="overview-measurement-row">
                <span>Unemployment rate</span>
                <strong>
                  {latestObservation(metric("unemployment_rate_seasonally_adjusted"))}
                </strong>
              </div>
              <div className="overview-measurement-row">
                <span>Average hourly earnings</span>
                <strong>
                  {latestObservation(metric("average_hourly_earnings_total_private_seasonally_adjusted"))}
                </strong>
              </div>
            </article>

            <article className="overview-report-card content-card">
              <span className="card-kicker">SCHEDULED EVENTS</span>
              <h3>{label(report.upcoming_events.status)}</h3>
              {events.length > 0 ? (
                <ul className="overview-compact-list">
                  {events.slice(0, 3).map((event, index) => (
                    <li key={`${event.identifier}-${index}`}>
                      <strong>{event.name}</strong>
                      <span>{event.currency} · {formatTimestamp(event.timestamp)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="overview-report-description">
                  {report.upcoming_events.status === "unavailable"
                    ? "Calendar evidence unavailable."
                    : "No qualifying upcoming events were reported."}
                </p>
              )}
            </article>

            <article className="overview-report-card content-card">
              <span className="card-kicker">PUBLISHED GOLD NEWS</span>
              <h3>{label(report.recent_news.status)}</h3>
              {articles.length > 0 ? (
                <ul className="overview-compact-list">
                  {articles.slice(0, 3).map((article, index) => (
                    <li key={`${article.id}-${index}`}>
                      <strong>{article.title}</strong>
                      <span>{article.source ?? "Source unknown"} · {formatTimestamp(article.published_at_utc)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="overview-report-description">
                  {report.recent_news.status === "unavailable"
                    ? "Gold News evidence unavailable."
                    : "No recent articles were reported."}
                </p>
              )}
            </article>

            <article className="overview-report-card overview-unified-card content-card">
              <span className="card-kicker">UNIFIED INTELLIGENCE ENGINE</span>
              <h3>{label(report.data_quality.status)} evidence quality</h3>
              <p>
                {report.cross_system_relationships.length} cross-source observations ·{" "}
                {report.missing_evidence.length} missing evidence items ·{" "}
                {report.limitations.length} limitations
              </p>
              <p className="overview-report-description">
                Cross-source observations are derived relationships, not proof of causation.
              </p>
            </article>
          </div>
        </>
      )}
    </section>
  );
}

function MetricCard({
  label: title,
  value,
  note,
  mark,
  accent,
}: {
  label: string;
  value: string;
  note: string;
  mark: string;
  accent: string;
}) {
  return (
    <article className={`metric-card accent-${accent}`}>
      <div className="metric-topline">
        <span>{title}</span>
        <span className="metric-mark">{mark}</span>
      </div>
      <strong className="metric-value">{value}</strong>
      <span className="metric-note">{note}</span>
    </article>
  );
}

export default OverviewPage;
