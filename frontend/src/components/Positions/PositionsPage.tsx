import { useDashboardStore } from '../../store/useDashboardStore';
import { formatCurrency, formatPct, formatQty } from '../../utils/formatters';

export function PositionsPage() {
  const positions = useDashboardStore((s) => s.positions);

  return (
    <div>
      <h2 className="page-title">Open Positions</h2>
      {positions.length === 0 ? (
        <div className="card"><div className="card-dim">No open positions</div></div>
      ) : (
        <div className="card">
          <table className="data-table full-width">
            <thead>
              <tr>
                <th>Asset</th>
                <th>Quantity</th>
                <th>Entry Price</th>
                <th>Current Price</th>
                <th>Value</th>
                <th>Invested</th>
                <th>P&L $</th>
                <th>P&L %</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((p) => {
                const hasCostBasis = p.total_invested_usd > 0;
                return (
                  <tr key={p.asset}>
                    <td className="text-primary">{p.asset}</td>
                    <td>{formatQty(p.quantity)}</td>
                    <td>{hasCostBasis ? formatCurrency(p.cost_basis_per_unit, 4) : <span className="card-dim">Unknown</span>}</td>
                    <td>{formatCurrency(p.current_price, 4)}</td>
                    <td>{formatCurrency(p.current_value_usd)}</td>
                    <td>{hasCostBasis ? formatCurrency(p.total_invested_usd) : <span className="card-dim">Unknown</span>}</td>
                    <td className={hasCostBasis ? (p.is_profitable ? 'text-profit' : 'text-loss') : 'card-dim'}>
                      {hasCostBasis ? formatCurrency(p.pnl_usd) : 'N/A'}
                    </td>
                    <td className={hasCostBasis ? (p.is_profitable ? 'text-profit' : 'text-loss') : 'card-dim'}>
                      {hasCostBasis ? formatPct(p.pnl_pct) : 'N/A'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
