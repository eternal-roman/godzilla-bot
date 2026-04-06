"""Collate backtest summary JSONs and update research_and_integration.md.
Default: Round 2 (10.2). Set RESEARCH_ROUND=3 for Round 3 (10.3). Set RESEARCH_ROUND=4 for Round 4 (10.4 segment). Set RESEARCH_ROUND=5 for Round 5 (10.5 TVHV)."""

import json
import math
import os
import re
from datetime import date
from pathlib import Path

RESEARCH_DIR = Path(__file__).resolve().parent


def _refresh_collated_timestamp(content: str) -> str:
    """Update 'Results last collated' line to today if present."""
    pattern = r"(\*\*Results last collated\*\*: )\d{4}-\d{2}-\d{2}(\.)"
    replacement = r"\g<1>" + date.today().isoformat() + r"\2"
    return re.sub(pattern, replacement, content, count=1)


def load_summary(camp: str, filename: str) -> dict:
    path = RESEARCH_DIR / camp / "data" / filename
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _row(s: dict, name: str) -> list:
    if not s:
        return [name, "", "", "", "", "", ""]
    pf = s.get("profit_factor")
    if pf is None:
        pf_str = ""
    elif pf == "inf" or (isinstance(pf, (int, float)) and math.isinf(pf) and pf > 0):
        pf_str = "inf"
    elif isinstance(pf, (int, float)) and not math.isfinite(pf):
        pf_str = ""
    elif isinstance(pf, (int, float)):
        pf_str = f"{pf:.2f}"
    else:
        pf_str = str(pf)
    return [
        name,
        f"{s.get('total_return_pct', 0):.2f}%",
        f"{s.get('sharpe_ratio', 0):.2f}",
        f"{s.get('max_drawdown_pct', 0):.2f}%",
        f"{s.get('win_rate', 0):.1%}",
        pf_str,
        str(s.get("total_trades", 0)),
    ]


def _update_round5(md_path: Path, content: str, block: str) -> str:
    section_prefix = "\n#### 10.5 "
    start_idx = content.find(section_prefix)
    if start_idx == -1:
        if content.startswith("#### 10.5 "):
            start_idx = 0
        else:
            start_idx = content.find("\n#### 10.5 ")
    if start_idx == -1:
        print("Could not find subsection #### 10.5 in research_and_integration.md; add 10.5 manually.")
        return content
    if start_idx > 0:
        start_idx += 1
    after_header = content.find("\n", start_idx) + 1
    table_start = content.find("| Strategy", after_header)
    if table_start == -1:
        return content
    end_idx = content.find("\n---", table_start)
    if end_idx == -1:
        end_idx = len(content)
    else:
        end_idx += 1
    return content[:table_start] + block + "\n\n" + content[end_idx:]


def _update_round4(md_path: Path, content: str, block: str) -> str:
    """Replace the segment table in #### 10.4."""
    section_prefix = "\n#### 10.4 "
    start_idx = content.find(section_prefix)
    if start_idx == -1:
        if content.startswith("#### 10.4 "):
            start_idx = 0
        else:
            start_idx = content.find("\n#### 10.4 ")
    if start_idx == -1:
        print("Could not find subsection #### 10.4 in research_and_integration.md.")
        return content
    if start_idx > 0:
        start_idx += 1
    after_header = content.find("\n", start_idx) + 1
    table_start = content.find("| Camp      | Segment          |", after_header)
    if table_start == -1:
        table_start = content.find("| Camp ", after_header)
    if table_start == -1:
        return content
    end_idx = content.find("\n**Panel review", table_start)
    if end_idx == -1:
        end_idx = content.find("\n\n", table_start)
    if end_idx == -1:
        end_idx = len(content)
    return content[:table_start] + block + "\n\n" + content[end_idx:]


def main():
    round_env = os.environ.get("RESEARCH_ROUND", "2")
    if round_env == "4":
        seg_path = RESEARCH_DIR / "segment_backtest_results.json"
        if not seg_path.exists():
            print("Missing segment_backtest_results.json. Run: python research/run_segment_backtests.py")
            return
        with open(seg_path, encoding="utf-8") as f:
            results = json.load(f)
        # Row order: Camp_B (tf, mr, grid), Camp_A (tf, mr, acc, grid), Camp_C (tf, mr, acc, grid), Hybrid_A (tf, mr, acc, grid)
        segment_order = [
            ("Camp_B", ["trend_following", "mean_reversion", "grid_trading"]),
            ("Camp_A", ["trend_following", "mean_reversion", "accumulation", "grid_trading"]),
            ("Camp_C", ["trend_following", "mean_reversion", "accumulation", "grid_trading"]),
            ("Hybrid_A", ["trend_following", "mean_reversion", "accumulation", "grid_trading"]),
        ]
        rows = [
            "| Camp      | Segment          | Total return % | Trades | PnL (segment) | Re-enable? |",
            "|-----------|------------------|----------------|--------|---------------|------------|",
        ]
        for camp_label, segments in segment_order:
            key_prefix = "Camp_B_" if camp_label == "Camp_B" else "Camp_A_" if camp_label == "Camp_A" else "Camp_C_" if camp_label == "Camp_C" else "Hybrid_A_"
            for seg in segments:
                key = key_prefix + seg
                r = results.get(key, {})
                ret = r.get("total_return_pct", 0) or 0
                n = r.get("total_trades", 0) or 0
                pnl_by = r.get("pnl_by_strategy") or {}
                pnl_usd = pnl_by.get(seg, 0) or 0
                pnl_str = "+$%.2f" % pnl_usd if pnl_usd >= 0 else "-$%.2f" % abs(pnl_usd)
                if n == 0 and pnl_usd == 0:
                    re_enable = "No (0 trades)"
                elif pnl_usd > 0:
                    re_enable = "Yes"
                else:
                    re_enable = "No"
                ret_str = "%+.2f%%" % ret if ret != 0 else "0.00%"
                rows.append("| %-9s | %-16s | %-14s | %-6s | %-13s | %-10s |" % (camp_label, seg, ret_str, n, pnl_str, re_enable))
        block = "\n".join(rows)
        print("Round 4 segment table:")
        print(block)
        md_path = RESEARCH_DIR / "research_and_integration.md"
        with open(md_path, encoding="utf-8") as f:
            content = f.read()
        new_content = _update_round4(md_path, content, block)
        if new_content != content:
            new_content = _refresh_collated_timestamp(new_content)
            with open(md_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            print("Updated Round 4 segment table in research_and_integration.md")
        return

    if round_env == "5":
        tvhv = load_summary("Camp_TVHV", "backtest_summary.json")
        if not tvhv:
            print("Missing Camp_TVHV/data/backtest_summary.json. Run Camp_TVHV backtest first.")
            return
        eod_pnl = tvhv.get("eod_exit_pnl_usd")
        eod_trades = tvhv.get("eod_exit_trades")
        ret_excl_eod = tvhv.get("return_pct_excluding_eod")
        note = "**Note**: Backtest truncates to last bar where supply >= 60% by default (no EOD exits)."
        if eod_pnl is not None or eod_trades is not None or ret_excl_eod is not None:
            parts = []
            if eod_pnl is not None:
                parts.append("eod_exit_pnl_usd=%.2f" % eod_pnl)
            if eod_trades is not None:
                parts.append("eod_exit_trades=%s" % eod_trades)
            if parts:
                note += " EOD metrics: " + ", ".join(parts) + "."
            if ret_excl_eod is not None and (eod_trades or 0) > 0:
                note += " Return excluding EOD: %.2f%%." % ret_excl_eod
            note += " Set TVHV_TRUNCATE_TO_LAST_SUPPLY_60=0 to run full series; set TVHV_GRID_ENABLED=1 to enable optional grid."
        block_lines = [
            "| Strategy | Total return % | Sharpe | Max DD % | Win rate | Profit factor | Trades |",
            "|----------|----------------|--------|----------|----------|---------------|--------|",
            "| TVHV (Round 5) | " + " | ".join(_row(tvhv, "TVHV")[1:]) + " |",
            "",
            note,
        ]
        block = "\n".join(block_lines)
        print("Round 5 (TVHV) backtest results table:")
        print(block)
        md_path = RESEARCH_DIR / "research_and_integration.md"
        if not md_path.exists():
            print(f"Not found: {md_path}")
            return
        with open(md_path, encoding="utf-8") as f:
            content = f.read()
        new_content = _update_round5(md_path, content, block)
        if new_content != content:
            new_content = _refresh_collated_timestamp(new_content)
            with open(md_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            print("Updated Round 5 table in research_and_integration.md")
        return

    round_num = 3 if os.environ.get("RESEARCH_ROUND") == "3" else 2
    required = [
        ("Camp_B", "backtest_summary.json"),
        ("Camp_A", "backtest_summary.json"),
        ("Camp_C", "backtest_summary.json"),
        ("Hybrid", "backtest_summary_hybrid_a.json"),
        ("Hybrid", "backtest_summary_hybrid_b.json"),
        ("Hybrid", "backtest_summary_hybrid_c.json"),
    ]
    def round2_filename(base):
        if base == "backtest_summary.json":
            return "backtest_summary_round2.json"
        if base.startswith("backtest_summary_hybrid_") and base.endswith(".json"):
            return base.replace(".json", "_round2.json")
        return base
    summaries = {}
    missing = []
    for camp, filename in required:
        if round_num == 2:
            s = load_summary(camp, round2_filename(filename)) or load_summary(camp, filename)
        else:
            s = load_summary(camp, filename)
        if not s:
            missing.append(f"{camp}/data/{filename}")
        if camp == "Camp_B":
            summaries["b"] = s
        elif camp == "Camp_A":
            summaries["a"] = s
        elif camp == "Camp_C":
            summaries["c"] = s
        elif "hybrid_a" in filename:
            summaries["ha"] = s
        elif "hybrid_b" in filename:
            summaries["hb"] = s
        else:
            summaries["hc"] = s
    if missing:
        print("Missing backtest summaries (run backtests first):")
        for m in missing:
            print("  %s" % m)
        print("Refusing to update table; all six summaries required for consistent results.")
        return
    b, a, c = summaries["b"], summaries["a"], summaries["c"]
    ha, hb, hc = summaries["ha"], summaries["hb"], summaries["hc"]

    row = _row
    candidates = [
        ("Regime-only (B)", b),
        ("Supply-only (A)", a),
        ("Third-camp (C)", c),
        ("Hybrid A", ha),
        ("Hybrid B", hb),
        ("Hybrid C", hc),
    ]
    best = None
    best_sharpe = float("-inf")
    for name, s in candidates:
        if s and s.get("sharpe_ratio", float("-inf")) > best_sharpe:
            best_sharpe = s["sharpe_ratio"]
            best = (name, s)
    winning_name = best[0] if best else "Regime-only (B)"
    winning = best[1] if best else b

    table_lines = [
        "| Strategy         | Total return % | Sharpe | Max DD % | Win rate | Profit factor | Trades |",
        "|------------------|----------------|--------|----------|----------|---------------|--------|",
        "| Regime-only (B)  | " + " | ".join(row(b, "Regime-only (B)")[1:]) + " |",
        "| Supply-only (A)  | " + " | ".join(row(a, "Supply-only (A)")[1:]) + " |",
        "| Third-camp (C)   | " + " | ".join(row(c, "Third-camp (C)")[1:]) + " |",
        "| Hybrid A         | " + " | ".join(row(ha, "Hybrid A")[1:]) + " |",
        "| Hybrid B         | " + " | ".join(row(hb, "Hybrid B")[1:]) + " |",
        "| Hybrid C         | " + " | ".join(row(hc, "Hybrid C")[1:]) + " |",
        "| **Winning strategy** | " + " | ".join(row(winning, winning_name)[1:]) + " |",
        "",
        f"**Winning strategy (by Sharpe)**: {winning_name}.",
    ]
    block = "\n".join(table_lines)
    print(f"Round {round_num} backtest results table:")
    print(block)

    md_path = RESEARCH_DIR / "research_and_integration.md"
    if not md_path.exists():
        print(f"Not found: {md_path}")
        return
    with open(md_path, encoding="utf-8") as f:
        content = f.read()

    # Match by prefix so doc heading wording can change without breaking collate.
    # Require a newline before the heading so we match the actual section, not in-text mentions (e.g. in doc maintenance).
    section_prefix = "\n#### 10.3 " if round_num == 3 else "\n#### 10.2 "
    start_idx = content.find(section_prefix)
    if start_idx == -1:
        # Try at start of file (section could be first in content)
        alt = "#### 10.3 " if round_num == 3 else "#### 10.2 "
        if content.startswith(alt):
            start_idx = 0
        else:
            start_idx = content.find("\n" + alt)
    if start_idx == -1:
        print(f"Could not find subsection starting with '#### 10.{round_num}' in research_and_integration.md")
        return
    if start_idx > 0:
        start_idx += 1  # skip the \n we searched for
    after_header = content.find("\n", start_idx) + 1
    next_section = content.find("\n#### 10.", after_header)
    if next_section == -1:
        next_section = len(content)
    table_start = content.find("| Strategy         | Total return % |", after_header)
    if table_start == -1:
        table_start = content.find("| Strategy", after_header)
    if table_start == -1 or table_start >= next_section:
        if table_start >= next_section:
            print("Could not find table in subsection (table is in next section); check doc structure.")
        else:
            print("Could not find table start in subsection")
        return
    winning_line = "**Winning strategy (by Sharpe)**:"
    end_idx = content.find(winning_line, table_start)
    if end_idx == -1:
        print("Could not find Winning strategy line in block")
        return
    end_idx = content.find("\n", end_idx) + 1
    next_line = content.find("\n", end_idx) + 1
    if next_line > end_idx:
        rest = content[end_idx:next_line].strip()
        if rest.startswith("Per-camp") or rest.startswith("**Validation"):
            end_idx = next_line
    new_content = content[:table_start] + block + "\n\n" + content[end_idx:]
    new_content = _refresh_collated_timestamp(new_content)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(new_content)
    print(f"Updated Round {round_num} table in research_and_integration.md")


if __name__ == "__main__":
    main()
