# TradeWithKUTAR — Market Intelligence Mentor

TradeWithKUTAR is a local XAUUSD market-analysis and mentoring application. Its Market Structure Brain analyzes completed D1, H4, and M15 candles; its separate macro and news evidence is assembled into a saved unified report for the Market Mentor and read-only intelligence workspaces.

It is an analysis tool, not an entry system or trading bot:

- It reads market data from the locally installed MetaTrader 5 terminal.
- It calculates descriptive market observations in Python.
- Claude can explain those observations and answer questions when an API key is configured.
- The Gold News tab fetches gold- and USD-related financial headlines from Marketaux and displays its entity sentiment tags.
- Telegram alerts can deliver a user-requested market observation.
- It does **not** place, close, or manage trades.

Any trading/entry system remains separate. Market structure analysis does not use news data or M1/M5 candles. The Gold News feed is informational; it does not provide economic release schedules or XAUUSD price forecasts.

## What it observes

The market read separates:

- **Structural direction** from confirmed swing highs/lows and HH, HL, LH, LL sequences
- **Immediate behaviour** from recent close direction and candle-range overlap
- **Price progress** across the latest ten completed closes, including net change and directional efficiency
- **Volatility** from the latest five mean ranges relative to the preceding twenty
- Relative **tick volume** from MT5 (not centralized exchange volume)
- **Evidence alignment** comparing the structural direction with recent price progress

Market measurements are kept distinct from interpretations. Claude is instructed to explain what the market is doing, why the available evidence supports that view, and what has changed or remains uncertain. These are observations, not automatic BUY/SELL rules. The success measure is whether explanations improve understanding of the M15 chart—not how many observations are generated.

## Project layout

```text
TradewithKUTAR/
├── backend/
│   ├── main.py                 # Local FastAPI endpoints
│   ├── mt5_connection.py       # Read-only MT5 session
│   ├── market_data.py          # Completed timeframe candle retrieval
│   ├── market_structure_brain.py # D1/H4/M15 market observations
│   ├── macro_data.py           # Treasury and BLS data collection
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
├── frontend/                   # React + TypeScript dashboard, mentor chat, and gold news feed
├── database/                   # Ignored local SQLite database
├── tests/
├── .env.example
├── .gitignore
└── requirements.txt
```

The MT5 candle-reading pattern and Telegram delivery approach are adapted for this mentor from [the existing `willyfx/trading_bot`](../willyfx/trading_bot/README.md). Its order-execution modules are not imported or changed.

## Requirements

- Windows with the MetaTrader 5 desktop terminal installed and available to the same user running this app
- Python 3.10+
- An MT5 account logged into the terminal, or MT5 credentials configured locally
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

Edit `.env` on your computer. It is ignored by Git. Never put API keys or MT5 passwords in frontend code or commit them.
Set `MARKETAUX_API_TOKEN` to enable the Gold News tab. Create a token through [Marketaux](https://www.marketaux.com/register). The local backend searches for gold and major USD drivers, normalizes article/entity sentiment, and caches the result in SQLite. The provider key stays in the backend `.env` and is never sent to the browser. The current [free plan](https://www.marketaux.com/pricing) allows 25 requests daily and up to 3 articles per news request; the app caps responses at 3 and caches for at least 65 minutes to help conserve quota.

If MT5 is already open and logged in, leave the MT5 credential fields blank. Otherwise configure all of `MT5_LOGIN`, `MT5_PASSWORD`, and `MT5_SERVER`; partial credentials are rejected. `MT5_PATH` is optional when the terminal is discoverable by the MT5 Python package.

Start the local API:

```powershell
python -m backend.main
```

The API binds to `127.0.0.1` and is available at `http://127.0.0.1:8000`. Interactive endpoint documentation is at `http://127.0.0.1:8000/docs`.

## Initial API

- `GET /health` — application health; does not connect to MT5.
- `GET /api/status` — MT5, Claude, Marketaux, and Telegram status without returning credentials.
- `GET /api/news/feed?limit=3` — recent gold/USD-related Marketaux headlines and entity sentiment. Stale cached headlines are marked when provider refresh fails.
- `GET /api/market/snapshot` — retrieves, summarizes, and records the latest completed M15 candle context.
- `GET /api/intelligence/latest` — returns the latest unified report already saved with an assistant response; it does not recollect sources or call Claude. Returns an unavailable state if no report is saved.
- `GET /api/system/status` — reports source availability and freshness using verifiable live checks or persisted evidence. A configured provider is not treated as reachable, and no background polling is started.
- `GET /api/history/snapshots?limit=50` — returns saved snapshots and their observations (1–100).
- `GET /api/conversations?limit=20&offset=0` — returns a bounded archive page with first user message, activity time, message counts, and saved-report counts (limit 1–50; offset capped at 10,000).
- `GET /api/conversations/{conversation_id}/messages?limit=50&before_message_id=...` — returns messages in chronological order with a cursor for loading older messages (limit 1–100). A valid conversation with no messages returns an empty page; an unknown conversation returns 404.
- `GET /api/conversations/{conversation_id}/messages/{assistant_message_id}/evidence` — returns the saved report associated with that assistant message (source-error details are sanitized), or an explicit unavailable state if no report was saved. A message from another conversation or a user message returns 404.
- `GET /api/conversations/{conversation_id}` — restores up to 100 saved conversation messages.
- `GET /api/conversations/{conversation_id}/evidence?limit=2` — returns bounded unified reports associated with assistant messages; older messages without a report remain explicitly unavailable.
- `POST /api/mentor/ask` — sends the question, current snapshot, and up to 8 persisted conversation messages to Claude.
- `POST /api/alerts/telegram` — sends a supplied observation message to the configured Telegram chat.

Example mentor request:

```json
{
  "question": "Price has made higher highs, but tick volume is declining. What does the current data show?"
}
```

Claude is called only when you ask a question, `ENABLE_CLAUDE=true`, and `CLAUDE_API_KEY` is configured. The backend sends the question, computed M15 snapshot, current Unified Intelligence report, and recent conversation to Anthropic; it does not send MT5 credentials. The exact report used for each answer is stored against that assistant message. When a question needs historical context, Claude can call bounded tools to retrieve recent saved observations or compare two equally sized groups of recorded snapshots. It cannot run arbitrary code or query MT5 through those tools. If Claude is disabled or not configured, the endpoint reports that explicitly rather than inventing an AI answer.

## Local market memory

SQLite is created at `database/mentor.sqlite3` by default; `DATABASE_PATH` can override it. The database is ignored by Git. Each snapshot request records one row per completed candle, keyed by symbol, timeframe, and candle timestamp, so repeated polling within the same M15 candle does not create duplicates. The frontend polls while open; the backend does not run a separate scheduler, so candles are not recorded while the app is stopped or not requesting snapshots.

Measured observations are stored alongside each snapshot. Successful Claude exchanges are stored as conversation messages. The Market Mentor can start a new conversation or switch between saved conversations; the selected conversation ID is retained in browser storage, while message history loads in bounded chronological pages. Conversation labels are derived from the first user question because titles are not stored. Each assistant message can open only its own saved report; reports are not regenerated and current evidence is never substituted when historical evidence is missing. Market-observation history remains available separately. History starts when the new code first observes candles; it does not fabricate or backfill old snapshots. Historical comparisons use recorded snapshots and report when there is not enough data; gaps can occur when the app was not running.

The Gold News tab is backed by the local Marketaux adapter; no separate NewsWithWilly process is required. This is a news feed, not an economic calendar: it has no scheduled release times, forecasts, or actual-release countdowns. Marketaux sentiment describes identified article entities and should not be read as a direct XAUUSD signal. If the provider is unavailable, the app serves saved headlines marked stale, or reports the provider error if no cached data exists. The app does not generate event predictions from this feed.

Telegram alerts are on-demand in this initial scaffold. The mentor accepts `TELEGRAM_SIGNAL_BOT_ENABLED` (or `TELEGRAM_ALERTS_ENABLED`) and uses the configured parse mode and web-preview setting. It does not send a startup test; the existing trading bot's trade-signal and execution alert workflow is deliberately not reused as-is.

## Safety and scope

- The MT5 adapter reads XAUUSD D1, H4, and M15 candles and checks account availability; it has no order-send, close-position, or position-management functions.
- The newest candle for each requested timeframe is excluded because it may still be forming.
- The server listens on localhost only; do not expose it directly to the internet.
- API keys and MT5 credentials belong only in the ignored local `.env`.
- MT5 FX volume is generally broker-provided tick volume; it is not consolidated market-wide traded volume.
- No profit, accuracy, or trading outcome is promised.

## Development status

The React interface is under `frontend/`. It includes the mentor conversation, layered market overview, saved observation history, and service settings. The current conversation is restored from SQLite in the same browser. Continuous scheduled monitoring while the app is closed and user-configurable alert cadence remain future work.

Run the frontend in a second terminal after starting the backend:

```powershell
Set-Location .\TradewithKUTAR\frontend
npm install
npm run dev
```

The development server proxies local API calls to FastAPI. It does not expose MT5 or AI credentials to the browser.

Run the local analysis tests with:

```powershell
python -m unittest discover -s tests
```
