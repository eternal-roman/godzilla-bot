import { useDashboardStore } from '../../store/useDashboardStore';
import { formatCurrency, formatPct } from '../../utils/formatters';

export function PortfolioCard() {
  const portfolio = useDashboardStore((s) => s.portfolio);

  if (!portfolio) {
    return (
      <div className="card">
        <h3 className="card-title">PORTFOLIO</h3>
        <div className="card-dim">Awaiting data...</div>
      </div>
    );
  }

  return (
    <div className="card">
      <h3 className="card-title">PORTFOLIO</h3>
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
