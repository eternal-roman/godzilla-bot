# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability, please report it privately via
[GitHub Security Advisories](https://github.com/eternal-roman/godzilla-bot/security/advisories/new).

- **Do not** file security vulnerabilities as public GitHub Issues.
- Do not include proof-of-concept exploit code in public issues or PRs.
- We will acknowledge reports within 48 hours.

## API Key Safety

- All API keys (Kraken, xAI) are loaded from `.env` which is gitignored.
- Never commit `.env`, `credentials.json`, or any file containing secrets.
- Enable GitHub Secret Scanning and Push Protection on this repository.
- Rotate keys immediately if exposed.

## Scope

**In scope:**
- Secret leakage in code or git history
- Command injection or code execution vulnerabilities
- SQL injection in database queries
- Authentication/authorization bypass
- Logic flaws that could cause unintended trades or fund loss

**Out of scope:**
- Trading strategy effectiveness or financial outcomes
- Vulnerabilities in third-party dependencies (report upstream)
- Social engineering attacks
