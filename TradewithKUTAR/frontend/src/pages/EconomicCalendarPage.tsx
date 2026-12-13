import { useCallback, useEffect, useState } from "react";

import type { EconomicCalendarEvent, EconomicCalendarResponse } from "../types";

interface Props {
  getCalendar: (week?: string) => Promise<EconomicCalendarResponse>;
  refreshCalendar: () => Promise<EconomicCalendarResponse>;
}

function formatWeek(weekStart: string): string {
  const start = new Date(`${weekStart}T00:00:00`);
  const end = new Date(start);
  end.setDate(end.getDate() + 6);
  const formatter = new Intl.DateTimeFormat([], { month: "short", day: "numeric" });
  return `${formatter.format(start)} – ${formatter.format(end)}, ${end.getFullYear()}`;
}

function formatTimestamp(value: string | null): string {
  if (!value) return "Not fetched yet";
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime())
    ? "Unknown"
    : timestamp.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function releaseStatusLabel(status: EconomicCalendarEvent["release_status"]): string {
  switch (status) {
    case "upcoming":
      return "Upcoming";
    case "awaiting_actual":
      return "Awaiting Actual";
    case "reported":
      return "Reported";
    case "not_reported":
      return "Not Reported";
  }
}

function groupByDay(events: EconomicCalendarEvent[]): Array<[string, EconomicCalendarEvent[]]> {
  const days = new Map<string, EconomicCalendarEvent[]>();
  for (const event of events) {
    const timestamp = new Date(event.timestamp_utc);
    const day = Number.isNaN(timestamp.getTime())
      ? "Time unavailable"
      : timestamp.toLocaleDateString([], {
          weekday: "long",
          year: "numeric",
          month: "long",
          day: "numeric",
        });
    const group = days.get(day) ?? [];
    group.push(event);
    days.set(day, group);
  }
  return [...days.entries()];
}

function EconomicCalendarPage({ getCalendar, refreshCalendar }: Props) {
  const [data, setData] = useState<EconomicCalendarResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const loadCalendar = useCallback(
    async (week?: string) => {
      setLoading(true);
      setError(null);
      try {
        setData(await getCalendar(week));
      } catch (requestError) {
        setError(
          requestError instanceof Error
            ? requestError.message
            : "Could not load the economic calendar.",
        );
      } finally {
        setLoading(false);
      }
    },
    [getCalendar],
  );

  useEffect(() => {
    void loadCalendar();
  }, [loadCalendar]);

  const refresh = async () => {
    setRefreshing(true);
    setError(null);
    try {
      setData(await refreshCalendar());
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Could not refresh the economic calendar.",
      );
    } finally {
      setRefreshing(false);
    }
  };

  const weekOptions = data
    ? [...new Set([data.current_week, ...data.available_weeks, data.week_start])]
        .filter(Boolean)
        .sort()
        .reverse()
    : [];
  const groupedEvents = data ? groupByDay(data.items) : [];

  return (
    <section className="standard-page economic-calendar-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> USD ECONOMIC EVENTS</div>
          <h1>Economic Calendar</h1>
        </div>
        <button
          className="quiet-button"
          disabled={refreshing}
          onClick={() => void refresh()}
          type="button"
        >
          <span className={refreshing ? "spin-mark" : ""}>↻</span>
          {refreshing ? "Refreshing" : "Refresh this week"}
        </button>
      </div>

      <p className="economic-calendar-intro">
        Scheduled medium- and high-impact USD events. Release times are shown in your local timezone;
        actual values appear only when supplied by the calendar source.
      </p>

      {error && <div className="inline-alert error-alert" role="alert">{error}</div>}

      {loading && !data && (
        <div className="empty-panel">
          <div className="loading-ring" />
          <p>Loading the economic calendar…</p>
        </div>
      )}

      {data && (
        <>
          <section className="economic-calendar-summary content-card" aria-label="Calendar week details">
            <div className="economic-calendar-week">
              <span className="economic-calendar-label">Selected week</span>
              <strong>{formatWeek(data.week_start)}</strong>
            </div>
            <label className="economic-calendar-history">
              <span className="economic-calendar-label">Saved weeks</span>
              <select
                aria-label="Choose a saved calendar week"
                onChange={(event) => void loadCalendar(event.currentTarget.value)}
                value={data.week_start}
              >
                {weekOptions.map((week) => (
                  <option key={week} value={week}>
                    {week === data.current_week ? "This week · " : ""}
                    {formatWeek(week)}
                  </option>
                ))}
              </select>
            </label>
            <div className="economic-calendar-source">
              <span><strong>Source:</strong> {data.source}</span>
              <span>Last fetched: {formatTimestamp(data.fetched_at_utc)}</span>
            </div>
          </section>

          {data.is_stale && (
            <div className="inline-alert warning-alert" role="status">
              {data.last_error || "The saved calendar may be out of date."}
            </div>
          )}
          {data.warning && (
            <div className="inline-alert warning-alert" role="status">{data.warning}</div>
          )}
          {loading && <div className="economic-calendar-loading" role="status">Loading selected week…</div>}

          {groupedEvents.length > 0 ? (
            <div className="economic-calendar-days">
              {groupedEvents.map(([day, events]) => (
                <section className="economic-calendar-day content-card" key={day}>
                  <h2>{day}</h2>
                  <div className="economic-calendar-table-wrap">
                    <table className="economic-calendar-table">
                      <thead>
                        <tr>
                          <th scope="col">Time</th>
                          <th scope="col">Event</th>
                          <th scope="col">Impact</th>
                          <th scope="col">Previous / Revised</th>
                          <th scope="col">Forecast</th>
                          <th scope="col">Actual</th>
                          <th scope="col">Release status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {events.map((event) => {
                          const impact = event.impact_level.toLowerCase();
                          const timestamp = new Date(event.timestamp_utc);
                          return (
                            <tr key={event.id}>
                              <td>
                                {Number.isNaN(timestamp.getTime())
                                  ? "—"
                                  : timestamp.toLocaleTimeString([], {
                                      hour: "numeric",
                                      minute: "2-digit",
                                    })}
                              </td>
                              <td className="economic-calendar-event-name">{event.name}</td>
                              <td>
                                <span className={`calendar-impact ${impact}`}>
                                  {event.impact_level}
                                </span>
                              </td>
                              <td>
                                {event.previous ?? "—"}
                                {event.revised_previous !== null && (
                                  <small className="calendar-revised-previous">
                                    Revised: {event.revised_previous}
                                  </small>
                                )}
                              </td>
                              <td>{event.forecast ?? "—"}</td>
                              <td>{event.actual ?? "—"}</td>
                              <td>
                                <span className={`calendar-release-status ${event.release_status}`}>
                                  {releaseStatusLabel(event.release_status)}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              ))}
            </div>
          ) : (
            <div className="calendar-empty content-card">
              No medium- or high-impact USD events were found for this week.
            </div>
          )}

          <footer className="economic-calendar-backups content-card">
            <span>Manual backup calendars</span>
            <nav aria-label="Manual backup calendars">
              <a href="https://www.tradingview.com/economic-calendar/" rel="noreferrer" target="_blank">
                TradingView
              </a>
              <a href="https://www.investing.com/economic-calendar/" rel="noreferrer" target="_blank">
                Investing.com
              </a>
              <a href="https://www.federalreserve.gov/newsevents/calendar.htm" rel="noreferrer" target="_blank">
                Federal Reserve
              </a>
            </nav>
          </footer>
        </>
      )}
    </section>
  );
}

export default EconomicCalendarPage;
