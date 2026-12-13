import { useEffect, useMemo, useState } from "react";

import { getLatestMacroSnapshot, getMacroSnapshot } from "../api";
import type { CotPositioningContext, CotPositioningReport, MacroSnapshot } from "../types";

const contractFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });

function contracts(value: number | null | undefined): string {
  return value === null || value === undefined ? "Not reported" : contractFormat.format(value);
}

function signedContracts(value: number | null): string {
  if (value === null) return "Waiting for prior report";
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return `${sign}${contractFormat.format(Math.abs(value))}`;
}

function reportDate(value: string): string {
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

function netDescription(value: number | null | undefined): string {
  if (value === null || value === undefined) return "Not reported";
  if (value === 0) return "Near flat";
  return `${value > 0 ? "Net long" : "Net short"} ${contracts(Math.abs(value))}`;
}

function NetPositionRow({
  label,
  value,
  maximum,
  tone,
}: {
  label: string;
  value: number | null;
  maximum: number;
  tone: "speculators" | "commercials";
}) {
  const width = value === null ? 0 : (Math.abs(value) / maximum) * 46;
  const left = value !== null && value < 0 ? 50 - width : 50;
  return (
    <div className="cot-net-row">
      <div className="cot-net-label">
        <strong>{label}</strong>
        <span>{netDescription(value)}</span>
      </div>
      <div className="cot-tug-track" aria-hidden="true">
        <span className="cot-tug-center" />
        {value !== null && (
          <span
            className={`cot-tug-fill ${tone} ${value < 0 ? "negative" : "positive"}`}
            style={{ left: `${left}%`, width: `${width}%` }}
          />
        )}
      </div>
      <div className="cot-tug-scale"><span>Net short</span><span>Net long</span></div>
    </div>
  );
}

function TugOfWarCard({ cot }: { cot: CotPositioningContext }) {
  const latest = cot.latest;
  const speculatorNet = latest?.managed_money_net_positioning ?? null;
  const commercialNet = latest?.producer_merchant_net_positioning ?? null;
  const maximum = Math.max(
    1,
    Math.abs(speculatorNet ?? 0),
    Math.abs(commercialNet ?? 0),
  );
  return (
    <article className="cot-card">
      <div className="cot-card-heading">
        <span className="macro-kicker">POSITIONING BALANCE</span>
        <h2>Speculators vs. commercials</h2>
      </div>
      <NetPositionRow
        label="Managed Money"
        value={speculatorNet}
        maximum={maximum}
        tone="speculators"
      />
      <NetPositionRow
        label="Producer / Merchant"
        value={commercialNet}
        maximum={maximum}
        tone="commercials"
      />
      <p className="cot-card-note">
        Each bar shows net contracts from the centre line; long and short positions are both included.
      </p>
    </article>
  );
}

function FlowValue({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="cot-flow-item">
      <span>{label}</span>
      <strong>{value === null ? "—" : contracts(value)}</strong>
      <small>contracts</small>
    </div>
  );
}

function FlowCard({ cot }: { cot: CotPositioningContext }) {
  const flow = cot.weekly_flow;
  return (
    <article className="cot-card">
      <div className="cot-card-heading">
        <span className="macro-kicker">WEEK-OVER-WEEK</span>
        <h2>Weekly flow breakdown</h2>
      </div>
      <strong className="cot-flow-action">{flow.action}</strong>
      <div className="cot-flow-grid">
        <FlowValue label="Longs added" value={flow.longs_added} />
        <FlowValue label="Longs closed" value={flow.longs_closed} />
        <FlowValue label="Shorts added" value={flow.shorts_added} />
        <FlowValue label="Shorts covered" value={flow.shorts_covered} />
      </div>
      <div className="cot-flow-net">
        <span>Net positioning change</span>
        <strong>{signedContracts(flow.net_change)} contracts</strong>
      </div>
    </article>
  );
}

function CrowdingCard({ cot }: { cot: CotPositioningContext }) {
  const crowding = cot.crowding;
  return (
    <article className="cot-card">
      <div className="cot-card-heading">
        <span className="macro-kicker">52-WEEK RANGE</span>
        <h2>Managed Money crowding</h2>
      </div>
      <div className="cot-crowding-reading">
        <strong>
          {crowding.percentile === null
            ? "—"
            : `${crowding.percentile.toFixed(0)}%`}
        </strong>
        <span>{crowding.classification}</span>
      </div>
      <div
        className={`cot-crowding-track ${crowding.percentile === null ? "unavailable" : ""}`}
        role="img"
        aria-label={
          crowding.percentile === null
            ? `Crowding unavailable: ${crowding.reports_used} of ${crowding.reports_required} weekly reports`
            : `${crowding.percentile.toFixed(0)}th percentile of the 52-week Managed Money net-position range`
        }
      >
        {crowding.percentile !== null && (
          <span
            className="cot-crowding-marker"
            style={{ left: `${crowding.percentile}%` }}
          />
        )}
      </div>
      <div className="cot-crowding-labels">
        <span>Crowded short</span><span>Balanced</span><span>Crowded long</span>
      </div>
      {crowding.percentile === null && (
        <p className="cot-card-note">
          {crowding.reports_used} of {crowding.reports_required} weekly reports saved; refresh data to build history.
        </p>
      )}
    </article>
  );
}

function PositioningChart({ reports }: { reports: CotPositioningReport[] }) {
  const width = 1000;
  const height = 270;
  const left = 34;
  const right = 18;
  const baseline = 126;
  const maxBarHeight = 88;
  const plotWidth = width - left - right;
  const maximum = Math.max(
    1,
    ...reports.flatMap((report) => [
      Math.abs(report.managed_money_net_positioning ?? 0),
      Math.abs(report.producer_merchant_net_positioning ?? 0),
    ]),
  );
  const step = reports.length ? plotWidth / reports.length : plotWidth;
  const barWidth = Math.max(2, Math.min(7, step * 0.3));
  const tickIndexes = reports.length <= 1
    ? [0]
    : [...new Set([0, Math.floor((reports.length - 1) / 2), reports.length - 1])];

  const bar = (
    report: CotPositioningReport,
    index: number,
    value: number | null,
    offset: number,
    kind: "managed" | "commercial",
  ) => {
    if (value === null) return null;
    const barHeight = Math.max(1, (Math.abs(value) / maximum) * maxBarHeight);
    const x = left + index * step + step / 2 + offset - barWidth / 2;
    const y = value >= 0 ? baseline - barHeight : baseline;
    return (
      <rect
        key={`${report.report_date}-${kind}`}
        x={x}
        y={y}
        width={barWidth}
        height={barHeight}
        rx="1.5"
        className={kind === "managed" ? "cot-chart-managed" : "cot-chart-commercial"}
      >
        <title>
          {reportDate(report.report_date)} · {kind === "managed" ? "Managed Money" : "Producer / Merchant"} net: {contracts(value)}
        </title>
      </rect>
    );
  };

  return (
    <div className="cot-chart-wrap">
      {reports.length === 0 ? (
        <div className="cot-chart-empty">Weekly positioning history will appear after a CFTC refresh.</div>
      ) : (
        <svg
          className="cot-positioning-chart"
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label="Weekly net positioning for Managed Money and Producer/Merchant COMEX gold traders"
          preserveAspectRatio="none"
        >
          <line x1={left} x2={width - right} y1={baseline} y2={baseline} className="cot-chart-zero" />
          {reports.map((report, index) => (
            <g key={report.report_date}>
              {bar(report, index, report.managed_money_net_positioning, -barWidth / 2, "managed")}
              {bar(report, index, report.producer_merchant_net_positioning, barWidth / 2, "commercial")}
            </g>
          ))}
          {tickIndexes.map((index) => {
            const report = reports[index];
            const x = left + index * step + step / 2;
            return (
              <text key={report.report_date} x={x} y={height - 13} className="cot-chart-date">
                {reportDate(report.report_date)}
              </text>
            );
          })}
          <text x={left} y="17" className="cot-chart-axis-label">Net long</text>
          <text x={left} y={height - 34} className="cot-chart-axis-label">Net short</text>
        </svg>
      )}
    </div>
  );
}

function actionTone(action: string): string {
  if (action.startsWith("Buyers in Control")) return "buyers";
  if (action.startsWith("Sellers in Control")) return "sellers";
  if (action.startsWith("Buyers Trimming") || action.startsWith("Sellers Trimming")) return "trimming";
  return "mixed";
}

function HistoryTable({ cot }: { cot: CotPositioningContext }) {
  const recent = useMemo(() => cot.history.slice(-8).reverse(), [cot.history]);
  return (
    <div className="cot-history-table-wrap">
      <table className="cot-history-table">
        <thead>
          <tr>
            <th>Report week</th>
            <th>MM longs</th>
            <th>MM shorts</th>
            <th>MM net</th>
            <th>Commercial net</th>
            <th>Weekly action</th>
          </tr>
        </thead>
        <tbody>
          {recent.map((report) => (
            <tr key={report.report_date}>
              <td>{reportDate(report.report_date)}</td>
              <td>{contracts(report.managed_money_long)}</td>
              <td>{contracts(report.managed_money_short)}</td>
              <td>{netDescription(report.managed_money_net_positioning)}</td>
              <td>{netDescription(report.producer_merchant_net_positioning)}</td>
              <td>
                <span className={`cot-action-tag ${actionTone(report.action_label)}`}>
                  {report.action_label}
                </span>
              </td>
            </tr>
          ))}
          {recent.length === 0 && (
            <tr><td colSpan={6}>No CFTC reports saved yet.</td></tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function mentorQuestion(cot: CotPositioningContext): string {
  const latest = cot.latest;
  const flow = cot.weekly_flow;
  const crowding = cot.crowding.percentile === null
    ? cot.crowding.classification
    : `${cot.crowding.percentile.toFixed(0)}th percentile (${cot.crowding.classification})`;
  return [
    "Explain the latest COMEX gold COT positioning for gold.",
    latest
      ? `Managed Money is ${netDescription(latest.managed_money_net_positioning)} and Producer/Merchant is ${netDescription(latest.producer_merchant_net_positioning)} as of ${latest.report_date}.`
      : "",
    `Weekly action: ${flow.action}; long change ${signedContracts(flow.long_change)} and short change ${signedContracts(flow.short_change)}.`,
    `52-week crowding: ${crowding}.`,
    "Explain the flow and positioning plainly, without giving a trade instruction.",
  ].filter(Boolean).join(" ");
}

function COTPositioningPage({
  onAskMentor,
}: {
  onAskMentor: (question: string) => void;
}) {
  const [snapshot, setSnapshot] = useState<MacroSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void getLatestMacroSnapshot()
      .then((result) => {
        if (active) setSnapshot(result);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load saved COT positioning.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const refresh = async () => {
    setRefreshing(true);
    setError(null);
    try {
      setSnapshot(await getMacroSnapshot());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not refresh CFTC positioning.");
    } finally {
      setRefreshing(false);
    }
  };

  const cot = snapshot?.cot_positioning ?? null;
  const reports = cot?.history ?? [];
  return (
    <section className="cot-page">
      <header className="cot-page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> COMEX GOLD · CFTC</div>
          <h1>COT Positioning</h1>
          <p>See who is adding risk, who is stepping back, and how crowded Managed Money positioning looks.</p>
        </div>
        <button className="quiet-button" onClick={() => void refresh()} type="button" disabled={refreshing}>
          <span className={refreshing ? "spin-mark" : ""}>↻</span>
          {refreshing ? "Refreshing CFTC data" : "Refresh COT data"}
        </button>
      </header>

      {error && <div className="inline-alert error-alert" role="alert">{error}</div>}
      {loading ? (
        <div className="cot-empty-card" role="status">Loading saved CFTC positioning…</div>
      ) : !cot?.latest ? (
        <div className="cot-empty-card">
          <strong>No COT report saved yet</strong>
          <span>Refresh COT data to load weekly COMEX gold positions from the CFTC.</span>
        </div>
      ) : (
        <>
          <section className="cot-hero" aria-label="Latest COT positioning read">
            <div className="cot-hero-copy">
              <span className="macro-kicker">PLAIN-ENGLISH WEEKLY READ</span>
              <h2>{cot.headline}</h2>
              <p>{cot.summary}</p>
            </div>
            <div className="cot-hero-meta">
              <span>Latest report</span>
              <strong>{reportDate(cot.latest.report_date)}</strong>
              <span>{cot.report_count} reports saved</span>
            </div>
          </section>

          <div className="cot-card-grid">
            <TugOfWarCard cot={cot} />
            <FlowCard cot={cot} />
            <CrowdingCard cot={cot} />
          </div>

          <section className="cot-panel">
            <div className="cot-section-heading">
              <div>
                <span className="macro-kicker">POSITIONING HISTORY</span>
                <h2>Net contracts by trader group</h2>
              </div>
              <div className="cot-chart-legend">
                <span><i className="managed" />Managed Money</span>
                <span><i className="commercial" />Producer / Merchant</span>
              </div>
            </div>
            <PositioningChart reports={reports} />
          </section>

          <section className="cot-panel">
            <div className="cot-section-heading">
              <div>
                <span className="macro-kicker">RECENT REPORTS</span>
                <h2>Last 8 weekly reports</h2>
              </div>
              <button
                className="primary-button"
                onClick={() => onAskMentor(mentorQuestion(cot))}
                type="button"
              >
                Ask Mentor About COT
              </button>
            </div>
            <HistoryTable cot={cot} />
          </section>
        </>
      )}
    </section>
  );
}

export default COTPositioningPage;
