import type { ReactNode } from "react";

interface WorkspaceHeaderProps {
  eyebrow: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}

export function WorkspaceHeader({
  eyebrow,
  title,
  description,
  actions,
}: WorkspaceHeaderProps) {
  return (
    <header className="page-title-row workspace-page-title">
      <div className="workspace-page-copy">
        <div className="eyebrow">
          <span className="eyebrow-line" />
          {eyebrow}
        </div>
        <h1>{title}</h1>
        {description && <p className="workspace-page-description">{description}</p>}
      </div>
      {actions && <div className="workspace-page-actions">{actions}</div>}
    </header>
  );
}

export type StatePanelKind = "loading" | "error" | "empty" | "unavailable";

interface StatePanelProps {
  kind: StatePanelKind;
  title: string;
  description: string;
  action?: ReactNode;
}

export function StatePanel({ kind, title, description, action }: StatePanelProps) {
  const role = kind === "error" ? "alert" : "status";

  return (
    <div className={`workspace-state-panel state-${kind}`} role={role}>
      {kind === "loading" ? (
        <span className="loading-ring" aria-hidden="true" />
      ) : (
        <span className="workspace-state-mark" aria-hidden="true">
          {kind === "error" ? "!" : kind === "empty" ? "—" : "i"}
        </span>
      )}
      <div className="workspace-state-copy">
        <strong>{title}</strong>
        <p>{description}</p>
      </div>
      {action}
    </div>
  );
}

interface SourcePlaceholderCardProps {
  eyebrow: string;
  title: string;
  description: string;
  status?: string;
}

export function SourcePlaceholderCard({
  eyebrow,
  title,
  description,
  status = "Not exposed yet",
}: SourcePlaceholderCardProps) {
  return (
    <article className="workspace-placeholder content-card">
      <div className="workspace-placeholder-top">
        <span className="card-kicker">{eyebrow}</span>
        <span className="workspace-placeholder-status">{status}</span>
      </div>
      <h2>{title}</h2>
      <p>{description}</p>
    </article>
  );
}

type StatusTone = "good" | "neutral" | "unknown" | "bad";

interface SystemStatusCardProps {
  title: string;
  state: string;
  detail: string;
  freshness: string;
  tone?: StatusTone;
  lastSuccessful?: string;
  latestObservation?: string;
}

export function SystemStatusCard({
  title,
  state,
  detail,
  freshness,
  tone = "unknown",
  lastSuccessful = "Unknown",
  latestObservation = "Unknown",
}: SystemStatusCardProps) {
  return (
    <article className="system-status-card content-card">
      <div className="system-status-top">
        <h2>{title}</h2>
        <span className={`system-status-badge tone-${tone}`}>
          <i />
          {state}
        </span>
      </div>
      <p>{detail}</p>
      <div className="system-freshness">
        <span>DATA FRESHNESS</span>
        <strong>{freshness}</strong>
      </div>
      <div className="system-status-timestamps">
        <div>
          <span>LAST SUCCESSFUL RETRIEVAL</span>
          <strong>{lastSuccessful}</strong>
        </div>
        <div>
          <span>LATEST OBSERVATION</span>
          <strong>{latestObservation}</strong>
        </div>
      </div>
    </article>
  );
}
