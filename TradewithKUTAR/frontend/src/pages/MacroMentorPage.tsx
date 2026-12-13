import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import {
  askMacroMentor,
  getLatestMacroSnapshot,
  getMacroMentorConversation,
  getMacroMentorEvidence,
  getMacroSnapshot,
} from "../api";
import type {
  MacroMentorEvidenceResponse,
  MacroMentorMessage,
  MacroObservationSnapshot,
  MacroReleaseEvent,
  MacroSnapshot,
} from "../types";

interface DisplayMessage {
  key: string;
  id: number | null;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
  evidenceAvailable: boolean;
}

interface EvidenceState {
  loading: boolean;
  error: string | null;
  evidence: MacroMentorEvidenceResponse | null;
}

const CONVERSATION_STORAGE_KEY = "tradewithkutar.macroConversationId";

const prompts = [
  "What is the macro picture for gold right now?",
  "Are yields and the dollar confirming each other?",
  "Did the latest US release surprise the market?",
];

function getOrCreateConversationId(): string {
  const existing = window.localStorage.getItem(CONVERSATION_STORAGE_KEY);
  if (
    existing &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(existing)
  ) {
    return existing;
  }
  const created = window.crypto.randomUUID();
  window.localStorage.setItem(CONVERSATION_STORAGE_KEY, created);
  return created;
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function formatNumber(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return "Not reported";
  const formatted = new Intl.NumberFormat(undefined, {
    maximumFractionDigits: 4,
  }).format(value);
  if (unit === "percent") return `${formatted}%`;
  if (unit === "usd_per_troy_ounce") return `$${formatted}/oz`;
  if (unit === "jpy_per_usd") return `${formatted} JPY/USD`;
  if (unit === "contracts") return `${formatted} contracts`;
  return `${formatted} ${unit.replaceAll("_", " ")}`;
}

function deltaLabel(observation: MacroObservationSnapshot): string | null {
  const change = observation.changes.one_observation;
  if (change.status !== "available" || change.delta === null) return null;
  const sign = change.delta > 0 ? "+" : "";
  const unit = observation.current.unit === "percent" ? " pp" : "";
  return `Δ ${sign}${new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(change.delta)}${unit}`;
}

function findObservation(
  snapshot: MacroSnapshot,
  metric: string,
): MacroObservationSnapshot | undefined {
  return snapshot.observations.find((item) => item.metric === metric);
}

function MetricRow({
  snapshot,
  metric,
  label,
}: {
  snapshot: MacroSnapshot;
  metric: string;
  label: string;
}) {
  const item = findObservation(snapshot, metric);
  if (!item) {
    return (
      <div className="macro-metric-row">
        <span>{label}</span>
        <strong>Not available</strong>
      </div>
    );
  }

  return (
    <div className="macro-metric-row">
      <span>{label}</span>
      <div>
        <strong>{formatNumber(item.current.value, item.current.unit)}</strong>
        <small>
          {deltaLabel(item) ? `${deltaLabel(item)} · ` : ""}
          {item.current.observation_period}
          {item.current.freshness === "stale" ? " · stale" : ""}
        </small>
      </div>
    </div>
  );
}

function ReleaseRow({ event }: { event: MacroReleaseEvent }) {
  const releaseValue = event.release_status !== "reported"
    ? event.release_status.replaceAll("_", " ")
    : event.surprise_delta === null
      ? event.status.replaceAll("_", " ")
      : `${event.surprise_delta > 0 ? "+" : ""}${new Intl.NumberFormat(undefined, {
          maximumFractionDigits: 4,
        }).format(event.surprise_delta)} ${event.surprise_unit ?? ""} surprise`;
  return (
    <article className="macro-release-row">
      <div>
        <strong>{event.name}</strong>
        <span>{event.category} · {formatTime(event.scheduled_at_utc)}</span>
      </div>
      <div className={`macro-release-status status-${event.release_status}`}>
        <strong>{releaseValue}</strong>
        <span>
          {event.actual === null
            ? `Previous ${event.previous ?? "not reported"}${event.revised_previous === null ? "" : ` · Revised ${event.revised_previous}`} · Forecast ${event.forecast ?? "not reported"}`
            : `Actual ${event.actual} · Forecast ${event.forecast ?? "not reported"}`}
        </span>
      </div>
    </article>
  );
}

function MacroCards({ snapshot }: { snapshot: MacroSnapshot }) {
  const events = snapshot.release_events.slice(0, 4);
  const cot = snapshot.cot_positioning;
  return (
    <>
      <div className="macro-summary-banner">
        <div>
          <span className="macro-kicker">MACRO READ</span>
          <strong>{snapshot.macro_summary.classification.replaceAll("_", " ")}</strong>
        </div>
        <span>
          Snapshot · {formatTime(snapshot.captured_at_utc)}
        </span>
      </div>
      <div className="macro-card-grid">
        <article className="macro-data-card">
          <span className="macro-kicker">RATES</span>
          <h2>{snapshot.macro_summary.rates.classification.replaceAll("_", " ")}</h2>
          <MetricRow snapshot={snapshot} metric="real_10_year_treasury_yield" label="10Y real yield" />
          <MetricRow snapshot={snapshot} metric="nominal_2_year_treasury_yield" label="2Y nominal" />
          <MetricRow snapshot={snapshot} metric="nominal_10_year_treasury_yield" label="10Y nominal" />
          <MetricRow snapshot={snapshot} metric="10_year_breakeven_inflation_rate" label="10Y breakeven" />
        </article>
        <article className="macro-data-card">
          <span className="macro-kicker">USD PROXIES</span>
          <h2>{snapshot.macro_summary.dollar.classification.replaceAll("_", " ")}</h2>
          <MetricRow snapshot={snapshot} metric="us_dollar_index" label="DXY" />
          <MetricRow snapshot={snapshot} metric="usd_jpy" label="USDJPY" />
          <p className="macro-card-note">Dollar proxies can confirm or conflict with rate pressure.</p>
        </article>
        <article className="macro-data-card macro-events-card">
          <span className="macro-kicker">US RELEASES</span>
          <h2>Surprises &amp; pending data</h2>
          {events.length > 0 ? events.map((event) => (
            <ReleaseRow key={event.event_id ?? `${event.name}-${event.scheduled_at_utc}`} event={event} />
          )) : <p className="macro-card-note">No saved Tier-1 release records yet.</p>}
        </article>
        <article className="macro-data-card">
          <span className="macro-kicker">POSITIONING &amp; SPOT</span>
          <h2>Context, not a signal</h2>
          <MetricRow snapshot={snapshot} metric="managed_money_net_positioning" label="COT managed money net" />
          <MetricRow snapshot={snapshot} metric="spot_gold_reference" label="Spot reference" />
          {cot && (
            <p className="macro-card-note">
              {cot.headline}
              {cot.crowding.percentile !== null
                ? ` · ${cot.crowding.percentile.toFixed(0)}th percentile`
                : ` · ${cot.crowding.classification}`}
            </p>
          )}
          <p className="macro-card-note">COT is weekly; spot is a price anchor only.</p>
        </article>
      </div>
    </>
  );
}

function toDisplayMessages(messages: MacroMentorMessage[]): DisplayMessage[] {
  return messages.map((message) => ({
    key: `saved-${message.id}`,
    id: message.id,
    role: message.role,
    content: message.content,
    createdAt: message.created_at_utc,
    evidenceAvailable: message.evidence_available,
  }));
}

interface MacroMentorPageProps {
  initialQuestion?: string | null;
  onInitialQuestionConsumed?: () => void;
}

function MacroMentorPage({
  initialQuestion,
  onInitialQuestionConsumed,
}: MacroMentorPageProps) {
  const [snapshot, setSnapshot] = useState<MacroSnapshot | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [snapshotError, setSnapshotError] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState(getOrCreateConversationId);
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [conversationLoading, setConversationLoading] = useState(true);
  const [conversationError, setConversationError] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [answerError, setAnswerError] = useState<string | null>(null);
  const [expandedEvidence, setExpandedEvidence] = useState<number[]>([]);
  const [evidence, setEvidence] = useState<Record<number, EvidenceState>>({});
  const conversationRef = useRef<HTMLDivElement>(null);
  const activeConversationId = useRef(conversationId);

  activeConversationId.current = conversationId;

  useEffect(() => {
    if (!initialQuestion) return;
    setQuestion(initialQuestion);
    onInitialQuestionConsumed?.();
  }, [initialQuestion, onInitialQuestionConsumed]);

  useEffect(() => {
    let active = true;
    setSnapshotLoading(true);
    setConversationLoading(true);
    void Promise.allSettled([
      getLatestMacroSnapshot(),
      getMacroMentorConversation(conversationId),
    ]).then(([snapshotResult, conversationResult]) => {
      if (!active) return;
      if (snapshotResult.status === "fulfilled") {
        setSnapshot(snapshotResult.value);
        setSnapshotError(null);
      } else {
        setSnapshotError(
          snapshotResult.reason instanceof Error
            ? snapshotResult.reason.message
            : "Could not load the saved macro snapshot.",
        );
      }
      if (conversationResult.status === "fulfilled") {
        setMessages(toDisplayMessages(conversationResult.value.messages));
        setConversationError(null);
      } else {
        setConversationError(
          conversationResult.reason instanceof Error
            ? conversationResult.reason.message
            : "Could not restore this macro conversation.",
        );
      }
      setSnapshotLoading(false);
      setConversationLoading(false);
    });
    return () => {
      active = false;
    };
  }, [conversationId]);

  useEffect(() => {
    conversationRef.current?.scrollTo({
      top: conversationRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages, sending]);

  const refreshSnapshot = async () => {
    setRefreshing(true);
    setSnapshotError(null);
    try {
      setSnapshot(await getMacroSnapshot());
    } catch (error) {
      setSnapshotError(error instanceof Error ? error.message : "Could not refresh macro data.");
    } finally {
      setRefreshing(false);
    }
  };

  const startNewConversation = () => {
    const nextId = window.crypto.randomUUID();
    window.localStorage.setItem(CONVERSATION_STORAGE_KEY, nextId);
    activeConversationId.current = nextId;
    setConversationId(nextId);
    setMessages([]);
    setExpandedEvidence([]);
    setEvidence({});
    setAnswerError(null);
  };

  const loadEvidence = async (messageId: number) => {
    setEvidence((current) => ({
      ...current,
      [messageId]: { loading: true, error: null, evidence: null },
    }));
    try {
      const result = await getMacroMentorEvidence(conversationId, messageId);
      if (activeConversationId.current !== conversationId) return;
      setEvidence((current) => ({
        ...current,
        [messageId]: { loading: false, error: null, evidence: result },
      }));
    } catch (error) {
      if (activeConversationId.current !== conversationId) return;
      setEvidence((current) => ({
        ...current,
        [messageId]: {
          loading: false,
          error: error instanceof Error ? error.message : "Could not load saved macro evidence.",
          evidence: null,
        },
      }));
    }
  };

  const toggleEvidence = async (messageId: number) => {
    if (expandedEvidence.includes(messageId)) {
      setExpandedEvidence((current) => current.filter((id) => id !== messageId));
      return;
    }
    setExpandedEvidence((current) => [...current, messageId]);
    if (!evidence[messageId]?.evidence && !evidence[messageId]?.loading) {
      await loadEvidence(messageId);
    }
  };

  const sendQuestion = async (raw: string) => {
    const text = raw.trim();
    if (!text || sending || conversationLoading || !snapshot?.captured_at_utc) return;
    const requestedConversationId = conversationId;
    const temporaryId = `pending-${Date.now()}`;
    setAnswerError(null);
    setMessages((current) => [
      ...current,
      {
        key: temporaryId,
        id: null,
        role: "user",
        content: text,
        createdAt: new Date().toISOString(),
        evidenceAvailable: false,
      },
    ]);
    setSending(true);
    try {
      const response = await askMacroMentor(text, requestedConversationId);
      if (activeConversationId.current !== requestedConversationId) return;
      if (response.conversation_id !== requestedConversationId) {
        throw new Error("The answer was saved to a different macro conversation.");
      }
      setSnapshot(response.macro_context);
      const saved = await getMacroMentorConversation(requestedConversationId);
      if (activeConversationId.current === requestedConversationId) {
        setMessages(toDisplayMessages(saved.messages));
      }
    } catch (error) {
      if (activeConversationId.current === requestedConversationId) {
        setMessages((current) => current.filter((message) => message.key !== temporaryId));
        setAnswerError(error instanceof Error ? error.message : "The Macro Mentor could not answer.");
      }
    } finally {
      if (activeConversationId.current === requestedConversationId) setSending(false);
    }
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = question.trim();
    if (!text || sending || conversationLoading || !snapshot?.captured_at_utc) return;
    setQuestion("");
    void sendQuestion(text);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  };

  const canAsk = Boolean(snapshot?.captured_at_utc) && !snapshotLoading;
  return (
    <section className="macro-mentor-page">
      <header className="macro-mentor-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> GOLD MACRO DESK</div>
          <h1>Macro Mentor</h1>
          <p>Rates, the dollar, releases, and positioning—explained for gold, without candle or structure analysis.</p>
        </div>
        <div className="macro-heading-actions">
          <button
            className="quiet-button"
            onClick={() => void refreshSnapshot()}
            type="button"
            disabled={refreshing}
          >
            <span className={refreshing ? "spin-mark" : ""}>↻</span>
            {refreshing ? "Refreshing" : "Refresh macro data"}
          </button>
          <button className="primary-button" onClick={startNewConversation} type="button" disabled={sending}>
            + New chat
          </button>
        </div>
      </header>

      {snapshotLoading ? (
        <div className="macro-empty-card" role="status">Loading your saved macro context…</div>
      ) : snapshot?.captured_at_utc ? (
        <MacroCards snapshot={snapshot} />
      ) : (
        <div className="macro-empty-card">
          <strong>Your macro desk is ready.</strong>
          <p>Refresh macro data to collect and save current yields, dollar proxies, releases, and positioning.</p>
          {snapshotError && <p className="inline-alert error-alert" role="alert">{snapshotError}</p>}
          <button className="primary-button" onClick={() => void refreshSnapshot()} type="button" disabled={refreshing}>
            {refreshing ? "Collecting macro data…" : "Load macro data"}
          </button>
        </div>
      )}
      {snapshotError && snapshot?.captured_at_utc && (
        <div className="inline-alert error-alert" role="alert">{snapshotError}</div>
      )}

      <section className="macro-chat-card" aria-label="Macro Mentor conversation">
        <div className="macro-chat-header">
          <div>
            <span className="macro-kicker">SAVED LOCALLY</span>
            <h2>Ask about the bigger picture</h2>
          </div>
          {snapshot?.captured_at_utc && (
            <span className={`macro-source-state state-${snapshot.status}`}>
              {snapshot.status} · {snapshot.observations.length} series
            </span>
          )}
        </div>
        <div className="macro-chat-scroll" ref={conversationRef}>
          {conversationLoading && <div className="thinking-row" role="status">Restoring this macro conversation…</div>}
          {conversationError && <div className="inline-alert error-alert" role="alert">{conversationError}</div>}
          {!conversationLoading && messages.length === 0 && (
            <div className="macro-chat-empty">
              <strong>What is driving gold?</strong>
              <span>Ask about yields, dollar confirmation, data surprises, or positioning.</span>
              <div className="prompt-chips">
                {prompts.map((prompt) => (
                  <button
                    key={prompt}
                    onClick={() => void sendQuestion(prompt)}
                    type="button"
                    disabled={!canAsk || sending}
                  >
                    {prompt}<span>↗</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((message) => {
            const isExpanded = message.id !== null && expandedEvidence.includes(message.id);
            const panel = message.id === null ? undefined : evidence[message.id];
            return (
              <article
                className={`chat-message ${message.role === "user" ? "user-message" : "assistant-message"}`}
                key={message.key}
              >
                <div className={message.role === "user" ? "user-message-label" : "message-author"}>
                  {message.role === "assistant" && <span className="assistant-avatar small-avatar">K</span>}
                  <strong>{message.role === "user" ? "You" : "Macro Mentor"}</strong>
                  <time className="message-time" dateTime={message.createdAt}>{formatTime(message.createdAt)}</time>
                </div>
                <div className="message-copy">{message.content}</div>
                {message.role === "assistant" && message.id !== null && message.evidenceAvailable && (
                  <div className="macro-evidence">
                    <button className="quiet-button" onClick={() => void toggleEvidence(message.id!)} type="button">
                      {isExpanded ? "Hide saved macro context" : "View macro context used"}
                    </button>
                    {isExpanded && (
                      <div className="macro-evidence-body">
                        {panel?.loading && <p role="status">Loading saved context…</p>}
                        {panel?.error && <p className="inline-alert error-alert" role="alert">{panel.error}</p>}
                        {panel?.evidence && (
                          <>
                            <p>Captured {formatTime(panel.evidence.captured_at_utc)}</p>
                            <MacroCards snapshot={panel.evidence.macro_context} />
                          </>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })}
          {sending && (
            <div className="thinking-row" role="status">
              <span className="assistant-avatar small-avatar">K</span>
              <span className="thinking-dots"><i /><i /><i /></span>
              <span>Reading the saved macro context</span>
            </div>
          )}
          {answerError && <div className="inline-alert error-alert" role="alert">{answerError}</div>}
        </div>
        <form className="composer macro-composer" onSubmit={submit}>
          <label className="sr-only" htmlFor="macro-mentor-question">Ask the Macro Mentor</label>
          <textarea
            id="macro-mentor-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask what is moving gold and why…"
            maxLength={2000}
            rows={2}
            disabled={sending || conversationLoading}
          />
          <div className="composer-bottom">
            <span><kbd>Enter</kbd> to send <span className="composer-divider">·</span> <kbd>Shift + Enter</kbd> for a new line</span>
            <button className="primary-button" type="submit" disabled={!canAsk || sending || conversationLoading || !question.trim()}>
              {sending ? "Thinking…" : "Ask Macro Mentor"}
            </button>
          </div>
        </form>
      </section>
    </section>
  );
}

export default MacroMentorPage;
