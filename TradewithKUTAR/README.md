# TradeWithKUTAR — Gold Macro Mentor

TradeWithKUTAR is a local-first XAUUSD macro research and mentoring application. Its user-facing Macro Mentor explains rates, the dollar, scheduled and released US data, and CFTC positioning. The COT Positioning workspace presents weekly COMEX gold flows and 52-week Managed Money crowding. MT5 integration is disabled: legacy analysis code remains in the repository, but cannot connect to a terminal or retrieve candles.

It is an analysis tool, not an entry system or trading bot:

- The Macro Mentor uses persisted macro context and conversation evidence from local SQLite.
- Macro observations are collected on demand from the configured public data sources.
- Claude can explain the supplied macro context when an API key is configured.
- The Economic Calendar workspace stores current and prior weeks locally, fetching FairEconomy first and BiQuote as a fallback.
- The Gold News tab fetches gold- and USD-related financial headlines from Marketaux and displays its entity sentiment tags.
- Legacy MT5 analysis modules remain as inactive source code; attempts to use their data endpoints return HTTP 503.
- It does **not** place, close, or manage trades.

The app does not require the MetaTrader 5 package or terminal. The Gold News feed is informational; it does not provide release schedules or XAUUSD price forecasts.

## Project layout

```text
TradewithKUTAR/
├── backend/
│   ├── main.py                 # Local FastAPI endpoints
│   ├── mt5_connection.py       # Explicitly disabled legacy connection guard
│   ├── market_data.py          # Inactive legacy candle retrieval
│   ├── market_structure_brain.py # Inactive legacy market observations
│   ├── macro_data.py           # Treasury and BLS data collection
│   ├── macro_feeds.py          # FRED, Yahoo Finance, and CFTC public feed adapters
│   ├── macro_analysis.py       # Macro measurements and derived changes
│   ├── macro_brain.py          # Macro evidence interpretation
│   ├── intelligence_context.py # Calendar/news/source assembly
│   ├── intelligence_engine.py  # Unified evidence report
│   ├── market_structure.py    # Confirmed swing/structure observations
│   ├── volume_analysis.py     # Relative MT5 tick-volume observations
│   ├── market_state.py        # Descriptive phase/volatility summary
│   ├── storage.py             # SQLite snapshots, observations, and conversations
│   ├── mentor.py              # Optional Claude API explanation and history tools
│   ├── market_news.py          # Marketaux news adapter, normalization, and quota-aware cache
│   ├── telegram_alerts.py     # Optional user-triggered Telegram alerts
│   └── config.py              # Local environment configuration
├── frontend/                   # React + TypeScript Macro Mentor, calendar, and gold news feed
├── database/                   # Ignored local SQLite database
├── tests/
├── .env.example
├── .gitignore
└── requirements.txt
```

The MT5 candle-reading pattern and Telegram delivery approach are adapted for this mentor from [the existing `willyfx/trading_bot`](../willyfx/trading_bot/README.md). Its order-execution modules are not imported or changed.

## Requirements

- Python 3.10+
- Optional: an Anthropic API key for Claude explanations
- Optional: a Marketaux API token for the gold-related news feed
- Optional: a Telegram bot token and destination chat ID for alerts

## Setup (PowerShell)

From the repository root:

```powershell
Set-Location .\TradewithKUTAR
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` on your computer. It is ignored by Git. Never put API keys in frontend code or commit them. Existing MT5 settings in a local `.env` are ignored and are not needed.
Set `FRED_API_KEY` to enable the extra 2-year Treasury and 10-year breakeven observations. Get a free key from the [FRED API key page](https://fred.stlouisfed.org/docs/api/api_key.html), then put it in the local `.env` file only. The existing U.S. Treasury provider remains the source for 10-year nominal and real yields, avoiding unnecessary duplicate series. The macro snapshot also saves the existing Treasury and BLS macro observations. Yahoo Finance and CFTC are accessed without credentials; Yahoo's chart endpoint is unofficial, returns daily bars in this first version, and may change or limit requests.
Set `MARKETAUX_API_TOKEN` to enable the Gold News tab. Create a token through [Marketaux](https://www.marketaux.com/register). The local backend searches for gold and major USD drivers, normalizes article/entity sentiment, and caches the result in SQLite. The provider key stays in the backend `.env` and is never sent to the browser. The current [free plan](https://www.marketaux.com/pricing) allows 25 requests daily and up to 3 articles per news request; the app caps responses at 3 and caches for at least 65 minutes to help conserve quota.

Start the local API:

```powershell
python -m backend.main
```

The API binds to `127.0.0.1` and is available at `http://127.0.0.1:8000`. Interactive endpoint documentation is at `http://127.0.0.1:8000/docs`.

## Initial API

- `GET /health` — application health; does not connect to MT5.
- `GET /api/status` — Claude, Marketaux, and Telegram status without returning credentials; it does not probe MT5.
- `GET /api/news/feed?limit=3` — recent gold/USD-related Marketaux headlines and entity sentiment. Stale cached headlines are marked when provider refresh fails.
- `GET /api/macro/sources` — on-demand FRED, Yahoo Finance (DXY/USDJPY and optional spot reference), 60 weeks of CFTC gold positioning, and high-impact USD CPI/NFP/PCE/FOMC/GDP calendar events.
- `POST /api/macro/snapshot` — collects and persists normalized macro observations, COT history, and Tier-1 release surprises. If a high-impact USD Tier-1 event has passed and its actual is missing, it refreshes the integrated calendar before saving the snapshot. `GET /api/macro/snapshot` remains available for compatibility.
- `GET /api/macro/latest` — returns the latest saved macro summary, observation deltas, and computed COT weekly flows/crowding without refreshing feeds.
- `POST /api/macro/ask` — answers from the latest saved macro context and recent Macro Mentor history; it does not refresh feeds or connect to MT5.
- `GET /api/macro/conversations/{conversation_id}` — restores locally saved Macro Mentor messages.
- `GET /api/macro/conversations/{conversation_id}/messages/{assistant_message_id}/context` — returns the exact macro context saved with that response.
- `GET /api/market/snapshot` — legacy endpoint; always returns HTTP 503 because MT5 is disabled.
- `GET /api/intelligence/latest` — returns the latest unified report already saved with an assistant response; it does not recollect sources or call Claude. Returns an unavailable state if no report is saved.
- `GET /api/calendar` and `POST /api/calendar/refresh` — read and refresh the locally persisted Economic Calendar.
- `GET /api/system/status` — reports source availability and freshness using verifiable live checks or persisted evidence. A configured provider is not treated as reachable.
- `GET /api/history/snapshots?limit=50` — returns saved snapshots and their observations (1–100).
- `GET /api/conversations?limit=20&offset=0` — returns a bounded archive page with first user message, activity time, message counts, and saved-report counts (limit 1–50; offset capped at 10,000).
- `GET /api/conversations/{conversation_id}/messages?limit=50&before_message_id=...` — returns messages in chronological order with a cursor for loading older messages (limit 1–100). A valid conversation with no messages returns an empty page; an unknown conversation returns 404.
- `GET /api/conversations/{conversation_id}/messages/{assistant_message_id}/evidence` — returns the saved report associated with that assistant message (source-error details are sanitized), or an explicit unavailable state if no report was saved. A message from another conversation or a user message returns 404.
- `GET /api/conversations/{conversation_id}` — restores up to 100 saved conversation messages.
- `GET /api/conversations/{conversation_id}/evidence?limit=2` — returns bounded unified reports associated with assistant messages; older messages without a report remain explicitly unavailable.
- `POST /api/mentor/ask` — legacy endpoint; always returns HTTP 503 because it depends on MT5.
- `POST /api/alerts/telegram` — sends a supplied observation message to the configured Telegram chat.

Example mentor request:

```json
{
  "question": "What is the macro picture for gold today?"
}
```

Claude is called only when you ask a question, `ENABLE_CLAUDE=true`, and `CLAUDE_API_KEY` is configured. The Macro Mentor sends only the saved macro context and macro conversation to Anthropic; it does not send candle, structure, MT5, or tick-volume data. The exact macro context used for each answer is saved with the assistant message and can be retrieved for audit. The legacy `/api/mentor/ask` route is disabled along with the MT5 connection.

## Local market memory

SQLite is created at `database/mentor.sqlite3` by default; `DATABASE_PATH` can override it. The database is ignored by Git. Previously saved market records remain in SQLite, but the disabled MT5 integration cannot add new ones. Macro snapshots record collection runs, normalized observations, and Tier-1 release records; repeating a fetch updates an existing series/date record rather than duplicating it. Daily and weekly macro history grows only when `/api/macro/snapshot` is requested; the backend does not schedule background polling.

Macro Mentor questions and answers are stored in a separate SQLite conversation history. Each assistant response is linked to the exact macro context used; the frontend can load that saved context for review. The legacy market conversation and candle-history tables remain for backend compatibility but are no longer part of the current frontend.

The Economic Calendar is part of the TradeWithKUTAR backend; it no longer requires a separate NewsWithWilly process. Calendar requests use FairEconomy first and BiQuote as a fallback, and events, refresh state, and release-poll attempts are saved in the main SQLite database. On API startup, any legacy `newswithwilly/newswithwilly.db` events are copied into that database without removing the old file. While the API is running, high-impact USD events are checked at +2, +10, +30, and +60 minutes after release; BiQuote is also queried from +10 minutes when the primary calendar still has no actual. If the API is closed during a scheduled check, missed offsets are recorded rather than replayed in a burst. Actuals already captured are preserved when a provider later returns null. Neither the calendar nor Marketaux news provides XAUUSD forecasts; Marketaux sentiment describes the article's identified entities.

Telegram alerts are on-demand in this initial scaffold. The mentor accepts `TELEGRAM_SIGNAL_BOT_ENABLED` (or `TELEGRAM_ALERTS_ENABLED`) and uses the configured parse mode and web-preview setting. It does not send a startup test; the existing trading bot's trade-signal and execution alert workflow is deliberately not reused as-is.

## Safety and scope

- Legacy MT5 code remains for reference, but every connection attempt is rejected before loading or calling the MetaTrader5 package.
- The server listens on localhost only; do not expose it directly to the internet.
- API keys belong only in the ignored local `.env`.
- No profit, accuracy, or trading outcome is promised.

## Development status

The React interface is under `frontend/`. It includes the Macro Mentor, Economic Calendar, Gold News, and service settings. Macro and COT collection is on demand. Calendar release checks run while the API is open; they do not continue while the app is closed.

## Start the whole app

After completing the one-time setup for TradeWithKUTAR, open PowerShell at the repository root and run:

```powershell
.\start-tradewithkutar.ps1
```

The launcher starts the TradeWithKUTAR API and React frontend in separate PowerShell windows, checks that the integrated calendar API is available, and opens `http://127.0.0.1:5173` in your browser. Leave both service windows open while using the app. Already-running services are reused. The script does not place or send the local URL to any external website.

For a normal daily launch, use [the all-services launcher](../start-tradewithkutar.ps1). To start only the frontend manually, use:

```powershell
Set-Location .\TradewithKUTAR\frontend
npm install
npm run dev
```

The development server proxies local API calls to FastAPI. It does not expose MT5 or AI credentials to the browser.

The calendar is served at `127.0.0.1:8000` by the same FastAPI process as the rest of the app. It needs no separate service or API key. Configure `CALENDAR_TIMEOUT_SECONDS` and `CALENDAR_TIMEZONE_NAME` in `.env` only if you want to override their defaults.

Run the local analysis tests with:

```powershell
python -m unittest discover -s tests
```
