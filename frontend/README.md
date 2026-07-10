# GodzillaBot dashboard frontend

React **19** + TypeScript + Vite SPA (terminal aesthetic: IBM Plex Mono, scanlines).

| Lib | Role |
|-----|------|
| React 19 | UI |
| Vite | Build / HMR |
| Zustand | Client state |
| React Router 7 | Routes |
| Recharts | Equity curves |

## Pages

Dashboard · Positions · Journal · Backtest · Config · Logs

## Commands

```bash
npm install          # or npm ci in CI
npm run dev          # :5173, proxies /api and /ws → :8080
npm run build        # → dist/ (served by FastAPI in production)
```

Backend (separate process or `start_dev.bat` from repo root):

```bash
python main.py --dashboard --dry-run --port 8080
```

Production: one process via `start_all.bat` / `python main.py --dashboard` serving `frontend/dist`.

**Note:** Do not add a bare `logs` entry to `.gitignore` — it hid `src/components/Logs/` on Linux CI. Use `/logs` for a root logs folder only.
