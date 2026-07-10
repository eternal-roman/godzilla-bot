import { useDashboardStore } from '../../store/useDashboardStore';
import { formatCurrency, formatPct, formatQty } from '../../utils/formatters';

export function PositionsSummary() {
  const positions = useDashboardStore((s) => s.positions);

  return (
    <div className="card">
      <h3 className="card-title">POSITIONS</h3>
      {positions.length === 0 ? (
        <div className="card-dim">No open positions</div>
      ) : (
        <div className="positions-list">
          {positions.map((p) => {
            const hasCostBasis = p.total_invested_usd > 0;
            return (
              <div key={p.asset} className="position-row">
                <div className="position-header">
                  <span className="text-primary">{p.asset}</span>
                  <span className={hasCostBasis ? (p.is_profitable ? 'text-profit' : 'text-loss') : 'card-dim'}>
                    {hasCostBasis ? formatPct(p.pnl_pct) : 'N/A'}
                  </span>
                </div>
                <div className="position-details">
                  <span>
                    {formatQty(p.quantity)} @ {formatCurrency(p.current_price, 4)}
                  </span>
                  <span>{formatCurrency(p.current_value_usd)}</span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
