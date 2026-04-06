# GodzillaBot Dashboard Frontend

React + TypeScript + Vite SPA with a retro terminal aesthetic (green-on-black, IBM Plex Mono, CRT scanlines).

## Stack

- **React 18** + TypeScript
- **Vite** for build tooling
- **Zustand** for state management
- **React Router v6** for page navigation
- **Recharts** for equity curve charts

## Pages

| Page | Description |
|------|-------------|
| Dashboard | Portfolio, prices, positions summary, performance metrics |
| Positions | Full sortable table with P&L, entry/current prices |
| Journal | Filterable AI decision history with detail modal |
| Backtest | Single + walk-forward with equity curves and overfitting detection |
| Config | JSON editor with validation, save & apply |
| Logs | Real-time log viewer with level filtering |

## Development

```bash
# Install dependencies
npm install

# Start dev server (proxies /api and /ws to localhost:8080)
npm run dev

# Build for production (output to dist/)
npm run build
```

The Vite dev server runs on `http://localhost:5173` and proxies API calls to the FastAPI backend on `:8080`. Run the backend separately:

```bash
# From project root
python main.py --dashboard --dry-run --port 8080
```

Or use `start_dev.bat` from the project root to launch both.

## Production

The production build (`npm run build`) outputs to `frontend/dist/`. FastAPI serves this directory as static files — no separate frontend server needed. Use `start_all.bat` from the project root for one-click launch.
