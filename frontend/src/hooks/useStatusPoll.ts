import { useEffect, useRef } from 'react';
import { useDashboardStore } from '../store/useDashboardStore';
import { apiFetch } from './useApi';
import type { BotStatus } from '../types/api';

const INTERVAL_MS = 8000;

export function useStatusPoll() {
  const setBotStatusFields = useDashboardStore((s) => s.setBotStatusFields);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    const fetchStatus = async () => {
      try {
        const data = await apiFetch<BotStatus>('/status');
        if (!data) return;
        setBotStatusFields({
          krakenMarketWsConnected: data.kraken_market_ws_connected,
          tradingHalted: data.trading_halted,
          botStatus: data.bot_status,
          cycleCount: data.cycle_count,
          mode: data.mode,
        });
      } catch {
        // ignore network errors (WS may still work)
      }
    };

    fetchStatus();
    timerRef.current = setInterval(fetchStatus, INTERVAL_MS);
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [setBotStatusFields]);
}
