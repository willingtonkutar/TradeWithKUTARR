import { useCallback, useEffect, useRef, useState } from "react";

import {
  getAssistantMessageEvidence,
  getConversationArchive,
  getConversationMessages,
} from "../api";
import HistoricalReportViewer from "../components/HistoricalReportViewer";
import type {
  ConversationArchiveItem,
  ConversationMessagesResponse,
  HistoricalMessageEvidenceResponse,
  MarketHistoryItem,
} from "../types";

interface Props {
  items: MarketHistoryItem[];
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}

type HistoryTab = "conversations" | "observations";
type EvidencePanelState = {
  loading: boolean;
  error: string | null;
  evidence: HistoricalMessageEvidenceResponse | null;
};

const ARCHIVE_PAGE_SIZE = 20;
const MESSAGE_PAGE_SIZE = 50;

function label(value: string): string {
  return value.replaceAll("_", " ");
}

function displayTimestamp(value: string | null | undefined): string {
  if (!value) return "Timestamp not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function conversationTitle(firstUserMessage: string | null): string {
  const firstQuestion = firstUserMessage?.trim();
  if (!firstQuestion) return "Conversation";
  return firstQuestion.length > 110 ? `${firstQuestion.slice(0, 107)}…` : firstQuestion;
}

function HistoryPage({ items, loading, error, onRefresh }: Props) {
  const [activeTab, setActiveTab] = useState<HistoryTab>("conversations");
  const [conversations, setConversations] = useState<ConversationArchiveItem[]>([]);
  const [archiveLoading, setArchiveLoading] = useState(true);
  const [archiveError, setArchiveError] = useState<string | null>(null);
  const [archiveHasMore, setArchiveHasMore] = useState(false);
  const [archiveOffset, setArchiveOffset] = useState(0);
  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [conversationPage, setConversationPage] = useState<ConversationMessagesResponse | null>(null);
  const [conversationLoading, setConversationLoading] = useState(false);
  const [conversationError, setConversationError] = useState<string | null>(null);
  const [olderMessagesLoading, setOlderMessagesLoading] = useState(false);
  const [evidencePanels, setEvidencePanels] = useState<Record<number, EvidencePanelState>>({});
  const [expandedEvidence, setExpandedEvidence] = useState<number[]>([]);
  const conversationRequest = useRef(0);

  const loadArchive = useCallback(async (offset: number, replace: boolean) => {
    setArchiveLoading(true);
    setArchiveError(null);
    try {
      const response = await getConversationArchive(ARCHIVE_PAGE_SIZE, offset);
      setConversations((current) =>
        replace ? response.items : [...current, ...response.items],
      );
      setArchiveOffset(offset + response.items.length);
      setArchiveHasMore(response.has_more);
    } catch (loadError) {
      setArchiveError(
        loadError instanceof Error ? loadError.message : "Could not load the conversation archive.",
      );
    } finally {
      setArchiveLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadArchive(0, true);
  }, [loadArchive]);

  const selectConversation = async (conversationId: string) => {
    const requestId = conversationRequest.current + 1;
    conversationRequest.current = requestId;
    setSelectedConversationId(conversationId);
    setConversationPage(null);
    setConversationLoading(true);
    setConversationError(null);
    setEvidencePanels({});
    setExpandedEvidence([]);
    try {
      const response = await getConversationMessages(conversationId, MESSAGE_PAGE_SIZE);
      if (conversationRequest.current === requestId) setConversationPage(response);
    } catch (loadError) {
      if (conversationRequest.current === requestId) {
        setConversationError(
          loadError instanceof Error ? loadError.message : "Could not load this conversation.",
        );
      }
    } finally {
      if (conversationRequest.current === requestId) setConversationLoading(false);
    }
  };

  const loadOlderMessages = async () => {
    if (
      !selectedConversationId ||
      !conversationPage?.next_before_message_id ||
      olderMessagesLoading
    ) {
      return;
    }
    setOlderMessagesLoading(true);
    setConversationError(null);
    try {
      const olderPage = await getConversationMessages(
        selectedConversationId,
        MESSAGE_PAGE_SIZE,
        conversationPage.next_before_message_id,
      );
      setConversationPage((current) => {
        if (!current || current.conversation_id !== olderPage.conversation_id) return current;
        const messages = new Map(
          [...olderPage.messages, ...current.messages].map((message) => [message.id, message]),
        );
        return {
          ...current,
          messages: [...messages.values()].sort((left, right) => left.id - right.id),
          has_more: olderPage.has_more,
          next_before_message_id: olderPage.next_before_message_id,
        };
      });
    } catch (loadError) {
      setConversationError(
        loadError instanceof Error ? loadError.message : "Could not load earlier messages.",
      );
    } finally {
      setOlderMessagesLoading(false);
    }
  };

  const toggleEvidence = async (messageId: number) => {
    if (expandedEvidence.includes(messageId)) {
      setExpandedEvidence((current) => current.filter((id) => id !== messageId));
      return;
    }
    setExpandedEvidence((current) => [...current, messageId]);
    if (evidencePanels[messageId]?.evidence || evidencePanels[messageId]?.loading) return;
    if (!selectedConversationId) return;

    setEvidencePanels((current) => ({
      ...current,
      [messageId]: { loading: true, error: null, evidence: null },
    }));
    try {
      const evidence = await getAssistantMessageEvidence(selectedConversationId, messageId);
      setEvidencePanels((current) => ({
        ...current,
        [messageId]: { loading: false, error: null, evidence },
      }));
    } catch (loadError) {
      setEvidencePanels((current) => ({
        ...current,
        [messageId]: {
          loading: false,
          error: loadError instanceof Error ? loadError.message : "Could not load saved evidence.",
          evidence: null,
        },
      }));
    }
  };

  const refreshSelectedEvidence = async (messageId: number) => {
    if (!selectedConversationId) return;
    setEvidencePanels((current) => ({
      ...current,
      [messageId]: { loading: true, error: null, evidence: null },
    }));
    try {
      const evidence = await getAssistantMessageEvidence(selectedConversationId, messageId);
      setEvidencePanels((current) => ({
        ...current,
        [messageId]: { loading: false, error: null, evidence },
      }));
    } catch (loadError) {
      setEvidencePanels((current) => ({
        ...current,
        [messageId]: {
          loading: false,
          error: loadError instanceof Error ? loadError.message : "Could not load saved evidence.",
          evidence: null,
        },
      }));
    }
  };

  return (
    <section className="standard-page archive-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> RESEARCH ARCHIVE</div>
          <h1>History</h1>
        </div>
        {activeTab === "conversations" ? (
          <button
            className="quiet-button"
            disabled={archiveLoading}
            onClick={() => void loadArchive(0, true)}
            type="button"
          >
            <span className={archiveLoading ? "spin-mark" : ""}>↻</span>
            {archiveLoading ? "Loading" : "Refresh archive"}
          </button>
        ) : (
          <button className="quiet-button" disabled={loading} onClick={onRefresh} type="button">
            <span className={loading ? "spin-mark" : ""}>↻</span>
            {loading ? "Loading" : "Refresh observations"}
          </button>
        )}
      </div>

      <div className="history-tabs" role="tablist" aria-label="History views">
        <button
          aria-selected={activeTab === "conversations"}
          className={activeTab === "conversations" ? "active" : ""}
          onClick={() => setActiveTab("conversations")}
          role="tab"
          type="button"
        >
          Mentor conversations
        </button>
        <button
          aria-selected={activeTab === "observations"}
          className={activeTab === "observations" ? "active" : ""}
          onClick={() => setActiveTab("observations")}
          role="tab"
          type="button"
        >
          Market observations
        </button>
      </div>

      {activeTab === "conversations" ? (
        <div className="research-archive">
          <p className="history-intro">
            Revisit saved questions, Mentor responses and the exact evidence captured for each
            response. Historical reports are never refreshed or replaced with current data.
          </p>
          {archiveError && <div className="inline-alert error-alert" role="alert">{archiveError}</div>}

          {archiveLoading && conversations.length === 0 ? (
            <div className="empty-panel"><div className="loading-ring" /><p>Loading saved conversations…</p></div>
          ) : conversations.length === 0 ? (
            archiveError ? null : (
              <div className="history-empty content-card">
                <span className="card-kicker">RESEARCH ARCHIVE</span>
                <h2>No saved conversations yet.</h2>
                <p>Mentor conversations appear here after a response has been saved by the backend.</p>
              </div>
            )
          ) : (
            <div className="conversation-archive-layout">
              <aside className="conversation-archive-list" aria-label="Saved conversations">
                <div className="archive-list-heading">
                  <strong>Conversations</strong>
                  <span>{conversations.length}{archiveHasMore ? "+" : ""} loaded</span>
                </div>
                <div className="archive-list-items">
                  {conversations.map((conversation) => (
                    <button
                      aria-pressed={selectedConversationId === conversation.conversation_id}
                      className={`archive-conversation ${selectedConversationId === conversation.conversation_id ? "selected" : ""}`}
                      key={conversation.conversation_id}
                      onClick={() => void selectConversation(conversation.conversation_id)}
                      type="button"
                    >
                      <strong>{conversationTitle(conversation.first_user_message)}</strong>
                      <span>{displayTimestamp(conversation.updated_at_utc)}</span>
                      <span>
                        {conversation.message_count} messages ·{" "}
                        {conversation.evidence_report_count} saved reports
                      </span>
                      <span className="archive-id">{conversation.conversation_id}</span>
                    </button>
                  ))}
                </div>
                {archiveHasMore && (
                  <button
                    className="quiet-button archive-more-button"
                    disabled={archiveLoading}
                    onClick={() => void loadArchive(archiveOffset, false)}
                    type="button"
                  >
                    {archiveLoading ? "Loading…" : "Load more conversations"}
                  </button>
                )}
              </aside>

              <section className="conversation-detail" aria-label="Conversation detail">
                {!selectedConversationId ? (
                  <div className="archive-detail-empty">
                    <strong>Select a conversation</strong>
                    <p>Choose an entry to review its original messages and saved reports.</p>
                  </div>
                ) : (
                  <>
                    <header className="conversation-detail-header">
                      <span className="historical-kicker">CONVERSATION</span>
                      <h2>
                        {conversationTitle(
                          conversations.find(
                            (item) => item.conversation_id === selectedConversationId,
                          )?.first_user_message ?? null,
                        )}
                      </h2>
                      <p className="archive-id">{selectedConversationId}</p>
                    </header>
                    {conversationError && (
                      <div className="inline-alert error-alert" role="alert">
                        Conversation unavailable: {conversationError}
                      </div>
                    )}
                    {conversationLoading ? (
                      <div className="empty-panel"><div className="loading-ring" /><p>Loading conversation…</p></div>
                    ) : conversationPage ? (
                      <>
                        {conversationPage.has_more && (
                          <button
                            className="quiet-button load-older-button"
                            disabled={olderMessagesLoading}
                            onClick={() => void loadOlderMessages()}
                            type="button"
                          >
                            {olderMessagesLoading ? "Loading earlier messages…" : "Load earlier messages"}
                          </button>
                        )}
                        {conversationPage.messages.length > 0 ? (
                          <div className="conversation-message-list">
                            {conversationPage.messages.map((message) => {
                              const evidenceState = evidencePanels[message.id];
                              const isExpanded = expandedEvidence.includes(message.id);
                              return (
                                <article
                                  className={`history-message ${message.role === "assistant" ? "assistant" : "user"}`}
                                  key={message.id}
                                >
                                  <div className="history-message-header">
                                    <strong>{message.role === "assistant" ? "Market Mentor" : "You"}</strong>
                                    <time dateTime={message.created_at_utc}>
                                      {displayTimestamp(message.created_at_utc)}
                                    </time>
                                  </div>
                                  <p className="history-message-content">{message.content}</p>
                                  {message.role === "assistant" && (
                                    <div className="historical-evidence-control">
                                      {message.evidence_available ? (
                                        <>
                                          <button
                                            className="evidence-toggle-button"
                                            aria-expanded={isExpanded}
                                            onClick={() => void toggleEvidence(message.id)}
                                            type="button"
                                          >
                                            {isExpanded ? "Hide saved report" : "Inspect saved report"}
                                          </button>
                                          {isExpanded && (
                                            <div className="historical-evidence-panel">
                                              {evidenceState?.loading ? (
                                                <div className="historical-evidence-loading" role="status">
                                                  Loading the saved report…
                                                </div>
                                              ) : evidenceState?.error ? (
                                                <div className="inline-alert error-alert" role="alert">
                                                  {evidenceState.error}
                                                  <button
                                                    className="evidence-retry-button"
                                                    onClick={() => void refreshSelectedEvidence(message.id)}
                                                    type="button"
                                                  >
                                                    Retry
                                                  </button>
                                                </div>
                                              ) : evidenceState?.evidence ? (
                                                <HistoricalReportViewer evidence={evidenceState.evidence} />
                                              ) : null}
                                            </div>
                                          )}
                                        </>
                                      ) : (
                                        <p className="historical-evidence-missing" role="status">
                                          Historical evidence was not saved for this assistant response.
                                        </p>
                                      )}
                                    </div>
                                  )}
                                </article>
                              );
                            })}
                          </div>
                        ) : (
                          <div className="archive-detail-empty">
                            <strong>No messages are available.</strong>
                            <p>This conversation may have been removed or has no saved messages.</p>
                          </div>
                        )}
                      </>
                    ) : null}
                  </>
                )}
              </section>
            </div>
          )}
        </div>
      ) : (
        <MarketObservationHistory
          error={error}
          items={items}
          loading={loading}
        />
      )}
    </section>
  );
}

function MarketObservationHistory({
  items,
  loading,
  error,
}: {
  items: MarketHistoryItem[];
  loading: boolean;
  error: string | null;
}) {
  return (
    <div className="market-history-view">
      <p className="history-intro">
        Saved completed-candle observations and how their evidence changes over time.
        History begins when this app records snapshots; it does not invent or backfill observations.
      </p>
      {error && <div className="inline-alert error-alert" role="alert">{error}</div>}

      {loading && items.length === 0 ? (
        <div className="empty-panel"><div className="loading-ring" /><p>Loading saved observations…</p></div>
      ) : items.length === 0 ? (
        <div className="history-empty content-card">
          <div className="history-orbit">
            <span className="orbit-dot dot-one" />
            <span className="orbit-dot dot-two" />
            <span className="orbit-center">M15</span>
          </div>
          <span className="card-kicker">YOUR MARKET JOURNAL</span>
          <h2>No saved observations yet.</h2>
          <p>Open the Market Overview while the local backend and MT5 are available. Each new completed M15 candle is stored once.</p>
          <div className="planned-list">
            <span><i /> Structural direction and confirmed swings</span>
            <span><i /> Immediate behaviour and price progress</span>
            <span><i /> Volatility, tick volume, and evidence alignment</span>
          </div>
        </div>
      ) : (
        <div className="history-list">
          {items.map((item) => {
            const state = item.snapshot.market_state;
            const progress = state.price_progress.net_change;
            const rangeRatio = state.volatility.expansion_ratio;
            const volumeRatio = state.volume.relative_to_baseline;
            return (
              <article className="history-entry content-card" key={item.id}>
                <div className="history-entry-header">
                  <div>
                    <span className="card-kicker">{item.snapshot.symbol} · M15</span>
                    <h2>
                      <time dateTime={item.candle_time_utc}>
                        {new Date(item.candle_time_utc).toLocaleString()}
                      </time>
                    </h2>
                  </div>
                  <span className="history-phase">{label(state.phase)}</span>
                </div>
                <div className="history-dimensions">
                  <span>Structure <strong>{label(state.structural_direction.direction)}</strong></span>
                  <span>Immediate <strong>{label(state.immediate_behavior.classification)}</strong></span>
                  <span>Volatility <strong>{label(state.volatility.classification)}{rangeRatio === null ? "" : ` · ${rangeRatio.toFixed(2)}×`}</strong></span>
                  <span>Progress <strong>{progress === null ? "Unavailable" : `${progress > 0 ? "+" : ""}${progress.toFixed(5)}`}</strong></span>
                  <span>Evidence alignment <strong>{label(state.evidence_alignment.classification)}</strong></span>
                  <span>Tick volume <strong>{volumeRatio === null ? "Unavailable" : `${volumeRatio.toFixed(2)}× baseline`}</strong></span>
                </div>
                {item.observations.length > 0 && (
                  <ul className="history-observations">
                    {item.observations.slice(0, 5).map((observation, index) => (
                      <li key={`${observation.category}-${index}`}>{observation.content}</li>
                    ))}
                  </ul>
                )}
              </article>
            );
          })}
        </div>
      )}
      <p className="history-storage-note">Market observations and Mentor conversations are stored separately.</p>
    </div>
  );
}

export default HistoryPage;
