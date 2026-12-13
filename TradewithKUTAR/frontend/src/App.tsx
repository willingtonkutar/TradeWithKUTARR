import { useCallback, useEffect, useState } from "react";

import {
  getEconomicCalendar,
  getMarketNews,
  getServiceStatus,
  refreshEconomicCalendar,
  sendTelegramTest,
} from "./api";
import EconomicCalendarPage from "./pages/EconomicCalendarPage";
import COTPositioningPage from "./pages/COTPositioningPage";
import MacroMentorPage from "./pages/MacroMentorPage";
import MarketNewsPage from "./pages/MarketNewsPage";
import SettingsPage from "./pages/SettingsPage";
import type { Section, ServiceStatus } from "./types";

type NavigationItem = { id: Section; label: string; mark: string };

const primaryNavigation: NavigationItem[] = [
  { id: "macro-mentor", label: "Macro Mentor", mark: "✳" },
  { id: "cot-positioning", label: "COT Positioning", mark: "⇄" },
  { id: "calendar", label: "Economic Calendar", mark: "◷" },
];

const toolNavigation: NavigationItem[] = [
  { id: "news", label: "Gold News", mark: "▤" },
  { id: "settings", label: "Settings", mark: "⚙" },
];

const navigation = [...primaryNavigation, ...toolNavigation];

function App() {
  const [section, setSection] = useState<Section>("macro-mentor");
  const [status, setStatus] = useState<ServiceStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [telegramSending, setTelegramSending] = useState(false);
  const [telegramMessage, setTelegramMessage] = useState<string | null>(null);
  const [mentorDraft, setMentorDraft] = useState<string | null>(null);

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

  useEffect(() => {
    if (section === "settings") void refreshStatus();
  }, [section, refreshStatus]);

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

  const openMentorWithQuestion = useCallback((question: string) => {
    setMentorDraft(question);
    setSection("macro-mentor");
  }, []);
  const clearMentorDraft = useCallback(() => setMentorDraft(null), []);
  const pageTitle = navigation.find((item) => item.id === section)?.label ?? "Macro Mentor";

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark">K</div>
          <div>
            <div className="brand-name">TradeWithKUTAR</div>
            <div className="brand-caption">GOLD MACRO DESK</div>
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
                  <span className="nav-mark" aria-hidden="true">{item.mark}</span>
                  <span>{item.label}</span>
                  {item.id === "macro-mentor" && <span className="nav-live-dot" aria-hidden="true" />}
                </button>
              ))}
            </nav>
          </div>
          <div className="sidebar-nav-group sidebar-tools-group">
            <div className="sidebar-section-label">TOOLS</div>
            <nav className="primary-nav" aria-label="Tools">
              {toolNavigation.map((item) => (
                <button
                  aria-current={section === item.id ? "page" : undefined}
                  className={`nav-item ${section === item.id ? "active" : ""}`}
                  key={item.id}
                  onClick={() => setSection(item.id)}
                  type="button"
                >
                  <span className="nav-mark" aria-hidden="true">{item.mark}</span>
                  <span>{item.label}</span>
                </button>
              ))}
            </nav>
          </div>
        </div>

        <div className="sidebar-bottom">
          <div className="scope-card">
            <span className="scope-icon">USD</span>
            <div>
              <strong>Macro first</strong>
              <span>No candle or trade execution</span>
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
              <span>MACRO</span>
            </div>
            <div className="connection-pill connected">
              <span className="connection-dot" />
              Local-first
            </div>
          </div>
        </header>

        <div className="page-content">
          {section === "macro-mentor" && (
            <MacroMentorPage
              initialQuestion={mentorDraft}
              onInitialQuestionConsumed={clearMentorDraft}
            />
          )}
          {section === "cot-positioning" && (
            <COTPositioningPage onAskMentor={openMentorWithQuestion} />
          )}
          {section === "calendar" && (
            <EconomicCalendarPage
              getCalendar={getEconomicCalendar}
              refreshCalendar={refreshEconomicCalendar}
            />
          )}
          {section === "news" && <MarketNewsPage getMarketNews={getMarketNews} />}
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
