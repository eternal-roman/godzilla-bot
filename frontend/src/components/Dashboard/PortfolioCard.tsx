import { useDashboardStore } from '../../store/useDashboardStore';
import { formatCurrency, formatPct } from '../../utils/formatters';

export function PortfolioCard() {
  const portfolio = useDashboardStore((s) => s.portfolio);

  if (!portfolio) {
    return (
      <div className="card">
        <h3 className="card-title">PORTFOLIO</h3>
        <div className="card-dim">Awaiting first cycle…</div>
      </div>
    );
  }

  const empty =
    portfolio.total_value_usd === 0 &&
    portfolio.cash_usd === 0 &&
    portfolio.invested_usd === 0 &&
    portfolio.positions.length === 0;

  return (
    <div className="card">
      <h3 className="card-title">PORTFOLIO</h3>
      {empty && (
        <div className="card-dim" style={{ marginBottom: 8 }}>
          No balances yet. Dry-run without Kraken API keys uses public market data only
          (private balances require keys).
        </div>
      )}
      <div className="portfolio-grid">
        <div className="portfolio-item">
          <span className="label">Total Value</span>
          <span className="value">{formatCurrency(portfolio.total_value_usd)}</span>
        </div>
        <div className="portfolio-item">
          <span className="label">Cash</span>
          <span className="value">{formatCurrency(portfolio.cash_usd)}</span>
        </div>
        <div className="portfolio-item">
          <span className="label">Invested</span>
          <span className="value">{formatCurrency(portfolio.invested_usd)}</span>
        </div>
        <div className="portfolio-item">
          <span className="label">Unrealized P&L</span>
          <span className={`value ${portfolio.is_profitable ? 'text-profit' : 'text-loss'}`}>
            {formatCurrency(portfolio.unrealized_pnl_usd)} ({formatPct(portfolio.unrealized_pnl_pct)})
          </span>
        </div>
      </div>
    </div>
  );
}
