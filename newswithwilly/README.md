# NewsWithWilly Economic Calendar

NewsWithWilly is a standalone calendar app. It keeps only **medium- and high-impact USD events**, saves each week's calendar locally, and shows events grouped by day. Open the app at `http://127.0.0.1:8100`; use the saved-weeks selector to revisit earlier calendars.

The app loads the saved calendar for the current week when available. It fetches the JSON feed only when no successful snapshot exists for that week; **Refresh this week** requests updated data manually. The app does not continuously poll news or run headline keyword filters. Legacy headline scraping, Claude analysis, and Telegram alert code has been removed.

## Setup

Requirements: Python 3.11+ and Poetry 2.x.

```powershell
poetry install
Copy-Item .env.example .env
poetry run newswithwilly serve
```

The app binds to localhost on port `8100`. Each week's events and source status are saved in SQLite, survive restarts, and remain available in the saved-weeks selector. It does not run a background refresh loop.

## Calendar data

- Automated source: [FairEconomy weekly JSON calendar](https://nfs.faireconomy.media/ff_calendar_thisweek.json); it requires no API key.
- The requested feed's `ff_calendar` naming suggests it may share data lineage with Forex Factory. The app does not scrape the Forex Factory webpage.
- The supplied feed is the only no-key JSON endpoint verified for automatic use so far. The app keeps the saved week if it is unavailable instead of replacing it with empty data.
- Manual calendar backups: [TradingView](https://www.tradingview.com/economic-calendar/), [Investing.com](https://www.investing.com/economic-calendar/), and the [Federal Reserve events calendar](https://www.federalreserve.gov/newsevents/calendar.htm). These are browser calendars, not configured automatic data feeds; the Fed calendar is focused on Federal Reserve events.
- TradingView's public webpage is useful to cross-check, but its undocumented JSON endpoint returned `403` to a normal request, so it is not used as an automatic provider.
- Only USD events marked medium or high impact are saved and displayed.
- Release timestamps are stored in UTC and displayed in the browser's local timezone.
- Calendar records persist in SQLite across restarts. The default database is `newswithwilly.db`; override it with `DATABASE_URL`.
- The current calendar view is limited to this week in the configured `TIMEZONE_NAME` (default: `Africa/Nairobi`).
- Every fetched week is retained in the database; refreshing one week does not erase earlier weeks. If the automatic feed fails, the app keeps the saved events and reports the error.

## API

- `GET /` — standalone calendar page.
- `GET /health` — local service health.
- `GET /api/calendar?limit=60` — current-week events; automatically fetches only if this week has no saved snapshot.
- `GET /api/calendar?week=YYYY-MM-DD` — saved events for a Monday-starting week.
- `POST /api/calendar/refresh` — explicitly fetch and save the current week's events.

The API is unauthenticated and must remain bound to localhost.

## Configuration

`.env` supports:

```dotenv
APP_NAME=newswithwilly
LOG_LEVEL=INFO
LOG_FILE=logs/newswithwilly.log
DATABASE_URL=sqlite+aiosqlite:///./newswithwilly.db
REQUEST_TIMEOUT_SECONDS=10
TIMEZONE_NAME=Africa/Nairobi
```

No API credentials are required; remove any obsolete `TRADING_ECONOMICS_API_KEY` assignment from `.env`.

## CLI

```powershell
poetry run newswithwilly serve
poetry run newswithwilly scrape
poetry run newswithwilly status
poetry run newswithwilly test
```

`serve` starts the local calendar app. `run` remains as a compatibility alias for `serve`. `scrape` fetches and prints this week's filtered calendar once, then exits. `status` reports the saved calendar snapshot and source status.

## Tests

```powershell
poetry run pytest
poetry run ruff check .
```

## Docker

The Docker entrypoint applies database migrations and launches the CLI. Configure `.env` before using Docker. The local `serve` command remains bound to localhost for safety.
