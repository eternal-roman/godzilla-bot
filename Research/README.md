# Research – Supply-in-Profit vs Regime

Isolated execution folders for each camp. No shared mutable code between camps; each pulls data and runs backtests independently. Canonical results and research log live in `research/research_and_integration.md`.

- **Camp_A**: Supply-in-profit (Cowen) strategy only.
- **Camp_B**: EMA regime strategy only.
- **Camp_C**: Third-camp (MVRV / best-in-industry) strategy only.
- **Hybrid**: Winning strategy and hybrid backtests (Hybrid A, B, C).

## Data consistency (reproducible research)

For comparable results across camps, **Camp_B is the single source of OHLCV**. Run Camp_B first so it creates `Camp_B/data/ohlcv_4h.csv` (fetches **weekly** bars from Kraken, 2014 until now, if missing). Then `build_synthetic_on_chain.py` builds `on_chain_daily.csv` for Camp_A, Camp_C, and Hybrid from that same OHLCV. If you run Camp_A/C/Hybrid without their own OHLCV, they will fetch independently and bar counts can differ; for segment backtests and collate, the script ensures all camps use Camp_B’s OHLCV.

## Run backtests (from project root)

Without on-chain data, Camp A, C, and Hybrid use the same regime-only logic and **produce identical results**. To get differentiated backtest results, use this order:

```bash
python research/Camp_B/run_backtest.py       # create OHLCV (fetches from Kraken if missing)
python research/build_synthetic_on_chain.py # build synthetic supply/MVRV from Camp_B OHLCV
python research/Camp_A/run_backtest.py
python research/Camp_C/run_backtest.py
python research/Hybrid/run_backtest.py
python research/collate_results.py
```

To refresh the Round 4 segment table: `python research/run_segment_backtests.py`, then `RESEARCH_ROUND=4 python research/collate_results.py`. For Round 5 (TVHV): run Camp_TVHV backtest, then `RESEARCH_ROUND=5 python research/collate_results.py`. See `research_and_integration.md` section 10 and "Data and consistency (review notes)" for details.

Copy `Camp_B/data/ohlcv_4h.csv` into `Camp_A/data/`, `Camp_C/data/`, and `Hybrid/data/` before running those camps if you want identical bar counts (segment backtests do this automatically). Camp_A, Camp_C, and Hybrid use `data/on_chain_daily.csv` (synthetic or Glassnode export) for supply-in-profit and MVRV.

## On-chain data (Camp_A, Camp_C, Hybrid)

Export daily **supply.ProfitRelative** and **market.Mvrv** from Glassnode for BTC, save as CSV with columns: `date,supply_in_profit_pct,mvrv` (date = YYYY-MM-DD; supply in 0–100; MVRV ratio). Place in each camp’s `data/` directory. If missing, backtests run with regime-only behavior.
