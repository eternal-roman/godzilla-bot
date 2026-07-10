import { useState, useEffect, useRef } from 'react';
import { apiFetch } from '../../hooks/useApi';
import type { BacktestResult, BacktestMetrics } from '../../types/api';
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';

function MetricsTable({ label, m }: { label: string; m: BacktestMetrics }) {
  return (
    <div>
      <h4 style={{ color: 'var(--text-secondary)', marginBottom: 8 }}>{label}</h4>
      <table className="backtest-metrics-table">
        <tbody>
          <tr><td>Capital</td><td>${m.initial_capital.toLocaleString()} &rarr; ${m.final_capital.toLocaleString()}</td></tr>
          <tr><td>Return</td><td style={{ color: m.total_return_pct >= 0 ? 'var(--text-primary)' : 'var(--loss)' }}>{m.total_return_pct >= 0 ? '+' : ''}{m.total_return_pct.toFixed(1)}%</td></tr>
          <tr><td>Trades</td><td>{m.total_trades} (W: {m.win_count} / L: {m.loss_count})</td></tr>
          <tr><td>Win Rate</td><td>{(m.win_rate * 100).toFixed(1)}%</td></tr>
          <tr><td>Profit Factor</td><td>{!isFinite(m.profit_factor) || m.profit_factor >= 999 ? 'Inf' : m.profit_factor.toFixed(2)}</td></tr>
          <tr><td>Sharpe Ratio</td><td>{m.sharpe_ratio.toFixed(2)}</td></tr>
          <tr><td>Max Drawdown</td><td style={{ color: 'var(--loss)' }}>{(m.max_drawdown_pct * 100).toFixed(1)}%</td></tr>
        </tbody>
      </table>
    </div>
  );
}

const PARAM_LABELS: Record<string, string> = {
  risk_per_trade_pct: 'Risk Per Trade',
  stop_loss_atr_mult: 'Stop Loss (ATR x)',
  take_profit_mult: 'Take Profit (x SL)',
};

/** Matches Backtester.MIN_LOOKBACK (EMA200 warm-up). */
const MIN_BARS = 210;

export function BacktestPage() {
  const [pair, setPair] = useState('BTC/USD');
  const [bars, setBars] = useState(720);
  const [capital, setCapital] = useState(600);
  const [optimize, setOptimize] = useState(false);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Use setTimeout (not setInterval) so polls chain sequentially -- this
  // prevents overlapping in-flight requests when a poll takes longer
  // than the interval and eliminates out-of-order resolution.
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancelledRef = useRef<boolean>(false);

  // Cleanup polling on unmount
  useEffect(() => {
    return () => {
      cancelledRef.current = true;
      if (pollRef.current) clearTimeout(pollRef.current);
    };
  }, []);

  const runBacktest = async () => {
    if (pollRef.current) clearTimeout(pollRef.current);
    cancelledRef.current = false;
    setRunning(true);
    setError(null);
    setResult(null);
    if (!Number.isFinite(bars) || bars < MIN_BARS) {
      setError(`Bars must be at least ${MIN_BARS} (indicator warm-up).`);
      setRunning(false);
      return;
    }
    try {
      const res = await apiFetch<BacktestResult>('/backtest', {
        method: 'POST',
        body: JSON.stringify({ pair, bars, capital, optimize }),
      });

      const pollOnce = async () => {
        if (cancelledRef.current) return;
        try {
          const status = await apiFetch<BacktestResult>(`/backtest/${res.job_id}`);
          if (cancelledRef.current) return;
          if (status.status === 'completed' || status.status === 'failed') {
            setResult(status.status === 'completed' ? status : null);
            setRunning(false);
            if (status.error) setError(status.error);
            else if (status.status === 'failed') setError('Backtest failed');
            return;
          }
        } catch {
          // Network blip -- keep polling
        }
        pollRef.current = setTimeout(pollOnce, 2000);
      };
      pollRef.current = setTimeout(pollOnce, 2000);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed');
      setRunning(false);
    }
  };

  const r = result?.result;
  const isWF = r?.type === 'walk_forward';
  const isSingle = r?.type === 'single';

  // Equity curve data for single backtest
  const singleEquity = isSingle && r.equity_curve
    ? r.equity_curve.map((v: number, i: number) => ({ bar: i, value: v }))
    : [];

  // Dual equity curves for walk-forward
  const wfTrainEquity = isWF && r.train?.equity_curve
    ? r.train.equity_curve.map((v: number, i: number) => ({ bar: i, train: v }))
    : [];
  const wfTestEquity = isWF && r.test?.equity_curve
    ? r.test.equity_curve.map((v: number, i: number) => ({ bar: i, test: v }))
    : [];

  return (
    <div>
      <h2 className="page-title">Backtest</h2>

      <div className="card">
        <div className="form-grid">
          <div className="form-field">
            <label>Pair</label>
            <input className="input" value={pair} onChange={(e) => setPair(e.target.value)} />
          </div>
          <div className="form-field">
            <label>Bars (1h candles, min {MIN_BARS})</label>
            <input
              className="input"
              type="number"
              min={MIN_BARS}
              value={bars}
              onChange={(e) => setBars(Number(e.target.value))}
            />
          </div>
          <div className="form-field">
            <label>Capital ($)</label>
            <input className="input" type="number" value={capital} onChange={(e) => setCapital(Number(e.target.value))} />
          </div>
          <div className="form-field">
            <label className="checkbox-label">
              <input type="checkbox" checked={optimize} onChange={(e) => setOptimize(e.target.checked)} />
              Walk-Forward Optimization
            </label>
          </div>
          <div className="form-field">
            <button className="btn btn-primary" onClick={runBacktest} disabled={running}>
              {running ? 'Running...' : 'Run Backtest'}
            </button>
          </div>
        </div>
      </div>

      {error && <div className="card text-loss">{error}</div>}

      {/* ---------- SINGLE BACKTEST RESULTS ---------- */}
      {isSingle && (
        <>
          <div className="card">
            <h3 className="card-title">Results</h3>
            <pre className="backtest-summary">{r.summary}</pre>
          </div>

          {singleEquity.length > 0 && (
            <div className="card">
              <h3 className="card-title">Equity Curve</h3>
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={singleEquity}>
                  <XAxis dataKey="bar" stroke="#116611" />
                  <YAxis stroke="#116611" />
                  <Tooltip contentStyle={{ background: '#111411', border: '1px solid #1a3a1a', color: '#33ff33' }} />
                  <Line type="monotone" dataKey="value" stroke="#33ff33" dot={false} strokeWidth={2} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </>
      )}

      {/* ---------- WALK-FORWARD RESULTS ---------- */}
      {isWF && (
        <>
          {/* Overfitting warning */}
          {r.overfitting_warning && (
            <div className="card" style={{ borderColor: 'var(--loss)' }}>
              <span style={{ color: 'var(--loss)', fontWeight: 'bold' }}>
                OVERFITTING WARNING
              </span>
              <span style={{ color: 'var(--text-dim)', marginLeft: 8 }}>
                Test Sharpe ({r.test.sharpe_ratio.toFixed(2)}) is less than
                half of Train Sharpe ({r.train.sharpe_ratio.toFixed(2)}).
                Results may not generalize to live trading.
              </span>
            </div>
          )}

          {/* Best parameters */}
          <div className="card">
            <h3 className="card-title">Optimal Parameters</h3>
            <table className="backtest-metrics-table">
              <tbody>
                {Object.entries(r.best_params).map(([key, val]) => (
                  <tr key={key}>
                    <td>{PARAM_LABELS[key] || key}</td>
                    <td style={{ color: 'var(--text-primary)' }}>
                      {key.includes('pct') ? `${((val as number) * 100).toFixed(1)}%` : (val as number).toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Train vs Test metrics side by side */}
          <div className="card">
            <h3 className="card-title">Train vs Test Comparison</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 24 }}>
              <MetricsTable label="Training Set (In-Sample)" m={r.train} />
              <MetricsTable label="Test Set (Out-of-Sample)" m={r.test} />
            </div>
          </div>

          {/* Dual equity curves */}
          {(wfTrainEquity.length > 0 || wfTestEquity.length > 0) && (
            <div className="card">
              <h3 className="card-title">Equity Curves</h3>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                {wfTrainEquity.length > 0 && (
                  <div>
                    <div style={{ fontSize: 10, color: 'var(--text-dim)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 4 }}>Training</div>
                    <ResponsiveContainer width="100%" height={220}>
                      <LineChart data={wfTrainEquity}>
                        <XAxis dataKey="bar" stroke="#116611" />
                        <YAxis stroke="#116611" />
                        <Tooltip contentStyle={{ background: '#111411', border: '1px solid #1a3a1a', color: '#33ff33' }} />
                        <Line type="monotone" dataKey="train" stroke="#33ff33" dot={false} strokeWidth={2} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
                {wfTestEquity.length > 0 && (
                  <div>
                    <div style={{ fontSize: 10, color: 'var(--text-dim)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 4 }}>Test (Out-of-Sample)</div>
                    <ResponsiveContainer width="100%" height={220}>
                      <LineChart data={wfTestEquity}>
                        <XAxis dataKey="bar" stroke="#116611" />
                        <YAxis stroke="#116611" />
                        <Tooltip contentStyle={{ background: '#111411', border: '1px solid #1a3a1a', color: '#ffaa00' }} />
                        <Line type="monotone" dataKey="test" stroke="#ffaa00" dot={false} strokeWidth={2} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Parameter grid results */}
          {r.all_results && r.all_results.length > 0 && (
            <div className="card">
              <h3 className="card-title">Parameter Grid ({r.all_results.length} combinations)</h3>
              <div style={{ maxHeight: 200, overflowY: 'auto' }}>
                <table className="backtest-metrics-table" style={{ width: '100%' }}>
                  <thead>
                    <tr style={{ color: 'var(--text-dim)', fontSize: 10, textTransform: 'uppercase' }}>
                      <th style={{ textAlign: 'left', padding: '4px 8px' }}>Risk %</th>
                      <th style={{ textAlign: 'left', padding: '4px 8px' }}>SL (ATR x)</th>
                      <th style={{ textAlign: 'left', padding: '4px 8px' }}>TP (x SL)</th>
                      <th style={{ textAlign: 'right', padding: '4px 8px' }}>Sharpe</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...r.all_results]
                      .sort((a, b) => b.sharpe - a.sharpe)
                      .map((row, i) => {
                        const isBest = JSON.stringify(row.params) === JSON.stringify(r.best_params);
                        return (
                          <tr key={i} style={isBest ? { color: 'var(--text-primary)', fontWeight: 'bold' } : { color: 'var(--text-dim)' }}>
                            <td style={{ padding: '2px 8px' }}>{((row.params.risk_per_trade_pct ?? 0) * 100).toFixed(1)}%</td>
                            <td style={{ padding: '2px 8px' }}>{(row.params.stop_loss_atr_mult ?? 0).toFixed(1)}</td>
                            <td style={{ padding: '2px 8px' }}>{(row.params.take_profit_mult ?? 0).toFixed(1)}</td>
                            <td style={{ padding: '2px 8px', textAlign: 'right' }}>{row.sharpe.toFixed(2)}</td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
