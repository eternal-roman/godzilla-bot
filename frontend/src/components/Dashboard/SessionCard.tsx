import { useDashboardStore } from '../../store/useDashboardStore';

export function SessionCard() {
  const session = useDashboardStore((s) => s.session);
  const sentiment = useDashboardStore((s) => s.sentiment);
  const lastDecision = useDashboardStore((s) => s.lastDecision);

  return (
    <div className="card">
      <h3 className="card-title">MARKET CONTEXT</h3>
      <div className="context-grid">
        {session ? (
          <>
            <div className="context-item">
              <span className="label">Session</span>
              <span className="value text-primary">
                {session.primary_session.toUpperCase()} ({session.session_phase})
              </span>
            </div>
            <div className="context-item">
              <span className="label">Volatility</span>
              <span className="value">{session.volatility_bias.toUpperCase()}</span>
            </div>
            {session.overlap && (
              <div className="context-item">
                <span className="label">Overlap</span>
                <span className="value text-amber">{session.overlap.toUpperCase()}</span>
              </div>
            )}
          </>
        ) : (
          <div className="card-dim">Awaiting session data...</div>
        )}

        {sentiment && (
          <div className="context-item">
            <span className="label">Fear & Greed</span>
            <span className={`value ${sentiment.value >= 50 ? 'text-profit' : 'text-loss'}`}>
              {sentiment.value} ({sentiment.classification})
            </span>
          </div>
        )}

        {lastDecision && (
          <div className="context-item full-width">
            <span className="label">Last Decision</span>
            <span className={`value ${lastDecision.action === 'BUY' ? 'text-profit' : lastDecision.action === 'SELL' ? 'text-loss' : 'text-dim'}`}>
              {lastDecision.pair}: {lastDecision.action} ({(lastDecision.confidence * 100).toFixed(0)}%)
            </span>
            <div className="decision-reasoning">{lastDecision.reasoning?.slice(0, 120)}</div>
          </div>
        )}
      </div>
    </div>
  );
}
