# TradeWithKUTAR Frontend

The React + TypeScript interface uses Vite and talks to the local FastAPI backend. Its five primary workspaces are:

- **Overview** — the M15 snapshot, latest saved intelligence summary, and source evidence currently exposed by the backend.
- **Intelligence** — an editorial report built from the saved market, macro, calendar, news, relationship, and evidence-quality fields.
- **Market Mentor** — focused conversation workspace with new/saved conversation selection, paginated message restoration, and exact per-response historical evidence.
- **History** — a paginated conversation archive with chronological message history and on-demand reports linked to exact assistant responses. Saved completed-candle observations remain available in a separate tab.
- **System Status** — source availability and evidence freshness reported separately; missing timestamps and unverifiable health remain unknown.

The existing **Gold News** and **Settings** pages remain available under Tools. Settings retains the Telegram test alert.

The frontend never reads or stores `.env` credentials. The market snapshot refreshes every minute. The backend records a snapshot once per completed candle while the app is requesting data; it does not collect candles while stopped.

The history archive does not regenerate reports or use the latest report as a substitute for missing historical evidence. Conversation labels are derived from the first user question because titles are not stored. The legacy Mentor conversation restore and response contracts remain unchanged.

## Run locally (PowerShell)

Use Node.js 20.19+ or 22.12+.

From the repository root, start the backend in one terminal:

```powershell
Set-Location .\TradewithKUTAR
.\.venv\Scripts\Activate.ps1
python -m backend.main
```

From the repository root, start the frontend in another terminal:

```powershell
Set-Location .\TradewithKUTAR\frontend
npm install
npm run dev
```

Open the localhost URL printed by Vite. Its development proxy forwards `/api` and `/health` to FastAPI on `127.0.0.1:8000`.

Build and type-check the frontend:

```powershell
Set-Location .\TradewithKUTAR\frontend
npm run build
```

The backend tests can be run separately:

```powershell
Set-Location .\TradewithKUTAR
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

See the [project README](../README.md) for backend setup, MT5 requirements, and the M15-only analysis boundaries.
