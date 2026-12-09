import type { ReactNode } from "react";
import type {
  IntelligenceRelationship,
  LatestIntelligenceResponse,
  MacroMetricEvidence,
  MacroObservation,
  TimeframeIntelligence,
  UnifiedIntelligenceReport,
} from "../types";
import { StatePanel, WorkspaceHeader } from "../components/WorkspacePrimitives";

interface Props {
  intelligence: LatestIntelligenceResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}

const TIMEFRAMES = ["D1", "H4", "M15"] as const;

const MACRO_GROUPS = [
  {
    title: "Treasury yields",
    metrics: [
      ["nominal_10_year_treasury_yield", "Nominal 10-year yield"],
      ["real_10_year_treasury_yield", "Real 10-year yield"],
    ],
  },
  {
    title: "Inflation",
    metrics: [
      ["cpi_all_items_seasonally_adjusted", "Headline CPI"],
      ["core_cpi_seasonally_adjusted", "Core CPI"],
    ],
  },
  {
    title: "Employment",
    metrics: [
      ["total_nonfarm_payrolls_seasonally_adjusted", "Nonfarm payrolls"],
      ["unemployment_rate_seasonally_adjusted", "Unemployment rate"],
      ["average_hourly_earnings_total_private_seasonally_adjusted", "Average hourly earnings"],
    ],
  },
] as const;

function label(value: string | null | undefined, fallback = "Not reported"): string {
  if (!value) return fallback;
  return value.replaceAll("_", " ");
}

function statusClass(value: string | null | undefined): string {
  return (value ?? "unknown").toLowerCase().replace(/[^a-z0-9-]/g, "-");
}

function timestamp(value: string | null | undefined): string {
  if (!value) return "Timestamp unavailable";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function valueText(value: unknown, fallback = "Not reported"): string {
  if (typeof value === "string" && value.trim()) return value;
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return fallback;
}

function reportRelationship(
  environment: Record<string, unknown> | null,
  key: string,
): Record<string, unknown> | null {
  return environment ? record(environment[key]) : null;
}

function relationshipDescription(
  environment: Record<string, unknown> | null,
  key: string,
): string | null {
  const relationship = reportRelationship(environment, key);
  return typeof relationship?.description === "string"
    ? relationship.description
    : null;
}

function evidenceKind(value: string): string {
  if (value === "temporal_proximity") return "Temporal proximity";
  if (value === "same_observed_direction") return "Same observed direction";
  if (value === "different_observed_directions") return "Different observed directions";
  if (value === "insufficient_evidence") return "Insufficient evidence";
  return label(value);
}

function StatusTag({ value }: { value: string }) {
  return (
    <span className={`editorial-status status-${statusClass(value)}`}>
      {label(value)}
    </span>
  );
}

function ReportHeader({
  intelligence,
}: {
  intelligence: LatestIntelligenceResponse;
}) {
  const generationTime =
    intelligence.generated_at_utc ?? intelligence.report?.generated_at ?? null;

  return (
    <>
      <div className="editorial-report-meta">
        <div>
          <span>REPORT GENERATED</span>
          <strong>{generationTime ? timestamp(generationTime) : "Not recorded"}</strong>
        </div>
        <div>
          <span>RETRIEVED</span>
          <strong>{timestamp(intelligence.retrieved_at_utc)}</strong>
        </div>
        <div>
          <span>REPORT STATUS</span>
          <StatusTag value={intelligence.status} />
        </div>
        <div>
          <span>DATA QUALITY</span>
          <StatusTag value={intelligence.data_quality_status} />
        </div>
      </div>
      {intelligence.freshness === "stale" && (
        <div className="editorial-warning" role="status">
          This saved report is stale. Refresh retrieves the latest saved report; it does not recollect sources.
        </div>
      )}
      {intelligence.status === "partial" && (
        <div className="editorial-warning" role="status">
          The report is partial. Unavailable and incomplete evidence is identified in the sections below.
        </div>
      )}
      {intelligence.freshness === "unknown" && (
        <div className="editorial-warning" role="status">
          Report freshness is unknown because a usable generation timestamp is not available.
        </div>
      )}
    </>
  );
}

function ExecutiveSummary({ report }: { report: UnifiedIntelligenceReport }) {
  const m15 = report.market_context.timeframes.M15;
  const marketSituation = m15
    ? `The M15 report records ${label(m15.structure.trend)} structure and a ${label(m15.price_behavior.phase)} phase.`
    : "The report does not include M15 observations.";
  const structuralContext = report.market_context.multi_timeframe_comparison?.summary ??
    "No multi-timeframe comparison was supplied.";
  const macroSummaries = [
    relationshipDescription(report.macro_context.interest_rate_environment, "yield_relationship"),
    relationshipDescription(
      report.macro_context.inflation_environment,
      "headline_core_monthly_comparison",
    ),
    relationshipDescription(report.macro_context.employment_environment, "employment_alignment"),
  ].filter((item): item is string => item !== null);
  const events = report.upcoming_events.upcoming_events;
  const articles = report.recent_news.articles;

  return (
    <section className="editorial-section" aria-labelledby="executive-summary-title">
      <SectionHeading
        number="01"
        title="Executive summary"
        id="executive-summary-title"
        description="A factual reading of the saved report. No additional AI narrative or frontend analysis is generated."
      />
      <div className="editorial-summary-grid">
        <SummaryItem title="Market situation">
          <p>{marketSituation}</p>
          <p className="editorial-muted">
            Market evidence status: {label(report.market_context.status)}.
          </p>
        </SummaryItem>
        <SummaryItem title="Structural context">
          <p>{structuralContext}</p>
          <p className="editorial-muted">
            Symbol: {report.market_context.symbol ?? "Not reported"}.
          </p>
        </SummaryItem>
        <SummaryItem title="Macroeconomic context">
          {macroSummaries.length > 0 ? (
            <ul>{macroSummaries.map((summary, index) => <li key={`${index}-${summary}`}>{summary}</li>)}</ul>
          ) : (
            <p>No Macro Brain summaries were supplied.</p>
          )}
          <p className="editorial-muted">
            Macro evidence status: {label(report.macro_context.status)}.
          </p>
        </SummaryItem>
        <SummaryItem title="Events and published news">
          <p>
            {events.length} scheduled calendar event{events.length === 1 ? "" : "s"} and{" "}
            {articles.length} published news article{articles.length === 1 ? "" : "s"} are in this report.
          </p>
          <p className="editorial-muted">
            Scheduled events and published articles are kept separate below.
          </p>
        </SummaryItem>
        <SummaryItem title="Combined observations">
          {report.cross_system_relationships.length > 0 ? (
            <ul>
              {report.cross_system_relationships.map((item, index) => (
                <li key={`${item.relationship ?? "observation"}-${index}`}>
                  {item.description ?? "No description was supplied."}
                </li>
              ))}
            </ul>
          ) : (
            <p>No cross-source observations were supplied.</p>
          )}
        </SummaryItem>
        <SummaryItem title="Unresolved questions">
          {report.missing_evidence.length > 0 ? (
            <ul>
              {report.missing_evidence.map((item, index) => (
                <li key={`${item.system}-${item.item}-${index}`}>
                  {label(item.system)} — {label(item.item)}: {item.reason}
                </li>
              ))}
            </ul>
          ) : (
            <p>No missing evidence was recorded in the report.</p>
          )}
        </SummaryItem>
      </div>
    </section>
  );
}

function SectionHeading({
  number,
  title,
  id,
  description,
}: {
  number: string;
  title: string;
  id: string;
  description?: string;
}) {
  return (
    <header className="editorial-section-heading">
      <span className="editorial-section-number">{number}</span>
      <div>
        <h2 id={id}>{title}</h2>
        {description && <p>{description}</p>}
      </div>
    </header>
  );
}

function SummaryItem({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <article className="editorial-summary-item">
      <h3>{title}</h3>
      {children}
    </article>
  );
}

function MarketStructureSection({ report }: { report: UnifiedIntelligenceReport }) {
  const comparison = report.market_context.multi_timeframe_comparison;

  return (
    <section className="editorial-section" aria-labelledby="market-structure-title">
      <SectionHeading
        number="02"
        title="Market structure"
        id="market-structure-title"
        description="Completed-candle observations from the Market Structure Brain. Timeframe agreement is stated only when present in the report."
      />
      <div className="editorial-context-line">
        <span>Market status</span>
        <StatusTag value={report.market_context.status} />
        {report.market_context.source_report_generated_at && (
          <span>Source report generated {timestamp(report.market_context.source_report_generated_at)}</span>
        )}
      </div>
      {comparison && (
        <div className="editorial-comparison">
          <span>Multi-timeframe comparison · {label(comparison.classification)}</span>
          <p>{comparison.summary}</p>
        </div>
      )}
      <div className="editorial-timeframes">
        {TIMEFRAMES.map((timeframe) => (
          <TimeframeSubsection
            key={timeframe}
            timeframe={timeframe}
            evidence={report.market_context.timeframes[timeframe]}
          />
        ))}
      </div>
    </section>
  );
}

function TimeframeSubsection({
  timeframe,
  evidence,
}: {
  timeframe: string;
  evidence: TimeframeIntelligence | undefined;
}) {
  if (!evidence) {
    return (
      <article className="editorial-timeframe">
        <div className="editorial-timeframe-heading">
          <h3>{timeframe}</h3>
          <StatusTag value="unavailable" />
        </div>
        <p>No timeframe report was supplied.</p>
      </article>
    );
  }

  const priceBehaviorEvidence = evidence.price_behavior.evidence ?? [];
  const completedCandle = evidence.latest_completed_candle;
  const limitations = evidence.data_quality?.limitations ?? [];

  return (
    <article className="editorial-timeframe">
      <div className="editorial-timeframe-heading">
        <h3>{timeframe}</h3>
        <StatusTag value={evidence.data_status} />
      </div>
      <dl className="editorial-fact-list">
        <div>
          <dt>Structural classification</dt>
          <dd>{label(evidence.structure.classification)}</dd>
        </div>
        <div>
          <dt>Trend</dt>
          <dd>{label(evidence.structure.trend)}</dd>
        </div>
        <div>
          <dt>Price behaviour</dt>
          <dd>{label(evidence.price_behavior.phase)}</dd>
        </div>
        <div>
          <dt>Immediate behaviour</dt>
          <dd>{label(evidence.price_behavior.immediate_behavior?.classification)}</dd>
        </div>
        <div>
          <dt>Volatility</dt>
          <dd>{label(evidence.price_behavior.volatility?.classification)}</dd>
        </div>
        <div>
          <dt>Net price progress</dt>
          <dd>
            {evidence.price_behavior.price_progress
              ? `${label(evidence.price_behavior.price_progress.direction)} · ${
                  evidence.price_behavior.price_progress.net_change === null
                    ? "change unavailable"
                    : evidence.price_behavior.price_progress.net_change.toLocaleString()
                }`
              : "Not reported"}
          </dd>
        </div>
        <div>
          <dt>Latest completed candle</dt>
          <dd>{completedCandle ? timestamp(completedCandle.time_utc) : "Unavailable"}</dd>
        </div>
      </dl>
      {evidence.structure.recent_sequence && (
        <p className="editorial-observation">
          Swing sequence: highs {label(evidence.structure.recent_sequence.highs)}; lows{" "}
          {label(evidence.structure.recent_sequence.lows)}.
        </p>
      )}
      {evidence.structure.evidence.length > 0 && (
        <ObservationList title="Structure observations" items={evidence.structure.evidence} />
      )}
      {priceBehaviorEvidence.length > 0 && (
        <ObservationList title="Price behaviour observations" items={priceBehaviorEvidence} />
      )}
      {limitations.length > 0 && (
        <ul className="editorial-limitations-inline">
          {limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
        </ul>
      )}
      <details className="editorial-details">
        <summary>Source references and swing points</summary>
        <div className="editorial-detail-content">
          <p>
            Source: {evidence.evidence.source} · Identifier:{" "}
            {evidence.evidence.identifier ?? "Not reported"} · Timeframe:{" "}
            {evidence.evidence.timeframe}
          </p>
          <p>
            Evidence timestamp: {timestamp(evidence.evidence.timestamp)} · Observation period:{" "}
            {evidence.evidence.observation_period ?? "Not reported"} · Freshness:{" "}
            {label(evidence.evidence.freshness)}
          </p>
          <StructuredReferences items={[evidence.evidence]} />
          <SwingPoints title="Swing highs" items={evidence.structure.swing_highs ?? []} />
          <SwingPoints title="Swing lows" items={evidence.structure.swing_lows ?? []} />
        </div>
      </details>
    </article>
  );
}

function ObservationList({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="editorial-observation-block">
      <h4>{title}</h4>
      <ul>{items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>
    </div>
  );
}

function SwingPoints({
  title,
  items,
}: {
  title: string;
  items: Array<{ time_utc: string; price: number }>;
}) {
  return (
    <div className="editorial-swing-points">
      <h4>{title}</h4>
      {items.length > 0 ? (
        <ul>
          {items.map((item, index) => (
            <li key={`${item.time_utc}-${index}`}>
              {timestamp(item.time_utc)} · {item.price.toLocaleString()}
            </li>
          ))}
        </ul>
      ) : (
        <p>No swing points supplied.</p>
      )}
    </div>
  );
}

function MacroSection({ report }: { report: UnifiedIntelligenceReport }) {
  const metricMap = new Map(
    report.macro_context.metric_observations.map((item) => [item.metric, item]),
  );

  return (
    <section className="editorial-section" aria-labelledby="macro-title">
      <SectionHeading
        number="03"
        title="Macroeconomic environment"
        id="macro-title"
        description="Measurements and Macro Brain classifications are shown as supplied. Observation periods are not publication timestamps."
      />
      <div className="editorial-context-line">
        <span>Macro status</span>
        <StatusTag value={report.macro_context.status} />
        {report.macro_context.source_report_generated_at && (
          <span>Source report generated {timestamp(report.macro_context.source_report_generated_at)}</span>
        )}
      </div>
      <div className="editorial-macro-summaries">
        <MacroFinding
          title="Treasury yield relationship"
          summary={relationshipDescription(
            report.macro_context.interest_rate_environment,
            "yield_relationship",
          )}
        />
        <MacroFinding
          title="Headline and core inflation"
          summary={relationshipDescription(
            report.macro_context.inflation_environment,
            "headline_core_monthly_comparison",
          )}
        />
        <MacroFinding
          title="Employment alignment"
          summary={relationshipDescription(
            report.macro_context.employment_environment,
            "employment_alignment",
          )}
        />
      </div>
      {MACRO_GROUPS.map((group) => (
        <div className="editorial-macro-group" key={group.title}>
          <h3>{group.title}</h3>
          <div className="editorial-metrics">
            {group.metrics.map(([id, title]) => (
              <MacroMetric
                key={id}
                title={title}
                metric={metricMap.get(id)}
              />
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}

function MacroFinding({ title, summary }: { title: string; summary: string | null }) {
  return (
    <div className="editorial-macro-finding">
      <h3>{title}</h3>
      <p>{summary ?? "No derived summary was supplied."}</p>
    </div>
  );
}

function MacroMetric({
  title,
  metric,
}: {
  title: string;
  metric: MacroMetricEvidence | undefined;
}) {
  if (!metric) {
    return (
      <article className="editorial-metric">
        <div className="editorial-metric-heading">
          <h4>{title}</h4>
          <StatusTag value="unavailable" />
        </div>
        <p>No measurement record for this metric was supplied.</p>
      </article>
    );
  }

  return (
    <article className="editorial-metric">
      <div className="editorial-metric-heading">
        <h4>{title}</h4>
        <StatusTag value={metric.freshness} />
      </div>
      <p className="editorial-source-id">
        {metric.source ?? "Source not reported"} · Series {metric.series_id ?? "not reported"} ·{" "}
        {label(metric.status)}
      </p>
      {metric.observations.length > 0 ? (
        <div className="editorial-observation-table-wrap">
          <table className="editorial-observation-table">
            <thead>
              <tr>
                <th>Observation</th>
                <th>Value</th>
                <th>Unit</th>
                <th>Period</th>
                <th>Retrieved</th>
                <th>Freshness</th>
              </tr>
            </thead>
            <tbody>
              {metric.observations.map((observation, index) => (
                <ObservationTableRow
                  key={`${observation.observation_period ?? "period"}-${index}`}
                  observation={observation}
                  index={index}
                />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>No usable observations were supplied.</p>
      )}
      <CalculatedChanges changes={metric.calculated_changes} />
      <details className="editorial-details">
        <summary>Observation references and quality notes</summary>
        <div className="editorial-detail-content">
          <StructuredReferences items={metric.observations} />
          {metric.observations.map((observation, index) => (
            <ObservationNotes
              key={`${observation.observation_period ?? "period"}-notes-${index}`}
              observation={observation}
            />
          ))}
        </div>
      </details>
    </article>
  );
}

function ObservationTableRow({
  observation,
  index,
}: {
  observation: MacroObservation;
  index: number;
}) {
  return (
    <tr>
      <td>{index === 0 ? "Latest observation" : "Comparison / supporting"}</td>
      <td>{observation.value === null ? "Unavailable" : observation.value.toLocaleString()}</td>
      <td>{observation.unit ?? "Not reported"}</td>
      <td>{observation.observation_period ?? "Not reported"}</td>
      <td>{timestamp(observation.retrieved_at)}</td>
      <td><StatusTag value={observation.freshness} /></td>
    </tr>
  );
}

function ObservationNotes({ observation }: { observation: MacroObservation }) {
  return (
    <div className="editorial-observation-reference">
      <p>
        {observation.series_id} · period {observation.observation_period ?? "not reported"} ·{" "}
        retrieved {timestamp(observation.retrieved_at)}
      </p>
      {observation.published_at && (
        <p>Published timestamp: {timestamp(observation.published_at)}</p>
      )}
      {observation.quality_notes.length > 0 && (
        <ul>{observation.quality_notes.map((note, index) => <li key={`${index}-${note}`}>{note}</li>)}</ul>
      )}
      {observation.source_url && /^https?:\/\//i.test(observation.source_url) && (
        <a href={observation.source_url} rel="noreferrer" target="_blank">
          Source record
        </a>
      )}
    </div>
  );
}

function CalculatedChanges({ changes }: { changes: Record<string, unknown> }) {
  const entries = Object.entries(changes).filter(([, value]) => record(value) !== null);
  return (
    <div className="editorial-calculated-changes">
      <h5>Reported comparisons</h5>
      {entries.length > 0 ? (
        <dl>
          {entries.map(([key, raw]) => {
            const change = record(raw);
            const from = record(change?.from_observation);
            const to = record(change?.to_observation);
            const absoluteChange = change?.absolute_change;
            const absoluteUnit = change?.absolute_change_unit;
            const absoluteUnitLabel =
              typeof absoluteUnit === "string" ? label(absoluteUnit, "") : "";
            const percentage = change?.percentage_change;
            const basisPoints = change?.basis_point_change;
            const periodRange =
              from?.observation_period || to?.observation_period
                ? `${valueText(from?.observation_period)} → ${valueText(to?.observation_period)}`
                : "Comparison periods unavailable";
            return (
              <div key={key}>
                <dt>{label(key)} · {label(valueText(change?.direction, "direction unavailable"))}</dt>
                <dd>
                  {periodRange}
                  {typeof absoluteChange === "number" && (
                    <> · Change {absoluteChange.toLocaleString()} {absoluteUnitLabel}</>
                  )}
                  {typeof percentage === "number" && <> · {percentage.toLocaleString()}%</>}
                  {typeof basisPoints === "number" && <> · {basisPoints.toLocaleString()} bps</>}
                  {typeof absoluteChange !== "number" &&
                    typeof percentage !== "number" &&
                    typeof basisPoints !== "number" &&
                    <> · No comparable change value reported</>}
                </dd>
              </div>
            );
          })}
        </dl>
      ) : (
        <p>No calculated comparison was supplied.</p>
      )}
    </div>
  );
}

function CalendarSection({ report }: { report: UnifiedIntelligenceReport }) {
  const calendar = report.upcoming_events;
  return (
    <section className="editorial-section" aria-labelledby="calendar-title">
      <SectionHeading
        number="04"
        title="Economic calendar"
        id="calendar-title"
        description="These are scheduled events from the existing calendar integration, not published releases."
      />
      <div className="editorial-context-line">
        <span>Calendar source</span>
        <strong>{calendar.source ?? "Not reported"}</strong>
        <StatusTag value={calendar.status} />
        <span>Retrieved {timestamp(calendar.fetched_at_utc)}</span>
      </div>
      {calendar.upcoming_events.length > 0 ? (
        <div className="editorial-calendar-list">
          {calendar.upcoming_events.map((event, index) => (
            <article className="editorial-calendar-event" key={`${event.identifier ?? event.name}-${index}`}>
              <div className="editorial-calendar-time">
                <span>Scheduled</span>
                <strong>{timestamp(event.timestamp)}</strong>
              </div>
              <div className="editorial-calendar-description">
                <h3>{event.name}</h3>
                <p>
                  {event.currency} · {label(event.impact_level)} impact ·{" "}
                  {label(event.freshness)}
                </p>
                <details className="editorial-details">
                  <summary>Event source details</summary>
                  <div className="editorial-detail-content">
                    <p>
                      Source: {event.source ?? "Not reported"} · Identifier:{" "}
                      {event.identifier ?? "Not reported"}
                    </p>
                    <p>Forecast: {valueText(event.forecast)} · Previous: {valueText(event.previous)}</p>
                    {event.quality_notes.length > 0 && (
                      <ul>{event.quality_notes.map((note, noteIndex) => <li key={`${noteIndex}-${note}`}>{note}</li>)}</ul>
                    )}
                  </div>
                </details>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <p className="editorial-empty-copy">
          {calendar.status === "unavailable"
            ? "Calendar evidence is unavailable; no events are inferred."
            : "No qualifying upcoming events were supplied."}
        </p>
      )}
    </section>
  );
}

function NewsSection({ report }: { report: UnifiedIntelligenceReport }) {
  const news = report.recent_news;
  return (
    <section className="editorial-section" aria-labelledby="gold-news-title">
      <SectionHeading
        number="05"
        title="Published Gold News"
        id="gold-news-title"
        description="Published headlines are presented as news evidence, separate from market measurements and scheduled events."
      />
      <div className="editorial-context-line">
        <span>News source</span>
        <strong>{news.source ?? "Not reported"}</strong>
        <StatusTag value={news.status} />
        <span>Feed retrieved {timestamp(news.fetched_at_utc)}</span>
      </div>
      {news.articles.length > 0 ? (
        <div className="editorial-news-list">
          {news.articles.map((article, index) => (
            <article className="editorial-news-article" key={`${article.id ?? article.title}-${index}`}>
              <div className="editorial-news-heading">
                <h3>
                  {article.url && /^https?:\/\//i.test(article.url) ? (
                    <a href={article.url} rel="noreferrer" target="_blank">{article.title}</a>
                  ) : article.title}
                </h3>
                <StatusTag value={article.freshness} />
              </div>
              <p>{article.description ?? "No description supplied."}</p>
              <p className="editorial-source-id">
                {article.source ?? "Source not reported"} · Published{" "}
                {timestamp(article.published_at_utc)}
                {article.source_stale ? " · Feed marked stale" : ""}
              </p>
              <div className="editorial-entity-summary">
                <span>Gold relevance: {label(article.entity_relevance.gold)}</span>
                <span>USD relevance: {label(article.entity_relevance.usd)}</span>
                {article.entity_relevance.matched_entities.map((entity, entityIndex) => (
                  <span key={`${entity.symbol ?? entity.name}-${entityIndex}`}>
                    {entity.name}
                    {entity.symbol ? ` (${entity.symbol})` : ""}
                    {" · sentiment "}
                    {entity.sentiment_score === null
                      ? "not reported"
                      : entity.sentiment_score.toLocaleString()}
                  </span>
                ))}
              </div>
              <details className="editorial-details">
                <summary>Article source and entity annotations</summary>
                <div className="editorial-detail-content">
                  <p>
                    Identifier: {article.id ?? "Not reported"} · Evidence type:{" "}
                    {label(article.evidence.evidence_type)}
                  </p>
                  <p>
                    Evidence timestamp: {timestamp(article.evidence.timestamp)} · Freshness:{" "}
                    {label(article.evidence.freshness)}
                  </p>
                  {article.entities.length > 0 ? (
                    <ul>
                      {article.entities.map((entity, entityIndex) => (
                        <li key={`${entity.symbol ?? entity.name}-${entityIndex}`}>
                          {entity.name}
                          {entity.symbol ? ` (${entity.symbol})` : ""} · entity sentiment{" "}
                          {entity.sentiment_score === null
                            ? "not reported"
                            : entity.sentiment_score.toLocaleString()}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p>No entity annotations were supplied.</p>
                  )}
                  <StructuredReferences items={[article.evidence]} />
                </div>
              </details>
            </article>
          ))}
        </div>
      ) : (
        <p className="editorial-empty-copy">
          {news.status === "unavailable"
            ? "Gold News evidence is unavailable."
            : "No recent articles were supplied."}
        </p>
      )}
    </section>
  );
}

function CrossSourceSection({ report }: { report: UnifiedIntelligenceReport }) {
  const temporalRelationships = report.cross_system_relationships.filter(
    (item) => item.classification === "temporal_proximity",
  );
  const otherRelationships = report.cross_system_relationships.filter(
    (item) =>
      item.classification !== "temporal_proximity" &&
      item.classification !== "same_observed_direction" &&
      item.classification !== "different_observed_directions",
  );

  return (
    <section className="editorial-section" aria-labelledby="cross-source-title">
      <SectionHeading
        number="06"
        title="Cross-source interpretation"
        id="cross-source-title"
        description="Relationships below are the Unified Intelligence Engine's existing derived observations; no new frontend analysis is performed."
      />
      <RelationshipGroup
        title="Evidence agreement"
        items={report.evidence_agreements}
        empty="No agreement was recorded."
      />
      <RelationshipGroup
        title="Evidence divergence"
        items={report.evidence_conflicts}
        empty="No divergence was recorded."
      />
      <RelationshipGroup
        title="Temporal proximity"
        items={temporalRelationships}
        empty="No temporal-proximity observation was recorded."
      />
      <RelationshipGroup
        title="Other derived observations"
        items={otherRelationships}
        empty="No other cross-source relationship was supplied."
      />
      <div className="editorial-interpretation-note">
        <h3>Possible explanations</h3>
        <p>
          The saved report does not provide a causal explanation. Temporal proximity or matching
          directions do not establish that one observation caused another.
        </p>
      </div>
      <RelationshipLimitations items={report.cross_system_relationships} />
    </section>
  );
}

function RelationshipGroup({
  title,
  items,
  empty,
}: {
  title: string;
  items: IntelligenceRelationship[];
  empty: string;
}) {
  return (
    <div className="editorial-relationship-group">
      <h3>{title}</h3>
      {items.length > 0 ? (
        <div>
          {items.map((item, index) => (
            <article className="editorial-relationship" key={`${item.relationship ?? title}-${index}`}>
              <div className="editorial-relationship-heading">
                <span>{label(item.relationship)}</span>
                <StatusTag value={item.classification ?? "unknown"} />
              </div>
              <p>{item.description ?? "No description supplied."}</p>
              <p className="editorial-source-id">
                System: {label(item.system)} · Evidence type: {label(item.evidence_type)}
              </p>
              {item.relevant_timestamps && item.relevant_timestamps.length > 0 && (
                <p className="editorial-source-id">
                  Relevant timestamps: {item.relevant_timestamps.map(timestamp).join(" · ")}
                </p>
              )}
              <details className="editorial-details">
                <summary>Supporting source evidence</summary>
                <div className="editorial-detail-content">
                  <StructuredReferences
                    items={item.supporting_evidence ?? item.evidence ?? []}
                  />
                </div>
              </details>
            </article>
          ))}
        </div>
      ) : (
        <p className="editorial-empty-copy">{empty}</p>
      )}
    </div>
  );
}

function RelationshipLimitations({ items }: { items: IntelligenceRelationship[] }) {
  const limitations = items.flatMap((item) =>
    (item.limitations ?? []).map((limitation) => ({
      relationship: item.relationship,
      limitation,
    })),
  );

  return (
    <div className="editorial-interpretation-note">
      <h3>Relationships not established</h3>
      {limitations.length > 0 ? (
        <ul>
          {limitations.map((item, index) => (
            <li key={`${item.relationship ?? "relationship"}-${index}`}>
              {label(item.relationship)}: {item.limitation}
            </li>
          ))}
        </ul>
      ) : (
        <p>No relationship-specific limitations were supplied.</p>
      )}
    </div>
  );
}

function EvidenceQualitySection({ report }: { report: UnifiedIntelligenceReport }) {
  const unknownFreshness = [
    ...TIMEFRAMES
      .filter((timeframe) => report.market_context.timeframes[timeframe]?.evidence.freshness === "unknown")
      .map((timeframe) => `${timeframe} market evidence`),
    ...report.macro_context.metric_observations
      .filter((metric) => metric.freshness === "unknown")
      .map((metric) => `${metric.metric} macro evidence`),
    ...report.upcoming_events.upcoming_events
      .filter((event) => event.freshness === "unknown")
      .map((event) => `${event.name} calendar event`),
    ...report.recent_news.articles
      .filter((article) => article.freshness === "unknown")
      .map((article) => `${article.title} news article`),
  ];
  const staleEvidence = [
    ...TIMEFRAMES
      .filter((timeframe) => {
        const evidence = report.market_context.timeframes[timeframe]?.evidence;
        return evidence?.freshness === "stale";
      })
      .map((timeframe) => `${timeframe} market evidence`),
    ...report.macro_context.metric_observations
      .filter((metric) =>
        metric.freshness === "stale" ||
        metric.observations.some((observation) => observation.freshness === "stale"),
      )
      .map((metric) => `${metric.metric} macro evidence`),
    ...report.upcoming_events.upcoming_events
      .filter((event) => event.freshness === "stale")
      .map((event) => `${event.name} scheduled event`),
    ...report.recent_news.articles
      .filter((article) => article.freshness === "stale" || article.source_stale)
      .map((article) => `${article.title} published news`),
  ];
  const unavailableSources = Object.entries(report.data_quality.systems)
    .filter(([, status]) => status === "unavailable")
    .map(([system]) => system);

  return (
    <section className="editorial-section" aria-labelledby="quality-title">
      <SectionHeading
        number="07"
        title="Evidence quality and limitations"
        id="quality-title"
        description="Unavailable, stale, and unknown evidence remains visible rather than being represented as a zero or a healthy source."
      />
      <div className="editorial-quality-block">
        <h3>Source status in this report</h3>
        <dl className="editorial-source-status-list">
          {Object.entries(report.data_quality.systems).map(([system, status]) => (
            <div key={system}>
              <dt>{label(system)}</dt>
              <dd><StatusTag value={status} /></dd>
            </div>
          ))}
        </dl>
        <p>Market-data freshness: {label(report.data_quality.market_data_freshness)}</p>
      </div>
      <div className="editorial-quality-columns">
        <div className="editorial-quality-block">
          <h3>Stale evidence</h3>
          {staleEvidence.length > 0 ? (
            <ul>{[...new Set(staleEvidence)].map((item) => <li key={item}>{item}</li>)}</ul>
          ) : (
            <p>No stale evidence was identified in the report.</p>
          )}
        </div>
        <div className="editorial-quality-block">
          <h3>Unavailable sources</h3>
          {unavailableSources.length > 0 ? (
            <ul>{unavailableSources.map((item) => <li key={item}>{label(item)}</li>)}</ul>
          ) : (
            <p>No source is marked unavailable in the report.</p>
          )}
        </div>
        <div className="editorial-quality-block">
          <h3>Missing evidence</h3>
          {report.missing_evidence.length > 0 ? (
            <ul>
              {report.missing_evidence.map((item, index) => (
                <li key={`${item.system}-${item.item}-${index}`}>
                  <strong>{label(item.system)} · {label(item.item)}:</strong> {item.reason}
                </li>
              ))}
            </ul>
          ) : (
            <p>No missing evidence recorded.</p>
          )}
        </div>
        <div className="editorial-quality-block">
          <h3>Unknown freshness</h3>
          {unknownFreshness.length > 0 ? (
            <ul>{unknownFreshness.map((item) => <li key={item}>{item}</li>)}</ul>
          ) : (
            <p>No unknown freshness values were identified in the report.</p>
          )}
        </div>
        <div className="editorial-quality-block">
          <h3>Conflicting observations</h3>
          {report.evidence_conflicts.length > 0 ? (
            <ul>
              {report.evidence_conflicts.map((item, index) => (
                <li key={`${item.relationship ?? "conflict"}-${index}`}>
                  {item.description ?? label(item.classification, "Conflict recorded")}
                </li>
              ))}
            </ul>
          ) : (
            <p>No conflicting observations were recorded.</p>
          )}
        </div>
      </div>
      <div className="editorial-quality-block">
        <h3>Report limitations</h3>
        {report.limitations.length > 0 ? (
          <ul>{report.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>
        ) : (
          <p>No additional report limitations were supplied.</p>
        )}
      </div>
    </section>
  );
}

function SourceReferences({ report }: { report: UnifiedIntelligenceReport }) {
  const references = [
    ...TIMEFRAMES.flatMap((timeframe) => {
      const evidence = report.market_context.timeframes[timeframe]?.evidence;
      return evidence ? [{ label: `${timeframe} market structure`, evidence }] : [];
    }),
    ...report.macro_context.metric_observations.map((item) => ({
      label: `${label(item.metric)} macro measurements`,
      evidence: item.observations,
    })),
    ...report.upcoming_events.upcoming_events.map((item) => ({
      label: `${item.name} scheduled event`,
      evidence: [item.evidence ?? item],
    })),
    ...report.recent_news.articles.map((item) => ({
      label: item.title,
      evidence: [item.evidence],
    })),
    ...report.cross_system_relationships.map((item) => ({
      label: item.relationship ?? "Cross-source relationship",
      evidence: item.supporting_evidence ?? item.evidence ?? [],
    })),
  ];

  return (
    <section className="editorial-section" aria-labelledby="source-references-title">
      <SectionHeading
        number="08"
        title="Source references"
        id="source-references-title"
        description="Expandable source identifiers, timestamps, observation periods, and measurement fields preserved in the saved report."
      />
      <details className="editorial-reference-index">
        <summary>{references.length} report source groups</summary>
        <div>
          {references.length > 0 ? references.map((reference, index) => (
            <details className="editorial-details" key={`${reference.label}-${index}`}>
              <summary>{reference.label}</summary>
              <div className="editorial-detail-content">
                <StructuredReferences items={Array.isArray(reference.evidence) ? reference.evidence : [reference.evidence]} />
              </div>
            </details>
          )) : (
            <p className="editorial-empty-copy">No source references were supplied.</p>
          )}
        </div>
      </details>
    </section>
  );
}

function StructuredReferences({ items }: { items: unknown[] }) {
  const references = items.map(record).filter(
    (item): item is Record<string, unknown> => item !== null,
  );
  if (references.length === 0) {
    return <p className="editorial-empty-copy">No structured source references were supplied.</p>;
  }

  return (
    <div className="editorial-structured-references">
      {references.map((reference, index) => {
        const measurement = record(reference.measurement);
        const fields = [
          ["System", reference.system],
          ["Evidence type", reference.evidence_type],
          ["Source", reference.source],
          ["Identifier", reference.identifier],
          ["Timeframe", reference.timeframe],
          ["Timestamp", reference.timestamp],
          ["Observation period", reference.observation_period],
          ["Freshness", reference.freshness],
        ].filter(([, value]) => value !== null && value !== undefined);
        const measurements = measurement
          ? Object.entries(measurement).filter(([name, value]) =>
              !(reference.evidence_type === "scheduled_economic_event" && name === "actual") &&
              (value === null ||
                typeof value === "string" ||
                typeof value === "number" ||
                typeof value === "boolean"),
            )
          : [];

        return (
          <dl key={`${valueText(reference.identifier, "reference")}-${index}`}>
            {fields.map(([name, value]) => (
              <div key={String(name)}>
                <dt>{String(name)}</dt>
                <dd>{valueText(value)}</dd>
              </div>
            ))}
            {measurements.map(([name, value]) => (
              <div key={`measurement-${name}`}>
                <dt>{label(name)}</dt>
                <dd>{valueText(value)}</dd>
              </div>
            ))}
          </dl>
        );
      })}
    </div>
  );
}

function IntelligencePage({ intelligence, loading, error, onRefresh }: Props) {
  const report = intelligence?.report;

  return (
    <section className="standard-page intelligence-page editorial-workspace">
      <WorkspaceHeader
        eyebrow="MARKET RESEARCH"
        title="Gold Market Intelligence"
        description="An editorial review of market structure, macroeconomic measurements, scheduled events, published news, and the relationships recorded in the unified report."
        actions={
          <button
            className="quiet-button"
            onClick={onRefresh}
            type="button"
            disabled={loading}
          >
            <span className={loading ? "spin-mark" : ""}>↻</span>
            {loading ? "Refreshing" : "Refresh report"}
          </button>
        }
      />
      {loading && !intelligence && (
        <StatePanel
          kind="loading"
          title="Loading the latest saved report"
          description="This read-only request does not recollect market or macro sources."
        />
      )}
      {error && (
        <StatePanel
          kind="error"
          title="Intelligence report could not be loaded"
          description={error}
          action={
            <button className="quiet-button" onClick={onRefresh} type="button">
              Retry
            </button>
          }
        />
      )}
      {intelligence && !report && (
        <StatePanel
          kind="unavailable"
          title="No saved unified report is available"
          description={
            intelligence.reason ??
            "A report will appear after a Mentor response has been saved."
          }
        />
      )}
      {report && intelligence && (
        <>
          <ReportHeader intelligence={intelligence} />
          <ExecutiveSummary report={report} />
          <MarketStructureSection report={report} />
          <MacroSection report={report} />
          <CalendarSection report={report} />
          <NewsSection report={report} />
          <CrossSourceSection report={report} />
          <EvidenceQualitySection report={report} />
          <SourceReferences report={report} />
        </>
      )}
    </section>
  );
}

export default IntelligencePage;
