import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { getAssistantMessageEvidence, getConversationArchive } from "../api";
import HistoricalReportViewer from "../components/HistoricalReportViewer";
import type {
  ChatMessage,
  ConversationArchiveItem,
  HistoricalMessageEvidenceResponse,
  MarketSnapshot,
} from "../types";

interface Props {
  snapshot: MarketSnapshot | null;
  snapshotLoading: boolean;
  snapshotError: string | null;
  messages: ChatMessage[];
  conversationId: string;
  conversationLoading: boolean;
  conversationError: string | null;
  hasMoreMessages: boolean;
  olderMessagesLoading: boolean;
  loading: boolean;
  error: string | null;
  onSend: (question: string) => Promise<boolean>;
  onStartNewConversation: () => void;
  onSelectConversation: (conversationId: string) => void;
  onLoadOlderMessages: () => Promise<boolean>;
  onRefresh: () => void;
}

type EvidencePanelState = {
  loading: boolean;
  error: string | null;
  evidence: HistoricalMessageEvidenceResponse | null;
};

const ARCHIVE_PAGE_SIZE = 20;

const prompts = [
  "Explain the current market phase using the evidence.",
  "How does tick volume compare with recent price movement?",
  "What is uncertain or missing in this market read?",
];

function formatLabel(value: string): string {
  return value.replaceAll("_", " ");
}

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return "Timestamp not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function conversationTitle(value: string | null | undefined): string {
  const question = value?.trim();
  if (!question) return "Conversation";
  return question.length > 78 ? `${question.slice(0, 75)}…` : question;
}

function Briefing({ snapshot }: { snapshot: MarketSnapshot }) {
  const evidence = snapshot.market_state.evidence.slice(0, 3);
  return (
    <article className="briefing-card">
      <div className="message-author">
        <span className="assistant-avatar">K</span>
        <div>
          <strong>Current market snapshot</strong>
          <span>
            Latest completed M15 candle · {snapshot.symbol} · separate from saved response evidence
          </span>
        </div>
        <span className="briefing-tag">CURRENT SNAPSHOT</span>
      </div>
      <p className="briefing-lead">
        Current read: <strong>{formatLabel(snapshot.market_state.phase)}</strong>.
      </p>
      <p className="briefing-dimensions">
        Structure: {formatLabel(snapshot.market_state.structural_direction.direction)} ·
        Immediate: {formatLabel(snapshot.market_state.immediate_behavior.classification)} ·
        Volatility: {formatLabel(snapshot.market_state.volatility.classification)} ·
        Alignment: {formatLabel(snapshot.market_state.evidence_alignment.classification)}
      </p>
      {evidence.length > 0 ? (
        <ul className="evidence-list">
          {evidence.map((item) => <li key={item}>{item}</li>)}
        </ul>
      ) : (
        <p className="muted-copy">
          There is not enough completed-candle evidence for a detailed read yet.
        </p>
      )}
      <div className="briefing-foot">
        <span>{snapshot.candles_used} completed candles analyzed</span>
        <span>{formatTimestamp(snapshot.latest_completed_candle_utc)}</span>
      </div>
    </article>
  );
}

function MentorPage({
  snapshot,
  snapshotLoading,
  snapshotError,
  messages,
  conversationId,
  conversationLoading,
  conversationError,
  hasMoreMessages,
  olderMessagesLoading,
  loading,
  error,
  onSend,
  onStartNewConversation,
  onSelectConversation,
  onLoadOlderMessages,
  onRefresh,
}: Props) {
  const [question, setQuestion] = useState("");
  const [conversations, setConversations] = useState<ConversationArchiveItem[]>([]);
  const [archiveLoading, setArchiveLoading] = useState(true);
  const [archiveError, setArchiveError] = useState<string | null>(null);
  const [archiveHasMore, setArchiveHasMore] = useState(false);
  const [archiveOffset, setArchiveOffset] = useState(0);
  const [evidencePanels, setEvidencePanels] = useState<Record<number, EvidencePanelState>>({});
  const [expandedEvidence, setExpandedEvidence] = useState<number[]>([]);
  const conversationRef = useRef<HTMLDivElement>(null);
  const skipNextAutoScroll = useRef(false);
  const selectedConversationId = useRef(conversationId);
  const evidenceRequests = useRef<Record<number, number>>({});
  const archiveRequest = useRef(0);

  selectedConversationId.current = conversationId;

  const loadArchive = useCallback(async (offset: number, replace: boolean) => {
    const requestId = archiveRequest.current + 1;
    archiveRequest.current = requestId;
    setArchiveLoading(true);
    setArchiveError(null);
    try {
      const response = await getConversationArchive(ARCHIVE_PAGE_SIZE, offset);
      if (archiveRequest.current !== requestId) return;
      setConversations((current) =>
        replace ? response.items : [...current, ...response.items],
      );
      setArchiveOffset(offset + response.items.length);
      setArchiveHasMore(response.has_more);
    } catch (loadError) {
      if (archiveRequest.current === requestId) {
        setArchiveError(
          loadError instanceof Error
            ? loadError.message
            : "Could not load the conversation archive.",
        );
      }
    } finally {
      if (archiveRequest.current === requestId) setArchiveLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadArchive(0, true);
    return () => {
      archiveRequest.current += 1;
    };
  }, [loadArchive]);

  useEffect(() => {
    setQuestion("");
    setEvidencePanels({});
    setExpandedEvidence([]);
    evidenceRequests.current = {};
  }, [conversationId]);

  useEffect(() => {
    if (skipNextAutoScroll.current) {
      skipNextAutoScroll.current = false;
      return;
    }
    conversationRef.current?.scrollTo({
      top: conversationRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages]);

  useEffect(() => {
    if (loading) {
      conversationRef.current?.scrollTo({
        top: conversationRef.current.scrollHeight,
        behavior: "smooth",
      });
    }
  }, [loading]);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = question.trim();
    if (!text || loading || conversationLoading || olderMessagesLoading) return;
    setQuestion("");
    void sendQuestion(text);
  };

  const sendQuestion = async (text: string) => {
    const saved = await onSend(text);
    if (saved) void loadArchive(0, true);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  };

  const loadOlderMessages = async () => {
    skipNextAutoScroll.current = true;
    const loaded = await onLoadOlderMessages();
    if (!loaded) skipNextAutoScroll.current = false;
  };

  const loadEvidence = async (message: ChatMessage) => {
    const messageId = message.serverMessageId;
    if (messageId === undefined) return;
    const requestedConversationId = conversationId;
    const requestId = (evidenceRequests.current[messageId] ?? 0) + 1;
    evidenceRequests.current[messageId] = requestId;
    setEvidencePanels((current) => ({
      ...current,
      [messageId]: { loading: true, error: null, evidence: null },
    }));
    try {
      const evidence = await getAssistantMessageEvidence(requestedConversationId, messageId);
      if (
        selectedConversationId.current !== requestedConversationId ||
        evidenceRequests.current[messageId] !== requestId
      ) {
        return;
      }
      if (
        evidence.conversation_id !== requestedConversationId ||
        evidence.assistant_message_id !== messageId
      ) {
        throw new Error("The server returned evidence for a different assistant response.");
      }
      setEvidencePanels((current) => ({
        ...current,
        [messageId]: { loading: false, error: null, evidence },
      }));
    } catch (loadError) {
      if (
        selectedConversationId.current === requestedConversationId &&
        evidenceRequests.current[messageId] === requestId
      ) {
        setEvidencePanels((current) => ({
          ...current,
          [messageId]: {
            loading: false,
            error: loadError instanceof Error ? loadError.message : "Could not load saved evidence.",
            evidence: null,
          },
        }));
      }
    }
  };

  const toggleEvidence = async (message: ChatMessage) => {
    const messageId = message.serverMessageId;
    if (messageId === undefined) return;
    if (expandedEvidence.includes(messageId)) {
      setExpandedEvidence((current) => current.filter((id) => id !== messageId));
      return;
    }
    setExpandedEvidence((current) => [...current, messageId]);

    const currentPanel = evidencePanels[messageId];
    if (currentPanel?.evidence || currentPanel?.loading) return;
    await loadEvidence(message);
  };

  const currentConversation = conversations.find(
    (item) => item.conversation_id === conversationId,
  );
  const firstUserMessage = messages.find((message) => message.role === "user")?.content;
  const selectedTitle = currentConversation?.first_user_message
    ? conversationTitle(currentConversation.first_user_message)
    : messages.length === 0
      ? "New conversation"
      : hasMoreMessages
        ? "Current conversation"
        : conversationTitle(firstUserMessage);
  const busy = loading || conversationLoading || olderMessagesLoading;

  return (
    <section className="mentor-layout">
      <div className="mentor-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> YOUR MARKET ANALYST</div>
          <h1>Market Mentor</h1>
          <p>
            Explore market structure and macro context. Each answer keeps its original
            intelligence report attached for later review.
          </p>
        </div>
        <button
          className="quiet-button"
          onClick={onRefresh}
          type="button"
          disabled={snapshotLoading}
        >
          <span className={snapshotLoading ? "spin-mark" : ""}>↻</span>
          {snapshotLoading ? "Refreshing" : "Refresh market"}
        </button>
      </div>

      <div className="mentor-workspace-grid">
        <aside className="mentor-conversation-sidebar" aria-label="Conversation history">
          <div className="mentor-sidebar-heading">
            <div>
              <span className="mentor-sidebar-kicker">RESEARCH THREADS</span>
              <h2>Conversations</h2>
            </div>
            <button
              className="primary-button mentor-new-button"
              onClick={onStartNewConversation}
              type="button"
              disabled={busy}
            >
              + New
            </button>
          </div>
          <div className="mentor-selected-conversation">
            <span>SELECTED</span>
            <strong>{selectedTitle}</strong>
            <code title={conversationId}>{conversationId}</code>
          </div>
          {archiveError && (
            <div className="inline-alert error-alert mentor-archive-alert" role="alert">
              <span>{archiveError}</span>
              <button onClick={() => void loadArchive(0, true)} type="button">Retry</button>
            </div>
          )}
          <div className="mentor-conversation-list" aria-live="polite">
            {conversations.map((conversation) => (
              <button
                aria-pressed={conversation.conversation_id === conversationId}
                className={`mentor-conversation-item ${
                  conversation.conversation_id === conversationId ? "selected" : ""
                }`}
                disabled={busy}
                key={conversation.conversation_id}
                onClick={() => onSelectConversation(conversation.conversation_id)}
                title={conversation.conversation_id}
                type="button"
              >
                <strong>{conversationTitle(conversation.first_user_message)}</strong>
                <span>
                  {formatTimestamp(conversation.updated_at_utc)} · {conversation.message_count} messages
                </span>
                <span>
                  {conversation.evidence_report_count} saved report
                  {conversation.evidence_report_count === 1 ? "" : "s"}
                </span>
              </button>
            ))}
            {!archiveLoading && conversations.length === 0 && !archiveError && (
              <p className="mentor-archive-empty">Saved conversations will appear here.</p>
            )}
          </div>
          {archiveLoading && (
            <p className="mentor-archive-status" role="status">Loading conversations…</p>
          )}
          {archiveHasMore && (
            <button
              className="quiet-button mentor-load-archive"
              disabled={archiveLoading || busy}
              onClick={() => void loadArchive(archiveOffset, false)}
              type="button"
            >
              Load older conversations
            </button>
          )}
        </aside>

        <div className="mentor-main">
          <div className="mentor-context-strip">
            <span className={`status-bead ${snapshot ? "good" : snapshotError ? "bad" : ""}`} />
            <span>
              {snapshot
                ? `Current ${snapshot.symbol} snapshot · completed M15 candle · ${new Date(snapshot.latest_completed_candle_utc).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
                : snapshotLoading
                  ? "Loading the current M15 snapshot"
                  : "Current market snapshot unavailable"}
            </span>
            <span className="context-scope">M15 + Unified Intelligence per question</span>
          </div>

          <div className="conversation-panel">
            <div className="conversation-scroll" ref={conversationRef}>
              {snapshotError && (
                <div className="inline-alert error-alert" role="alert">
                  <strong>Market data unavailable</strong>
                  <span>{snapshotError}</span>
                  <button onClick={onRefresh} type="button">Try again</button>
                </div>
              )}
              {snapshot && <Briefing snapshot={snapshot} />}

              {conversationLoading && (
                <div className="thinking-row" role="status">Restoring this conversation…</div>
              )}
              {conversationError && (
                <div className="inline-alert error-alert" role="alert">
                  Conversation history could not be synchronized: {conversationError}
                </div>
              )}

              {hasMoreMessages && (
                <div className="load-older-messages">
                  <button
                    className="quiet-button"
                    disabled={olderMessagesLoading || loading || conversationLoading}
                    onClick={() => void loadOlderMessages()}
                    type="button"
                  >
                    {olderMessagesLoading ? "Loading earlier messages…" : "Load earlier messages"}
                  </button>
                </div>
              )}

              {!conversationLoading && messages.length === 0 && (
                <div className="mentor-empty-state">
                  <span className="mentor-sidebar-kicker">A NEW RESEARCH THREAD</span>
                  <h2>Start with a question.</h2>
                  <p>
                    The Mentor uses the existing completed-candle snapshot and Unified
                    Intelligence report. The saved report for each answer can be inspected below it.
                  </p>
                </div>
              )}

              {messages.map((message) => {
                const messageId = message.serverMessageId;
                const panel = messageId === undefined ? undefined : evidencePanels[messageId];
                const evidenceIsExpanded =
                  messageId !== undefined && expandedEvidence.includes(messageId);
                return (
                  <article
                    className={`chat-message ${message.role === "user" ? "user-message" : "assistant-message"}`}
                    key={message.id}
                  >
                    {message.role === "assistant" ? (
                      <div className="message-author">
                        <span className="assistant-avatar small-avatar">K</span>
                        <strong>Market Mentor</strong>
                        <time className="message-time" dateTime={message.createdAt}>
                          {formatTimestamp(message.createdAt)}
                        </time>
                      </div>
                    ) : (
                      <div className="user-message-label">
                        You <time dateTime={message.createdAt}>{formatTimestamp(message.createdAt)}</time>
                      </div>
                    )}
                    <div className="message-copy">{message.content}</div>
                    {message.role === "assistant" && message.evidenceAvailable === true &&
                      messageId !== undefined && (
                        <div className="mentor-message-evidence">
                          <button
                            aria-expanded={evidenceIsExpanded}
                            className="quiet-button"
                            onClick={() => void toggleEvidence(message)}
                            type="button"
                          >
                            {evidenceIsExpanded ? "Hide attached evidence" : "Inspect attached evidence"}
                          </button>
                          {evidenceIsExpanded && (
                            <div className="mentor-evidence-panel">
                              {panel?.loading && (
                                <p className="mentor-evidence-status" role="status">
                                  Loading the original report for this response…
                                </p>
                              )}
                              {panel?.error && (
                                <div className="inline-alert error-alert" role="alert">
                                  Could not load this response’s saved evidence: {panel.error}
                                  <button
                                    onClick={() => void loadEvidence(message)}
                                    type="button"
                                  >
                                    Retry
                                  </button>
                                </div>
                              )}
                              {panel?.evidence && <HistoricalReportViewer evidence={panel.evidence} />}
                            </div>
                          )}
                        </div>
                      )}
                    {message.role === "assistant" && message.evidenceAvailable === false && (
                      <p className="mentor-evidence-unavailable">
                        No historical report was saved for this response. Current data is not substituted.
                      </p>
                    )}
                    {message.role === "assistant" &&
                      message.evidenceAvailable == null && (
                        <p className="mentor-evidence-unavailable">
                          {loading
                            ? "Verifying the saved evidence association…"
                            : "The saved evidence association could not be verified. Reload this conversation to check it."}
                        </p>
                      )}
                  </article>
                );
              })}

              {loading && (
                <div className="thinking-row" role="status">
                  <span className="assistant-avatar small-avatar">K</span>
                  <span className="thinking-dots"><i /><i /><i /></span>
                  <span>Reading the latest market and macro context</span>
                </div>
              )}
              {error && (
                <div className="inline-alert error-alert chat-error" role="alert">{error}</div>
              )}
            </div>

            {messages.length === 0 && snapshot && (
              <div className="suggested-prompts">
                <span className="suggested-label">EXPLORE THIS SNAPSHOT</span>
                <div className="prompt-chips">
                  {prompts.map((prompt) => (
                    <button
                      key={prompt}
                      onClick={() => void sendQuestion(prompt)}
                      type="button"
                      disabled={busy}
                    >
                      {prompt}<span>↗</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <form className="composer" onSubmit={submit}>
              <label className="sr-only" htmlFor="mentor-question">Ask the market mentor</label>
              <textarea
                id="mentor-question"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Ask about structure, macro context, evidence, or uncertainty…"
                maxLength={2000}
                rows={2}
                disabled={busy}
              />
              <div className="composer-bottom">
                <span>
                  <kbd>Enter</kbd> to send <span className="composer-divider">·</span>{" "}
                  <kbd>Shift + Enter</kbd> for a new line
                </span>
                <button
                  className="send-button"
                  type="submit"
                  disabled={!question.trim() || busy}
                >
                  <span>{loading ? "Thinking" : "Ask mentor"}</span>
                  <span className="send-arrow">↑</span>
                </button>
              </div>
            </form>
          </div>
          <div className="mentor-disclaimer">
            <span className="disclaimer-mark">i</span>
            Contextual market analysis, not a trading instruction. Claude may be uncertain.
          </div>
        </div>
      </div>
    </section>
  );
}

export default MentorPage;
