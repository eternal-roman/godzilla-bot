import { useState } from 'react';
import { apiFetch } from '../../hooks/useApi';
import type { BacktestResult } from '../../types/api';
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';

export function BacktestPage() {
  const [pair, setPair] = useState('BTC/USD');
  const [bars, setBars] = useState(720);
  const [capital, setCapital] = useState(600);
  const [optimize, setOptimize] = useState(false);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runBacktest = async () => {
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const res = await apiFetch<BacktestResult>('/backtest', {
        method: 'POST',
        body: JSON.stringify({ pair, bars, capital, optimize }),
      });

      // Poll for results
      const pollInterval = setInterval(async () => {
        const status = await apiFetch<BacktestResult>(`/backtest/${res.job_id}`);
        if (status.status === 'completed' || status.status === 'failed') {
          clearInterval(pollInterval);
          setResult(status);
          setRunning(false);
          if (status.error) setError(status.error);
        }
      }, 2000);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed');
      setRunning(false);
    }
  };

  const equityData = result?.result?.equity_curve?.map((v, i) => ({
    bar: i, value: v,
  })) || [];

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
            <label>Bars (1h candles)</label>
            <input className="input" type="number" value={bars} onChange={(e) => setBars(Number(e.target.value))} />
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

      {result?.result && (
        <>
          {result.result.summary && (
            <div className="card">
              <h3 className="card-title">Results</h3>
              <pre className="backtest-summary">{result.result.summary}</pre>
            </div>
          )}

          {equityData.length > 0 && (
            <div className="card">
              <h3 className="card-title">Equity Curve</h3>
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={equityData}>
                  <XAxis dataKey="bar" stroke="#116611" />
                  <YAxis stroke="#116611" />
                  <Tooltip
                    contentStyle={{ background: '#111411', border: '1px solid #1a3a1a', color: '#33ff33' }}
                  />
                  <Line
                    type="monotone"
                    dataKey="value"
                    stroke="#33ff33"
                    dot={false}
                    strokeWidth={2}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </>
      )}
    </div>
  );
}
