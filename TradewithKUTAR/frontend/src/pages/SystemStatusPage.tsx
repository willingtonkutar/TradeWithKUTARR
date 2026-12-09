import type {
  SourceAvailability,
  SystemSourceId,
  SystemSourceStatus,
  SystemStatusResponse,
} from "../types";
import {
  StatePanel,
  SystemStatusCard,
  WorkspaceHeader,
} from "../components/WorkspacePrimitives";

interface Props {
  status: SystemStatusResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onOpenSettings: () => void;
}

const SOURCES: Array<{ id: SystemSourceId; title: string }> = [
  { id: "mt5", title: "MT5" },
  { id: "us_treasury", title: "U.S. Treasury" },
  { id: "bls", title: "Bureau of Labor Statistics" },
  { id: "newswithwilly_calendar", title: "NewsWithWilly calendar" },
  { id: "gold_news", title: "Gold News" },
  { id: "sqlite", title: "SQLite storage" },
  { id: "claude_api", title: "Claude API" },
];

function displayTimestamp(value: string | null): string {
  if (!value) return "Unknown";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function statusTone(value: SourceAvailability): "good" | "neutral" | "unknown" | "bad" {
  if (value === "available") return "good";
  if (value === "unavailable") return "bad";
  if (value === "stale") return "neutral";
  return "unknown";
}

function describeStatus(source: SystemSourceStatus): string {
  const detail = source.error ?? source.reason;
  return detail
    ? `${detail} Status observed: ${displayTimestamp(source.status_observed_at_utc)}.`
    : `Status observed: ${displayTimestamp(source.status_observed_at_utc)}.`;
}

function SystemStatusPage({
  status,
  loading,
  error,
  onRefresh,
  onOpenSettings,
}: Props) {
  return (
    <section className="standard-page system-status-page">
      <WorkspaceHeader
        eyebrow="SOURCE OBSERVABILITY"
        title="System Status"
        description="Availability and evidence freshness are reported separately. Configuration alone is not treated as proof of service health."
        actions={
          <>
            <button
              className="quiet-button"
              onClick={onRefresh}
              type="button"
              disabled={loading}
            >
              <span className={loading ? "spin-mark" : ""}>↻</span>
              {loading ? "Checking" : "Refresh"}
            </button>
            <button className="secondary-button" onClick={onOpenSettings} type="button">
              Settings &amp; alerts
            </button>
          </>
        }
      />

      {loading && !status && (
        <StatePanel
          kind="loading"
          title="Checking source status"
          description="The backend reports status from observed data and existing services; no background polling is started."
        />
      )}
      {error && (
        <StatePanel
          kind="error"
          title="Source status could not be loaded"
          description={error}
          action={
            <button className="quiet-button" onClick={onRefresh} type="button">
              Retry
            </button>
          }
        />
      )}

      <div className="system-status-grid">
        {SOURCES.map(({ id, title }) => {
          const source = status?.sources[id];
          const availability = source?.availability_status ?? "unknown";
          return (
            <SystemStatusCard
              key={id}
              title={title}
              state={availability.replaceAll("_", " ")}
              detail={
                source
                  ? describeStatus(source)
                  : "No verified status is currently available."
              }
              freshness={source?.freshness.replaceAll("_", " ") ?? "unknown"}
              tone={statusTone(availability)}
              lastSuccessful={displayTimestamp(source?.last_successful_retrieval_utc ?? null)}
              latestObservation={
                source?.latest_observation_timestamp_utc
                  ? displayTimestamp(source.latest_observation_timestamp_utc)
                  : source?.latest_observation_period ?? "Unknown"
              }
            />
          );
        })}
      </div>

      <div className="system-status-note content-card">
        <p>
          Status checked: {displayTimestamp(status?.checked_at_utc ?? null)}. The last saved report
          was captured: {displayTimestamp(status?.latest_report_captured_at_utc ?? null)}.
          These timestamps describe observed or persisted data, not a continuous live health probe.
        </p>
        <p>
          Claude status indicates configuration only unless a response has been observed. It does
          not assert that the provider is currently reachable.
        </p>
      </div>
    </section>
  );
}

export default SystemStatusPage;
