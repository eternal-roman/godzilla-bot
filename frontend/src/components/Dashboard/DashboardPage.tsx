import { PortfolioCard } from './PortfolioCard';
import { PricesTicker } from './PricesTicker';
import { PositionsSummary } from './PositionsSummary';
import { PerformanceCard } from './PerformanceCard';
import { SessionCard } from './SessionCard';

export function DashboardPage() {
  return (
    <div className="dashboard-grid">
      <div className="dashboard-left">
        <PortfolioCard />
        <PositionsSummary />
        <PerformanceCard />
      </div>
      <div className="dashboard-right">
        <PricesTicker />
        <SessionCard />
      </div>
    </div>
  );
}
