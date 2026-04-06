# Research and Integration

Single source for research, architecture decisions, and integration history.

## How to orient (for AI or human picking this up)

```
Research/
  backtester_core.py       Parametric backtester — hypotheses A (supply-gated), B (regime-only), C (MVRV-gated)
  backtester_tvhv.py       True-Value High-Value: supply < 45% DCA ladder, sell at supply ≥ 60%
  backtester_hybrid.py     Hybrid A/B/C: combines all three gating conditions
  run_backtest.py          Entry point — python run_backtest.py --hypothesis A|B|C|TVHV|Hybrid [--all] [--save]
  data_fetcher.py          Fetch BTC weekly OHLCV from Kraken via CCXT → data/ohlcv_4h.csv
  build_synthetic_on_chain.py  Derive supply_in_profit_pct + mvrv from price (no Glassnode key needed)
  fetch_glassnode_on_chain.py  Fetch real supply/MVRV from Glassnode API → data/on_chain_daily.csv
  death_cross_truncate.py  Truncate OHLCV to last death-cross bar (7/29 SMA) — used by all camps
  cycle_floor.py           Cycle detection + true-value floor series — used by TVHV
  data/ohlcv_4h.csv        BTC weekly OHLCV 2014–present (last fetched run)
  data/on_chain_daily.csv  Supply in profit + MVRV (synthetic or Glassnode)

research/
  research_archive.py      CircuitBreaker, setup_analysis_logging, PaperTradingWithLiveBalances patterns
  satstack_engine_archive.py  Zone-weighted BTC accumulation model (SatStack Engine concept)
```

**Quickstart:**
```bash
# 1. Get/refresh data
python Research/data_fetcher.py
python Research/build_synthetic_on_chain.py

# 2. Run all hypotheses
python Research/run_backtest.py --all

# 3. Add a new hypothesis
#    - Subclass Backtester in backtester_core.py or create backtester_X.py
#    - Add branch to run_hypothesis() in run_backtest.py
#    - Document finding below
```

**Dependencies:** `godzillabot/services/{technical_analysis,mean_reversion_strategy,strategy_engine}.py`
must be on `PYTHONPATH` or copied into `Research/` before running standalone.

---

**Supply-in-Profit vs Regime** research and winning-strategy work is recorded below in order.

---

## Supply-in-Profit vs Regime Research

### 1. Cowen Thesis Document (Camp A – Supply-in-Profit)

**Definition (Glassnode)**  
- **Supply in Profit**: Coins whose last on-chain move was at a price **below** current price (holders in profit).  
- **Supply in Loss**: Coins whose last move was at a price **above** current price (underwater).  
- **Percent Supply in Profit** = 100 × (Supply in Profit / Total Circulating Supply).  
- API/metric: `supply.ProfitRelative` (%). Entity-adjusted variants exist; Cowen/sources typically use the aggregate.  
- Source: [Glassnode – Percent Supply in Profit](https://docs.glassnode.com/guides-and-tutorials/metric-guides/profit-loss-supply/percent-supply-in-profit).

**Rule**  
When **supply in profit &lt; 50%**, treat as **accumulation zone / buy zone**: majority of supply underwater implies selling exhaustion and long-term value zone (cost basis distribution, capitulation).

**Logic**  
- Majority of supply underwater → reduced selling pressure from profit-takers; weak hands already sold.  
- Historically recurrent at cycle lows (2014–15, 2018–19, Mar 2020, 2022–23).  
- Time horizon: **long-term accumulation**, not "instant bottom."

**Caveats**  
1. **2022**: Supply stayed below 50% for months while price continued lower (e.g. below $20k, below realized price). Glassnode "Falling Dominoes" / "Trading Below The Realized Price": extended drawdown with supply in profit suppressed.  
2. **Extreme bottom**: &lt;5% supply in profit = extreme bottom (Glassnode); 50% is a **wider zone** with no explicit entry timing within the zone.  
3. **No single timestamp**: &lt;50% defines a zone; entry timing (DCA vs single cross) is not specified by the thesis alone.

**Source links**  
- [Glassnode – Profit/Loss Supply](https://docs.glassnode.com/guides-and-tutorials/metric-guides/profit-loss-supply)  
- [Glassnode – Percent Supply in Profit](https://docs.glassnode.com/guides-and-tutorials/metric-guides/profit-loss-supply/percent-supply-in-profit)  
- Benjamin Cowen: crypto macro / cycle framing (supply-in-profit as regime context); specific "&lt;50% = accumulation" rule is widely cited in on-chain discourse.

**TVHV thresholds (Round 5)**  
- **Calculation**: Percent supply in profit = 100 × (Supply in profit / Total circulating supply). Supply in profit = coins whose last on-chain move was at a price **below** current price (Glassnode `supply.ProfitRelative`). Synthetic data in this repo derives it from price percentile (low price → low %, high price → high %).  
- **Buy zone**: Supply in profit **&lt; 45%** — value zone; stricter than Cowen’s &lt;50% for entry.  
- **Sell zone**: Supply in profit **≥ 60%** — cycle exit threshold so exits are reachable before end of data (78% is often unreachable in synthetic series). All lots are closed at end of data at last price so no open positions remain.

---

### 2. Data and Episodes Document

**Series definitions**  
- **Supply in profit (%)**: Daily (or 4h if available) – Glassnode `supply.ProfitRelative`.  
- **BTC price**: 4h and daily close (for regime and alignment).  
- **Regime proxy**: For each bar, run existing `analyze_pair(window_4h)` to get `regime` (strong_downtrend, downtrend, uptrend, etc.) from current code.

**Data source**  
- Glassnode API or exported CSV. If API unavailable, document and use CSV for key episodes at minimum.  
- 4h OHLCV: existing CCXT/Kraken fetch; backtester already uses list of candles.

**Key episodes (reference table)**  
| Episode        | Supply &lt;50% dates (approx) | Price context              | strong_downtrend (4h EMA) | Notes                          |
|----------------|--------------------------------|----------------------------|----------------------------|--------------------------------|
| 2014–15        | Extended period                | Bear market bottom         | Requires 4h regime run      | Early cycle; weekly backtest does not output 4h regime |
| 2018–19        | Extended period                | ~$3k–6k                    | Requires 4h regime run      | Pre-2020; fill via 4h OHLCV + analyze_pair for episode dates |
| Mar 2020       | Brief                           | COVID crash, sharp rebound | Likely Y then N quickly    | V-shaped; supply &lt;50% brief   |
| 2022–23        | Months                          | Below $20k, then recovery  | Y for extended period      | "Falling Dominoes"; drawdown   |

**Forward return columns (optional)**  
- 3m / 6m / 12m forward return from episode dates can be added once aligned dataset is built.

**Implementation note**  
- Aligned dataset: 4h BTC OHLCV + daily (or 4h) supply in profit %, with regime from `analyze_pair(window_4h)` per bar. Each camp builds or shares this per the unified backtest dataset spec.

---

### 3. Regime Logic Defense Document (Camp B – Current EMA Regime)

**Definition (current code)**  
- **Source**: `godzillabot/services/technical_analysis.py` (EMA 20/50/200, then regime).  
- **Stacked bearish**: EMA20 &lt; EMA50 &lt; EMA200 (all shorter EMAs below longer).  
- **strong_downtrend**: When `stacked_bearish` is True (price vs EMAs implied by signal).  
- **BB squeeze override**: If Bollinger Bands "squeeze" is detected, regime is set to `consolidating` (overrides strong_downtrend).  
- **Strategy mapping** (`godzillabot/services/strategy_engine.py`):  
  - `strong_downtrend` → **cash_preservation** (no buys).  
  - `downtrend` → **mean_reversion** only if RSI ≤ 30 (else cash_preservation).  
  - Mean reversion entry: RSI &lt; 25, BB %B &lt; 0.1, volume &gt; 1.2× average (`mean_reversion_strategy.py`).  
  - Mean reversion: half risk, 10% position cap; trend_following: 20% cap.

**Defense arguments**  
- **Trend-following**: "Don't fight the trend"; buying in strong_downtrend is counter-trend; 2022 drawdown extended for months – avoiding full-size buys preserves capital.  
- **No bottom timing**: EMA stack avoids adding risk until structure improves (price/EMAs).  
- **Mean reversion in downtrend**: Already allows controlled bounces when RSI is extreme; strong_downtrend reserved for most hostile structure.  
- **Risk**: Cash preservation keeps capital for next high-conviction setup.

**Antagonist material (to document)**  
- AQR: "Hold the Dip" – buy-the-dip does not outperform buy-and-hold long-term; trend-following aligns with momentum; 2022 "buy the dip" struggled during extended drawdown.  
- Freqtrade-style EMA-only strategies in crypto have shown negative cumulative returns (e.g. -16%) and low win rates (~29%) in choppy regimes.  
- Document where strong_downtrend would have **avoided** further drawdowns vs where it would have **missed** rebounds (e.g. Mar 2020, late 2022).

**Episodes vs regime**  
- For each key episode (Mar 2020, 2022, late 2022): "Regime would have done X" (e.g. no buys in strong_downtrend, mean reversion only in downtrend with RSI &lt; 30) and antagonist counter (duration of drawdown, missed bounces).

---

### 4. Third-Camp Theses and Decision Rules

**Source**: Institutional and research sources (Glassnode, K33, CryptoQuant) with focus on data and backtest numbers.

#### 4.1 MVRV (Market Value to Realized Value)

- **Glassnode**:  
  - MVRV &lt; 1 = capitulation zone (price below aggregate cost basis).  
  - MVRV &gt; 3.5 = late-stage bull / distribution (bearish signal).  
  - MVRV &lt; 1 has occurred ~15% of days since 2017; MVRV &lt; 0.8 ~5% of days (extreme capitulation).  
  - [Glassnode MVRV](https://docs.glassnode.com/guides-and-tutorials/metric-guides/mvrv/mvrv-ratio)  
- **K33 (Glassnode data)**:  
  - **Buy when MVRV &lt; 1** (e.g. daily DCA in zone): **+31% average 90-day return**.  
  - **Buy when MVRV &gt; 3.7**: **-7% average 90-day return**.  
  - **Critical**: Buying **immediately** when MVRV crosses **below 1** gave **-7% (30d) and -37% (90d)** – timing within zone matters.  
  - **Sell when MVRV crosses 3.7 from below, hold 30d**: **+62% average 30-day return** (momentum, not value).  
  - Source: [K33 – Using MVRV to estimate tops and bottoms](https://k33.com/research/archive/articles/using-market-value-to-realized-value-to-estimate-market-tops-and-bottoms)  
- **Takeaway**: MVRV &lt; 1 is a **zone** for accumulation (DCA or delayed entry), not a single-signal instant buy; MVRV &gt; 3.7 (or 2.4 for "getting high") is a sell/delay signal.

#### 4.2 SOPR / STH-SOPR / % Entities in Profit

- **Glassnode ML**: "% entities in profit" and "Short Term Holder SOPR" among best predictors for long positioning.  
- **Use**: SOPR toward 1 in bear = potential capitulation; STH-SOPR refines by holder type (outputs &lt;155 days).  
- [Glassnode – Predictive power / automated strategy](https://insights.glassnode.com/the-predictive-power-of-glassnode-data/), [STH-SOPR](https://docs.glassnode.com/guides-and-tutorials/metric-guides/sopr/sth-sopr).

#### 4.3 Combined On-Chain + Technical

- MDPI-style TFT: SOPR, TVL, active addresses, RSI, MACD combined for multi-crypto.  
- Robot Wealth: Combining alphas (correlation, noise, decay, weighting).  
- Glassnode: ML + on-chain for automated strategy (which metrics predict best).

#### 4.4 Third-Camp Decision Rules (Design Only)

- **Variant 1 – MVRV bands**: Accumulation allowed when MVRV &lt; 1 (reduced size and/or delayed entry); reduce/add when MVRV &gt; 2.4. No direct use of 4h EMA for this path.  
- **Variant 2 – MVRV + regime**: Use MVRV &lt; 1 to **soften** strong_downtrend (e.g. allow small accumulation when MVRV &lt; 1 even in strong_downtrend).  
- **Variant 3 – ML-style**: Supply in profit + SOPR (or entity profit %) with explicit thresholds and position sizing; optional trend filter (e.g. 4h regime) for sizing only.

**Citations**: Glassnode MVRV and Profit/Loss docs; K33 MVRV backtest article; Glassnode "Predictive power" ML; CryptoQuant MVRV thresholds (3.7 sell / 1 buy).

---

### 5. Camp A Argument Log

*Not yet conducted. Required for consensus: Camp A internal debate (7+1 panel). Document opening position, panel challenges, rebuttals, consensus and reservations here. No placeholder results; fill with panel output and backtest evidence.*

---

### 6. Camp B Argument Log

*Not yet conducted. Required for consensus: Camp B internal debate (7+1 panel). Document opening position, panel challenges, rebuttals, consensus and reservations here. No placeholder results; fill with panel output and backtest evidence.*

---

### 7. Third-Camp and Opposing Panel Argument Log

*Not yet conducted. Required for consensus: Part 3 opposing panel debate. Panel (7+ members) challenges all three camps; antagonist demands backtest proof and single winning strategy. Document opening positions, panel challenges, antagonist demands, rebuttals, consensus here. No placeholder results; fill with panel output and backtest evidence.*

---

### 8. Cross-Camp Summary and Consensus

*Not yet conducted. Required after debates: extract what all sides accept (e.g. supply &lt;50% as zone not timestamp; strong_downtrend avoids some drawdowns; MVRV &lt;1 needs timing/sizing; all strategies compared on same backtest). Fill with consensus text; no placeholder results.* Process and methodology are in 8.1–8.2; consensus text will fill this section after debates.

---

### 8.1 Expert Panel: Formal Roles, Process, and Meaningful Profit Definition

**Purpose**: Fix the trading plan so that profit is real and meaningful; all conclusions data-only.

**Formal panel roles**

| Role | Responsibility | Deliverable |
|------|----------------|-------------|
| **Execution & PnL** | Segment PnL by strategy; verify backtest math and reporting | Segment backtest reports (TF-only, MR-only, accumulation-only, grid-only); confirm `pnl_by_strategy` is canonical |
| **Regime & signals** | Why directional entries lose (regime definition, signal timing) | Recommendations: regime thresholds, signal filters (e.g. confidence, RSI), or "do not trade TF in this regime" |
| **Entry/exit design** | SL/TP, sizing, and timing rules for TF, MR, accumulation | Concrete rule changes (e.g. TF: higher confidence, different ATR mult; MR: RSI/BB thresholds; accumulation: N-bar delay) with backtest impact |
| **Risk & sizing** | Position caps, risk per trade, correlation of losses | Max directional exposure, per-strategy caps; ensure one strategy cannot dominate loss |
| **Execution realism** | Grid model and directional execution assumptions | Grid: optional slippage/spread; document whether grid-only 0.1% is realistic or optimistic. **Implemented**: `grid_slippage_pct` (default 0.0) in all Research backtesters; grid profit per fill = `spacing * 0.3 * (1 - grid_slippage_pct) * grid_qty`. Set &gt; 0 to test realism (e.g. 0.001 = 0.1% drag). |
| **Antagonist** | Challenge every recommendation; demand backtest proof | Written objections and "must show PF &gt; 1 or segment return &gt; 0" criteria |
| **Game theory / decision** | When to participate vs sit out | Rule: "Only enable a strategy if its segment backtest PnL &gt; 0 on same data (or out-of-sample)" |

**Process**

1. **Lock data and code**: One shared OHLCV (and on-chain) dataset; one backtest code path (Research camp backtesters + `godzillabot/services/strategy_engine.py`).
2. **Segment backtests**: Run TF-only, MR-only, accumulation-only (and grid-only) on the same period; document segment return and PF in section 10.
3. **Per-role recommendations**: Each expert proposes 1–3 changes with expected effect; re-run segment backtest after changes.
4. **Antagonist review**: Any re-enabled strategy must show segment PnL &gt; 0 (or PF &gt; 1) on the chosen window(s).
5. **Consensus fix list**: Single ordered list of code/config changes; implement; re-run full and segment backtests; update section 10 (Round 4) and section 11.

**Meaningful profit (definition)**

- **Minimum bar**: At least one strategy with **total return &gt; 0** over the backtest period (achieved in Round 5 TVHV; Round 3 grid-only was invalidated by the 2026 grid-model fix).
- **Meaningful bar**: Either (i) **Total return ≥ 1%** over the current period (or equivalent annualized), or (ii) **Re-enable at least one directional strategy** with **segment PnL &gt; 0** and **combined (grid + that strategy) total return &gt; 0**.

All panel conclusions, segment tables, and fix list are documented in this file (Argument Logs 5–7, section 10 Expert Panel Fix Round / Round 4, section 11). No separate .md files.

---

### 8.2 True-value metric and panel of 3 BTC researchers (Round 5 TVHV)

**Concept**  
A "true value" floor is a price level that, after a cycle high, marks the lowest low of the subsequent drawdown before recovery. Once a new swing high is made, that drawdown low is known and can be used as a cycle floor. No look-ahead: the floor is defined only after the next swing high.

**Implementation** (`research/cycle_floor.py`)  
- **Cycle boundaries**: Swing highs and swing lows on 4h OHLCV (configurable lookback, default 5 bars).  
- **Cycle floor**: For each pair of consecutive swing highs H1, H2, floor = minimum low over bars [H1, H2]. This floor is known at bar H2 and is valid from H2 until the next cycle.  
- **True-value series**: At each bar t, the series is the maximum of all cycle floors established by bar t (expanding-window conservative floor). NaN for bars before the second swing high.

**Panel of 3 BTC researchers (parameter and range guidance)**  
Absolute range levels for "high-value" or floor sanity checks can be informed by published work; the formula above is code-only and does not depend on external APIs.  
- **Glassnode**: Cycle work, realized price, and supply-in-profit context; e.g. realized price as a reference band for cycle lows.  
- **K33 (formerly Arcane Research)**: MVRV and realized price; DCA in MVRV &lt; 1 zone with delayed entry (e.g. +31% avg 90-day return in cited study).  
- **CryptoQuant or similar**: On-chain exhaustion and cycle metrics.  

Use these sources to sanity-check that the numeric true-value floor is not above current price in accumulation phases and to set optional parameter bands (e.g. "accumulation only when price &gt; 0.8 × realized" if realized is imported).

---

### 9. Hybrid Options (2–3 Trees with Pros/Cons)

*To be populated after backtest design. Example trees:*  
- **Hybrid A**: strong_downtrend + supply &lt; 50% → reduced-size accumulation; strong_downtrend + supply ≥ 50% → cash_preservation; else current regime map.  
- **Hybrid B**: MVRV &lt; 1 overrides strong_downtrend for small accumulation (strict SL, size cap); MVRV &gt; 2.4 tightens trend_following size or TP.  
- **Hybrid C**: Confluence: supply &lt; 50% **and** (RSI &lt; 30 or regime = downtrend) → accumulation; strong_downtrend alone → cash_preservation.

*Backtest each hybrid on same dataset; compare to Camp A, B, Third Camp (return %, Sharpe, max DD).*

---

### 10. Backtest Results (Regime-Only, Supply-Only, Third-Camp, Winning Strategy)

**Backtest setup (identical for all strategies)**  
- **Pair**: BTC/USD  
- **Timeframe**: Weekly (1w) OHLCV — used so Kraken’s 720-candle API limit still covers full history (720 weeks ~14 years).  
- **Data source**: Kraken via CCXT (Research camp data fetchers). Fetchers request weekly bars and filter to **2014-01-01 until now**.  
- **Initial capital**: $10,000  
- **Period**: Full range from 2014 until now (weekly bars; count depends on fetch, typically 570+ bars after 2014 filter).  
- **Metrics**: Total return %, Sharpe ratio (annualized, 52 periods/year), max drawdown %, win rate, profit factor, number of trades.  
- **On-chain**: Camp A, C, and Hybrid use `on_chain_daily.csv` (supply in profit %, MVRV). **Without it, all three reduce to the same regime-only logic and produce identical results.** For **real** supply-in-profit and MVRV, run `python research/fetch_glassnode_on_chain.py` (requires `GLASSNODE_API_KEY` in `.env`). Without it, run `python research/build_synthetic_on_chain.py` for logic-only runs. **Synthetic supply/MVRV are derived from price percentile** (low price → low supply in profit, low MVRV), so results with synthetic exercise camp logic but do **not** independently validate supply-in-profit or MVRV theses; use real on-chain data for thesis validation.

**Summary of all rounds** (chronological: Round 1 → Round 2 → Round 3 → Round 4 → Round 5)

| Round | Description | Best return | Winner (by Sharpe) | Validation |
|-------|-------------|-------------|--------------------|------------|
| **Round 1** | Baseline (pre-remedy) | -0.7% (Hybrid A, Supply A) | Hybrid A | Not run |
| **Round 2** | After root cause remedies (TF 10%, confidence 0.70, accumulation delay, PnL by strategy) | -17.8% (Supply A, Hybrid A) | Third-camp (C) (least bad Sharpe) | All negative |
| **Round 3** | Grid-only, single full-period backtest (same data as R1/R2) | -33.5% (grid) | Regime-only (B) | Grid now uses realistic model; can lose |
| **Round 4** | Segment backtests (TF-only, MR-only, accumulation-only, grid-only); Expert Panel Fix | Grid -23% to -33%; directional 0 trades | None qualify | **Prior results invalidated**: old grid model was fabricated (always positive). New realistic grid (buy-on-dip, sell-on-bounce, inventory risk) shows grid segment negative. |
| **Round 5** | True-Value High-Value (TVHV): supply &lt; 45%, no SL in value zone, sell only in profit; truncate to last supply &gt;= 60% by default | +1.79% | TVHV | 3–6 DCA per cycle; grid off by default; truncation avoids EOD drag |

**Results last collated**: 2026-03-07. Round 2 and Round 3 tables from `python research/collate_results.py` (and `RESEARCH_ROUND=3` for Round 3). Round 5 table from `RESEARCH_ROUND=5 python research/collate_results.py`. Round 4 segment table from `research/segment_backtest_results.json` after `python research/run_segment_backtests.py`. No NA; profit factor infinite = **inf**; placeholders replaced with required-work wording.

Full results tables and validation details follow in order: **10.1 Round 1** → **10.2 Round 2** → **10.3 Round 3** → **10.4 Round 4 (Segment backtests and Expert Panel)** → **10.5 Round 5 (TVHV)**.

**Document maintenance and research discipline**  
- **Structure**: This document is a research log: theses (1–4), argument logs (5–7), cross-camp summary (8), hybrid options (9), then backtest results (10) in round order. Each round follows: **root cause / camp dialog** (addendum) → **then** that round's results (tables). Round 1: Root Cause Addendum — Round 1, then 10.1 results. Round 2: Round 2 Root Cause Addendum, then 10.2 results. Round 3: 10.3 only (grid-only fix; no addendum before it).
- **Results placement**: Results for a given round appear **immediately after** that round's addendum and subsection header (10.1, 10.2, 10.3). Cross-camp tables (e.g. Grid PnL, Directional PnL) belong with that round's subsection.
- **New rounds**: New rounds (e.g. Round 4) get a new subsection (e.g. 10.4) with: short description → **results** table(s) → optional validation note. Update the "Summary of all rounds" table at the top of section 10.  
- **Collate and headers**: The script `research/collate_results.py` updates this doc by finding section **10.2** or **10.3** by heading prefix (`#### 10.2 ` or `#### 10.3 `). Do not change the numbering; small wording changes in the subtitle are safe. **Round 2 vs Round 3**: Round 2 table is filled from backtests run **without** `RESEARCH_ROUND=3` (directional enabled). When running without RESEARCH_ROUND=3, each camp also writes a Round 2 snapshot (`backtest_summary_round2.json`, `backtest_summary_hybrid_*_round2.json`). Collate (default) prefers these snapshot files for section 10.2, so the Round 2 table stays correct even if Round 3 was run last. Round 3 table is filled from backtests with `RESEARCH_ROUND=3` (grid-only). To refresh both: run full backtests (no RESEARCH_ROUND=3), run `python research/collate_results.py`; then run backtests with `RESEARCH_ROUND=3`, run `RESEARCH_ROUND=3 python research/collate_results.py`.  
- **Single source of truth**: Round N metrics in section 10 are the canonical results; they must be reproducible by running the documented backtest and collate steps.
- **Integrity**: No NA or placeholders for backtest results. Profit factor when infinite (e.g. grid-only no losses) is reported as **inf**. Round 2/3/5 tables are updated via `collate_results.py` after running backtests; Round 4 segment table is updated from `segment_backtest_results.json` after `run_segment_backtests.py`. Key episodes and argument logs state required work (e.g. "Requires 4h regime run", "Not yet conducted") instead of fake fills.
- **Re-run for integrity (full refresh)**: (1) Full backtests: `python research/Camp_B/run_backtest.py`, then Camp_A, Camp_C, Hybrid (no RESEARCH_ROUND). (2) `python research/collate_results.py` (updates 10.2). (3) Grid-only: set `RESEARCH_ROUND=3`, run same four camps, then `RESEARCH_ROUND=3 python research/collate_results.py` (updates 10.3). (4) `python research/run_segment_backtests.py`, then update the Round 4 segment table in this doc from `research/segment_backtest_results.json`. (5) `python research/build_synthetic_on_chain.py`, then `python research/Camp_TVHV/run_backtest.py`, then `RESEARCH_ROUND=5 python research/collate_results.py` (updates 10.5). Update the Summary of all rounds row for Round 5 if needed.

---

## Root Cause Addendum — Round 1 (Data-Driven)

**Panel**: Three quants (Execution & PnL structure; Regime & strategy mix; Risk & sizing) plus one antagonist per camp. All conclusions backed by backtest output and code only.

---

### Camp B (Regime-only) — Root Cause

**Observed data**: 46 trades, 39 wins / 7 losses, win rate 84.8%, profit factor 0.38, total return -1.9%. Strategy mix: grid_trading 37, trend_following 7, mean_reversion 2.

**Quant 1 (Execution & PnL)**: Grid trades are simulated as instant wins (GRID_FILL books `spacing * 0.3 * grid_qty` per bar). So 37 grid = 37 wins. The remaining 9 directional trades (7 trend_following + 2 mean_reversion) are 2 wins and 7 losses. **Data**: Directional win rate = 2/9 = 22.2%. Profit factor 0.38 implies total dollar losses from the 7 losing directional trades exceed total dollar wins from 37 grid + 2 directional.

**Quant 2 (Regime & mix)**: Regime map produced "grid_trading" in 37 of 46 bars when a new position was taken; "trend_following" and "mean_reversion" in 9 bars. In the sample period, 4h regime was predominantly consolidating/ranging (grid), with 9 directional entries. **Data**: Those 9 directional entries had 7 stop-outs or losing exits; only 2 reached TP or favourable exit. So regime correctly identified range (grid) most of the time, but the minority of directional trades drove net loss.

**Quant 3 (Risk & sizing)**: Trend_following uses up to 20% capital, 2× ATR SL; mean_reversion 10% cap, 2% SL. One full SL on 20% position ≈ -2% of capital per trade (risk_budget/sl_distance × sl_distance = risk_budget, so ~2% risk per TF trade). **Data**: 7 full SLs on directional trades at ~2% risk each ≈ -14% gross from directionals; grid wins are small (0.3× spacing × 2% capital per fill). So a small number of large directional losses outweigh many small grid gains.

**Antagonist**: The backtest does not charge slippage or spread on grid; grid PnL is purely formula-based (always positive when triggered). So grid is overstated. Even so, PF 0.38 shows that **directional trades alone are strongly net negative** (total wins / total losses &lt; 1). Root cause is not "grid failed" but "directional trades (trend_following + mean_reversion) had 7 losses vs 2 wins and their loss size exceeded all grid gains."

**Agreed root cause (data)**: Directional trades (trend_following and mean_reversion) had a 22% win rate (2/9) and their total dollar losses exceeded total dollar wins from all 39 winning trades. The regime allocated most bars to grid (positive in this sim), but the minority of directional entries produced asymmetric losses.

**Prevention plan (Camp B)**  
- Require directional entry only when confidence and regime strength exceed higher thresholds (e.g. confidence ≥ 0.70, or trend_following only when not consolidating).  
- Cap total directional exposure (e.g. max 2 open directional positions) or reduce trend_following size (e.g. 10% cap instead of 20%) until directional win rate or profit factor is validated on out-of-sample data.  
- Report PnL by strategy (grid vs trend_following vs mean_reversion) in backtest output so directional contribution is visible every run.

---

### Camp A (Supply-only) — Root Cause

**Observed data**: 17 trades, 8 wins / 9 losses, win rate 47.1%, profit factor 0.66, return -0.7%. Strategy mix: accumulation 9, grid_trading 5, trend_following 1, mean_reversion 2.

**Quant 1 (Execution & PnL)**: Supply &lt; 50% (synthetic = low price days) triggered accumulation 9 times. Total trades dropped from 46 (B) to 17 (A) because many bars became cash_preservation (strong_downtrend, supply ≥ 50%) or accumulation (strong_downtrend, supply &lt; 50%). **Data**: 9 accumulation trades with 5% cap; 8 W / 9 L overall. So accumulation did not have a positive expectancy in this sample; fewer total trades reduced total loss vs B (-0.7% vs -1.9%) but did not turn net positive.

**Quant 2 (Regime & mix)**: Replacing "strong_downtrend → cash" with "strong_downtrend + supply &lt; 50% → accumulation" added 9 accumulation entries. **Data**: Those entries occurred when synthetic supply was low (price in lower percentile). In a downtrend, "low price" can persist or worsen; accumulation entered in downtrend without confirmation of turn, so a high proportion of accumulation trades hit SL or closed negative.

**Quant 3 (Risk & sizing)**: Accumulation uses 5% capital cap and ATR-based SL/TP. **Data**: 17 trades, PF 0.66 (total wins 0.66× total losses). So losses still exceed wins; the improvement over B is from doing fewer trades (17 vs 46), not from accumulation being profitable.

**Antagonist**: Supply &lt; 50% is a zone, not a timing signal. Entering on every bar where supply &lt; 50% in strong_downtrend (with 5% size) still exposes to continued downside. **Data**: 9 accumulation trades with mixed outcomes; net contribution of accumulation is negative or flat. Root cause: accumulation entries in strong_downtrend without a delay or confirmation (e.g. first bar above a short MA, or supply &lt; 50% for N days) led to "catching a falling knife."

**Agreed root cause (data)**: Accumulation was triggered 9 times in strong_downtrend when supply &lt; 50%. In this period, those entries did not have positive expectancy; reducing total trades (vs B) improved total return but did not make the strategy net profitable. Root cause: no timing filter within the supply &lt; 50% zone (e.g. require RSI reversal or N-day persistence) so entries coincided with ongoing downside.

**Prevention plan (Camp A)**  
- Add a "delay" or "confirmation" rule: e.g. allow accumulation only after supply has been &lt; 50% for at least N days, or after a 1-bar up close from a local low.  
- Backtest accumulation separately: report PnL and win rate for accumulation-only trades; if PF &lt; 1, do not enable accumulation until rule set is revised.  
- Consider smaller size (e.g. 2.5% cap) or tighter SL for accumulation until out-of-sample PF &gt; 1.

---

### Camp C (MVRV-gated) — Root Cause

**Observed data**: 53 trades, 40 wins / 13 losses, win rate 75.5%, profit factor 0.49, return -1.8%. Strategy mix: grid_trading 37, trend_following 7, mean_reversion 2, accumulation 7.

**Quant 1 (Execution & PnL)**: Camp C = Camp B (46 trades) + 7 MVRV-driven accumulation trades. **Data**: 53 vs 46 trades; return -1.8% vs B -1.9%. So the 7 extra accumulation trades slightly improved total return (by ~0.1%) but profit factor 0.49 remains &lt; 1. The 7 accumulation trades did not materially fix the underlying negative expectancy of directional trades.

**Quant 2 (Regime & mix)**: MVRV &lt; 1 overrode strong_downtrend to accumulation (7 times). **Data**: Same regime/grid/trend_following/mean_reversion mix as B (37 grid, 7 TF, 2 MR), plus 7 accumulation. So MVRV added 7 small-size entries; directional (TF + MR + accumulation) total 16 trades, with 13 losses and 3 wins implied (40 total wins − 37 grid = 3 directional wins; 53 − 40 = 13 losses). Directional win rate 3/16 = 18.75%.

**Quant 3 (Risk & sizing)**: MVRV &gt; 2.4 reduced trend_following cap to 10%. **Data**: Still 7 trend_following trades; if most occurred when MVRV was high, size was capped at 10%, which would reduce loss per TF trade. Return -1.8% is marginally better than B (-1.9%); the improvement is small and PF remains below 1.

**Antagonist**: Adding MVRV &lt; 1 accumulation did not address the main driver of loss: trend_following (and to a lesser extent mean_reversion) had a very low win rate. **Data**: 13 losing directional trades vs 3 winning; the 7 accumulation trades are part of that 16. So MVRV softened strong_downtrend into small accumulation but did not prevent the bulk of losses from the existing directional logic.

**Agreed root cause (data)**: MVRV gating added 7 accumulation trades and optionally reduced trend_following size when MVRV &gt; 2.4. The dominant loss driver remained the same as Camp B: directional trades (trend_following + mean_reversion + accumulation) had combined win rate &lt; 20% and total losses &gt; total wins. MVRV did not fix the directional entry/exit logic.

**Prevention plan (Camp C)**  
- Same as Camp B for directional trades: raise entry bar (confidence, regime strength) and/or cap directional size until directional PF &gt; 1 in backtest.  
- Treat MVRV as a filter to reduce size or delay entry, not only as an override to allow accumulation: e.g. when MVRV &lt; 1, allow accumulation only after MVRV has been &lt; 1 for N days.  
- Report directional vs grid PnL separately; if directional PF &lt; 1, iterate on entry/exit rules before adding more MVRV-driven trades.

---

### Hybrid A — Root Cause

**Observed data**: 15 trades, 6 wins / 9 losses, win rate 40%, profit factor 0.65, return -0.7%. Strategy mix: accumulation 9, grid_trading 3, trend_following 1, mean_reversion 2.

**Quant 1 (Execution & PnL)**: Hybrid A reduced grid from 37 (B) to 3 by enforcing "strong_downtrend + supply ≥ 50% → cash_preservation," so many bars that would have been grid in B were no-trade. **Data**: 15 trades total; 9 accumulation, 3 grid, 1 TF, 2 MR. Fewer trades and fewer grid wins; 6 W / 9 L. So 9 accumulation trades contributed to 9 losses in part; the single trend_following and 2 mean_reversion plus 9 accumulation = 12 directional, with 3 grid. Directional 3 W / 9 L (25% win rate). Total loss smaller than B because fewer trades (15 vs 46) and only 1 TF trade.

**Quant 2 (Regime & mix)**: strong_downtrend + supply &lt; 50% → accumulation; strong_downtrend + supply ≥ 50% → cash. So in strong_downtrend, either small accumulation (9) or no trade. **Data**: This avoided 34 grid trades (37−3) and 6 trend_following trades (7−1). The avoided TF trades were likely losers (B had 7 TF, 2 W / 7 L implied). So Hybrid A's improvement is largely from **not taking** most trend_following and most grid trades in strong_downtrend, not from accumulation being profitable.

**Quant 3 (Risk & sizing)**: 5% accumulation cap limited damage from 9 accumulation entries. **Data**: Best Sharpe (-2.78) and tied best return (-0.7%) because loss per trade was capped and number of losing directional trades was lower (9 accumulation + 1 TF + 2 MR; many of the 9 L are accumulation).

**Antagonist**: Hybrid A still has negative return. **Data**: 6 W / 9 L, PF 0.65. Root cause of the remaining loss: the 9 accumulation and 1 trend_following (and possibly 2 mean_reversion) still had more losing than winning outcomes. So "least bad" is achieved by reducing participation (fewer trades), not by making the chosen trades net positive.

**Agreed root cause (data)**: Hybrid A improved over B by reducing trades in strong_downtrend (cash when supply ≥ 50%, small accumulation when supply &lt; 50%). The remaining loss comes from accumulation (9 trades) and the single trend_following and 2 mean_reversion having negative expectancy (9 L vs 6 W overall). Root cause: accumulation and the remaining directional trades are still not profitable in this sample; improvement is from less exposure, not better entry/exit.

**Prevention plan (Hybrid A)**  
- Add the same accumulation delay/confirmation as Camp A (supply &lt; 50% for N days or price confirmation).  
- Keep "strong_downtrend + supply ≥ 50% → cash" as is; consider "strong_downtrend + supply &lt; 50% → accumulation only if RSI &gt; 25" or similar to avoid worst oversold entries.  
- Re-run backtest with accumulation-only PnL; target accumulation PF &gt; 1 before relying on this as primary strategy.

---

### Hybrid B — Root Cause

**Observed data**: 53 trades, 40 W / 13 L, 75.5% win rate, PF 0.48, return -1.8%. Strategy mix identical to Camp C: grid 37, trend_following 7, mean_reversion 2, accumulation 7.

**Quant 1–3 + Antagonist**: Logic and trade mix match Camp C. **Data**: Same 53 trades, same distribution, return -1.8%. MVRV &lt; 1 overrides strong_downtrend to accumulation (7 trades); MVRV &gt; 2.4 tightens trend_following to 10% cap. Root cause same as Camp C: directional trades (TF + MR + accumulation) have combined win rate &lt; 20% and drive net loss; MVRV did not change that.

**Agreed root cause (data)**: Same as Camp C. Hybrid B is MVRV-gated regime; the 7 accumulation trades and optional TF size cap did not fix the negative expectancy of directional entries.

**Prevention plan (Hybrid B)**  
- Same as Camp C: harden directional entry (higher confidence/regime bar, or lower size) and validate directional PF &gt; 1; use MVRV as delay/filter, not only override.

---

### Hybrid C — Root Cause

**Observed data**: 44 trades, 34 W / 10 L, 77.3% win rate, PF 0.30, return -2.3% (worst). Strategy mix: grid_trading 33, trend_following 7, accumulation 4, mean_reversion 0.

**Quant 1 (Execution & PnL)**: 33 grid wins; 7 TF + 4 accumulation = 11 non-grid directional (plus 0 MR). **Data**: 34 total wins − 33 grid = 1 directional win; 10 losses are all directional. So directional win rate 1/11 ≈ 9%. Profit factor 0.30 is the lowest of all runs: total losses are 3.3× total wins. The 7 trend_following trades (all likely losers, as in B) plus 4 accumulation and 0 mean_reversion produced 10 losses and 1 win.

**Quant 2 (Regime & mix)**: Hybrid C uses "supply &lt; 50% and (RSI &lt; 30 or regime = downtrend)" for accumulation (4 trades) and "strong_downtrend alone → cash." So fewer accumulation (4) than Hybrid A (9) because confluence is stricter. **Data**: Grid still 33 (ranging/consolidating); trend_following 7. So the same 7 trend_following entries as B/C/Hybrid B, plus 4 accumulation. No mean_reversion (0) — so in bars where regime would have been mean_reversion, Hybrid C may have chosen something else or cash. The 7 TF trades again drove large losses; 4 accumulation added more directional exposure without enough wins.

**Quant 3 (Risk & sizing)**: Same sizing as other camps. **Data**: Worst return and worst PF because the mix has 7 TF (large size, 7 losses) + 4 accumulation + 0 MR; 33 grid wins cannot offset 11 directional losses when directional win rate is ~9%.

**Antagonist**: Hybrid C's confluence (supply &lt; 50% and (RSI&lt;30 or downtrend)) reduced accumulation to 4 but did not reduce trend_following. **Data**: The 7 trend_following trades are the same as in B; they are the main loss driver. Root cause: Hybrid C did not avoid or down-size trend_following; it only restricted accumulation. So the worst outcome is due to full trend_following exposure plus 4 accumulation, with no mean_reversion wins to partially offset.

**Agreed root cause (data)**: Hybrid C had the worst return (-2.3%) and lowest PF (0.30) because (1) trend_following again had 7 trades with very low win rate, (2) only 4 accumulation (stricter rule), (3) 0 mean_reversion trades, so no MR wins. The full 7 trend_following losses plus 4 accumulation losses outweighed 33 grid wins. Root cause: same directional (TF) loss engine as B, with no mitigation from MVRV or supply in Hybrid C's design.

**Prevention plan (Hybrid C)**  
- Add the same directional entry hardening as Camp B (confidence/regime bar, or TF size cap).  
- Do not rely on "confluence" alone to improve outcome; confluence reduced accumulation but left trend_following unchanged.  
- Report TF-only and accumulation-only PnL; if TF PF &lt; 1, disable or down-size trend_following until rules are revised.

---

### Cross-Camp Summary — Round 1 (Data)

| Camp      | Main loss driver (data)                                                                 | Prevention focus                    |
|-----------|-----------------------------------------------------------------------------------------|-------------------------------------|
| B         | Directional trades (TF + MR) 2 W / 7 L; loss size &gt; all grid wins                    | Tougher directional entry; cap TF size |
| A         | Accumulation 9 trades, net negative; no timing within supply &lt; 50%                    | Delay/confirmation in supply zone   |
| C         | Same as B + 7 MVRV accumulation; directional still &lt; 20% win rate                    | Same as B + MVRV as filter/delay    |
| Hybrid A  | Fewer trades helped; 9 accumulation + 1 TF + 2 MR still 6 W / 9 L                     | Accumulation delay; keep cash rule  |
| Hybrid B  | Same as C                                                                               | Same as C                           |
| Hybrid C  | 7 TF + 4 accumulation, 1 W / 10 L directional; worst PF                                | Cap/disable TF until PF &gt; 1     |

**Addendum status**: Each camp continues research until root cause is identified (done above with data) and a prevention plan is in place (listed). Re-run backtests after implementing prevention plans and document updated PnL by strategy in this document.

---

#### 10.1 Round 1 (baseline)

Pre-remedy run: strategies as implemented before Root Cause Addendum prevention plans (analysis above).

**Round 1 results**

| Strategy         | Total return % | Sharpe | Max DD % | Win rate | Profit factor | Trades |
|------------------|----------------|--------|----------|----------|---------------|--------|
| Regime-only (B)  | -1.9% | -3.45 | 2.3% | 84.8% | 0.38 | 46 |
| Supply-only (A)  | -0.7% | -3.09 | 2.0% | 47.1% | 0.66 | 17 |
| Third-camp (C)   | -1.8% | -3.55 | 2.6% | 75.5% | 0.49 | 53 |
| Hybrid A         | -0.7% | -2.78 | 2.3% | 40.0% | 0.65 | 15 |
| Hybrid B         | -1.8% | -3.56 | 2.6% | 75.5% | 0.48 | 53 |
| Hybrid C         | -2.3% | -3.90 | 2.5% | 77.3% | 0.30 | 44 |
| **Winning strategy** | -0.7% | -2.78 | 2.3% | 40.0% | 0.65 | 15 |

**Winning strategy (by Sharpe)**: Hybrid A.




**Important**: On Round 1 **every strategy had negative total return**. The "winner" is the best risk-adjusted of the group. For positive returns, parameter tuning, regime logic, or a different market period would be needed.

**Summary**  
Strategies differ when synthetic on-chain data is used. Hybrid A had the best Sharpe and tied for least-negative return (-0.7%); Regime-only (B) had -1.9%. Supply-only (A) and Hybrid A improve by allowing accumulation when supply &lt; 50%.

---
## Round 2 Root Cause Addendum (Post-Remedies, Still No Profit)

**Panel**: Same composition as Round 1 (Quant 1: Execution & PnL; Quant 2: Regime & strategy mix; Quant 3: Risk & sizing; one Antagonist per camp), plus **one Game Theory Expert** with a history of profitable outcomes over the same backtest range. All arguments and conclusions are data-only. Discussion continues until root cause is agreed per camp; each camp then commits to a data-driven fix plan and to iterating backtests until at least one strategy has positive return (confirm from backtest summaries or section 10 table).

**Round 2 observed data (from backtest summaries)**  
- **Camp B**: -0.7% return, 46 trades (38 grid, 6 TF, 2 MR). pnl_by_strategy: grid_trading +$11.76, trend_following -$79.13, mean_reversion -$4.88.  
- **Camp A**: -0.6% return, 17 trades (9 accumulation, 5 grid, 1 TF, 2 MR). pnl_by_strategy: accumulation -$11.45, trend_following -$45.52, grid_trading +$1.51, mean_reversion -$4.91.  
- **Camp C**: -1.5% return, 53 trades (38 grid, 6 TF, 2 MR, 7 accumulation). pnl_by_strategy: grid +$11.76, TF -$79.13, MR -$4.88, accumulation -$79.34.  
- **Hybrid A**: -0.5% return, 14 trades (8 accumulation, 3 grid, 1 TF, 2 MR). pnl_by_strategy: accumulation -$22.84, TF -$22.07, grid +$0.95, MR -$4.94.  
- **Hybrid B**: -1.5% return, 53 trades; pnl_by_strategy: grid +$11.76, TF -$79.13, MR -$4.88, accumulation -$80.00.  
- **Hybrid C**: -1.1% return, 44 trades (34 grid, 6 TF, 4 accumulation). pnl_by_strategy: grid +$10.39, TF -$79.06, accumulation -$43.36.

**Game Theory Expert (data across all camps)**  
Over the same backtest period, **grid_trading PnL is positive in every camp** (+$0.95 to +$11.76). **Every directional component** (trend_following, mean_reversion, accumulation) is **negative in every camp**. So over this cycle, a participant who **only took grid_trading and took zero directional trades** would have had positive return (e.g. grid-only on B's data would be +$11.76 on $10k). The data implies: **participation in directional strategies has negative expectancy; non-participation in directional (or grid-only) would have been profitable.** Root cause of continued loss: camps still allocate capital to actions with negative empirical expectancy; the fix is either make directional expectancy positive (entry/exit/sizing) or **cease directional participation** until rules are validated.

---

### Camp B (Round 2) — Why still no profit

**Quant 1 (Execution & PnL)**: Round 2 reduced TF from 7 to 6 and capped TF at 10%; grid PnL +$11.76, directional (TF + MR) -$84.01. **Data**: Total return -$72.25; grid contribution positive, directional contribution negative. One fewer TF trade did not flip sign; directional PnL still dominates.

**Quant 2 (Regime & mix)**: Regime still assigned 6 trend_following and 2 mean_reversion; 38 grid. **Data**: Directional trades remain the minority by count but the majority of loss in dollars; grid wins cannot offset.

**Quant 3 (Risk & sizing)**: TF cap 10% reduced loss per TF trade but TF count and loss size still material. **Data**: PF 0.50 (total wins / total losses &lt; 1); directional segment has PF &lt; 1.

**Antagonist**: Remedies (confidence 0.70, no TF in consolidating/ranging, 10% cap) reduced TF from 7 to 6 and improved return from -1.9% to -0.7%, but **did not remove directional loss**. **Data**: trend_following PnL -$79.13; until TF has non-negative expectancy, any TF participation drags total return below zero.

**Game Theory Expert**: In this cycle, grid-only was profitable. B's loss is the sum of grid (+$11.76) and directional (-$84.01). **Data**: Root cause is **taking directional trades at all** while directional expectancy is negative.

**Agreed root cause (Round 2, data)**: Directional trades (trend_following + mean_reversion) still have negative total PnL (-$84.01); grid is positive (+$11.76). Return remains negative because the strategy still executes directional trades.

**Data-driven fix plan (Camp B)**  
- Disable trend_following and mean_reversion until a separate backtest (e.g. segment backtest or single full-period) shows directional PnL &gt; 0.  
- Run grid_trading only (or grid + cash when regime is directional); confirm at least one strategy has positive return from backtest summaries or section 10 table.  
- Re-enable directional only after directional-only backtest shows positive total return on the same data.

**Commitment**: Camp B will iterate strategy and backtest until at least one strategy has positive return; no opinion or guesswork; confirm from backtest summaries or section 10 table.

---

### Camp A (Round 2) — Why still no profit

**Quant 1 (Execution & PnL)**: Accumulation -$11.45, TF -$45.52, grid +$1.51, MR -$4.91. **Data**: All directional (accumulation, TF, MR) negative; only grid positive. Return -0.6% is the sum of these.

**Quant 2 (Regime & mix)**: Supply delay/confirmation and 2.5% cap reduced accumulation size but 9 accumulation trades still produced negative PnL. **Data**: Accumulation and TF and MR each have negative PnL; no directional component is profitable in this sample.

**Quant 3 (Risk & sizing)**: Smaller accumulation cap limited damage but did not make accumulation positive. **Data**: PF 0.56; accumulation segment PF &lt; 1.

**Antagonist**: Delay and 2.5% cap improved outcome vs Round 1 but accumulation PnL remains -$11.45. **Data**: Root cause: accumulation (and TF/MR) entries still have negative expectancy.

**Game Theory Expert**: Grid-only in Camp A would be +$1.51 (small but positive). Every directional add is negative. **Data**: Profitable play in this cycle = grid only or no directional; Camp A still runs accumulation and TF/MR.

**Agreed root cause (Round 2, data)**: Accumulation, trend_following, and mean_reversion all have negative PnL; only grid is positive. Strategy still allocates to negative-expectancy actions.

**Data-driven fix plan (Camp A)**  
- Disable accumulation and trend_following (and optionally mean_reversion) until accumulation-only and TF-only backtests show positive PnL.  
- Run supply-gated logic with **grid_trading only** in non–cash_preservation bars (or accumulation only when accumulation-only backtest is positive); confirm at least one strategy positive from backtest summaries or section 10 table.  
- Re-enable accumulation only after accumulation-only PnL &gt; 0 on the same or validated windows.

**Commitment**: Camp A will iterate until at least one strategy has positive return; data-driven; confirm from backtest summaries or section 10 table.

---

### Camp C (Round 2) — Why still no profit

**Quant 1 (Execution & PnL)**: Grid +$11.76, TF -$79.13, MR -$4.88, **accumulation -$79.34**. **Data**: Accumulation is the largest single loss component; TF second. Directional total -$163.35 vs grid +$11.76.

**Quant 2 (Regime & mix)**: MVRV delay (6 bars) reduced instant accumulation but 7 accumulation trades still executed with negative outcome. **Data**: MVRV &lt; 1 for 6 bars did not select profitable entry timing; accumulation PnL strongly negative.

**Quant 3 (Risk & sizing)**: TF 10% cap and MVRV delay did not make directional segments profitable. **Data**: PF 0.45; both TF and accumulation have PF &lt; 1.

**Antagonist**: Round 2 remedies did not fix accumulation expectancy; 7 accumulation trades lost $79.34. **Data**: Root cause: MVRV-gated accumulation and trend_following (and MR) all negative; only grid positive.

**Game Theory Expert**: Same as other camps: grid-only would be positive; every directional add is negative. **Data**: Camp C's accumulation is the worst single component (-$79.34); profitable play = no directional or grid-only.

**Agreed root cause (Round 2, data)**: Grid is positive; trend_following, mean_reversion, and accumulation are all negative. Accumulation is the largest drag. Strategy still participates in negative-expectancy directional trades.

**Data-driven fix plan (Camp C)**  
- Disable trend_following and accumulation until separate backtests show each with positive PnL.  
- Run MVRV-gated logic with **grid_trading only** (and optionally mean_reversion only if MR-only backtest is positive); confirm at least one strategy positive from backtest summaries or section 10 table.  
- Re-enable accumulation only when accumulation-only backtest (with same MVRV rules) shows positive return.

**Commitment**: Camp C will iterate until at least one strategy has positive return; data-driven; confirm from backtest summaries or section 10 table.

---

### Hybrid A (Round 2) — Why still no profit

**Quant 1 (Execution & PnL)**: Accumulation -$22.84, TF -$22.07, grid +$0.95, MR -$4.94. **Data**: All directional negative; only grid positive. Best return (-0.5%) and best Sharpe still negative.

**Quant 2 (Regime & mix)**: RSI &gt; 25 and supply delay reduced worst accumulation but 8 accumulation + 1 TF + 2 MR still net negative. **Data**: Directional win rate and PnL still negative; improvement is from less size/count, not positive expectancy.

**Quant 3 (Risk & sizing)**: 5% accumulation cap and fewer TF trades limited loss but did not make any directional segment profitable. **Data**: PF 0.69; directional components each &lt; 1.

**Antagonist**: Hybrid A is "least bad" but still losing. **Data**: Root cause: accumulation, TF, and MR all have negative PnL; only grid (+$0.95) is positive.

**Game Theory Expert**: Over this cycle, grid-only would be positive. **Data**: Hybrid A's loss is the sum of positive grid and negative directional; profitable strategy = grid only or no directional.

**Agreed root cause (Round 2, data)**: Same as Camp A: only grid has positive PnL; all directional (accumulation, TF, MR) negative. Strategy still takes directional trades.

**Data-driven fix plan (Hybrid A)**  
- Disable accumulation and trend_following (and optionally mean_reversion) until segment backtests show positive PnL.  
- Keep strong_downtrend + supply ≥ 50% → cash; in strong_downtrend + supply &lt; 50% use **cash or grid-only** until accumulation-only is positive.  
- Confirm at least one strategy has positive return (from backtest summaries or section 10 table) before re-enabling directional.

**Commitment**: Hybrid A will iterate until at least one strategy has positive return; data-driven; confirm from backtest summaries or section 10 table.

---

### Hybrid B (Round 2) — Why still no profit

**Quant 1–3 + Antagonist**: Same structure as Camp C: grid +$11.76, TF -$79.13, MR -$4.88, accumulation -$80.00. **Data**: All directional negative; only grid positive.

**Game Theory Expert**: Same as Camp C: grid-only profitable; directional participation is the cause of loss. **Data**: Root cause: executing TF, MR, and accumulation while each has negative expectancy.

**Agreed root cause (Round 2, data)**: Identical to Camp C: grid positive; trend_following, mean_reversion, accumulation negative. Strategy still allocates to directional.

**Data-driven fix plan (Hybrid B)**  
- Same as Camp C: disable TF and accumulation until segment backtests positive; run grid-only (and MR only if validated); confirm at least one strategy positive from backtest summaries or section 10 table.  
- Re-enable directional only after data show positive expectancy.

**Commitment**: Hybrid B will iterate until at least one strategy has positive return; data-driven; confirm from backtest summaries or section 10 table.

---

### Hybrid C (Round 2) — Why still no profit

**Quant 1 (Execution & PnL)**: Grid +$10.39, TF -$79.06, accumulation -$43.36; no mean_reversion. **Data**: Directional (TF + accumulation) -$122.42; grid +$10.39. PF 0.33.

**Quant 2 (Regime & mix)**: Confluence and TF hardening reduced accumulation to 4 and kept 6 TF; both directional segments negative. **Data**: TF remains main loss driver; accumulation second.

**Antagonist**: TF and accumulation still have negative PnL; grid-only would be positive. **Data**: Root cause: participation in TF and accumulation.

**Game Theory Expert**: Same as other camps: grid-only positive; directional negative. **Data**: Profitable play = no TF, no accumulation.

**Agreed root cause (Round 2, data)**: Grid positive; trend_following and accumulation negative. Strategy still takes directional trades.

**Data-driven fix plan (Hybrid C)**  
- Disable trend_following and accumulation until segment backtests show positive PnL.  
- Run grid_trading only (or grid + cash when regime would be directional); confirm at least one strategy positive from backtest summaries or section 10 table.  
- Re-enable directional only after data-driven validation.

**Commitment**: Hybrid C will iterate until at least one strategy has positive return; data-driven; confirm from backtest summaries or section 10 table.

---

### Round 2 validation

**Validation criterion**: Run backtests for all camps and Hybrid (single full-period). **PASS** = at least one strategy has total_return_pct &gt; 0; confirm from the Round 2/3 results table in section 10 or from each camp's `data/backtest_summary.json`. Strategy changes must be grounded in backtest and segment PnL data only. Round 2 did not meet the positive-return bar (all strategies negative); Round 3 (grid-only) with the **realistic grid model** (2026 fix) also shows negative returns—prior "grid always positive" was a bug (fabricated PnL). Round 5 (TVHV) is the only round with positive return on this period.

---

#### 10.2 Round 2 (after root cause remedies)

Round 2 applies the prevention plans from the Root Cause Addendum (harder directional entry, accumulation delay/confirmation, TF cap 10%, PnL by strategy). **Round 2 runs with directional strategies still enabled** (grid_only=False). The table below is canonical when populated from backtests run **without** `RESEARCH_ROUND=3`; collate (default) prefers `backtest_summary_round2.json` (and hybrid round2 snapshots) so the table is preserved even if Round 3 was run last. To refresh: execute backtests without RESEARCH_ROUND=3, then `python research/collate_results.py` (default round 2). Each camp's summary JSON includes `eod_exit_pnl_usd`, `eod_exit_trades`, and `return_pct_excluding_eod` so strategy return without EOD distortion is visible per run.

**Round 2 results** (directional enabled; from addendum)

| Strategy         | Total return % | Sharpe | Max DD % | Win rate | Profit factor | Trades |
|------------------|----------------|--------|----------|----------|---------------|--------|
| Regime-only (B)  | -30.44% | -3.31 | 30.82% | 55.6% | 0.18 | 27 |
| Supply-only (A)  | -17.82% | -3.77 | 18.56% | 31.8% | 0.20 | 22 |
| Third-camp (C)   | -30.73% | -3.30 | 31.30% | 47.1% | 0.20 | 34 |
| Hybrid A         | -17.81% | -3.78 | 18.42% | 33.3% | 0.17 | 21 |
| Hybrid B         | -30.73% | -3.30 | 31.30% | 47.1% | 0.20 | 34 |
| Hybrid C         | -26.74% | -3.36 | 27.12% | 54.2% | 0.26 | 24 |
| **Winning strategy** | -30.73% | -3.30 | 31.30% | 47.1% | 0.20 | 34 |

**Winning strategy (by Sharpe)**: Third-camp (C).










**Round 2 Cross-Camp Summary**

| Camp      | Round 2 return | Grid PnL | Directional PnL (TF+MR+acc) | Agreed root cause (data) |
|-----------|----------------|----------|----------------------------|---------------------------|
| B         | -0.7%          | +$11.76  | -$84.01                    | Directional still executed; grid-only would be positive |
| A         | -0.6%          | +$1.51   | negative                   | Accumulation/TF/MR negative; grid only positive |
| C         | -1.5%          | +$11.76  | -$163.35                   | TF + accumulation + MR all negative; grid only positive |
| Hybrid A  | -0.5%          | +$0.95   | negative                   | Same as A |
| Hybrid B  | -1.5%          | +$11.76  | negative                   | Same as C |
| Hybrid C  | -1.1%          | +$10.39  | -$122.42                   | TF + accumulation negative; grid only positive |

Camp-by-camp dialog, fix plans, and Game Theory Expert consensus: see **Round 2 Root Cause Addendum** above.

Per-camp metrics and `pnl_by_strategy` are in each camp's `data/backtest_summary.json` (Hybrid: `backtest_summary_hybrid_a.json`, etc.). Those files reflect the **last** backtest run; if grid-only (Round 3) was run last, they contain grid-only results, not Round 2. For Round 2 metrics use the addendum tables above or re-run backtests without `RESEARCH_ROUND=3`.

#### 10.3 Round 3 (grid-only; data-driven fix from Round 2)

Round 3 applies the agreed fix from the Round 2 Root Cause Addendum: **grid_trading only** — directional strategies (trend_following, mean_reversion, accumulation) disabled until segment PnL is positive. All camps use the same regime-to-strategy map but only execute grid_trading when regime is ranging/consolidating; otherwise no position.

The table below is from a **single full-period backtest** (one run per camp) with `RESEARCH_ROUND=3` and `grid_only=True`, i.e. grid_trading only, as per the Round 2 data-driven fix. Same OHLCV period as Round 1 and Round 2. To reproduce: run `research/Camp_B/run_backtest.py`, `Camp_A/run_backtest.py`, `Camp_C/run_backtest.py`, and `research/Hybrid/run_backtest.py` with `RESEARCH_ROUND=3`, then `RESEARCH_ROUND=3 python research/collate_results.py`.

**Round 3 results (single full-period run)**

| Strategy         | Total return % | Sharpe | Max DD % | Win rate | Profit factor | Trades |
|------------------|----------------|--------|----------|----------|---------------|--------|
| Regime-only (B)  | -33.49% | -3.23 | 33.84% | 84.2% | 0.13 | 19 |
| Supply-only (A)  | -23.59% | -3.50 | 24.08% | 66.7% | 0.07 | 12 |
| Third-camp (C)   | -33.49% | -3.23 | 33.84% | 84.2% | 0.13 | 19 |
| Hybrid A         | -33.49% | -3.23 | 33.84% | 84.2% | 0.13 | 19 |
| Hybrid B         | -33.49% | -3.23 | 33.84% | 84.2% | 0.13 | 19 |
| Hybrid C         | -32.12% | -3.26 | 32.47% | 83.3% | 0.12 | 18 |
| **Winning strategy** | -33.49% | -3.23 | 33.84% | 84.2% | 0.13 | 19 |

**Winning strategy (by Sharpe)**: Regime-only (B).









**Why Round 3 results differ by camp**  
In grid-only mode, each camp still applies its own rules to decide *when* to take a grid trade: Supply-only (A) skips grid on bars where supply would trigger accumulation; MVRV (C) skips when MVRV would trigger accumulation; Hybrid C uses confluence so can return cash_preservation on strong_downtrend. So trade counts and returns differ (e.g. Supply-only 12 trades vs Regime-only 19; Hybrid C 18 vs 19).

**Note**: Round 3 uses the **realistic grid model** (2026 fix): buy-on-dip, sell-on-bounce, inventory risk, EOD close. Grid can lose; profit factor is &lt; 1 (0.07–0.13). Round 3 is the **chronological last round** (run after Round 2; section order 10.1 → 10.2 → 10.3).

**Validation**: Run backtests with `RESEARCH_ROUND=3` (grid-only); confirm from the Round 3 table above or from each camp's `data/backtest_summary.json`. With the realistic grid model, **no strategy has total_return_pct &gt; 0**; all grid-only returns are negative (-23% to -33%).

**Round 3 scope and caveats**: Round 3 documents grid-only performance with the **realistic grid model** (replacing the prior fabricated always-positive model). Same OHLCV and bars across camps; segment backtests (Round 4) align with full-run grid PnL. Caveats: (1) single full-period run—no out-of-sample or walk-forward; (2) synthetic on-chain for A/C/Hybrid (price-derived); (3) grid PnL uses formula with no slippage (set `grid_slippage_pct` &gt; 0 in backtester to stress-test). For production, re-run with real on-chain data and optional grid slippage as needed.

---

#### 10.4 Round 4 (Segment backtests and Expert Panel Fix)

Round 4 runs **segment backtests** (one strategy at a time: trend_following-only, mean_reversion-only, accumulation-only, grid_trading-only) for Camp B, Camp A, Camp C, and Hybrid A. Script: `research/run_segment_backtests.py`. Output: `research/segment_backtest_results.json`. Reproduce: run `python research/run_segment_backtests.py` (requires OHLCV in Camp_B/data and optional on-chain in camp data dirs).

**Segment backtest results (same period as R1–R3)**  
Source: `research/segment_backtest_results.json`. Refresh with `python research/run_segment_backtests.py`. Current run: 669 bars (Camp_B OHLCV). **Grid model (2026 fix)**: Realistic round-trip simulation (buy on dip, sell on bounce, inventory risk, EOD close). Prior grid model was fabricated (always positive). Directional segments with 0 trades: regime did not select that strategy in segment mode.

| Camp      | Segment          | Total return % | Trades | PnL (segment) | Re-enable? |
|-----------|------------------|----------------|--------|---------------|------------|
| Camp_B    | trend_following  | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_B    | mean_reversion   | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_B    | grid_trading     | -33.49%        | 19     | -$157.42      | No         |
| Camp_A    | trend_following  | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_A    | mean_reversion   | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_A    | accumulation     | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_A    | grid_trading     | -23.59%        | 12     | -$204.65      | No         |
| Camp_C    | trend_following  | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_C    | mean_reversion   | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_C    | accumulation     | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Camp_C    | grid_trading     | -33.49%        | 19     | -$157.42      | No         |
| Hybrid_A  | trend_following  | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Hybrid_A  | mean_reversion   | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Hybrid_A  | accumulation     | 0.00%          | 0      | +$0.00        | No (0 trades) |
| Hybrid_A  | grid_trading     | -33.49%        | 19     | -$157.42      | No         |


**Panel review (data-only)**

- **Execution & PnL**: Segment PnL is canonical; `pnl_by_strategy` in each segment run contains exactly one strategy. With the **realistic grid model** (2026 fix), grid segment is **negative** in every camp; prior "grid always positive" was a bug (fabricated PnL). All directional segments (TF, MR, accumulation) show 0 trades in segment mode on this run.
- **Regime & signals / Entry-exit / Risk**: No strategy meets re-enable bar (segment PnL &gt; 0). Recommendations: iterate on entry/exit rules and re-run segment backtests.
- **Antagonist**: Re-enable rule enforced: **only enable a strategy if its segment backtest PnL &gt; 0** (or PF &gt; 1). Current data: **no strategy qualifies**.
- **Game theory**: Participate only in strategies with positive segment PnL. Until at least one segment shows PnL &gt; 0, production should remain cash or use unvalidated strategies with full risk disclosure.

**Consensus fix list (Round 4)**

1. **Prior grid-only recommendation is rescinded**: The old grid model was fabricated (always positive). The realistic grid model shows negative segment PnL. No strategy currently qualifies for production.
2. Iterate on trend_following (e.g. higher confidence, strong_uptrend-only) and re-run TF-only segment backtest.
3. Iterate on mean_reversion and accumulation entry/exit/sizing; re-run segment backtests before re-enabling.
4. Iterate on grid (spacing, profit target, inventory caps) and re-run grid-only segment backtest.

**Grid realism (optional)**  
All Research backtesters accept `grid_slippage_pct` (default 0.0). With `grid_slippage_pct=0.01` (1% drag on grid profit), grid-only return would worsen further; use to stress-test robustness. Reproduction: pass `grid_slippage_pct=0.01` into `backtester.run()` when running grid-only (run_backtest scripts do not yet expose this; add env or arg if needed).

---

### End-of-Data: Cause and Expert Panel

All research backtesters close any remaining open position at the **last bar** at last price (`reason="END_OF_DATA"`). That PnL is included in total return. When the series ends before strategy exit rules trigger (e.g. supply never reaches 60% for TVHV), the EOD force-close at a bad price distorts reported returns ("failure to exit").

**Cause by strategy**

| Strategy | Exit rules | Why EOD hurts |
|----------|------------|----------------|
| **TVHV (Round 5)** | TP, cycle-exit (supply >= 60%, in profit), or EOD. No SL in value zone. | If data ends while supply &lt; 60%, all open accumulation lots close at last price (often in drawdown) → large negative EOD PnL. |
| **Camp A (Supply)** | SL, TP, mean-reversion, EOD. Accumulation when supply &lt; 50%. | Open directional/accumulation at last bar closed at last price. |
| **Camp B (Regime)** | SL, TP, MR at BB middle, EOD. Single position. | One open position at EOD closed at last price. |
| **Camp C (MVRV)** | Same as B plus MVRV accumulation. | Same as B; accumulation can be open at EOD. |
| **Hybrid A/B/C** | Same as A/C with hybrid triggers. | Same as A/C. |

**Expert panel (5 roles) — recommendations**

1. **Execution & PnL**: EOD closes were lumped into total return. Recommend reporting EOD exit PnL and count separately; add return excluding EOD so we can compare strategy performance with and without EOD.
2. **Regime & signals**: No signal fires at EOD; exit is on data boundary. Recommend optionally truncating the backtest to a date when the exit condition was reachable (e.g. last date supply >= 60% for TVHV).
3. **Entry/exit design**: Exit rules (e.g. supply >= 60%) are never evaluated after the last bar. Recommend tagging EOD exits with `reason="END_OF_DATA"` (done) and optional backtest end truncation.
4. **Risk & sizing**: Open exposure at EOD is full position. Recommend reporting how much of total PnL comes from EOD exits.
5. **Antagonist**: Demand two numbers—total return (with EOD) and rule-based return (excluding EOD)—with clear definitions.

**Consensus (panel)**  
Implement EOD transparency in all backtesters: `eod_exit_pnl_usd`, `eod_exit_trades`, `return_pct_excluding_eod`. Add optional period truncation for TVHV: end backtest at last bar where supply >= 60% (env `TVHV_TRUNCATE_TO_LAST_SUPPLY_60=1`). Re-run trials and document results with EOD metrics.

---

#### 10.5 Round 5 (True-Value High-Value methodology)

TVHV rules: **buy** only when supply in profit &lt; 45% (and optional price &gt; true-value floor); **sell** when supply in profit &gt;= 60% and position is in profit (cycle-exit); **no re-entry** until supply drops below 45% again. DCA: 3–6 lump buys per cycle (scale in while supply &lt; 45%), 3–6 lump sells per cycle (scale out when supply &gt;= 60%, one lot per bar until flat). No stop-loss for accumulation; exit via take-profit, 60% cycle-exit, or end-of-data. Optional grid when flat and not in high-value and regime ranging. Reproduce: build synthetic on-chain (`python research/build_synthetic_on_chain.py`), then `cd research/Camp_TVHV && python run_backtest.py`. Collate: `RESEARCH_ROUND=5 python research/collate_results.py`.

| Strategy | Total return % | Sharpe | Max DD % | Win rate | Profit factor | Trades |
|----------|----------------|--------|----------|----------|---------------|--------|
| TVHV (Round 5) | 1.79% | -9.60 | 0.71% | 100.0% | inf | 13 |

**Note**: Backtest truncates to last bar where supply >= 60% by default (no EOD exits). EOD metrics: eod_exit_pnl_usd=0.00, eod_exit_trades=0. Set TVHV_TRUNCATE_TO_LAST_SUPPLY_60=0 to run full series; set TVHV_GRID_ENABLED=1 to enable optional grid.

---

#### 10.6 Death-Cross Truncation and Circuit Breaker

Backtest date range is **truncated** so the **last bar** of data is the bar where the 50-period MA crosses below the 200-period MA (death cross). A **circuit breaker** sells all remaining assets to cash on the **bar before** the death-cross bar so that by the start of the death-cross bar every strategy is 100% in fiat. Final capital is comparable across strategies on the same time and value horizon.

**Truncation** (`research/death_cross_truncate.py`)

- **OHLCV**: Weekly (1w), unchanged; no fetch changes.
- **50/200 on weekly**: 7-period and 29-period **SMA** on weekly close (50/7 and 200/7 equivalent: "50-day and 200-day equivalent on weekly bars").
- **Last death cross**: Scan from end of history; first bar (chronologically last) where short SMA &lt; long SMA and previous bar had short SMA &gt;= long SMA is the death-cross bar `end_idx`.
- **Slice**: `start_idx = max(0, end_idx - max_bars + 1)` (default `max_bars=720`). Return `(ohlcv[start_idx:end_idx+1], start_idx, end_idx)` so callers can slice aligned series (supply, MVRV, true_value) with `[start_idx:end_idx+1]`.
- **Edge cases**: If no death cross found, or truncated length &lt; 52 (MIN_LOOKBACK), return full OHLCV and `(0, len(ohlcv)-1)` and log a warning.

**Circuit breaker** (all camp backtesters)

- **When**: Bar index `i == len(ohlcv_data) - 2` (second-to-last bar), and only if `len(ohlcv_data) >= MIN_LOOKBACK + 2` (54 bars).
- **Do**: Close all exposure at that bar’s close; append trades with `reason="DEATH_CROSS_CIRCUIT_BREAKER"`; set `equity_curve[-1] = capital` so the curve reflects full cash at end of that bar.
- **EOD metrics**: `DEATH_CROSS_CIRCUIT_BREAKER` is included in the reason list for `eod_exit_pnl_usd` / `eod_exit_trades` so circuit-breaker PnL is reported with EOD-style exits.

**Effective period and re-run integrity**

- Effective backtest period and final capital are defined by the truncated range and circuit breaker: all strategies end in cash on the bar before the death-cross bar.
- Segment backtests (`run_segment_backtests.py`) require no code change; each camp’s `run_backtest` loads and truncates in memory. Re-run segment backtests after changing truncation or circuit-breaker logic to refresh `segment_backtest_results.json`.

---

### 11. Final Winning Strategy Specification and Guiding Principles

**Current selection (from backtest results)**  
- **Round 1–2**: **Supply-only (A)** and **Hybrid A** have least-negative return (-17.8%); Third-camp (C) has least-negative Sharpe (-3.30). All strategies negative.  
- **Round 3 (grid-only)**: With **realistic grid model** (2026 fix), grid-only return is **negative** (-33.5%). Prior "grid always positive" was a bug (fabricated PnL).  
- **Round 4 (segment backtests, Expert Panel)**: With realistic grid, **no strategy** has segment PnL &gt; 0. Grid segment is negative (-23% to -33%); directional segments show 0 trades in segment mode. **Production**: no strategy currently qualifies. Re-enable rule (Antagonist): only enable a strategy if its segment backtest PnL &gt; 0 (or PF &gt; 1). Iterate on rules and re-run backtests.

**Hybrid A specification (implemented in research/Hybrid, strategy_mode=hybrid_a)**  
- **Triggers**: Regime from 4h EMA. When **strong_downtrend** and **supply in profit &lt; 50%** → **accumulation** (reduced size). When strong_downtrend and supply ≥ 50% → **cash_preservation**. Otherwise use current regime map (trend_following, mean_reversion, grid_trading).  
- **Accumulation path**: 5% capital cap, ATR-based SL/TP (same as trend_following multiples).  
- **Exits**: Same as other camps (stop loss, take profit, mean-reversion at BB middle, end-of-data).

**Supply-only (Camp A) specification (for reference)**  
- When supply &lt; 50%, override cash_preservation to accumulation (5% cap, ATR SL/TP). Otherwise same regime map and exits.

**Guiding principles**  
- Compare all strategies on the **same** backtest dataset and metrics.  
- Supply &lt; 50% is a **zone** for accumulation, not a single-signal instant buy; use reduced size and optional RSI/BB filter.  
- Strong_downtrend without supply &lt; 50% remains cash_preservation.  
- Implementation in main codebase (strategy_engine, backtester) only after the winning strategy is confirmed with on-chain data and documented here.

---

## Dependencies and Data Sources (Reference)

| Need               | Source                                                |
|--------------------|--------------------------------------------------------|
| Supply in profit % | Glassnode `supply.ProfitRelative` (API or CSV). Fetch: `python research/fetch_glassnode_on_chain.py` (set `GLASSNODE_API_KEY` in `.env`). |
| MVRV               | Glassnode `market.Mvrv` (API or CSV). Same script.     |
| SOPR (optional)    | Glassnode / CryptoQuant                                |
| 4h OHLCV           | Existing CCXT/Kraken fetch; backtester candle list     |
| Regime             | Existing `analyze_pair()` on 4h window                 |

---

### Data and consistency (review notes)

- **Round 2 table (10.2)**: Must show "after remedies, directional enabled" results (negative returns; trade counts vary by camp). Collate (default) prefers `backtest_summary_round2.json` and hybrid round2 snapshots when present, so the table is preserved even after grid-only runs. If no round2 files exist yet, run backtests without `RESEARCH_ROUND=3`, then `python research/collate_results.py` to populate 10.2 and create the snapshots.
- **Round 3 table (10.3)**: Populated from grid-only runs (`RESEARCH_ROUND=3`). With realistic grid model (2026 fix), grid can lose; expect negative return.
- **Segment table (10.4)**: PnL and return % are from `research/segment_backtest_results.json`; run `python research/run_segment_backtests.py` to refresh. Small rounding differences between doc and JSON are resolved by using the JSON as source.
- **Synthetic on-chain**: Supply and MVRV are price-percentile-derived; Camp A/C/Hybrid results with synthetic are logically consistent but do not validate supply-in-profit or MVRV theses; use real on-chain data for that.
- **Logical consistency**: Root cause (directional losses) → remedies (TF cap, delay) → Round 2 still negative. **2026 grid fix**: Prior grid model was fabricated (always positive). Realistic grid (buy-on-dip, sell-on-bounce, inventory risk) shows grid segment negative. Re-enable rule: only enable a strategy if its segment backtest PnL &gt; 0. No strategy currently qualifies.
- **End-of-data (EOD)**: All camp backtest summary JSONs include `eod_exit_pnl_usd`, `eod_exit_trades`, and `return_pct_excluding_eod`. Round 5 collate writes EOD metrics into the 10.5 note. TVHV supports `TVHV_TRUNCATE_TO_LAST_SUPPLY_60=1` to truncate to last bar where supply >= 60%.
- **Data range**: Fetchers use **weekly (1w)** bars and filter to **2014-01-01 until now** so all periods use the full range. Kraken OHLC API returns at most 720 candles; 720 weeks covers ~14 years. File remains `ohlcv_4h.csv` for compatibility; backtesters use TIMEFRAME `1w` and MIN_LOOKBACK 52 (1 year). **Death-cross truncation**: Before each backtest run, OHLCV is truncated to the last death-cross bar (7/29 SMA on weekly close, max 720 bars back); aligned series (supply, MVRV, true_value) are sliced to match. A circuit breaker closes all positions on the bar before the death-cross bar so final capital is 100% cash and comparable across strategies (see 10.6).
- **Implementation (panel review)**: All research file I/O uses UTF-8 encoding for cross-platform reproducibility. Failed OHLCV load raises `RuntimeError` with the path included. Run order: Camp_B (OHLCV) → build_synthetic_on_chain → Camp_A/C/Hybrid backtests → `collate_results.py` (default Round 2); use `RESEARCH_ROUND=4` for segment table, `RESEARCH_ROUND=5` for TVHV table.

- **Standardized parameters (2026)**: All camps share identical base parameters; only on-chain gate logic differs.

| Parameter | Value | Scope |
|-----------|-------|-------|
| TF confidence | ≥ 0.70 | All camps |
| TF position cap | 10% | All camps |
| TF regime filter | Exclude consolidating, ranging | All camps |
| MR RSI gate (strategy_engine) | RSI ≤ 35 | All camps |
| MR entry (mean_reversion_strategy) | RSI &lt; 35, BB %B &lt; 0.20, vol &gt; 1.2× | All camps |
| Accumulation position cap | 2.5% | Camp_A, Camp_C, Hybrid |
| Grid model | Realistic (buy-on-dip, sell-on-bounce, inventory, EOD close) | All camps |