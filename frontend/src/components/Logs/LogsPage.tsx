import { useEffect, useRef, useState } from 'react';
import { useDashboardStore } from '../../store/useDashboardStore';

const LEVELS = ['ALL', 'DEBUG', 'INFO', 'WARNING', 'ERROR'];

export function LogsPage() {
  const logs = useDashboardStore((s) => s.logs);
  const [levelFilter, setLevelFilter] = useState('ALL');
  const [autoScroll, setAutoScroll] = useState(true);
  const bottomRef = useRef<HTMLDivElement>(null);

  const filtered = levelFilter === 'ALL'
    ? logs
    : logs.filter((l) => l.level === levelFilter);

  useEffect(() => {
    if (autoScroll) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [filtered.length, autoScroll]);

  return (
    <div>
      <h2 className="page-title">Logs</h2>

      <div className="card filter-bar">
        {LEVELS.map((level) => (
          <button
            key={level}
            className={`btn btn-sm ${levelFilter === level ? 'btn-active' : ''}`}
            onClick={() => setLevelFilter(level)}
          >
            {level}
          </button>
        ))}
        <label className="auto-scroll-toggle">
          <input
            type="checkbox"
            checked={autoScroll}
            onChange={(e) => setAutoScroll(e.target.checked)}
          />
          Auto-scroll
        </label>
      </div>

      <div className="card log-container">
        {filtered.map((log, i) => (
          <div key={i} className={`log-entry log-${log.level.toLowerCase()}`}>
            <span className="log-ts">{new Date(log.ts).toLocaleTimeString('en-US', { hour12: false })}</span>
            <span className={`log-level level-${log.level.toLowerCase()}`}>[{log.level}]</span>
            <span className="log-msg">{log.message}</span>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
