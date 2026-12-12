export type Direction = 'LONG' | 'SHORT';
export type SignalAction = 'BUY' | 'SELL' | 'EXIT' | 'HOLD';
export type BotStatus = 'ACTIVE' | 'PAUSED' | 'HALTED';
export type DecisionOutcome = 'ALLOW' | 'REDUCE' | 'DELAY' | 'BLOCK';
export type RuleStatus = 'PASS' | 'WARN' | 'FAIL';
export type GuardrailStatus = 'PENDING_APPROVAL' | 'ACTIVE' | 'REJECTED';

export interface AssetState {
  symbol: 'BTC-PERP' | 'ETH-PERP';
  mark_price: number;
  index_price: number;
  bid_price: number;
  ask_price: number;
  volatility_ann_pct: number;
  funding_rate_8h_bps: number;
  taker_fee_bps: number;
  maker_fee_bps: number;
  base_slippage_bps: number;
  session_open_price: number;
  change_pct: number;
}

export interface MarketTickPoint {
  tick: number;
  timestamp: number;
  btc_price: number;
  eth_price: number;
  btc_vol_pct: number;
  eth_vol_pct: number;
  equity: number;
  gross_exposure_usd: number;
  correlated_exposure_usd: number;
}

export interface BotStrategyRules {
  lookback_ticks: number;
  entry_threshold_pct: number;
  carry_funding_threshold_bps: number;
  take_profit_pct: number;
  stop_loss_pct: number;
  exit_on_reversal: boolean;
}

export interface BotState {
  bot_id: string;
  name: string;
  strategy_type: string;
  asset: 'BTC-PERP' | 'ETH-PERP';
  direction: Direction;
  position_size_usd: number;
  quantity: number;
  entry_price: number;
  risk_limit_usd: number;
  status: BotStatus;
  signal_frequency_sec: number;
  default_order_size_usd: number;
  expected_edge_bps: number;
  rules: BotStrategyRules;
  unrealized_pnl_usd: number;
  realized_pnl_usd: number;
  fees_paid_usd: number;
  funding_paid_usd: number;
  individual_utilization_pct: number;
  last_signal_ts: number;
  last_signal_sim_sec: number;
  last_signal_action: SignalAction;
  last_signal_reason: string;
  signals_allowed: number;
  signals_reduced: number;
  signals_delayed: number;
  signals_blocked: number;
  signals_hold: number;
}

export interface ManualPosition {
  position_id: string;
  label: string;
  asset: 'BTC-PERP' | 'ETH-PERP';
  direction: Direction;
  position_size_usd: number;
  quantity: number;
  entry_price: number;
  unrealized_pnl_usd: number;
  attributed: boolean;
}

export interface RiskPolicy {
  max_gross_exposure_usd: number;
  max_net_btc_exposure_usd: number;
  max_net_eth_exposure_usd: number;
  max_correlated_directional_usd: number;
  max_margin_utilization_pct: number;
  max_price_deviation_pct: number;
  max_signal_age_sec: number;
  max_slippage_bps: number;
  max_execution_cost_bps: number;
  crash_brake_active: boolean;
  crash_brake_reason: string;
  crash_brake_drawdown_trigger_pct: number;
  crash_brake_vol_trigger_pct: number;
  btc_eth_correlation: number;
  use_correlation_risk: boolean;
  initial_margin_rate: number;
  maintenance_margin_rate: number;
}

export interface GuardrailImpactReport {
  worst_case_scenario_id: string;
  baseline_crash_drawdown_pct: number;
  guarded_crash_drawdown_pct: number;
  drawdown_improvement_pct: number;
  baseline_crash_ending_equity_usd: number;
  guarded_crash_ending_equity_usd: number;
  crash_capital_saved_usd: number;
  baseline_calm_net_pnl_usd: number;
  guarded_calm_net_pnl_usd: number;
  calm_opportunity_cost_usd: number;
  calm_opportunity_cost_pct: number;
  summary_verdict: string;
}

export interface Guardrail {
  guardrail_id: string;
  title: string;
  description: string;
  rule_type: string;
  threshold_value: number;
  secondary_threshold: number | null;
  unit: string;
  status: GuardrailStatus;
  proposed_by: string;
  rationale: string;
  estimated_risk_reduction_pct: number;
  impact_report?: GuardrailImpactReport | null;
  created_at: number;
  reviewed_at: number | null;
  reviewed_by: string | null;
}

export interface AssetExposureSummary {
  asset: 'BTC-PERP' | 'ETH-PERP';
  strategy_long_usd: number;
  strategy_short_usd: number;
  manual_long_usd: number;
  manual_short_usd: number;
  total_long_usd: number;
  total_short_usd: number;
  net_exposure_usd: number;
  gross_exposure_usd: number;
  net_cap_usd: number;
  net_cap_utilization_pct: number;
  contributing_bots: string[];
}

export interface RiskWarning {
  warning_id: string;
  severity: 'WARN' | 'CRITICAL';
  category: string;
  title: string;
  explanation: string;
  metric_actual: number;
  metric_limit: number;
  utilization_pct: number;
}

export interface StrategyExposureRow {
  source_id: string;
  source_name: string;
  attributed: boolean;
  asset: 'BTC-PERP' | 'ETH-PERP';
  direction: Direction;
  long_usd: number;
  short_usd: number;
  net_usd: number;
  gross_usd: number;
  individual_limit_usd: number | null;
  individual_utilization_pct: number | null;
  individual_status: 'PASS' | 'BREACH' | 'UNATTRIBUTED';
  share_of_gross_pct: number;
}

export interface CollisionArithmeticItem {
  metric_id: string;
  label: string;
  formula: string;
  arithmetic_expression: string;
  result_usd: number;
  cap_usd: number;
  headroom_usd: number;
  utilization_pct: number;
  contributing_positions: string[];
}

export interface CollisionReport {
  assets: AssetExposureSummary[];
  strategy_attributed_gross_usd: number;
  unattributed_manual_gross_usd: number;
  total_gross_exposure_usd: number;
  gross_cap_usd: number;
  gross_cap_utilization_pct: number;
  use_correlation_risk: boolean;
  effective_correlation: number;
  correlated_directional_exposure_usd: number;
  correlated_cap_usd: number;
  correlated_cap_utilization_pct: number;
  margin_utilization_pct: number;
  margin_cap_pct: number;
  illusion_of_safety_detected: boolean;
  max_individual_bot_utilization_pct: number;
  strategy_breakdown: StrategyExposureRow[];
  arithmetic_breakdown: CollisionArithmeticItem[];
  warnings: RiskWarning[];
}

export interface IncomingSignal {
  signal_id: string;
  bot_id: string;
  bot_name: string;
  asset: 'BTC-PERP' | 'ETH-PERP';
  action: SignalAction;
  direction: Direction;
  requested_notional_usd: number;
  reference_price: number;
  created_at: number;
  expires_at: number;
  expected_edge_bps: number;
  rule_reason: string;
  source: 'AUTO' | 'MANUAL_PROBE';
}

export interface RuleCheckResult {
  rule_id: string;
  label: string;
  status: RuleStatus;
  actual_value: string;
  threshold_value: string;
  headroom_usd: number | null;
  detail: string;
}

export interface ArbitrationDecision {
  decision_id: string;
  signal: IncomingSignal;
  outcome: DecisionOutcome;
  approved_notional_usd: number;
  fill_price: number | null;
  estimated_fee_usd: number;
  estimated_slippage_bps: number;
  estimated_funding_impact_bps: number;
  total_cost_bps: number;
  reason: string;
  primary_constraint: string;
  arithmetic_summary: string;
  contributing_positions: string[];
  rule_checks: RuleCheckResult[];
  decided_at: number;
  re_evaluated_from_delay: boolean;
}

export interface DelayedSignalEntry {
  signal: IncomingSignal;
  delayed_since: number;
  delay_reason: string;
  retry_count: number;
  last_checked_at: number;
}

export interface FundingAssetBreakdown {
  asset: 'BTC-PERP' | 'ETH-PERP';
  long_notional_usd: number;
  short_notional_usd: number;
  net_notional_usd: number;
  gross_notional_usd: number;
  simulated_rate_8h_bps: number;
  simulated_rate_interval_bps: number;
  annualized_apr_pct: number;
  estimated_funding_transfer_usd: number;
  estimated_close_fee_usd: number;
  estimated_slippage_usd: number;
  estimated_slippage_bps: number;
  total_projected_friction_usd: number;
}

export interface FundingClockState {
  simulated_notice: string;
  interval_seconds: number;
  funding_period_label: string;
  countdown_seconds: number;
  settlement_count: number;
  last_settlement_ts: number | null;
  last_settlement_net_usd: number;
  total_funding_settled_usd: number;
  total_fees_paid_usd: number;
  total_slippage_cost_usd: number;
  assets: FundingAssetBreakdown[];
  net_projected_funding_usd: number;
  total_projected_close_fees_usd: number;
  total_projected_slippage_usd: number;
}

export interface PortfolioAccountState {
  initial_capital_usd: number;
  cash_balance_usd: number;
  unrealized_pnl_usd: number;
  realized_pnl_usd: number;
  equity_usd: number;
  peak_equity_usd: number;
  max_drawdown_pct: number;
  current_drawdown_pct: number;
  used_margin_usd: number;
  available_margin_usd: number;
  margin_utilization_pct: number;
  leverage: number;
}

export interface BlackSwanConfig {
  btc_crash_pct: number;
  eth_crash_pct: number;
  crash_speed_steps: number;
  volatility_pct: number;
  funding_shock_bps: number;
  slippage_shock_bps: number;
  calm_steps: number;
  btc_eth_correlation: number;
  seed: number;
}

export interface BlackSwanStepPoint {
  step: number;
  phase: 'CALM' | 'CRASH' | 'AFTERSHOCK';
  btc_price: number;
  eth_price: number;
  volatility_pct: number;
  funding_rate_8h_bps: number;
  slippage_bps: number;
  unprotected_equity: number;
  protected_equity: number;
  baseline_protected_equity?: number | null;
  unprotected_pnl_usd: number;
  protected_pnl_usd: number;
  unprotected_drawdown_pct: number;
  protected_drawdown_pct: number;
  baseline_protected_drawdown_pct?: number | null;
  unprotected_exposure_usd: number;
  protected_exposure_usd: number;
  baseline_protected_exposure_usd?: number | null;
  unprotected_liquidated: boolean;
  protected_crash_brake: boolean;
  event_note: string | null;
}

export interface BlackSwanFleetSummary {
  fleet_name: string;
  starting_equity_usd: number;
  calm_end_equity_usd: number;
  ending_equity_usd: number;
  calm_pnl_usd: number;
  crash_pnl_usd: number;
  net_pnl_usd: number;
  net_pnl_pct: number;
  max_drawdown_pct: number;
  peak_exposure_usd: number;
  ending_exposure_usd: number;
  signals_received: number;
  signals_allowed: number;
  signals_reduced: number;
  signals_delayed: number;
  signals_blocked: number;
  fills_executed: number;
  liquidated: boolean;
  liquidation_step: number | null;
  fees_paid_usd: number;
  slippage_cost_usd: number;
  fees_and_slippage_usd: number;
  funding_net_usd: number;
  realized_pnl_usd: number;
  unrealized_pnl_usd: number;
}

export interface BlackSwanDecisionLog {
  step: number;
  phase: 'CALM' | 'CRASH' | 'AFTERSHOCK';
  bot_name: string;
  asset: string;
  action: string;
  direction: string;
  requested_usd: number;
  unprotected_action: string;
  unprotected_fill_usd: number;
  unprotected_fill_price: number | null;
  unprotected_fee_usd: number;
  unprotected_slippage_usd: number;
  protected_action: string;
  protected_fill_usd: number;
  protected_fill_price: number | null;
  protected_fee_usd: number;
  protected_slippage_usd: number;
  protected_reason: string;
}

export interface BlackSwanResult {
  run_id: string;
  status: 'IDLE' | 'RUNNING' | 'COMPLETED';
  config: BlackSwanConfig;
  current_step: number;
  total_steps: number;
  calm_steps: number;
  steps: BlackSwanStepPoint[];
  unprotected_summary: BlackSwanFleetSummary | null;
  protected_summary: BlackSwanFleetSummary | null;
  baseline_protected_summary?: BlackSwanFleetSummary | null;
  active_guardrail_titles?: string[];
  decision_comparisons: BlackSwanDecisionLog[];
  profit_sacrificed_calm_usd: number;
  losses_avoided_crash_usd: number;
  capital_saved_usd: number;
  drawdown_reduction_pct: number;
  guardrail_delta_usd?: number;
  guardrail_drawdown_reduction_pct?: number;
}

export interface RedTeamConfig {
  population_size: number;
  generations: number;
  mutation_rate: number;
  seed: number;
  min_crash_depth_pct: number;
  max_crash_depth_pct: number;
  min_crash_speed_steps: number;
  max_crash_speed_steps: number;
  min_volatility_pct: number;
  max_volatility_pct: number;
  min_funding_rate_bps: number;
  max_funding_rate_bps: number;
  min_slippage_bps: number;
  max_slippage_bps: number;
}

export interface RedTeamFitnessBreakdown {
  drawdown_component: number;
  margin_strain_component: number;
  funding_bleed_component: number;
  breach_component: number;
  realism_penalty: number;
  realism_notes: string[];
}

export interface RedTeamCandidate {
  candidate_id: string;
  generation: number;
  crash_depth_pct: number;
  crash_speed_steps: number;
  volatility_pct: number;
  funding_rate_bps: number;
  slippage_bps: number;
  btc_eth_correlation: number;
  worst_case_score: number;
  protected_drawdown_pct: number;
  peak_margin_util_pct: number;
  ending_equity_usd: number;
  funding_bleed_usd: number;
  breach_count: number;
  fitness_breakdown?: RedTeamFitnessBreakdown | null;
  scenario_path: number[];
}

export interface RedTeamGenerationStats {
  generation: number;
  best_score: number;
  mean_score: number;
  worst_drawdown_pct: number;
  best_candidate_id: string;
}

export interface RedTeamGenerationDetail {
  generation: number;
  candidates: RedTeamCandidate[];
}

export interface RedTeamResult {
  run_id: string;
  status: 'IDLE' | 'RUNNING' | 'COMPLETED';
  config: RedTeamConfig;
  current_generation: number;
  total_generations: number;
  fitness_formula?: string;
  realism_constraints?: string[];
  generation_history: RedTeamGenerationStats[];
  generations_detail?: RedTeamGenerationDetail[];
  top_candidates: RedTeamCandidate[];
  latest_candidates: RedTeamCandidate[];
  worst_case_scenario: RedTeamCandidate | null;
  proposed_guardrail_id: string | null;
}

export interface AuditLogEntry {
  log_id: number;
  timestamp: number;
  iso_time: string;
  category: string;
  severity: 'INFO' | 'WARN' | 'CRITICAL';
  source: string;
  asset: string;
  summary: string;
  reason: string;
  metadata: Record<string, unknown>;
}

export interface DemoState {
  active: boolean;
  current_step: number;
  completed_steps: number[];
  funding_probe_decision_id: string | null;
  step_note: string;
}

export interface ConductorSnapshot {
  data_mode: string;
  market_data_mode?: 'SIMULATED' | 'LIVE_DELTA';
  feed_status?: string;
  feed_last_updated?: number | null;
  feed_exchange_source?: string;
  tick_count: number;
  sim_elapsed_sec: number;
  sim_clock_iso: string;
  sim_running: boolean;
  sim_speed: number;
  timestamp: number;
  account: PortfolioAccountState;
  assets: AssetState[];
  market_history: MarketTickPoint[];
  bots: BotState[];
  manual_positions: ManualPosition[];
  policy: RiskPolicy;
  collision: CollisionReport;
  recent_decisions: ArbitrationDecision[];
  delayed_queue: DelayedSignalEntry[];
  funding: FundingClockState;
  black_swan: BlackSwanResult;
  red_team: RedTeamResult;
  guardrails: Guardrail[];
  audit_logs: AuditLogEntry[];
  demo?: DemoState;
}
