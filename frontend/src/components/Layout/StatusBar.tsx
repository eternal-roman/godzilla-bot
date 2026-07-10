import { useDashboardStore } from '../../store/useDashboardStore';
import { formatUptime } from '../../utils/formatters';
import { apiFetch } from '../../hooks/useApi';
import { useEffect, useState, useCallback } from 'react';

export function StatusBar() {
  const connected = useDashboardStore((s) => s.connected);
  const mode = useDashboardStore((s) => s.mode);
  const botStatus = useDashboardStore((s) => s.botStatus);
  const krakenWs = useDashboardStore((s) => s.krakenMarketWsConnected);
  const tradingHalted = useDashboardStore((s) => s.tradingHalted);
  const cycleCount = useDashboardStore((s) => s.cycleCount);
  const startedAt = useDashboardStore((s) => s.startedAt);
  const [uptime, setUptime] = useState('0m');
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    if (!startedAt) return;
    const start = new Date(startedAt).getTime();
    if (Number.isNaN(start)) {
      setUptime('--');
      return;
    }
    const update = () => {
      const seconds = Math.max(0, (Date.now() - start) / 1000);
      setUptime(formatUptime(seconds));
    };
    update(); // compute immediately, don't wait for first interval tick
    const timer = setInterval(update, 5000);
    return () => clearInterval(timer);
  }, [startedAt]);

  const handleEmergencyStop = useCallback(async () => {
    const confirmed = window.confirm(
      'EMERGENCY STOP: This will halt all trading immediately.\n\n' +
      'Do you also want to close all open positions at market price?'
    );
    if (!confirmed) return;
    const closePositions = window.confirm(
      'Close all open positions at market?\n\n' +
      'OK = Close positions\nCancel = Keep positions open (halt only)'
    );

    setStopping(true);
    try {
      await apiFetch('/emergency-stop', {
        method: 'POST',
        body: JSON.stringify({ close_positions: closePositions }),
      });
    } catch (e) {
      alert(`Emergency stop failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setStopping(false);
    }
  }, []);

  return (
    <footer className="status-bar">
      <span className={`status-dot ${connected ? 'connected' : 'disconnected'}`} />
      <span>{connected ? 'Dashboard live' : 'Dashboard offline'}</span>
      <span className="status-divider">|</span>
      <span>
        Kraken data:{' '}
        <strong className={krakenWs ? '' : 'text-loss'}>
          {krakenWs ? 'WS OK' : 'WS down / REST'}
        </strong>
      </span>
      <span className="status-divider">|</span>
      <span>Mode: <strong>{mode}</strong></span>
      <span className="status-divider">|</span>
      <span>
        Status:{' '}
        <strong className={botStatus === 'halted' || tradingHalted ? 'text-loss' : ''}>
          {tradingHalted || botStatus === 'halted' ? 'halted (restart to resume)' : botStatus}
        </strong>
      </span>
      <span className="status-divider">|</span>
      <span>Cycle: #{cycleCount}</span>
      <span className="status-divider">|</span>
      <span>Uptime: {uptime}</span>
      <span className="status-divider">|</span>
      <button
        className="emergency-stop-btn"
        onClick={handleEmergencyStop}
        disabled={stopping || botStatus === 'halted'}
        title="Emergency stop — halt all trading immediately"
      >
        {stopping ? 'STOPPING...' : 'STOP'}
      </button>
    </footer>
  );
}
