# Research – Supply-in-Profit vs Regime

Isolated execution folders for each camp. Canonical results and research log live in `Research/research_and_integration.md`.

## Structure

```
Research/
  shared/           # Shared infrastructure (config_stub, constants, data_fetcher, strategy_engine_tvhv)
  data/             # Single source of truth: ohlcv_4h.csv, on_chain_daily.csv
  Camp_A/           # Supply-in-profit gated (Cowen thesis) — backtester.py + run_backtest.py
  Camp_B/           # Regime-only (EMA stack baseline) — backtester.py + run_backtest.py
  Camp_C/           # MVRV-gated (MVRV < 1 allows accumulation) — backtester.py + run_backtest.py
  Camp_TVHV/        # True-Value High-Value (supply < 45% DCA, sell at ≥ 60%) — backtester.py
  Hybrid/           # Hybrid A/B/C decision trees — backtester_hybrid.py + run_backtest.py
  collate_results.py         # Collates summary JSONs and updates research_and_integration.md
  run_segment_backtests.py   # Runs per-strategy segment backtests for Expert Panel
  build_synthetic_on_chain.py # Derives supply/MVRV from OHLCV when Glassnode unavailable
  fetch_glassnode_on_chain.py # Fetches real supply/MVRV from Glassnode API
  cycle_floor.py             # Cycle detection + true-value floor series (TVHV input)
  death_cross_truncate.py    # Truncates OHLCV to last death-cross bar for consistent range
```

## Dependencies to run camps

Each camp's `backtester.py` imports `technical_analysis`, `mean_reversion_strategy`, and `strategy_engine` from the same directory. These are production modules — copy them in before running:

```bash
cp godzillabot/services/technical_analysis.py Research/Camp_X/
cp godzillabot/services/mean_reversion_strategy.py Research/Camp_X/
cp godzillabot/services/strategy_engine.py Research/Camp_X/
```

Or add `godzillabot/services/` to `PYTHONPATH` when running. `Camp_TVHV` uses `Research/shared/strategy_engine_tvhv.py` instead.

## Data consistency (reproducible research)

Shared OHLCV (`Research/data/ohlcv_4h.csv`) and on-chain data (`Research/data/on_chain_daily.csv`) are the single source of truth. Copy them into each camp’s `data/` dir before running:

```bash
cp Research/data/ohlcv_4h.csv Research/Camp_X/data/
cp Research/data/on_chain_daily.csv Research/Camp_X/data/  # Camp_A, C, TVHV, Hybrid only
```

Or run `Research/run_segment_backtests.py`, which handles this automatically.

## Run backtests

Without on-chain data, Camp A, C, and Hybrid use the same regime-only logic and produce identical results. For differentiated results, supply on-chain data first:

```bash
# Option 1: Build synthetic on-chain data from OHLCV
python Research/build_synthetic_on_chain.py

# Option 2: Fetch real Glassnode data (requires GLASSNODE_API_KEY)
python Research/fetch_glassnode_on_chain.py

# Then run camps
python Research/Camp_B/run_backtest.py
python Research/Camp_A/run_backtest.py
python Research/Camp_C/run_backtest.py
python Research/Camp_TVHV/run_backtest.py
python Research/Hybrid/run_backtest.py
python Research/collate_results.py
```

For segment backtests: `python Research/run_segment_backtests.py`

## On-chain data (Camp_A, Camp_C, Hybrid)

Export daily **supply.ProfitRelative** and **market.Mvrv** from Glassnode for BTC, save as CSV with columns: `date,supply_in_profit_pct,mvrv` (date = YYYY-MM-DD; supply in 0–100; MVRV ratio). Place in each camp’s `data/` directory. If missing, backtests run with regime-only behavior.
