import type { ReactNode } from "react";

import type { ServiceStatus } from "../types";

interface Props {
  status: ServiceStatus | null;
  loading: boolean;
  error: string | null;
  telegramSending: boolean;
  telegramMessage: string | null;
  onRefresh: () => void;
  onTestTelegram: () => void;
}

function SettingsPage({
  status,
  loading,
  error,
  telegramSending,
  telegramMessage,
  onRefresh,
  onTestTelegram,
}: Props) {
  return (
    <section className="standard-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> CONFIGURATION</div>
          <h1>Settings</h1>
        </div>
        <button className="quiet-button" onClick={onRefresh} type="button" disabled={loading}>
          <span className={loading ? "spin-mark" : ""}>↻</span>
          {loading ? "Checking" : "Refresh status"}
        </button>
      </div>
      <p className="settings-intro">
        Service health and setup status. Credentials stay in the backend&apos;s local <code>.env</code> file.
      </p>
      {error && <div className="inline-alert error-alert" role="alert">{error}</div>}

      <div className="settings-grid">
        <ServiceCard
          eyebrow="MARKET DATA"
          title="MetaTrader 5"
          icon="M"
          state={
            loading
              ? "Checking terminal…"
              : status
                ? status.mt5.connected ? "Connected" : "Not connected"
                : "Unavailable"
          }
          healthy={status?.mt5.connected ?? false}
          detail={
            status
              ? `${status.mt5.symbol} · ${status.mt5.timeframe} · completed candles only`
              : "Could not read the local backend status."
          }
          footer="Read-only data access · No orders are sent"
        />
        <ServiceCard
          eyebrow="AI PROVIDER"
          title="Claude"
          icon="✳"
          state={
            loading
              ? "Checking configuration…"
              : status
                ? !status.claude.enabled
                  ? "Disabled"
                  : status.claude.configured ? "Configured" : "Not configured"
                : "Unavailable"
          }
          healthy={status?.claude.configured ?? false}
          detail={
            status?.claude.enabled && status.claude.configured
              ? `Model: ${status.claude.model}`
              : status && !status.claude.enabled
                ? "Claude is disabled. Set ENABLE_CLAUDE=true in the local backend .env to enable answers."
                : status
                  ? "Add CLAUDE_API_KEY to the local backend .env file to enable mentor answers."
                : "Could not read the local backend status."
          }
          footer="The API key is never sent to this browser"
        />
        <ServiceCard
          eyebrow="OBSERVATIONS"
          title="Telegram alerts"
          icon="↗"
          state={
            loading
              ? "Checking configuration…"
              : status?.telegram.ready
                ? "Ready"
                : status?.telegram.configured
                  ? "Disabled"
                  : status
                    ? "Not configured"
                    : "Unavailable"
          }
          healthy={status?.telegram.ready ?? false}
          detail={
            status?.telegram.ready
              ? "On-demand observation alerts are enabled."
              : status?.telegram.configured
                ? "Credentials are set, but Telegram alerts are disabled."
                : status
                  ? "Set the bot token and chat ID in the backend .env; then enable alerts."
                  : "Could not read the local backend status."
          }
          footer="Test sends a single setup-check message"
          action={
            <button
              className="secondary-button"
              onClick={onTestTelegram}
              type="button"
              disabled={!status?.telegram.ready || telegramSending}
            >
              {telegramSending ? "Sending…" : "Send test alert"}
            </button>
          }
        />
      </div>
      {telegramMessage && (
        <div className={`inline-alert ${telegramMessage.includes("sent") ? "success-alert" : "error-alert"}`} role="status">
          {telegramMessage}
        </div>
      )}

      <div className="security-note">
        <span className="security-icon">⌑</span>
        <div>
          <strong>Private by design</strong>
          <p>Do not paste credentials here. Edit <code>TradewithKUTAR/.env</code> on this computer and restart the backend if settings change.</p>
        </div>
      </div>
    </section>
  );
}

function ServiceCard({
  eyebrow,
  title,
  icon,
  state,
  healthy,
  detail,
  footer,
  action,
}: {
  eyebrow: string;
  title: string;
  icon: string;
  state: string;
  healthy: boolean;
  detail: string;
  footer: string;
  action?: ReactNode;
}) {
  return (
    <article className="service-card content-card">
      <div className="service-card-top">
        <span className="service-icon">{icon}</span>
        <span className={`service-state ${healthy ? "state-good" : ""}`}>
          <i />{state}
        </span>
      </div>
      <span className="card-kicker">{eyebrow}</span>
      <h2>{title}</h2>
      <p className="service-detail">{detail}</p>
      <div className="service-footer">
        <span>{footer}</span>
        {action}
      </div>
    </article>
  );
}

export default SettingsPage;
