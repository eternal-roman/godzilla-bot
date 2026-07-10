# Dashboard frontend

React 19 + TypeScript + Vite SPA.

| Lib | Role |
|-----|------|
| React 19 | UI |
| Vite | Build / HMR |
| Zustand | Client state |
| React Router 7 | Routes |
| Recharts | Charts |

Pages: Dashboard · Positions · Journal · Backtest · Config · Logs

```bash
npm install
npm run dev    # :5173, proxies /api and /ws → :8080
npm run build  # → dist/ (served by FastAPI)
```

Backend: `python main.py --dashboard --dry-run --port 8080` (or `start_dev.bat` / `start_all.bat` from repo root).

Do not add a bare `logs` entry to root `.gitignore` (hides `src/components/Logs/` on Linux CI). Use `/logs` for a root logs folder only.
