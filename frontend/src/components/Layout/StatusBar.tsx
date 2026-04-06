import { useDashboardStore } from '../../store/useDashboardStore';
import { formatUptime } from '../../utils/formatters';
import { useEffect, useState, useCallback } from 'react';

export function StatusBar() {
  const connected = useDashboardStore((s) => s.connected);
  const mode = useDashboardStore((s) => s.mode);
  const botStatus = useDashboardStore((s) => s.botStatus);
  const cycleCount = useDashboardStore((s) => s.cycleCount);
  const startedAt = useDashboardStore((s) => s.startedAt);
  const [uptime, setUptime] = useState('0m');
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    if (!startedAt) return;
    const timer = setInterval(() => {
      const seconds = (Date.now() - new Date(startedAt).getTime()) / 1000;
      setUptime(formatUptime(seconds));
    }, 5000);
    return () => clearInterval(timer);
  }, [startedAt]);

  const handleEmergencyStop = useCallback(async () => {
    const confirmed = window.confirm(
      'EMERGENCY STOP: This will halt all trading immediately.\n\n' +
      'Do you also want to close all open positions at market price?'
    );
    if (confirmed === undefined) return; // dialog dismissed

    // Ask about closing positions only if they confirmed the stop
    if (!confirmed) return;
    const closePositions = window.confirm(
      'Close all open positions at market?\n\n' +
      'OK = Close positions\nCancel = Keep positions open (halt only)'
    );

    setStopping(true);
    try {
      const res = await fetch('/api/emergency-stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ close_positions: closePositions }),
      });
      if (!res.ok) {
        const err = await res.text();
        alert(`Emergency stop failed: ${err}`);
      }
    } catch (e) {
      alert(`Emergency stop error: ${e}`);
    } finally {
      setStopping(false);
    }
  }, []);

  return (
    <footer className="status-bar">
      <span className={`status-dot ${connected ? 'connected' : 'disconnected'}`} />
      <span>{connected ? 'WS Connected' : 'Disconnected'}</span>
      <span className="status-divider">|</span>
      <span>Mode: <strong>{mode}</strong></span>
      <span className="status-divider">|</span>
      <span>Status: <strong className={botStatus === 'halted' ? 'text-loss' : ''}>{botStatus}</strong></span>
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
