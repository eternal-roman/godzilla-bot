import { useEffect } from 'react';
import { useDashboardStore } from '../../store/useDashboardStore';
import { apiFetch } from '../../hooks/useApi';
import type { PerformanceMetrics } from '../../types/api';

export function PerformanceCard() {
  const performance = useDashboardStore((s) => s.performance);
  const setPerformance = useDashboardStore((s) => s.setPerformance);

  useEffect(() => {
    apiFetch<PerformanceMetrics>('/performance')
      .then(setPerformance)
      .catch(() => {});
  }, [setPerformance]);

  const p = performance;

  return (
    <div className="card">
      <h3 className="card-title">PERFORMANCE</h3>
      {!p || p.total_trades === 0 ? (
        <div className="card-dim">No trades yet</div>
      ) : (
        <div className="perf-grid">
          <div className="perf-item">
            <span className="label">Win Rate</span>
            <span className="value">{(p.win_rate * 100).toFixed(0)}%</span>
          </div>
          <div className="perf-item">
            <span className="label">Expectancy</span>
            <span className={`value ${p.expectancy >= 0 ? 'text-profit' : 'text-loss'}`}>
              ${p.expectancy.toFixed(2)}
            </span>
          </div>
          <div className="perf-item">
            <span className="label">Profit Factor</span>
            <span className="value">{p.profit_factor.toFixed(2)}</span>
          </div>
          <div className="perf-item">
            <span className="label">Sharpe</span>
            <span className="value">{p.sharpe_estimate.toFixed(2)}</span>
          </div>
          <div className="perf-item">
            <span className="label">Max DD</span>
            <span className="value text-loss">-{p.max_drawdown_pct.toFixed(1)}%</span>
          </div>
          <div className="perf-item">
            <span className="label">Trades</span>
            <span className="value">{p.total_trades}</span>
          </div>
        </div>
      )}
    </div>
  );
}
