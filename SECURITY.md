# Security Policy

## Reporting

Report privately via [GitHub Security Advisories](https://github.com/eternal-roman/godzilla-bot/security/advisories/new).

- Do not open public issues for vulnerabilities or attach exploit PoCs.
- Aim to acknowledge within 48 hours.

## Secrets

- Load Kraken / xAI keys from `.env` only (see `.env.example`; gitignored).
- Never commit `.env`, credentials, or API keys.
- Enable Secret Scanning and Push Protection when the repo is public.
- Rotate keys immediately if exposed.
- Prefer Kraken API keys with the minimum permissions you need; use dry-run until ready.

## Dashboard and admin

| Surface | Default | Notes |
|---------|---------|--------|
| Dashboard bind | `127.0.0.1` | Loopback only |
| LAN bind (`0.0.0.0` / `::`) | Refused without `GODZILLABOT_DASHBOARD_TOKEN` | Emergency stop and config are protected when token is set |
| Dashboard auth | Off if token unset | Fine on loopback; **set a token before any non-local exposure** |
| WebSocket | Query `?token=` when dashboard token set | Prefer not logging full WS URLs |
| Headless `POST /halt` | Requires `GODZILLABOT_ADMIN_TOKEN` | **Loopback hosts only** (`127.0.0.1` / `localhost` / `::1`) |

Mutating `/api/*` methods and selected GETs (`/api/config`, parameters, learning) require `Authorization: Bearer <token>` when the dashboard token is set.

## Scope

**In:** secret leakage, injection/RCE, SQL injection, auth bypass, logic that can force unintended trades or fund loss, open bind of kill-switch controls.

**Out:** strategy PnL quality, pure third-party dependency bugs (report upstream), social engineering, losses from operator misconfiguration of live mode.

## Safe defaults

- `config.json` ships with `"mode": "dry_run"`.
- Live trading requires explicit `--live` (or config mode change).
- Circuit breaker and emergency stop halt trading until process restart.
