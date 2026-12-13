export type ChatRole = "user" | "assistant";

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  createdAt: string;
  serverMessageId?: number;
  evidenceAvailable?: boolean | null;
}

export interface Candle {
  time: number;
  time_utc: string;
  open: number;
  high: number;
  low: number;
  close: number;
  tick_volume: number;
  spread: number | null;
}

export interface MarketState {
  phase: string;
  evidence: string[];
  range_expansion_ratio: number | null;
  range_overlap_ratio: number | null;
  structure: {
    classification: string;
    evidence: string[];
    swing_highs: Array<{ time_utc: string; price: number }>;
    swing_lows: Array<{ time_utc: string; price: number }>;
  };
  structural_direction: {
    direction: string;
    classification: string;
    evidence: string[];
  };
  immediate_behavior: {
    classification: string;
    lookback_candles?: number;
    range_overlap_ratio?: number | null;
    up_closes?: number;
    down_closes?: number;
    evidence: string[];
  };
  volatility: {
    classification: string;
    expansion_ratio: number | null;
    recent_mean_range: number | null;
    baseline_mean_range: number | null;
    evidence: string[];
  };
  price_progress: {
    direction: string;
    lookback_candles: number;
    net_change: number | null;
    directional_efficiency: number | null;
    up_closes: number;
    down_closes: number;
    evidence: string[];
  };
  evidence_alignment: {
    classification: string;
    structural_direction?: string;
    price_progress_direction?: string;
    evidence: string[];
  };
  volume: {
    kind: "tick_volume";
    classification: string;
    latest: number | null;
    baseline: number | null;
    relative_to_baseline: number | null;
    note: string;
  };
}

export interface MarketSnapshot {
  symbol: string;
  timeframe: "M15";
  candles_used: number;
  latest_completed_candle_utc: string;
  latest_candles: Candle[];
  market_state: MarketState;
}

export interface ServiceStatus {
  market_news: {
    provider: string;
    configured: boolean;
  };
  claude: {
    enabled: boolean;
    configured: boolean;
    model: string | null;
  };
  telegram: {
    enabled: boolean;
    configured: boolean;
    ready: boolean;
  };
}

export interface MentorResponse {
  answer: string;
  market_snapshot: MarketSnapshot;
  conversation_id: string;
}

export interface MacroChange {
  status: string;
  observations_back: number;
  delta: number | null;
  percent_change: number | null;
  from_period: string | null;
}

export interface MacroObservationSnapshot {
  metric: string;
  series_id: string;
  source: string;
  current: {
    value: number | null;
    unit: string;
    observation_period: string;
    retrieved_at_utc: string;
    published_at_utc: string | null;
    status: string;
    freshness: string;
    source_url: string | null;
    source_metadata: Record<string, unknown>;
  };
  history_count: number;
  changes: {
    one_observation: MacroChange;
    five_observations: MacroChange;
  };
}

export interface MacroReleaseEvent {
  event_id: string | null;
  name: string;
  category: string;
  scheduled_at_utc: string;
  previous: string | null;
  revised_previous: string | null;
  forecast: string | null;
  actual: string | null;
  numeric_forecast: number | null;
  numeric_actual: number | null;
  surprise_delta: number | null;
  surprise_percent: number | null;
  surprise_unit: string | null;
  status: string;
  release_status: "upcoming" | "awaiting_actual" | "reported" | "not_reported" | string;
  freshness: string;
  source: string;
  captured_at_utc: string;
  source_metadata: Record<string, unknown>;
}

export interface CotPositioningReport {
  report_date: string;
  status: string;
  freshness: string;
  managed_money_long: number | null;
  managed_money_short: number | null;
  managed_money_net_positioning: number | null;
  producer_merchant_long: number | null;
  producer_merchant_short: number | null;
  producer_merchant_net_positioning: number | null;
  long_change: number | null;
  short_change: number | null;
  net_change: number | null;
  action_label: string;
}

export interface CotPositioningContext {
  status: string;
  headline: string;
  summary: string;
  report_count: number;
  latest: CotPositioningReport | null;
  weekly_flow: {
    action: string;
    long_change: number | null;
    short_change: number | null;
    net_change: number | null;
    longs_added: number | null;
    longs_closed: number | null;
    shorts_added: number | null;
    shorts_covered: number | null;
  };
  crowding: {
    status: string;
    percentile: number | null;
    classification: string;
    reports_used: number;
    reports_required: number;
  };
  history: CotPositioningReport[];
}

export interface MacroFactor {
  status: string;
  classification: string;
  description: string;
  metrics: string[] | Array<{
    metric: string;
    value: number | null;
    unit: string;
    observation_period: string;
    one_observation_delta: number | null;
    freshness: string;
  }>;
}

export interface MacroSnapshot {
  status: "available" | "partial" | "unavailable" | string;
  captured_at_utc: string | null;
  sources: Record<string, unknown>;
  observations: MacroObservationSnapshot[];
  release_events: MacroReleaseEvent[];
  reason: string | null;
  collection_id?: number;
  cot_positioning?: CotPositioningContext;
  macro_summary: {
    classification: string;
    rates: MacroFactor;
    dollar: MacroFactor;
    quality: {
      stale_metrics: string[];
      unavailable_metrics: string[];
      insufficient_comparisons: string[];
    };
    notes: string[];
  };
}

export interface MacroMentorMessage {
  id: number;
  role: ChatRole;
  content: string;
  created_at_utc: string;
  evidence_available: boolean;
}

export interface MacroMentorConversationResponse {
  conversation_id: string;
  messages: MacroMentorMessage[];
}

export interface MacroMentorResponse {
  answer: string;
  conversation_id: string;
  macro_context: MacroSnapshot;
}

export interface MacroMentorEvidenceResponse {
  conversation_id: string;
  assistant_message_id: number;
  response_created_at_utc: string;
  captured_at_utc: string;
  macro_context: MacroSnapshot;
}

export interface MarketHistoryItem {
  id: number;
  recorded_at_utc: string;
  candle_time_utc: string;
  snapshot: MarketSnapshot;
  observations: Array<{ category: string; content: string }>;
}

export interface ConversationMessage {
  id: number;
  role: ChatRole;
  content: string;
  created_at_utc: string;
}

export interface ConversationResponse {
  conversation_id: string;
  messages: ConversationMessage[];
}

export interface ConversationArchiveItem {
  conversation_id: string;
  created_at_utc: string;
  updated_at_utc: string;
  first_user_message: string | null;
  message_count: number;
  assistant_message_count: number;
  evidence_report_count: number;
  has_evidence_reports: boolean;
}

export interface ConversationArchiveResponse {
  items: ConversationArchiveItem[];
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ConversationHistoryMessage extends ConversationMessage {
  evidence_available: boolean;
}

export interface ConversationMessagesResponse {
  conversation_id: string;
  messages: ConversationHistoryMessage[];
  has_more: boolean;
  next_before_message_id: number | null;
}

export interface MarketNewsEntity {
  symbol: string | null;
  name: string;
  sentiment_score: number | null;
}

export interface MarketNewsArticle {
  id: string;
  title: string;
  description: string | null;
  url: string;
  source: string;
  published_at_utc: string;
  entities: MarketNewsEntity[];
}

export interface MarketNewsResponse {
  source: string;
  fetched_at_utc: string;
  is_stale: boolean;
  stale_reason?: string;
  items: MarketNewsArticle[];
}

export interface EconomicCalendarEvent {
  id: string;
  name: string;
  timestamp_utc: string;
  currency: string;
  impact_level: string;
  previous: string | null;
  revised_previous: string | null;
  forecast: string | null;
  actual: string | null;
  release_status: "upcoming" | "awaiting_actual" | "reported" | "not_reported";
  polling_status: string;
  poll_attempt_count: number;
  next_poll_at_utc: string | null;
  url: string | null;
  source: string;
}

export interface EconomicCalendarResponse {
  source: string;
  fetched_at_utc: string | null;
  is_stale: boolean;
  last_error: string | null;
  warning: string | null;
  week_start: string;
  current_week: string;
  available_weeks: string[];
  items: EconomicCalendarEvent[];
}

export type IntelligenceStatus = "available" | "partial" | "unavailable" | "unknown";
export type DataFreshness = "fresh" | "stale" | "unknown" | "unavailable" | "not_applicable";

export interface UnifiedMarketEvidence {
  system: string;
  evidence_type: string;
  source: string;
  identifier: string | null;
  timeframe: string;
  timestamp: string | null;
  timestamp_status: string;
  observation_period: string | null;
  measurement: {
    latest_close: number | null;
    trend: string;
    structure_classification: string;
    phase: string;
    volatility_classification: string;
    volatility_expansion_ratio: number | null;
  };
  freshness: string;
  quality_notes: string[];
}

export interface TimeframeIntelligence {
  data_status: string;
  latest_completed_candle: {
    time_utc: string;
    close: number;
  } | null;
  structure: {
    trend: string;
    classification: string;
    recent_sequence?: { highs: string | null; lows: string | null };
    swing_highs?: Array<{ time_utc: string; price: number }>;
    swing_lows?: Array<{ time_utc: string; price: number }>;
    evidence: string[];
  };
  price_behavior: {
    phase: string;
    volatility?: {
      classification: string;
      expansion_ratio: number | null;
    };
    price_progress?: {
      direction: string;
      lookback_candles: number;
      net_change: number | null;
      directional_efficiency: number | null;
      evidence: string[];
    } | null;
    immediate_behavior?: {
      classification: string;
      range_overlap_ratio: number | null;
      evidence: string[];
    } | null;
    range_overlap_ratio?: number | null;
    evidence?: string[];
  };
  data_quality?: {
    status: string;
    limitations: string[];
  };
  evidence: UnifiedMarketEvidence;
}

export interface MacroObservation {
  source: string;
  series_id: string;
  observation_period: string | null;
  value: number | null;
  unit: string | null;
  freshness: string;
  published_at: string | null;
  retrieved_at: string | null;
  source_url: string | null;
  quality_notes: string[];
}

export interface MacroMetricEvidence {
  metric: string;
  source: string | null;
  series_id: string | null;
  status: string;
  freshness: string;
  observations: MacroObservation[];
  calculated_changes: Record<string, unknown>;
}

export interface IntelligenceRelationship {
  relationship?: string;
  system?: string;
  classification?: string | null;
  evidence_type?: string;
  description?: string | null;
  supporting_evidence?: unknown[];
  evidence?: unknown[];
  relevant_timestamps?: string[];
  limitations?: string[];
}

export interface MissingIntelligenceEvidence {
  system: string;
  item: string;
  reason: string;
}

export interface UnifiedIntelligenceReport {
  generated_at: string;
  market_context: {
    status: string;
    symbol: string | null;
    source_report_generated_at: string | null;
    timeframes: Partial<Record<"D1" | "H4" | "M15", TimeframeIntelligence>>;
    multi_timeframe_comparison: {
      classification: string;
      summary: string;
      evidence: unknown[];
    } | null;
    conditions: Array<{
      kind: string;
      timeframe: string;
      classification: string;
      evidence: unknown[];
    }>;
  };
  macro_context: {
    status: string;
    source_report_generated_at: string | null;
    interest_rate_environment: Record<string, unknown> | null;
    inflation_environment: Record<string, unknown> | null;
    employment_environment: Record<string, unknown> | null;
    metric_observations: MacroMetricEvidence[];
    data_quality: Record<string, unknown> | null;
    stale_metrics: string[];
  };
  upcoming_events: {
    status: string;
    source: string | null;
    fetched_at_utc: string | null;
    fetched_age_seconds: number | null;
    is_stale: boolean | null;
    upcoming_events: Array<{
      name: string;
      currency: string;
      impact_level: string;
      identifier: string | null;
      source: string | null;
      timestamp: string | null;
      forecast: unknown;
      previous: unknown;
      freshness: string;
      quality_notes: string[];
      evidence?: unknown;
    }>;
  };
  recent_news: {
    status: string;
    source: string | null;
    fetched_at_utc: string | null;
    fetched_age_seconds: number | null;
    is_stale: boolean | null;
    articles: Array<{
      id: string | null;
      title: string;
      description: string | null;
      url: string | null;
      source: string | null;
      published_at_utc: string | null;
      freshness: string;
      source_stale: boolean;
      entity_relevance: {
        gold: string;
        usd: string;
        matched_entities: Array<ReportNewsEntity>;
      };
      entities: Array<ReportNewsEntity>;
      evidence: {
        evidence_type: string;
        source: string | null;
        timestamp: string | null;
        measurement?: Record<string, unknown>;
        freshness?: string;
        quality_notes?: string[];
      };
    }>;
  };
  cross_system_relationships: IntelligenceRelationship[];
  evidence_agreements: IntelligenceRelationship[];
  evidence_conflicts: IntelligenceRelationship[];
  missing_evidence: MissingIntelligenceEvidence[];
  data_quality: {
    status: string;
    systems: Record<string, string>;
    market_data_freshness: string;
  };
  limitations: string[];
}

export interface ReportNewsEntity {
  symbol: string | null;
  name: string;
  sentiment_score: number | null;
}

export interface LatestIntelligenceResponse {
  status: IntelligenceStatus;
  data_quality_status: "complete" | "partial" | "unavailable" | "unknown";
  freshness: "fresh" | "stale" | "unknown";
  report: UnifiedIntelligenceReport | null;
  generated_at_utc: string | null;
  captured_at_utc: string | null;
  retrieved_at_utc: string;
  reason: string | null;
}

export type SourceAvailability =
  | "available"
  | "unavailable"
  | "stale"
  | "unknown"
  | "not_configured";

export type SystemSourceId =
  | "mt5"
  | "us_treasury"
  | "bls"
  | "economic_calendar"
  | "gold_news"
  | "sqlite"
  | "claude_api";

export interface SystemSourceStatus {
  source_id: SystemSourceId;
  availability_status: SourceAvailability;
  status_observed_at_utc: string | null;
  last_successful_retrieval_utc: string | null;
  latest_observation_timestamp_utc: string | null;
  latest_observation_period: string | null;
  freshness: DataFreshness;
  error: string | null;
  reason: string | null;
}

export interface SystemStatusResponse {
  checked_at_utc: string;
  latest_report_captured_at_utc: string | null;
  sources: Record<SystemSourceId, SystemSourceStatus>;
}

export interface HistoricalEvidenceReport {
  assistant_message_id: number;
  response_created_at_utc: string;
  captured_at_utc: string | null;
  report: UnifiedIntelligenceReport | null;
}

export interface ConversationEvidenceResponse {
  status: "available" | "unavailable";
  conversation_id: string;
  reports: HistoricalEvidenceReport[];
  available_count: number;
  missing_report_count: number;
  reason: string | null;
}

export interface HistoricalMessageEvidenceResponse {
  status: "available" | "unavailable";
  conversation_id: string;
  assistant_message_id: number;
  response_created_at_utc: string;
  captured_at_utc: string | null;
  report: UnifiedIntelligenceReport | null;
  reason: string | null;
}

export type Section =
  | "macro-mentor"
  | "cot-positioning"
  | "calendar"
  | "news"
  | "settings";
