import type {
  HistoricalMessageEvidenceResponse,
  IntelligenceRelationship,
  MacroObservation,
  UnifiedIntelligenceReport,
} from "../types";

interface Props {
  evidence: HistoricalMessageEvidenceResponse;
}

function display(value: unknown, fallback = "Not recorded"): string {
  if (typeof value === "string" && value.trim()) return value.replaceAll("_", " ");
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return fallback;
}

function label(value: string): string {
  return value.replaceAll("_", " ");
}

function timestamp(value: string | null | undefined): string {
  if (!value) return "Timestamp not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function SavedStructure({ title, value }: { title: string; value: unknown }) {
  if (value === null || value === undefined) return null;
  return (
    <details className="historical-saved-structure">
      <summary>{title}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}

function SupportingEvidence({ items }: { items: unknown[] }) {
  if (items.length === 0) return null;
  return (
    <details className="historical-supporting-evidence">
      <summary>{items.length} linked source record{items.length === 1 ? "" : "s"}</summary>
      <ul className="historical-evidence-list">
        {items.map((item, index) => {
          if (!record(item)) return <li key={index}>{display(item)}</li>;
          const source = item;
          const measurement = record(source.measurement);
          return (
            <li key={index}>
              <strong>{display(source.evidence_type, "Source record")}</strong>
              <span>
                {display(source.system ?? source.source)} · {display(source.identifier)} ·{" "}
                {timestamp(typeof source.timestamp === "string" ? source.timestamp : null)}
              </span>
              {source.observation_period != null && (
                <span>Observation period: {display(source.observation_period)}</span>
              )}
              {source.freshness != null && (
                <span>Freshness at capture: {display(source.freshness)}</span>
              )}
              {measurement && (
                <span>
                  Saved measurement:{" "}
                  {Object.entries(measurement)
                    .map(([key, value]) => `${label(key)}: ${display(value)}`)
                    .join(" · ")}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function ReportMetadata({ report }: { report: UnifiedIntelligenceReport }) {
  return (
    <dl className="historical-metadata">
      <div>
        <dt>Report generated</dt>
        <dd>{timestamp(report.generated_at)}</dd>
      </div>
      <div>
        <dt>Market data freshness at capture</dt>
        <dd>{display(report.data_quality.market_data_freshness)}</dd>
      </div>
      <div>
        <dt>Overall evidence quality</dt>
        <dd>{display(report.data_quality.status)}</dd>
      </div>
    </dl>
  );
}

function MarketEvidence({ report }: { report: UnifiedIntelligenceReport }) {
  const frames = ["D1", "H4", "M15"] as const;
  return (
    <section className="historical-report-section">
      <h4>Market structure evidence</h4>
      <div className="historical-timeframes">
        {frames.map((timeframe) => {
          const item = report.market_context.timeframes[timeframe];
          const structureEvidence = Array.isArray(item?.structure.evidence)
            ? item.structure.evidence
            : [];
          const limitations = Array.isArray(item?.data_quality?.limitations)
            ? item.data_quality.limitations
            : [];
          const qualityNotes = Array.isArray(item?.evidence.quality_notes)
            ? item.evidence.quality_notes
            : [];
          return (
            <article className="historical-timeframe" key={timeframe}>
              <span className="historical-kicker">{timeframe}</span>
              {item ? (
                <>
                  <strong>
                    {display(item.structure.trend)} · {display(item.structure.classification)}
                  </strong>
                  <p>{display(item.price_behavior.phase)}</p>
                  <p>
                    Completed candle: {timestamp(item.latest_completed_candle?.time_utc)}
                  </p>
                  <p>
                    Evidence source: {display(item.evidence.source)} ·{" "}
                    {display(item.evidence.identifier)}
                  </p>
                  <p>Evidence timestamp: {timestamp(item.evidence.timestamp)}</p>
                  <p>
                    Observation period: {display(item.evidence.observation_period)} · Freshness:{" "}
                    {display(item.evidence.freshness)}
                  </p>
                  {structureEvidence.length > 0 && (
                    <ul>
                      {structureEvidence.map((line, index) => (
                        <li key={`${timeframe}-structure-${index}`}>{line}</li>
                      ))}
                    </ul>
                  )}
                  {limitations.map((line, index) => (
                    <p className="historical-limitation" key={`${timeframe}-limit-${index}`}>
                      {line}
                    </p>
                  ))}
                  {qualityNotes.length > 0 && (
                    <ul className="historical-quality-notes">
                      {qualityNotes.map((note, index) => (
                        <li key={`${timeframe}-quality-${index}`}>{note}</li>
                      ))}
                    </ul>
                  )}
                </>
              ) : (
                <p>No {timeframe} evidence was saved with this response.</p>
              )}
            </article>
          );
        })}
      </div>
      <p className="historical-report-note">
        {report.market_context.multi_timeframe_comparison
          ? report.market_context.multi_timeframe_comparison.summary
          : "No multi-timeframe comparison was saved."}
      </p>
    </section>
  );
}

function MacroEvidence({ report }: { report: UnifiedIntelligenceReport }) {
  const hasMetrics = Array.isArray(report.macro_context.metric_observations);
  const metrics = hasMetrics
    ? report.macro_context.metric_observations
    : [];
  const staleMetrics = Array.isArray(report.macro_context.stale_metrics)
    ? report.macro_context.stale_metrics
    : [];
  return (
    <section className="historical-report-section">
      <h4>Macro observations</h4>
      {metrics.length > 0 ? (
        <div className="historical-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Metric</th>
                <th>Value</th>
                <th>Unit</th>
                <th>Observation period</th>
                <th>Source / series</th>
                <th>Published</th>
                <th>Retrieved</th>
                <th>Freshness</th>
                <th>Quality notes</th>
              </tr>
            </thead>
            <tbody>
              {metrics.flatMap((metric) =>
                (Array.isArray(metric.observations) ? metric.observations : []).map((observation: MacroObservation, index) => (
                  <tr key={`${metric.metric}-${observation.observation_period}-${index}`}>
                    <td>{display(metric.metric)}</td>
                    <td>{display(observation.value)}</td>
                    <td>{display(observation.unit)}</td>
                    <td>{display(observation.observation_period)}</td>
                    <td>
                      {display(observation.source)} · {display(observation.series_id)}
                    </td>
                    <td>{timestamp(observation.published_at)}</td>
                    <td>{timestamp(observation.retrieved_at)}</td>
                    <td>{display(observation.freshness)}</td>
                    <td>
                      {Array.isArray(observation.quality_notes) && observation.quality_notes.length > 0
                        ? observation.quality_notes.join("; ")
                        : "None recorded"}
                    </td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <p>
          {hasMetrics
            ? "No macro observations were saved with this response."
            : "Macro-observation data was not recorded in this report."}
        </p>
      )}
      {staleMetrics.length > 0 && (
        <p className="historical-limitation">
          Stale metrics at capture:{" "}
          {staleMetrics.map((metric) => display(metric)).join(", ")}.
        </p>
      )}
      <SavedStructure
        title="Saved macro-analysis classifications"
        value={{
          interest_rate_environment: report.macro_context.interest_rate_environment,
          inflation_environment: report.macro_context.inflation_environment,
          employment_environment: report.macro_context.employment_environment,
        }}
      />
      {metrics.map((metric, index) => (
        <SavedStructure
          key={`${metric.metric}-${index}`}
          title={`${display(metric.metric)} · calculated changes`}
          value={metric.calculated_changes}
        />
      ))}
    </section>
  );
}

function CalendarEvidence({ report }: { report: UnifiedIntelligenceReport }) {
  const hasEvents = Array.isArray(report.upcoming_events.upcoming_events);
  const events = hasEvents
    ? report.upcoming_events.upcoming_events
    : [];
  return (
    <section className="historical-report-section">
      <h4>Calendar evidence at response time</h4>
      <p className="historical-report-note">
        This is the schedule recorded with the original report, not a current upcoming-events list.
      </p>
      {events.length > 0 ? (
        <ul className="historical-evidence-list">
          {events.map((event, index) => (
            <li key={`${event.identifier ?? event.name}-${index}`}>
              <strong>{event.name}</strong> · {display(event.impact_level)} ·{" "}
              {display(event.currency)}
              <span>
                Event identifier: {display(event.identifier)} ·{" "}
                Scheduled time in saved record: {timestamp(event.timestamp)} · Source:{" "}
                {display(event.source ?? report.upcoming_events.source)} · Freshness at capture:{" "}
                {display(event.freshness)}
              </span>
              {(event.forecast !== null || event.previous !== null) && (
                <span>
                  Forecast: {display(event.forecast)} · Previous: {display(event.previous)}
                </span>
              )}
              {Array.isArray(event.quality_notes) && event.quality_notes.length > 0 && (
                <span className="historical-limitation">
                  Source notes: {event.quality_notes.join("; ")}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>
          {hasEvents
            ? "No calendar events were saved with this response."
            : "Calendar-event data was not recorded in this report."}
        </p>
      )}
    </section>
  );
}

function NewsEvidence({ report }: { report: UnifiedIntelligenceReport }) {
  const hasArticles = Array.isArray(report.recent_news.articles);
  const articles = hasArticles
    ? report.recent_news.articles
    : [];
  return (
    <section className="historical-report-section">
      <h4>Gold News evidence</h4>
      {articles.length > 0 ? (
        <ul className="historical-evidence-list">
          {articles.map((article, index) => (
            <li key={article.id ?? `${article.title}-${index}`}>
              <strong>{article.title}</strong>
              <span>
                {display(article.source)} · Identifier {display(article.id)} · Published{" "}
                {timestamp(article.published_at_utc)} · {display(article.freshness)}
              </span>
              {Array.isArray(article.entities) && article.entities.length > 0 && (
                <span>
                  Entities:{" "}
                  {article.entities
                    .map((entity) =>
                      `${entity.name}${entity.sentiment_score === null ? "" : ` (sentiment ${entity.sentiment_score})`}`,
                    )
                    .join(", ")}
                </span>
              )}
              <span>Source stale at capture: {article.source_stale ? "Yes" : "No"}</span>
              {Array.isArray(article.evidence?.quality_notes) && article.evidence.quality_notes.length > 0 && (
                <span className="historical-limitation">
                  Source notes: {article.evidence.quality_notes.join("; ")}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>
          {hasArticles
            ? "No Gold News articles were saved with this response."
            : "Gold News article data was not recorded in this report."}
        </p>
      )}
    </section>
  );
}

function RelationshipGroup({
  title,
  items,
}: {
  title: string;
  items: IntelligenceRelationship[];
}) {
  return (
    <div className="historical-relationship-group">
      <h5>{title}</h5>
      {items.length > 0 ? (
        <ul className="historical-evidence-list">
          {items.map((item, index) => (
            <li key={`${item.relationship ?? item.system ?? title}-${index}`}>
              <strong>{display(item.classification, "Observation")}</strong>
              <span>{display(item.description ?? item.relationship)}</span>
              {item.relevant_timestamps && item.relevant_timestamps.length > 0 && (
                <span>
                  Saved timestamps: {item.relevant_timestamps.map(timestamp).join(" · ")}
                </span>
              )}
              {item.limitations?.map((limitation, limitationIndex) => (
                <span className="historical-limitation" key={limitationIndex}>
                  {limitation}
                </span>
              ))}
              <SupportingEvidence
                items={item.supporting_evidence ?? item.evidence ?? []}
              />
            </li>
          ))}
        </ul>
      ) : (
        <p>None recorded.</p>
      )}
    </div>
  );
}

function ReportQuality({ report }: { report: UnifiedIntelligenceReport }) {
  const sourceStatuses = record(report.data_quality.systems)
    ? Object.entries(report.data_quality.systems)
    : [];
  const missingEvidence = Array.isArray(report.missing_evidence)
    ? report.missing_evidence
    : null;
  const limitations = Array.isArray(report.limitations) ? report.limitations : null;
  return (
    <>
      <section className="historical-report-section">
        <h4>Data freshness and source status at capture</h4>
        {sourceStatuses.length > 0 ? (
          <dl className="historical-source-status">
            {sourceStatuses.map(([source, status]) => (
              <div key={source}>
                <dt>{display(source)}</dt>
                <dd>{display(status)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p>Source-status metadata was not recorded in this report.</p>
        )}
      </section>
      <section className="historical-report-section">
        <h4>Missing evidence</h4>
        {missingEvidence?.length ? (
          <ul className="historical-evidence-list">
            {missingEvidence.map((item, index) => (
              <li key={`${item.system}-${item.item}-${index}`}>
                <strong>{display(item.item)}</strong>
                <span>{display(item.system)} · {item.reason}</span>
              </li>
            ))}
          </ul>
        ) : missingEvidence ? (
          <p>No missing evidence was recorded.</p>
        ) : (
          <p>Missing-evidence metadata was not recorded in this report.</p>
        )}
      </section>
      <section className="historical-report-section">
        <h4>Report limitations</h4>
        {limitations?.length ? (
          <ul className="historical-evidence-list">
            {limitations.map((limitation, index) => (
              <li key={index}>{limitation}</li>
            ))}
          </ul>
        ) : limitations ? (
          <p>No report limitations were recorded.</p>
        ) : (
          <p>Limitation metadata was not recorded in this report.</p>
        )}
      </section>
    </>
  );
}

function HistoricalReportViewer({ evidence }: Props) {
  if (evidence.status === "unavailable" || !evidence.report) {
    return (
      <div className="historical-report-unavailable" role="status">
        <strong>Historical evidence unavailable</strong>
        <p>{evidence.reason ?? "No report was saved for this assistant response."}</p>
        <p>Current market data is not substituted for the missing original report.</p>
      </div>
    );
  }

  const { report } = evidence;
  return (
    <section className="historical-report-viewer" aria-label="Historical intelligence report">
      <header className="historical-report-header">
        <span className="historical-kicker">HISTORICAL EVIDENCE · READ ONLY</span>
        <h3>Report used for this response</h3>
        <p className="historical-report-note">
          This is the original report captured for the response, not a description of current market conditions.
          Source freshness below is shown as recorded at capture.
        </p>
        <dl className="historical-metadata">
          <div>
            <dt>Assistant response</dt>
            <dd>{timestamp(evidence.response_created_at_utc)}</dd>
          </div>
          <div>
            <dt>Report captured</dt>
            <dd>{timestamp(evidence.captured_at_utc)}</dd>
          </div>
        </dl>
        <ReportMetadata report={report} />
      </header>
      <MarketEvidence report={report} />
      <MacroEvidence report={report} />
      <CalendarEvidence report={report} />
      <NewsEvidence report={report} />
      <section className="historical-report-section">
        <h4>Cross-source observations</h4>
        <p className="historical-report-note">
          These are observations saved by the original report. Timing or correlation does not
          establish causation.
        </p>
        <RelationshipGroup
          title="Relationships"
          items={report.cross_system_relationships}
        />
        <RelationshipGroup title="Evidence agreement" items={report.evidence_agreements} />
        <RelationshipGroup title="Evidence divergence" items={report.evidence_conflicts} />
      </section>
      <ReportQuality report={report} />
    </section>
  );
}

export default HistoricalReportViewer;
