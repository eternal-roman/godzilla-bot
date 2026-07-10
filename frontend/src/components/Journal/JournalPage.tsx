import { useEffect, useState } from 'react';
import { apiFetch } from '../../hooks/useApi';
import { formatCurrency, formatPct, formatDateTime } from '../../utils/formatters';
import type { Decision } from '../../types/api';

export function JournalPage() {
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [filterPair, setFilterPair] = useState('');
  const [filterAction, setFilterAction] = useState('');
  const [selected, setSelected] = useState<Decision | null>(null);

  useEffect(() => {
    const params = new URLSearchParams();
    params.set('limit', '100');
    if (filterPair) params.set('pair', filterPair);
    if (filterAction) params.set('action', filterAction);

    const controller = new AbortController();
    apiFetch<Decision[]>(`/decisions?${params}`, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted && data) setDecisions(data);
      })
      .catch((err) => {
        // Swallow aborts; they are expected when filters change rapidly.
        if (err?.name === 'AbortError') return;
      });
    return () => {
      controller.abort();
    };
  }, [filterPair, filterAction]);

  return (
    <div>
      <h2 className="page-title">Decision Journal</h2>

      <div className="card filter-bar">
        <input
          className="input"
          placeholder="Filter by pair (e.g. BTC/USD)"
          value={filterPair}
          onChange={(e) => setFilterPair(e.target.value)}
        />
        <select
          className="input"
          value={filterAction}
          onChange={(e) => setFilterAction(e.target.value)}
        >
          <option value="">All Actions</option>
          <option value="BUY">BUY</option>
          <option value="SELL">SELL</option>
          <option value="HOLD">HOLD</option>
        </select>
      </div>

      <div className="card">
        <table className="data-table full-width">
          <thead>
            <tr>
              <th>Time</th>
              <th>Pair</th>
              <th>Action</th>
              <th>Confidence</th>
              <th>Price</th>
              <th>Outcome</th>
              <th>P&L</th>
            </tr>
          </thead>
          <tbody>
            {decisions.length === 0 && (
              <tr>
                <td colSpan={7} className="card-dim">
                  No decisions yet. They appear after analysis cycles (AI or strategy HOLD/BUY/SELL).
                </td>
              </tr>
            )}
            {decisions.map((d) => (
              <tr
                key={d.id}
                className="clickable"
                onClick={() => setSelected(d)}
              >
                <td className="text-dim">{formatDateTime(d.timestamp)}</td>
                <td className="text-primary">{d.pair}</td>
                <td className={
                  d.action === 'BUY' ? 'text-profit' :
                  d.action === 'SELL' ? 'text-loss' : 'text-dim'
                }>{d.action}</td>
                <td>{(d.confidence * 100).toFixed(0)}%</td>
                <td>{formatCurrency(d.price, 4)}</td>
                <td className={
                  d.outcome === 'WIN' ? 'text-profit' :
                  d.outcome === 'LOSS' ? 'text-loss' : 'text-dim'
                }>{d.outcome || '-'}</td>
                <td className={
                  (d.outcome_pnl_usd ?? 0) >= 0 ? 'text-profit' : 'text-loss'
                }>
                  {d.outcome_pnl_usd != null ? formatCurrency(d.outcome_pnl_usd) : '-'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {selected && (
        <div className="modal-overlay" onClick={() => setSelected(null)}>
          <div className="modal-content" onClick={(e) => e.stopPropagation()}>
            <h3>Decision Detail</h3>
            <div className="detail-grid">
              <div><strong>Pair:</strong> {selected.pair}</div>
              <div><strong>Action:</strong> {selected.action}</div>
              <div><strong>Confidence:</strong> {(selected.confidence * 100).toFixed(0)}%</div>
              <div><strong>Price:</strong> {formatCurrency(selected.price, 4)}</div>
              {selected.outcome && <div><strong>Outcome:</strong> {selected.outcome}</div>}
              {selected.outcome_pnl_pct != null && (
                <div><strong>P&L:</strong> {formatPct(selected.outcome_pnl_pct)}</div>
              )}
              {selected.hold_duration_hours != null && (
                <div><strong>Hold:</strong> {selected.hold_duration_hours.toFixed(1)}h</div>
              )}
            </div>
            <div className="detail-reasoning">
              <strong>Reasoning:</strong>
              <p>{selected.reasoning}</p>
            </div>
            {selected.risk_assessment && (
              <div className="detail-section">
                <strong>Risk Assessment:</strong>
                <pre>{JSON.stringify(selected.risk_assessment, null, 2)}</pre>
              </div>
            )}
            <button className="btn" onClick={() => setSelected(null)}>Close</button>
          </div>
        </div>
      )}
    </div>
  );
}
