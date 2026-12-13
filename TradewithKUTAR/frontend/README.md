# TradeWithKUTAR Frontend

The React + TypeScript interface uses Vite and talks to the local FastAPI backend. Its workspaces are:

- **Macro Mentor** — a macro-only conversation backed by saved SQLite context. It displays yields, DXY/USDJPY, release surprises, COT positioning, and optional spot gold, and saves the exact evidence used for each answer.
- **COT Positioning** — weekly COMEX gold Managed Money and Producer/Merchant positions, plain-English flow labels, a 52-week crowding gauge, and a multi-week net-position chart.
- **Economic Calendar** — current and saved weeks of medium- and high-impact USD events, with manual refresh.
- **Gold News** — recent gold- and USD-related financial headlines.
- **Settings** — Claude and Telegram service status and the Telegram test alert.

The frontend never reads or stores `.env` credentials. It does not request MT5 candles, display market structure, or poll M15 snapshots. Macro collection is explicitly refreshed by the user; asking the Macro Mentor uses the latest saved macro snapshot and does not trigger a market-data refresh.

## Run locally (PowerShell)

Use Node.js 20.19+ or 22.12+.

After one-time setup, the simplest way to start the API and frontend and open the dashboard is the repository-root [launcher](../../start-tradewithkutar.ps1):

```powershell
.\start-tradewithkutar.ps1
```

Run that command from the repository root. It starts the TradeWithKUTAR API and this frontend in separate windows, then opens the app in your browser. Both service windows must remain open.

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

The Economic Calendar is served by the TradeWithKUTAR API. No third process or separate calendar-service setup is required.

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

See the [project README](../README.md) for backend setup and optional legacy backend capabilities.
