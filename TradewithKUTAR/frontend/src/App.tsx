import { useCallback, useEffect, useRef, useState } from "react";

import {
  askMentor,
  getConversation,
  getConversationMessages,
  getLatestIntelligenceReport,
  getMarketHistory,
  getMarketNews,
  getMarketSnapshot,
  getServiceStatus,
  getSystemStatus,
  sendTelegramTest,
} from "./api";
import IntelligencePage from "./pages/IntelligencePage";
import HistoryPage from "./pages/HistoryPage";
import MentorPage from "./pages/MentorPage";
import MarketNewsPage from "./pages/MarketNewsPage";
import OverviewPage from "./pages/OverviewPage";
import SettingsPage from "./pages/SettingsPage";
import SystemStatusPage from "./pages/SystemStatusPage";
import type {
  ChatMessage,
  ConversationHistoryMessage,
  LatestIntelligenceResponse,
  MarketHistoryItem,
  MarketSnapshot,
  Section,
  ServiceStatus,
  SystemStatusResponse,
} from "./types";

type NavigationItem = { id: Section; label: string; mark: string };

const primaryNavigation: NavigationItem[] = [
  { id: "overview", label: "Overview", mark: "◫" },
  { id: "intelligence", label: "Intelligence", mark: "⌘" },
  { id: "mentor", label: "Market Mentor", mark: "✳" },
  { id: "history", label: "History", mark: "↗" },
  { id: "system-status", label: "System Status", mark: "◉" },
];

const toolNavigation: NavigationItem[] = [
  { id: "news", label: "Gold News", mark: "▤" },
  { id: "settings", label: "Settings", mark: "⚙" },
];

const navigation = [...primaryNavigation, ...toolNavigation];

function createMessage(role: ChatMessage["role"], content: string): ChatMessage {
  return {
    id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
    role,
    content,
    createdAt: new Date().toISOString(),
  };
}

function mapSavedMessages(messages: ConversationHistoryMessage[]): ChatMessage[] {
  return messages.map((message) => ({
    id: `saved-${message.id}`,
    serverMessageId: message.id,
    role: message.role,
    content: message.content,
    createdAt: message.created_at_utc,
    evidenceAvailable: message.evidence_available,
  }));
}

const CONVERSATION_STORAGE_KEY = "tradewithkutar.conversationId";

function getOrCreateConversationId(): string {
  const existing = window.localStorage.getItem(CONVERSATION_STORAGE_KEY);
  if (existing && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(existing)) {
    return existing;
  }
  const conversationId = window.crypto.randomUUID();
  window.localStorage.setItem(CONVERSATION_STORAGE_KEY, conversationId);
  return conversationId;
}

function App() {
  const [section, setSection] = useState<Section>("mentor");
  const [snapshot, setSnapshot] = useState<MarketSnapshot | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(true);
  const [snapshotError, setSnapshotError] = useState<string | null>(null);
  const [status, setStatus] = useState<ServiceStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [intelligence, setIntelligence] = useState<LatestIntelligenceResponse | null>(null);
  const [intelligenceLoading, setIntelligenceLoading] = useState(false);
  const [intelligenceError, setIntelligenceError] = useState<string | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatusResponse | null>(null);
  const [systemStatusLoading, setSystemStatusLoading] = useState(false);
  const [systemStatusError, setSystemStatusError] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [mentorLoading, setMentorLoading] = useState(false);
  const [mentorError, setMentorError] = useState<string | null>(null);
  const [telegramSending, setTelegramSending] = useState(false);
  const [telegramMessage, setTelegramMessage] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState(getOrCreateConversationId);
  const activeConversationId = useRef(conversationId);
  const [conversationLoading, setConversationLoading] = useState(true);
  const [conversationError, setConversationError] = useState<string | null>(null);
  const [conversationCursor, setConversationCursor] = useState<number | null>(null);
  const [conversationHasMore, setConversationHasMore] = useState(false);
  const [olderMessagesLoading, setOlderMessagesLoading] = useState(false);
  const [marketHistory, setMarketHistory] = useState<MarketHistoryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const refreshSnapshot = useCallback(async () => {
    setSnapshotLoading(true);
    setSnapshotError(null);
    try {
      setSnapshot(await getMarketSnapshot());
    } catch (error) {
      setSnapshotError(error instanceof Error ? error.message : "Could not load market data.");
    } finally {
      setSnapshotLoading(false);
    }
  }, []);

  const refreshStatus = useCallback(async () => {
    setStatusLoading(true);
    setStatusError(null);
    try {
      setStatus(await getServiceStatus());
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : "Could not load service status.");
      setStatus(null);
    } finally {
      setStatusLoading(false);
    }
  }, []);

  const refreshIntelligence = useCallback(async () => {
    setIntelligenceLoading(true);
    setIntelligenceError(null);
    try {
      setIntelligence(await getLatestIntelligenceReport());
    } catch (error) {
      setIntelligenceError(
        error instanceof Error ? error.message : "Could not load the saved intelligence report.",
      );
    } finally {
      setIntelligenceLoading(false);
    }
  }, []);

  const refreshSystemStatus = useCallback(async () => {
    setSystemStatusLoading(true);
    setSystemStatusError(null);
    try {
      setSystemStatus(await getSystemStatus());
    } catch (error) {
      setSystemStatusError(
        error instanceof Error ? error.message : "Could not load system status.",
      );
    } finally {
      setSystemStatusLoading(false);
    }
  }, []);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const response = await getMarketHistory();
      setMarketHistory(response.items);
    } catch (error) {
      setHistoryError(error instanceof Error ? error.message : "Could not load market history.");
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSnapshot();
    void refreshStatus();
    const timer = window.setInterval(() => void refreshSnapshot(), 60_000);
    return () => window.clearInterval(timer);
  }, [refreshSnapshot, refreshStatus]);

  useEffect(() => {
    let active = true;
    setConversationLoading(true);
    setConversationError(null);
    setMessages([]);
    setConversationCursor(null);
    setConversationHasMore(false);

    const restoreConversation = async () => {
      try {
        const savedConversation = await getConversation(conversationId);
        if (!active) return;
        if (savedConversation.messages.length === 0) return;

        const page = await getConversationMessages(conversationId, 100);
        if (!active) return;
        if (page.conversation_id !== conversationId) {
          throw new Error("The server returned messages for a different conversation.");
        }
        setMessages(mapSavedMessages(page.messages));
        setConversationCursor(page.next_before_message_id);
        setConversationHasMore(page.has_more);
      } catch (error) {
        if (active) {
          setConversationError(
            error instanceof Error ? error.message : "Could not restore the saved conversation.",
          );
        }
      } finally {
        if (active) setConversationLoading(false);
      }
    };

    void restoreConversation();
    return () => {
      active = false;
    };
  }, [conversationId]);

  useEffect(() => {
    if (section === "history") void refreshHistory();
  }, [section, refreshHistory]);

  useEffect(() => {
    if (section === "overview" || section === "intelligence") {
      void refreshIntelligence();
    }
    if (section === "system-status") {
      void refreshSystemStatus();
    }
  }, [section, refreshIntelligence, refreshSystemStatus]);

  const activateConversation = useCallback((nextConversationId: string) => {
    if (nextConversationId === activeConversationId.current) return;
    activeConversationId.current = nextConversationId;
    window.localStorage.setItem(CONVERSATION_STORAGE_KEY, nextConversationId);
    setMessages([]);
    setConversationCursor(null);
    setConversationHasMore(false);
    setOlderMessagesLoading(false);
    setConversationError(null);
    setMentorError(null);
    setConversationLoading(true);
    setConversationId(nextConversationId);
  }, []);

  const startNewConversation = useCallback(() => {
    activateConversation(window.crypto.randomUUID());
  }, [activateConversation]);

  const loadOlderMessages = useCallback(async (): Promise<boolean> => {
    if (!conversationHasMore || conversationCursor === null || olderMessagesLoading) return false;
    const requestedConversationId = conversationId;
    setOlderMessagesLoading(true);
    setConversationError(null);
    try {
      const page = await getConversationMessages(
        requestedConversationId,
        100,
        conversationCursor,
      );
      if (activeConversationId.current !== requestedConversationId) return false;
      if (page.conversation_id !== requestedConversationId) {
        throw new Error("The server returned messages for a different conversation.");
      }
      setMessages((current) =>
        [...mapSavedMessages(page.messages), ...current].sort(
          (left, right) => (left.serverMessageId ?? 0) - (right.serverMessageId ?? 0),
        ),
      );
      setConversationCursor(page.next_before_message_id);
      setConversationHasMore(page.has_more);
      return true;
    } catch (error) {
      if (activeConversationId.current === requestedConversationId) {
        setConversationError(
          error instanceof Error ? error.message : "Could not load earlier messages.",
        );
      }
      return false;
    } finally {
      if (activeConversationId.current === requestedConversationId) {
        setOlderMessagesLoading(false);
      }
    }
  }, [
    conversationHasMore,
    conversationCursor,
    conversationId,
    olderMessagesLoading,
  ]);

  const sendQuestion = async (rawQuestion: string): Promise<boolean> => {
    const question = rawQuestion.trim();
    if (!question || mentorLoading || conversationLoading) return false;

    const requestedConversationId = conversationId;
    setMentorError(null);
    const userMessage = createMessage("user", question);
    setMessages((current) => [...current, userMessage]);
    setMentorLoading(true);
    try {
      const history = messages
        .slice(-8)
        .map(({ role, content }) => ({ role, content: content.slice(0, 4000) }));
      const response = await askMentor(question, history, requestedConversationId);
      if (activeConversationId.current !== requestedConversationId) return false;
      if (response.conversation_id !== requestedConversationId) {
        throw new Error("The mentor response was associated with a different conversation.");
      }
      setSnapshot(response.market_snapshot);
      setMessages((current) => [...current, createMessage("assistant", response.answer)]);
      setConversationError(null);
      try {
        const page = await getConversationMessages(requestedConversationId, 100);
        if (activeConversationId.current !== requestedConversationId) return true;
        if (page.conversation_id !== requestedConversationId) {
          throw new Error("The server returned messages for a different conversation.");
        }
        setMessages(mapSavedMessages(page.messages));
        setConversationCursor(page.next_before_message_id);
        setConversationHasMore(page.has_more);
      } catch (error) {
        if (activeConversationId.current === requestedConversationId) {
          setConversationError(
            `The reply was received, but its saved evidence association could not be refreshed: ${
              error instanceof Error ? error.message : "unknown error"
            }`,
          );
        }
      }
      return true;
    } catch (error) {
      if (activeConversationId.current === requestedConversationId) {
        setMessages((current) => current.filter((message) => message.id !== userMessage.id));
        setMentorError(error instanceof Error ? error.message : "The mentor could not answer.");
      }
      return false;
    } finally {
      if (activeConversationId.current === requestedConversationId) {
        setMentorLoading(false);
      }
    }
  };

  const testTelegram = async () => {
    setTelegramSending(true);
    setTelegramMessage(null);
    try {
      await sendTelegramTest();
      setTelegramMessage("Test alert sent. Check your Telegram chat.");
    } catch (error) {
      setTelegramMessage(error instanceof Error ? error.message : "Telegram test failed.");
    } finally {
      setTelegramSending(false);
    }
  };

  const pageTitle = navigation.find((item) => item.id === section)?.label ?? "Market Mentor";
  const snapshotTime = snapshot
    ? new Date(snapshot.latest_completed_candle_utc).toLocaleString([], {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : null;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark">K</div>
          <div>
            <div className="brand-name">TradeWithKUTAR</div>
            <div className="brand-caption">MARKET INTELLIGENCE</div>
          </div>
        </div>

        <div className="sidebar-navigation">
          <div className="sidebar-nav-group">
            <div className="sidebar-section-label">WORKSPACE</div>
            <nav className="primary-nav" aria-label="Main navigation">
              {primaryNavigation.map((item) => (
                <button
                  aria-current={section === item.id ? "page" : undefined}
                  className={`nav-item ${section === item.id ? "active" : ""}`}
                  key={item.id}
                  onClick={() => setSection(item.id)}
                  type="button"
                >
                  <span className="nav-mark" aria-hidden="true">
                    {item.mark}
                  </span>
                  <span>{item.label}</span>
                  {item.id === "mentor" && (
                    <span className="nav-live-dot" aria-hidden="true" />
                  )}
                </button>
              ))}
            </nav>
          </div>
          <div className="sidebar-nav-group sidebar-tools-group">
            <div className="sidebar-section-label">TOOLS</div>
            <nav className="primary-nav" aria-label="Existing tools">
              {toolNavigation.map((item) => (
                <button
                  aria-current={section === item.id ? "page" : undefined}
                  className={`nav-item ${section === item.id ? "active" : ""}`}
                  key={item.id}
                  onClick={() => setSection(item.id)}
                  type="button"
                >
                  <span className="nav-mark" aria-hidden="true">
                    {item.mark}
                  </span>
                  <span>{item.label}</span>
                </button>
              ))}
            </nav>
          </div>
        </div>

        <div className="sidebar-bottom">
          <div className="scope-card">
            <span className="scope-icon">M15</span>
            <div>
              <strong>Analysis only</strong>
              <span>No trade execution</span>
            </div>
          </div>
          <div className="sidebar-version">LOCAL WORKSPACE · 0.1</div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{pageTitle}</strong>
          </div>
          <div className="topbar-meta">
            <div className="instrument-chip">
              <span className="gold-dot" />
              <strong>XAUUSD</strong>
              <span className="chip-divider" />
              <span>M15</span>
            </div>
            <div className={`connection-pill ${status?.mt5.connected ? "connected" : ""}`}>
              <span className="connection-dot" />
              {statusLoading
                ? "Checking MT5"
                : status
                  ? status.mt5.connected ? "MT5 connected" : "MT5 offline"
                  : "Backend offline"}
            </div>
          </div>
        </header>

        <div className="page-content">
          {section === "mentor" && (
            <MentorPage
              snapshot={snapshot}
              snapshotLoading={snapshotLoading}
              snapshotError={snapshotError}
              messages={messages}
              conversationId={conversationId}
              conversationLoading={conversationLoading}
              conversationError={conversationError}
              hasMoreMessages={conversationHasMore}
              olderMessagesLoading={olderMessagesLoading}
              loading={mentorLoading}
              error={mentorError}
              onSend={sendQuestion}
              onStartNewConversation={startNewConversation}
              onSelectConversation={activateConversation}
              onLoadOlderMessages={loadOlderMessages}
              onRefresh={refreshSnapshot}
            />
          )}
          {section === "overview" && (
            <OverviewPage
              snapshot={snapshot}
              loading={snapshotLoading}
              error={snapshotError}
              lastUpdated={snapshotTime}
              onRefresh={refreshSnapshot}
              onAskMentor={() => setSection("mentor")}
              onOpenIntelligence={() => setSection("intelligence")}
              intelligence={intelligence}
              intelligenceLoading={intelligenceLoading}
              intelligenceError={intelligenceError}
              onRefreshIntelligence={refreshIntelligence}
            />
          )}
          {section === "intelligence" && (
            <IntelligencePage
              intelligence={intelligence}
              loading={intelligenceLoading}
              error={intelligenceError}
              onRefresh={refreshIntelligence}
            />
          )}
          {section === "news" && (
            <MarketNewsPage getMarketNews={getMarketNews} />
          )}
          {section === "history" && (
            <HistoryPage
              items={marketHistory}
              loading={historyLoading}
              error={historyError}
              onRefresh={refreshHistory}
            />
          )}
          {section === "system-status" && (
            <SystemStatusPage
              status={systemStatus}
              loading={systemStatusLoading}
              error={systemStatusError}
              onRefresh={refreshSystemStatus}
              onOpenSettings={() => setSection("settings")}
            />
          )}
          {section === "settings" && (
            <SettingsPage
              status={status}
              loading={statusLoading}
              error={statusError}
              telegramSending={telegramSending}
              telegramMessage={telegramMessage}
              onRefresh={refreshStatus}
              onTestTelegram={testTelegram}
            />
          )}
        </div>
      </main>
    </div>
  );
}

export default App;
