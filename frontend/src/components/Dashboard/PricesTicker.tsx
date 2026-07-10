import { useDashboardStore } from '../../store/useDashboardStore';
import { formatCurrency } from '../../utils/formatters';

export function PricesTicker() {
  const prices = useDashboardStore((s) => s.prices);
  const entries = Object.entries(prices);

  return (
    <div className="card">
      <h3 className="card-title">MARKET PRICES</h3>
      {entries.length === 0 ? (
        <div className="card-dim">
          Awaiting market data… (public REST/WS loads after startup; if halted, prices still refresh periodically)
        </div>
      ) : (
        <table className="data-table">
          <thead>
            <tr>
              <th>Pair</th>
              <th>Price</th>
              <th>Spread</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([pair, data]) => (
              <tr key={pair}>
                <td className="text-primary">{pair}</td>
                <td>{formatCurrency(data.last, data.last < 1 ? 6 : 2)}</td>
                <td className="text-dim">{data.spread_pct.toFixed(3)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
