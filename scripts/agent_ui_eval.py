#!/usr/bin/env python3
"""Agent-only UI/API evaluation harness (not for end users).

Starts the dashboard with GODZILLABOT_AGENT_DEMO=1 and empty secrets,
probes REST endpoints, and exits non-zero on failures.

Usage (from repo root):
  set GODZILLABOT_AGENT_DEMO=1
  python scripts/agent_ui_eval.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Force agent demo + no secrets before app import side effects
os.environ["GODZILLABOT_AGENT_DEMO"] = "1"
os.environ["KRAKEN_API_KEY"] = ""
os.environ["KRAKEN_SECRET_KEY"] = ""
os.environ["XAI_API_KEY"] = ""
os.environ["GODZILLABOT_DASHBOARD_TOKEN"] = ""


def _http(
    method: str,
    url: str,
    body: dict | None = None,
    timeout: float = 30.0,
    *,
    as_json: bool = True,
):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            if not as_json:
                return resp.status, raw
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        if not as_json:
            return e.code, raw
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = {"raw": raw[:300]}
        return e.code, parsed


def main() -> int:
    import uvicorn
    from dashboard.app import create_app

    demo_dir = Path(tempfile.mkdtemp(prefix="gb-agent-eval-"))
    cfg_path = demo_dir / "config.json"
    db_path = demo_dir / "demo.db"
    base_cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    base_cfg["trading"]["db_path"] = str(db_path).replace("\\", "/")
    base_cfg["trading"]["mode"] = "dry_run"
    cfg_path.write_text(json.dumps(base_cfg, indent=2), encoding="utf-8")

    port = 18081
    app = create_app(mode="dry_run", config_path=str(cfg_path))

    def _run() -> None:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")

    t = threading.Thread(target=_run, daemon=True)
    t.start()

    base = f"http://127.0.0.1:{port}"
    # Wait for readiness
    for _ in range(60):
        try:
            st, _ = _http("GET", f"{base}/api/status")
            if st == 200:
                break
        except Exception:
            pass
        time.sleep(0.5)
    else:
        print("FAIL: server did not become ready")
        return 1

    # Allow agent demo reseed (3s)
    time.sleep(4)

    failures: list[str] = []

    def expect(name: str, cond: bool, detail: str = "") -> None:
        if cond:
            print(f"OK  {name}")
        else:
            print(f"FAIL {name} {detail}")
            failures.append(name)

    st, status = _http("GET", f"{base}/api/status")
    expect("status", st == 200 and status is not None)

    st, portf = _http("GET", f"{base}/api/portfolio")
    expect(
        "portfolio_seeded",
        st == 200 and portf is not None and portf.get("total_value_usd", 0) > 0,
        str(portf)[:120],
    )

    st, mkt = _http("GET", f"{base}/api/market/BTC-USD")
    expect(
        "market_btc",
        st == 200 and mkt is not None and mkt.get("last", 0) > 0,
        str(mkt)[:120],
    )

    st, cfg = _http("GET", f"{base}/api/config")
    expect("config_get", st == 200 and "config" in (cfg or {}))

    # Nested wrapper must unwrap
    if cfg and "config" in cfg:
        bad = {"config": cfg["config"]}
        st, put = _http("PUT", f"{base}/api/config", bad)
        expect(
            "config_unwrap",
            st == 200 and put is not None and put.get("restart_required") is True,
            str(put)[:120] if put else "",
        )
        # File must not stay double-wrapped
        on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
        expect("config_file_flat", "trading" in on_disk and "config" not in on_disk)

    # Short backtest must fail clearly
    st, job = _http(
        "POST",
        f"{base}/api/backtest",
        {"pair": "BTC/USD", "bars": 50, "capital": 600, "optimize": False},
    )
    expect("backtest_submit", st == 200 and job and job.get("job_id"))
    if job and job.get("job_id"):
        failed_clear = False
        for _ in range(40):
            time.sleep(0.5)
            st, res = _http("GET", f"{base}/api/backtest/{job['job_id']}")
            if res and res.get("status") in ("failed", "completed"):
                failed_clear = res.get("status") == "failed" and bool(res.get("error"))
                break
        expect("backtest_insufficient_failed", failed_clear, str(res)[:200] if res else "")

    st, html = _http("GET", f"{base}/", as_json=False)
    expect("spa_index", st == 200 and isinstance(html, str) and "GodzillaBot" in html)

    st, em = _http("POST", f"{base}/api/emergency-stop", {"close_positions": False})
    expect("emergency_stop", st == 200 and em and em.get("status") == "halted")

    if failures:
        print(f"\n{len(failures)} failure(s): {failures}")
        return 1
    print("\nAll agent UI eval checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
