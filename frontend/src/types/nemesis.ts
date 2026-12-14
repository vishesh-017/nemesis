export type DecisionAction = 'ALLOW' | 'RESIZE' | 'HEDGE' | 'DELAY' | 'BLOCK';
export type CapitalMode = 'ALLOCATED_BUDGET' | 'DELTA_WALLET';
export type MainTab = 'GATEWAY' | 'STRESS' | 'WEBHOOK_VALUE';

export interface RiskLimitsConfig {
  max_correlated_cluster_usd: number;
  max_gross_exposure_usd: number;
  max_margin_utilization_pct: number;
  max_l2_slippage_bps: number;
  volatility_hedge_trigger_pct: number;
  max_signal_age_sec: number;
  crash_brake_active: boolean;
}

export interface LiveTickerInfo {
  product_id: number;
  symbol: string;
  description: string;
  underlying: string;
  mark_price: number;
  spot_price: number;
  best_bid: number;
  best_ask: number;
  spread_bps: number;
  funding_rate_pct: number;
  funding_rate_8h_bps: number;
  change_24h_pct: number;
  turnover_usd: number;
  oi_value_usd: number;
  contract_value: number;
  tick_size: number;
  realized_vol_pct: number;
  rsi_14: number;
  momentum_pct: number;
  beta_to_btc: number;
  recent_closes: number[];
}

export interface ActivePositionSlot {
  slot_id: string;
  name: string;
  source_type: 'BOT' | 'MANUAL' | 'DELTA_LIVE';
  strategy_tag: string;
  symbol: string;
  direction: 'LONG' | 'SHORT';
  notional_usd: number;
  contracts: number;
  entry_price: number;
  mark_price: number;
  risk_limit_usd: number;
  status: 'ACTIVE' | 'PAUSED';
  unrealized_pnl_usd: number;
  individual_utilization_pct: number;
}

export interface PortfolioExposureReport {
  effective_capital_usd: number;
  gross_exposure_usd: number;
  gross_cap_usd: number;
  gross_utilization_pct: number;
  beta_adjusted_net_btc_usd: number;
  correlated_cluster_usd: number;
  correlated_cap_usd: number;
  correlated_utilization_pct: number;
  used_margin_usd: number;
  available_margin_usd: number;
  margin_utilization_pct: number;
  portfolio_var_95_24h_usd: number;
  max_individual_bot_util_pct: number;
  illusion_of_safety_detected: boolean;
  warnings: string[];
  asset_breakdown: Array<{
    symbol: string;
    long_usd: number;
    short_usd: number;
    net_usd: number;
    gross_usd: number;
    realized_vol_pct: number;
    beta_to_btc: number;
  }>;
  empirical_correlations: Record<string, number>;
}

export interface RuleEvaluationItem {
  rule_id: string;
  label: string;
  status: 'PASS' | 'WARN' | 'FAIL';
  actual: string;
  limit: string;
  detail: string;
}

export interface SignedDeltaOrderPreview {
  endpoint: string;
  symbol: string;
  payload: Record<string, unknown>;
  body_json: string;
  headers_masked: Record<string, string>;
  signature_preimage_preview: string;
}

export interface TradeEvaluationResult {
  evaluation_id: string;
  timestamp_iso: string;
  source: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  order_type: string;
  requested_usd: number;
  requested_contracts: number;
  approved_usd: number;
  approved_contracts: number;
  action: DecisionAction;
  headline: string;
  ai_reasoning: string;
  before_correlated_usd: number;
  after_correlated_usd: number;
  before_margin_util_pct: number;
  after_margin_util_pct: number;
  before_var_95_usd: number;
  after_var_95_usd: number;
  orderbook: {
    symbol: string;
    best_bid: number;
    best_ask: number;
    mid_price: number;
    spread_bps: number;
    vwap_fill_price: number;
    estimated_slippage_bps: number;
    levels_consumed: number;
    top_bid_liquidity_usd: number;
    top_ask_liquidity_usd: number;
    bids_preview: Array<{ price: number; size: number }>;
    asks_preview: Array<{ price: number; size: number }>;
  };
  fee_bps: number;
  slippage_bps: number;
  funding_cost_bps: number;
  total_cost_bps: number;
  expected_edge_bps: number;
  rules: RuleEvaluationItem[];
  signed_primary_order: SignedDeltaOrderPreview | null;
  recommended_hedge_order: SignedDeltaOrderPreview | null;
  hedge_explanation: string | null;
  execution_status: 'PENDING_ACTION' | 'PAPER_EXECUTED' | 'LIVE_DISPATCHED' | 'REJECTED' | 'BLOCKED';
  live_delta_response: Record<string, unknown> | null;
}

export interface StressTestResult {
  config: {
    btc_drop_pct: number;
    volatility_spike_mult: number;
    correlation_override: number;
    funding_shock_bps: number;
    slippage_shock_bps: number;
    steps: number;
  };
  starting_equity_usd: number;
  unprotected_ending_usd: number;
  unprotected_max_dd_pct: number;
  protected_ending_usd: number;
  protected_max_dd_pct: number;
  capital_saved_usd: number;
  drawdown_reduced_pct: number;
  actions_taken: string[];
  curve: Array<{
    step: number;
    btc_price: number;
    unprotected_equity: number;
    protected_equity: number;
    unprotected_dd_pct: number;
    protected_dd_pct: number;
  }>;
}

export interface AuditRecord {
  record_id: string;
  iso_time: string;
  category: string;
  severity: 'INFO' | 'WARN' | 'CRITICAL';
  symbol: string;
  summary: string;
  detail: string;
  metadata: Record<string, unknown>;
}

export interface DeltaBusinessImpact {
  total_signals_inspected: number;
  orders_allowed: number;
  orders_resized: number;
  hedges_recommended: number;
  orders_blocked: number;
  live_api_dispatches: number;
  estimated_drawdown_saved_usd: number;
  estimated_slippage_saved_usd: number;
  trader_survival_score_pct: number;
  value_thesis: string;
}

export interface TerminalStateSnapshot {
  product: string;
  delta_base_url: string;
  delta_auth_connected: boolean;
  delta_auth_error: string | null;
  delta_user_id: number | null;
  real_wallet_equity_usd: number;
  real_available_balance_usd: number;
  real_balances: Array<Record<string, unknown>>;
  real_open_positions: Array<Record<string, unknown>>;
  real_open_orders: Array<Record<string, unknown>>;
  capital_mode: CapitalMode;
  allocated_budget_usd: number;
  limits: RiskLimitsConfig;
  tickers: LiveTickerInfo[];
  empirical_correlations: Record<string, number>;
  candle_resolution: string;
  last_market_sync_iso: string;
  positions: ActivePositionSlot[];
  exposure: PortfolioExposureReport;
  latest_evaluation: TradeEvaluationResult | null;
  recent_evaluations: TradeEvaluationResult[];
  stress_test: StressTestResult | null;
  business_impact: DeltaBusinessImpact;
  audit_logs: AuditRecord[];
}
