# Security Policy

## Reporting

Report privately via [GitHub Security Advisories](https://github.com/eternal-roman/godzilla-bot/security/advisories/new).

- Do **not** open public issues for vulnerabilities or attach exploit PoCs.
- Aim to acknowledge within 48 hours.

## Secrets

- Load Kraken / xAI keys from `.env` only (gitignored).
- Never commit `.env`, credentials files, or keys in code.
- Enable Secret Scanning and Push Protection on the repo when available.
- Rotate keys immediately if exposed.

## Scope

**In:** secret leakage, injection/RCE, SQL injection, auth bypass, logic that can force unintended trades or fund loss.

**Out:** strategy PnL quality, pure third-party dependency bugs (report upstream), social engineering.
