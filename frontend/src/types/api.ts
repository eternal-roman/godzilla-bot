export interface PortfolioSummary {
  total_value_usd: number;
  cash_usd: number;
  invested_usd: number;
  unrealized_pnl_usd: number;
  unrealized_pnl_pct: number;
  is_profitable: boolean;
  positions: Position[];
}

export interface Position {
  asset: string;
  quantity: number;
  current_price: number;
  current_value_usd: number;
  cost_basis_per_unit: number;
  total_invested_usd: number;
  pnl_usd: number;
  pnl_pct: number;
  is_profitable: boolean;
}

export interface Trade {
  id: string;
  pair: string;
  side: string;
  quantity: number;
  price: number;
  order_type: string;
  status: string;
  created_at: string;
  executed_at?: string;
  executed_price?: number;
  stop_loss?: number;
  take_profit?: number;
  fee_cost: number;
}

export interface Decision {
  id: number;
  timestamp: string;
  pair: string;
  action: string;
  confidence: number;
  reasoning: string;
  price: number;
  portfolio_value: number;
  outcome?: string;
  outcome_pnl_usd?: number;
  outcome_pnl_pct?: number;
  hold_duration_hours?: number;
  indicators?: Record<string, unknown>;
  risk_assessment?: Record<string, unknown>;
}

export interface PerformanceMetrics {
  total_trades: number;
  win_count: number;
  loss_count: number;
  win_rate: number;
  avg_win_pct: number;
  avg_loss_pct: number;
  expectancy: number;
  profit_factor: number;
  max_drawdown_pct: number;
  sharpe_estimate: number;
  best_pair?: string;
  worst_pair?: string;
}

export interface MarketData {
  pair: string;
  bid: number;
  ask: number;
  last: number;
  spread_pct: number;
  volume?: number;
  high_24h?: number;
  low_24h?: number;
}

export interface LogEntry {
  level: string;
  message: string;
  module: string;
  ts: string;
}

export interface BotStatus {
  bot_status: string;
  mode: string;
  cycle_count: number;
  ws_connected: boolean;
  kraken_market_ws_connected: boolean;
  trading_halted: boolean;
  started_at?: string;
  uptime_seconds: number;
  client_count: number;
}

export interface BacktestMetrics {
  summary: string;
  initial_capital: number;
  final_capital: number;
  total_return_pct: number;
  total_trades: number;
  win_count: number;
  loss_count: number;
  win_rate: number;
  profit_factor: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  equity_curve: number[];
  strategy_distribution?: Record<string, number>;
}

export interface SingleBacktestResult extends BacktestMetrics {
  type: 'single';
}

export interface WalkForwardResult {
  type: 'walk_forward';
  best_params: Record<string, number>;
  overfitting_warning: boolean;
  train: BacktestMetrics;
  test: BacktestMetrics;
  all_results: { params: Record<string, number>; sharpe: number }[];
}

export interface BacktestResult {
  job_id: string;
  status: string;
  result?: SingleBacktestResult | WalkForwardResult;
  error?: string;
}

export interface SessionContext {
  primary_session: string;
  session_phase: string;
  volatility_bias: string;
  overlap?: string;
  is_weekend: boolean;
}

export interface SentimentData {
  value: number;
  classification: string;
  source: string;
}
