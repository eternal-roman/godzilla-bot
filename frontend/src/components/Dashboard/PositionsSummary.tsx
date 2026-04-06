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
          {positions.map((p) => (
            <div key={p.asset} className="position-row">
              <div className="position-header">
                <span className="text-primary">{p.asset}</span>
                <span className={p.is_profitable ? 'text-profit' : 'text-loss'}>
                  {formatPct(p.pnl_pct)}
                </span>
              </div>
              <div className="position-details">
                <span>{formatQty(p.quantity)} @ {formatCurrency(p.cost_basis_per_unit, 4)}</span>
                <span className={p.is_profitable ? 'text-profit' : 'text-loss'}>
                  {formatCurrency(p.pnl_usd)}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
