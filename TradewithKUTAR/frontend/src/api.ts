import type {
  ConversationResponse,
  ConversationArchiveResponse,
  ConversationMessagesResponse,
  HistoricalMessageEvidenceResponse,
  MarketSnapshot,
  MarketHistoryItem,
  MentorResponse,
  MarketNewsResponse,
  ServiceStatus,
  ChatRole,
  ConversationEvidenceResponse,
  EconomicCalendarResponse,
  LatestIntelligenceResponse,
  SystemStatusResponse,
  MacroMentorConversationResponse,
  MacroMentorEvidenceResponse,
  MacroMentorResponse,
  MacroSnapshot,
} from "./types";

interface ConversationTurn {
  role: ChatRole;
  content: string;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });
  const responseText = await response.text();
  let body: unknown;
  try {
    body = JSON.parse(responseText);
  } catch {
    const detail = responseText.replace(/\s+/g, " ").trim().slice(0, 240);
    if (!response.ok) {
      throw new Error(
        detail
          ? `Request failed (${response.status}): ${detail}`
          : `Request failed (${response.status}).`,
      );
    }
    throw new Error(`The server returned invalid JSON (${response.status}).`);
  }

  if (!response.ok) {
    const detail =
      typeof body === "object" && body !== null && "detail" in body
        ? String(body.detail)
        : `Request failed (${response.status}).`;
    throw new Error(detail);
  }
  return body as T;
}

export function getMarketSnapshot(): Promise<MarketSnapshot> {
  return requestJson<MarketSnapshot>("/api/market/snapshot");
}

export function getMacroSnapshot(): Promise<MacroSnapshot> {
  return requestJson<MacroSnapshot>("/api/macro/snapshot", { method: "POST" });
}

export function getLatestMacroSnapshot(): Promise<MacroSnapshot> {
  return requestJson<MacroSnapshot>("/api/macro/latest");
}

export function askMacroMentor(
  question: string,
  conversationId: string,
): Promise<MacroMentorResponse> {
  return requestJson<MacroMentorResponse>("/api/macro/ask", {
    method: "POST",
    body: JSON.stringify({ question, conversation_id: conversationId }),
  });
}

export function getMacroMentorConversation(
  conversationId: string,
  limit = 100,
): Promise<MacroMentorConversationResponse> {
  return requestJson<MacroMentorConversationResponse>(
    `/api/macro/conversations/${encodeURIComponent(conversationId)}?limit=${limit}`,
  );
}

export function getMacroMentorEvidence(
  conversationId: string,
  assistantMessageId: number,
): Promise<MacroMentorEvidenceResponse> {
  return requestJson<MacroMentorEvidenceResponse>(
    `/api/macro/conversations/${encodeURIComponent(conversationId)}/messages/${assistantMessageId}/context`,
  );
}

export function getServiceStatus(): Promise<ServiceStatus> {
  return requestJson<ServiceStatus>("/api/status");
}

export function getLatestIntelligenceReport(): Promise<LatestIntelligenceResponse> {
  return requestJson<LatestIntelligenceResponse>("/api/intelligence/latest");
}

export function getSystemStatus(): Promise<SystemStatusResponse> {
  return requestJson<SystemStatusResponse>("/api/system/status");
}

export function getMarketHistory(limit = 50): Promise<{ items: MarketHistoryItem[] }> {
  return requestJson<{ items: MarketHistoryItem[] }>(`/api/history/snapshots?limit=${limit}`);
}

export function getMarketNews(limit = 3): Promise<MarketNewsResponse> {
  return requestJson<MarketNewsResponse>(`/api/news/feed?limit=${limit}`);
}

export function getEconomicCalendar(week?: string): Promise<EconomicCalendarResponse> {
  const query = new URLSearchParams({ limit: "60" });
  if (week) query.set("week", week);
  return requestJson<EconomicCalendarResponse>(`/api/calendar?${query.toString()}`);
}

export function refreshEconomicCalendar(): Promise<EconomicCalendarResponse> {
  return requestJson<EconomicCalendarResponse>("/api/calendar/refresh?limit=60", {
    method: "POST",
  });
}

export function getConversation(conversationId: string): Promise<ConversationResponse> {
  return requestJson<ConversationResponse>(
    `/api/conversations/${encodeURIComponent(conversationId)}`,
  );
}

export function getConversationArchive(
  limit = 20,
  offset = 0,
): Promise<ConversationArchiveResponse> {
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return requestJson<ConversationArchiveResponse>(`/api/conversations?${query.toString()}`);
}

export function getConversationMessages(
  conversationId: string,
  limit = 50,
  beforeMessageId?: number,
): Promise<ConversationMessagesResponse> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (beforeMessageId !== undefined) {
    query.set("before_message_id", String(beforeMessageId));
  }
  return requestJson<ConversationMessagesResponse>(
    `/api/conversations/${encodeURIComponent(conversationId)}/messages?${query.toString()}`,
  );
}

export function getAssistantMessageEvidence(
  conversationId: string,
  assistantMessageId: number,
): Promise<HistoricalMessageEvidenceResponse> {
  return requestJson<HistoricalMessageEvidenceResponse>(
    `/api/conversations/${encodeURIComponent(conversationId)}/messages/${assistantMessageId}/evidence`,
  );
}

export function getConversationEvidence(
  conversationId: string,
  limit = 2,
): Promise<ConversationEvidenceResponse> {
  return requestJson<ConversationEvidenceResponse>(
    `/api/conversations/${encodeURIComponent(conversationId)}/evidence?limit=${limit}`,
  );
}

export function askMentor(
  question: string,
  history: ConversationTurn[],
  conversationId: string,
): Promise<MentorResponse> {
  return requestJson<MentorResponse>("/api/mentor/ask", {
    method: "POST",
    body: JSON.stringify({ question, history, conversation_id: conversationId }),
  });
}

export function sendTelegramTest(): Promise<{ status: string }> {
  return requestJson<{ status: string }>("/api/alerts/telegram", {
    method: "POST",
    body: JSON.stringify({
      message: "TradeWithKUTAR test alert · Telegram delivery is working.",
    }),
  });
}
