import { PortfolioCard } from './PortfolioCard';
import { PricesTicker } from './PricesTicker';
import { PositionsSummary } from './PositionsSummary';
import { PerformanceCard } from './PerformanceCard';
import { SessionCard } from './SessionCard';
import { DinoAscii } from './DinoAscii';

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
        <DinoAscii />
      </div>
    </div>
  );
}
