import { create } from 'zustand';
import type {
  PortfolioSummary, Position, PerformanceMetrics,
  LogEntry, SessionContext, SentimentData,
} from '../types/api';
import type { WsMessage } from '../types/websocket';

interface PriceData {
  bid: number;
  ask: number;
  last: number;
  spread_pct: number;
  volume?: number;
  high_24h?: number;
  low_24h?: number;
}

interface DashboardState {
  connected: boolean;
  portfolio: PortfolioSummary | null;
  positions: Position[];
  prices: Record<string, PriceData>;
  performance: PerformanceMetrics | null;
  logs: LogEntry[];
  lastDecision: { pair: string; action: string; confidence: number; reasoning: string } | null;
  lastRiskAssessment: Record<string, unknown> | null;
  session: SessionContext | null;
  sentiment: SentimentData | null;
  botStatus: string;
  cycleCount: number;
  mode: string;
  startedAt: string | null;
  /** Kraken market data WebSocket from GET /api/status (not browser /ws). */
  krakenMarketWsConnected: boolean;
  tradingHalted: boolean;

  setConnected: (v: boolean) => void;
  setBotStatusFields: (p: Partial<Pick<DashboardState,
    'krakenMarketWsConnected' | 'tradingHalted' | 'botStatus' | 'cycleCount' | 'mode'>>) => void;
  handleWsMessage: (msg: WsMessage) => void;
  setPortfolio: (p: PortfolioSummary) => void;
  setPerformance: (p: PerformanceMetrics) => void;
  addLog: (log: LogEntry) => void;
}

const MAX_LOGS = 500;

export const useDashboardStore = create<DashboardState>((set) => ({
  connected: false,
  portfolio: null,
  positions: [],
  prices: {},
  performance: null,
  logs: [],
  lastDecision: null,
  lastRiskAssessment: null,
  session: null,
  sentiment: null,
  botStatus: 'connecting',
  cycleCount: 0,
  mode: 'dry_run',
  startedAt: null,
  krakenMarketWsConnected: false,
  tradingHalted: false,

  setConnected: (v) => set({ connected: v }),
  setBotStatusFields: (p) => set(p),

  handleWsMessage: (msg) => {
    const { type, data } = msg;
    switch (type) {
      case 'portfolio_updated':
        set({
          portfolio: data.summary as PortfolioSummary,
          positions: (data.positions || []) as Position[],
        });
        break;
      case 'prices_updated':
        set({ prices: data as Record<string, PriceData> });
        break;
      case 'cycle_start':
        set({
          cycleCount: (data as { cycle: number }).cycle,
          botStatus: 'running',
        });
        break;
      case 'decision_made':
        set({
          lastDecision: data as { pair: string; action: string; confidence: number; reasoning: string },
        });
        break;
      case 'risk_assessment':
        set({ lastRiskAssessment: data as Record<string, unknown> });
        break;
      case 'session_updated':
        // Backend shape is validated server-side; guard against null payload.
        if (data && typeof data === 'object') {
          set({ session: data as unknown as SessionContext });
        }
        break;
      case 'sentiment_updated':
        if (data && typeof data === 'object') {
          set({ sentiment: data as unknown as SentimentData });
        }
        break;
      case 'performance_updated':
        if (data && typeof data === 'object') {
          set({ performance: data as unknown as PerformanceMetrics });
        }
        break;
      case 'ws_status':
        set({
          krakenMarketWsConnected: Boolean(
            (data as { connected?: unknown } | null)?.connected
          ),
        });
        break;
      case 'circuit_breaker':
        set({ botStatus: 'halted' });
        break;
      case 'bot_started':
        set({
          startedAt: (data as { started_at: string }).started_at,
          mode: (data as { mode: string }).mode,
          botStatus: 'running',
        });
        break;
      case 'log_entry':
        set((state) => {
          const logs = [...state.logs, data as unknown as LogEntry];
          return { logs: logs.length > MAX_LOGS ? logs.slice(-MAX_LOGS) : logs };
        });
        break;
    }
  },

  setPortfolio: (p) => set({ portfolio: p }),
  setPerformance: (p) => set({ performance: p }),
  addLog: (log) =>
    set((state) => {
      const logs = [...state.logs, log];
      return { logs: logs.length > MAX_LOGS ? logs.slice(-MAX_LOGS) : logs };
    }),
}));
