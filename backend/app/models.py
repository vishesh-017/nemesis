from __future__ import annotations

from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    EXIT = "EXIT"
    HOLD = "HOLD"


class BotStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    HALTED = "HALTED"


class DecisionOutcome(str, Enum):
    ALLOW = "ALLOW"
    REDUCE = "REDUCE"
    DELAY = "DELAY"
    BLOCK = "BLOCK"


class RuleStatus(str, Enum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class GuardrailStatus(str, Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    ACTIVE = "ACTIVE"
    REJECTED = "REJECTED"


class GuardrailRuleType(str, Enum):
    CORRELATED_VOL_CAP = "CORRELATED_VOL_CAP"
    CRASH_BRAKE_DRAWDOWN = "CRASH_BRAKE_DRAWDOWN"
    MAX_SLIPPAGE_BPS = "MAX_SLIPPAGE_BPS"
    MAX_MARGIN_UTIL_PCT = "MAX_MARGIN_UTIL_PCT"
    MAX_NET_BTC_USD = "MAX_NET_BTC_USD"


class AssetState(BaseModel):
    symbol: Literal["BTC-PERP", "ETH-PERP"]
    mark_price: float
    index_price: float
    bid_price: float
    ask_price: float
    volatility_ann_pct: float
    funding_rate_8h_bps: float  # e.g. +1.5 bps = +0.0150% per 8h (SIMULATED)
    taker_fee_bps: float = 5.0
    maker_fee_bps: float = 2.0
    base_slippage_bps: float = 3.5
    session_open_price: float
    change_pct: float = 0.0


class MarketTickPoint(BaseModel):
    tick: int
    timestamp: float
    btc_price: float
    eth_price: float
    btc_vol_pct: float
    eth_vol_pct: float
    equity: float
    gross_exposure_usd: float
    correlated_exposure_usd: float


class BotStrategyRules(BaseModel):
    lookback_ticks: int = Field(default=4, ge=2, le=30)
    entry_threshold_pct: float = Field(default=0.06, ge=0.01, le=10.0)
    carry_funding_threshold_bps: float = Field(default=0.80, ge=0.0, le=50.0)
    take_profit_pct: float = Field(default=1.40, ge=0.1, le=50.0)
    stop_loss_pct: float = Field(default=1.10, ge=0.1, le=50.0)
    exit_on_reversal: bool = True


class BotStrategyRulesUpdate(BaseModel):
    lookback_ticks: int | None = Field(default=None, ge=2, le=30)
    entry_threshold_pct: float | None = Field(default=None, ge=0.01, le=10.0)
    carry_funding_threshold_bps: float | None = Field(default=None, ge=0.0, le=50.0)
    take_profit_pct: float | None = Field(default=None, ge=0.1, le=50.0)
    stop_loss_pct: float | None = Field(default=None, ge=0.1, le=50.0)
    exit_on_reversal: bool | None = None


class BotState(BaseModel):
    bot_id: str
    name: str
    strategy_type: str
    asset: Literal["BTC-PERP", "ETH-PERP"]
    direction: Direction
    position_size_usd: float  # Current mark-to-market notional (always >= 0)
    quantity: float  # Unsigned base asset units
    entry_price: float
    risk_limit_usd: float
    status: BotStatus
    signal_frequency_sec: int = Field(ge=2, le=120)
    default_order_size_usd: float = Field(ge=1000.0, le=200000.0)
    expected_edge_bps: float = Field(ge=1.0, le=500.0)
    rules: BotStrategyRules = Field(default_factory=BotStrategyRules)
    unrealized_pnl_usd: float = 0.0
    realized_pnl_usd: float = 0.0
    fees_paid_usd: float = 0.0
    funding_paid_usd: float = 0.0
    individual_utilization_pct: float = 0.0
    last_signal_ts: float = 0.0
    last_signal_sim_sec: int = 0
    last_signal_action: SignalAction = SignalAction.HOLD
    last_signal_reason: str = "Awaiting next simulation clock evaluation"
    signals_allowed: int = 0
    signals_reduced: int = 0
    signals_delayed: int = 0
    signals_blocked: int = 0
    signals_hold: int = 0


class BotConfigUpdate(BaseModel):
    direction: Direction | None = None
    position_size_usd: float | None = Field(default=None, ge=0.0, le=500000.0)
    entry_price: float | None = Field(default=None, gt=0.0)
    risk_limit_usd: float | None = Field(default=None, ge=5000.0, le=500000.0)
    status: BotStatus | None = None
    signal_frequency_sec: int | None = Field(default=None, ge=2, le=120)
    default_order_size_usd: float | None = Field(default=None, ge=1000.0, le=200000.0)
    expected_edge_bps: float | None = Field(default=None, ge=1.0, le=500.0)
    rules: BotStrategyRulesUpdate | None = None


class ManualPosition(BaseModel):
    position_id: str
    label: str
    asset: Literal["BTC-PERP", "ETH-PERP"]
    direction: Direction
    position_size_usd: float
    quantity: float
    entry_price: float
    unrealized_pnl_usd: float = 0.0
    attributed: bool = False


class ManualPositionCreate(BaseModel):
    label: str = Field(min_length=2, max_length=80)
    asset: Literal["BTC-PERP", "ETH-PERP"]
    direction: Direction
    position_size_usd: float = Field(gt=0.0, le=500000.0)
    entry_price: float | None = Field(default=None, gt=0.0)


class ManualPositionUpdate(BaseModel):
    label: str | None = None
    direction: Direction | None = None
    position_size_usd: float | None = Field(default=None, ge=0.0, le=500000.0)
    entry_price: float | None = Field(default=None, gt=0.0)


class RiskPolicy(BaseModel):
    max_gross_exposure_usd: float = 360000.0
    max_net_btc_exposure_usd: float = 200000.0
    max_net_eth_exposure_usd: float = 140000.0
    max_correlated_directional_usd: float = 240000.0
    max_margin_utilization_pct: float = 70.0
    max_price_deviation_pct: float = 1.25
    max_signal_age_sec: float = 15.0
    max_slippage_bps: float = 35.0
    max_execution_cost_bps: float = 45.0
    crash_brake_active: bool = False
    crash_brake_reason: str = ""
    crash_brake_drawdown_trigger_pct: float = 4.5
    crash_brake_vol_trigger_pct: float = 120.0
    btc_eth_correlation: float = 0.82
    use_correlation_risk: bool = True
    initial_margin_rate: float = 0.10
    maintenance_margin_rate: float = 0.05


class RiskPolicyUpdate(BaseModel):
    max_gross_exposure_usd: float | None = Field(default=None, ge=50000.0, le=2000000.0)
    max_net_btc_exposure_usd: float | None = Field(default=None, ge=20000.0, le=1000000.0)
    max_net_eth_exposure_usd: float | None = Field(default=None, ge=20000.0, le=1000000.0)
    max_correlated_directional_usd: float | None = Field(default=None, ge=30000.0, le=1000000.0)
    max_margin_utilization_pct: float | None = Field(default=None, ge=20.0, le=95.0)
    max_price_deviation_pct: float | None = Field(default=None, ge=0.1, le=10.0)
    max_signal_age_sec: float | None = Field(default=None, ge=1.0, le=120.0)
    max_slippage_bps: float | None = Field(default=None, ge=5.0, le=300.0)
    crash_brake_active: bool | None = None
    crash_brake_drawdown_trigger_pct: float | None = Field(default=None, ge=1.0, le=25.0)
    crash_brake_vol_trigger_pct: float | None = Field(default=None, ge=60.0, le=400.0)
    btc_eth_correlation: float | None = Field(default=None, ge=-0.99, le=0.99)
    use_correlation_risk: bool | None = None


class GuardrailImpactReport(BaseModel):
    worst_case_scenario_id: str
    baseline_crash_drawdown_pct: float
    guarded_crash_drawdown_pct: float
    drawdown_improvement_pct: float
    baseline_crash_ending_equity_usd: float
    guarded_crash_ending_equity_usd: float
    crash_capital_saved_usd: float
    baseline_calm_net_pnl_usd: float
    guarded_calm_net_pnl_usd: float
    calm_opportunity_cost_usd: float
    calm_opportunity_cost_pct: float
    summary_verdict: str


class Guardrail(BaseModel):
    guardrail_id: str
    title: str
    description: str
    rule_type: GuardrailRuleType
    threshold_value: float
    secondary_threshold: float | None = None
    unit: str
    status: GuardrailStatus
    proposed_by: str
    rationale: str
    estimated_risk_reduction_pct: float
    impact_report: GuardrailImpactReport | None = None
    created_at: float
    reviewed_at: float | None = None
    reviewed_by: str | None = None


class AssetExposureSummary(BaseModel):
    asset: Literal["BTC-PERP", "ETH-PERP"]
    strategy_long_usd: float
    strategy_short_usd: float
    manual_long_usd: float
    manual_short_usd: float
    total_long_usd: float
    total_short_usd: float
    net_exposure_usd: float
    gross_exposure_usd: float
    net_cap_usd: float
    net_cap_utilization_pct: float
    contributing_bots: list[str]


class RiskWarning(BaseModel):
    warning_id: str
    severity: Literal["WARN", "CRITICAL"]
    category: str
    title: str
    explanation: str
    metric_actual: float
    metric_limit: float
    utilization_pct: float


class StrategyExposureRow(BaseModel):
    source_id: str
    source_name: str
    attributed: bool
    asset: Literal["BTC-PERP", "ETH-PERP"]
    direction: Direction
    long_usd: float
    short_usd: float
    net_usd: float
    gross_usd: float
    individual_limit_usd: float | None = None
    individual_utilization_pct: float | None = None
    individual_status: Literal["PASS", "BREACH", "UNATTRIBUTED"]
    share_of_gross_pct: float


class CollisionArithmeticItem(BaseModel):
    metric_id: str
    label: str
    formula: str
    arithmetic_expression: str
    result_usd: float
    cap_usd: float
    headroom_usd: float
    utilization_pct: float
    contributing_positions: list[str]


class CollisionReport(BaseModel):
    assets: list[AssetExposureSummary]
    strategy_attributed_gross_usd: float
    unattributed_manual_gross_usd: float
    total_gross_exposure_usd: float
    gross_cap_usd: float
    gross_cap_utilization_pct: float
    use_correlation_risk: bool = True
    effective_correlation: float
    correlated_directional_exposure_usd: float
    correlated_cap_usd: float
    correlated_cap_utilization_pct: float
    margin_utilization_pct: float
    margin_cap_pct: float
    illusion_of_safety_detected: bool
    max_individual_bot_utilization_pct: float
    strategy_breakdown: list[StrategyExposureRow] = []
    arithmetic_breakdown: list[CollisionArithmeticItem] = []
    warnings: list[RiskWarning]


class IncomingSignal(BaseModel):
    signal_id: str
    bot_id: str
    bot_name: str
    asset: Literal["BTC-PERP", "ETH-PERP"]
    action: SignalAction = SignalAction.BUY
    direction: Direction
    requested_notional_usd: float
    reference_price: float
    created_at: float
    expires_at: float
    expected_edge_bps: float
    rule_reason: str = ""
    source: Literal["AUTO", "MANUAL_PROBE"] = "AUTO"


class SignalProbeRequest(BaseModel):
    bot_id: str
    action: SignalAction | None = None
    direction: Direction
    requested_notional_usd: float = Field(ge=0.0, le=300000.0)
    price_offset_pct: float = Field(default=0.0, ge=-15.0, le=15.0)
    signal_age_sec: float = Field(default=0.5, ge=0.0, le=120.0)
    ttl_sec: float = Field(default=20.0, ge=-10.0, le=300.0)
    expected_edge_bps: float | None = Field(default=None, ge=0.0, le=500.0)


class RuleCheckResult(BaseModel):
    rule_id: str
    label: str
    status: RuleStatus
    actual_value: str
    threshold_value: str
    headroom_usd: float | None = None
    detail: str


class ArbitrationDecision(BaseModel):
    decision_id: str
    signal: IncomingSignal
    outcome: DecisionOutcome
    approved_notional_usd: float
    fill_price: float | None = None
    estimated_fee_usd: float
    estimated_slippage_bps: float
    estimated_funding_impact_bps: float
    total_cost_bps: float
    reason: str
    primary_constraint: str
    arithmetic_summary: str = ""
    contributing_positions: list[str] = []
    rule_checks: list[RuleCheckResult]
    decided_at: float
    re_evaluated_from_delay: bool = False


class DelayedSignalEntry(BaseModel):
    signal: IncomingSignal
    delayed_since: float
    delay_reason: str
    retry_count: int
    last_checked_at: float


class FundingAssetBreakdown(BaseModel):
    asset: Literal["BTC-PERP", "ETH-PERP"]
    long_notional_usd: float
    short_notional_usd: float
    net_notional_usd: float
    gross_notional_usd: float
    simulated_rate_8h_bps: float
    simulated_rate_interval_bps: float
    annualized_apr_pct: float
    estimated_funding_transfer_usd: float  # Positive = receive, Negative = pay
    estimated_close_fee_usd: float
    estimated_slippage_usd: float
    estimated_slippage_bps: float
    total_projected_friction_usd: float


class FundingClockState(BaseModel):
    simulated_notice: str = "SIMULATED FUNDING SCHEDULE & RATES — NOT LIVE EXCHANGE DATA"
    interval_seconds: int = 120  # Interactive sim cycle representing 8h institutional funding window
    funding_period_label: str = "8h Simulated Window"
    countdown_seconds: int = 120
    settlement_count: int = 0
    last_settlement_ts: float | None = None
    last_settlement_net_usd: float = 0.0
    total_funding_settled_usd: float = 0.0
    total_fees_paid_usd: float = 0.0
    total_slippage_cost_usd: float = 0.0
    assets: list[FundingAssetBreakdown]
    net_projected_funding_usd: float
    total_projected_close_fees_usd: float
    total_projected_slippage_usd: float


class FundingConfigUpdate(BaseModel):
    interval_seconds: int | None = Field(default=None, ge=15, le=28800)
    countdown_seconds: int | None = Field(default=None, ge=0, le=28800)
    btc_funding_rate_8h_bps: float | None = Field(default=None, ge=-250.0, le=250.0)
    eth_funding_rate_8h_bps: float | None = Field(default=None, ge=-250.0, le=250.0)
    taker_fee_bps: float | None = Field(default=None, ge=0.0, le=50.0)


class PortfolioAccountState(BaseModel):
    initial_capital_usd: float
    cash_balance_usd: float
    unrealized_pnl_usd: float
    realized_pnl_usd: float
    equity_usd: float
    peak_equity_usd: float
    max_drawdown_pct: float
    current_drawdown_pct: float
    used_margin_usd: float
    available_margin_usd: float
    margin_utilization_pct: float
    leverage: float


class BlackSwanConfig(BaseModel):
    btc_crash_pct: float = Field(default=28.0, ge=0.0, le=75.0)
    eth_crash_pct: float = Field(default=34.0, ge=0.0, le=80.0)
    crash_speed_steps: int = Field(default=30, ge=5, le=80)
    volatility_pct: float = Field(default=185.0, ge=40.0, le=380.0)
    funding_shock_bps: float = Field(default=-65.0, ge=-200.0, le=200.0)
    slippage_shock_bps: float = Field(default=75.0, ge=0.0, le=300.0)
    calm_steps: int = Field(default=10, ge=0, le=25)
    btc_eth_correlation: float = Field(default=0.92, ge=0.40, le=0.99)
    seed: int = Field(default=42, ge=1, le=99999)


class BlackSwanStepPoint(BaseModel):
    step: int
    phase: Literal["CALM", "CRASH", "AFTERSHOCK"] = "CRASH"
    btc_price: float
    eth_price: float
    volatility_pct: float = 52.0
    funding_rate_8h_bps: float = 1.5
    slippage_bps: float = 3.5
    unprotected_equity: float
    protected_equity: float
    baseline_protected_equity: float | None = None
    unprotected_pnl_usd: float = 0.0
    protected_pnl_usd: float = 0.0
    unprotected_drawdown_pct: float
    protected_drawdown_pct: float
    baseline_protected_drawdown_pct: float | None = None
    unprotected_exposure_usd: float
    protected_exposure_usd: float
    baseline_protected_exposure_usd: float | None = None
    unprotected_liquidated: bool
    protected_crash_brake: bool
    event_note: str | None = None


class BlackSwanFleetSummary(BaseModel):
    fleet_name: str
    starting_equity_usd: float
    calm_end_equity_usd: float = 0.0
    ending_equity_usd: float
    calm_pnl_usd: float = 0.0
    crash_pnl_usd: float = 0.0
    net_pnl_usd: float
    net_pnl_pct: float
    max_drawdown_pct: float
    peak_exposure_usd: float
    ending_exposure_usd: float
    signals_received: int
    signals_allowed: int
    signals_reduced: int
    signals_delayed: int
    signals_blocked: int
    fills_executed: int = 0
    liquidated: bool
    liquidation_step: int | None = None
    fees_paid_usd: float = 0.0
    slippage_cost_usd: float = 0.0
    fees_and_slippage_usd: float
    funding_net_usd: float
    realized_pnl_usd: float = 0.0
    unrealized_pnl_usd: float = 0.0


class BlackSwanDecisionLog(BaseModel):
    step: int
    phase: Literal["CALM", "CRASH", "AFTERSHOCK"] = "CRASH"
    bot_name: str
    asset: str
    action: str = "BUY"
    direction: str
    requested_usd: float
    unprotected_action: str
    unprotected_fill_usd: float
    unprotected_fill_price: float | None = None
    unprotected_fee_usd: float = 0.0
    unprotected_slippage_usd: float = 0.0
    protected_action: str
    protected_fill_usd: float
    protected_fill_price: float | None = None
    protected_fee_usd: float = 0.0
    protected_slippage_usd: float = 0.0
    protected_reason: str


class BlackSwanResult(BaseModel):
    run_id: str
    status: Literal["IDLE", "RUNNING", "COMPLETED"]
    config: BlackSwanConfig
    current_step: int
    total_steps: int
    calm_steps: int = 0
    steps: list[BlackSwanStepPoint]
    unprotected_summary: BlackSwanFleetSummary | None = None
    protected_summary: BlackSwanFleetSummary | None = None
    baseline_protected_summary: BlackSwanFleetSummary | None = None
    active_guardrail_titles: list[str] = []
    decision_comparisons: list[BlackSwanDecisionLog] = []
    profit_sacrificed_calm_usd: float = 0.0
    losses_avoided_crash_usd: float = 0.0
    capital_saved_usd: float = 0.0
    drawdown_reduction_pct: float = 0.0
    guardrail_delta_usd: float = 0.0
    guardrail_drawdown_reduction_pct: float = 0.0


class RedTeamConfig(BaseModel):
    population_size: int = Field(default=16, ge=8, le=32)
    generations: int = Field(default=10, ge=3, le=25)
    mutation_rate: float = Field(default=0.25, ge=0.05, le=0.60)
    seed: int = Field(default=101, ge=1, le=99999)
    # Bounds
    min_crash_depth_pct: float = Field(default=10.0, ge=5.0, le=30.0)
    max_crash_depth_pct: float = Field(default=52.0, ge=15.0, le=70.0)
    min_crash_speed_steps: int = Field(default=6, ge=5, le=20)
    max_crash_speed_steps: int = Field(default=48, ge=15, le=80)
    min_volatility_pct: float = Field(default=75.0, ge=50.0, le=150.0)
    max_volatility_pct: float = Field(default=300.0, ge=120.0, le=400.0)
    min_funding_rate_bps: float = Field(default=-120.0, ge=-200.0, le=0.0)
    max_funding_rate_bps: float = Field(default=120.0, ge=0.0, le=200.0)
    min_slippage_bps: float = Field(default=8.0, ge=2.0, le=50.0)
    max_slippage_bps: float = Field(default=180.0, ge=30.0, le=300.0)


class RedTeamFitnessBreakdown(BaseModel):
    drawdown_component: float
    margin_strain_component: float
    funding_bleed_component: float
    breach_component: float
    realism_penalty: float
    realism_notes: list[str] = []


class RedTeamCandidate(BaseModel):
    candidate_id: str
    generation: int
    crash_depth_pct: float
    crash_speed_steps: int
    volatility_pct: float
    funding_rate_bps: float
    slippage_bps: float
    btc_eth_correlation: float
    worst_case_score: float
    protected_drawdown_pct: float
    peak_margin_util_pct: float
    ending_equity_usd: float
    funding_bleed_usd: float
    breach_count: int
    fitness_breakdown: RedTeamFitnessBreakdown | None = None
    scenario_path: list[float]  # Equity curve path for top scenarios


class RedTeamGenerationStats(BaseModel):
    generation: int
    best_score: float
    mean_score: float
    worst_drawdown_pct: float
    best_candidate_id: str


class RedTeamGenerationDetail(BaseModel):
    generation: int
    candidates: list[RedTeamCandidate]


class RedTeamResult(BaseModel):
    run_id: str
    status: Literal["IDLE", "RUNNING", "COMPLETED"]
    config: RedTeamConfig
    current_generation: int
    total_generations: int
    fitness_formula: str = (
        "Score = (2.2 × MaxDD%) + (0.45 × max(0, PeakMargin% - 35)) "
        "+ (2.0 × FundingBleed%) + (1.8 × CapBreaches) - RealismPenalty"
    )
    realism_constraints: list[str] = [
        "Vol-to-Crash Floor: min_vol = 60% + 2.2×CrashDepth% + 18×max(0, DropPerStep - 1.2%)",
        "Liquidity-to-Vol Floor: min_slippage = 5 bps + 0.20×max(0, Vol% - 60%)",
        "Crash Velocity Cap: DropPerStep > 5.5%/step incurs steep velocity penalty",
    ]
    generation_history: list[RedTeamGenerationStats]
    generations_detail: list[RedTeamGenerationDetail] = []
    top_candidates: list[RedTeamCandidate]
    latest_candidates: list[RedTeamCandidate]
    worst_case_scenario: RedTeamCandidate | None = None
    proposed_guardrail_id: str | None = None


class AuditLogEntry(BaseModel):
    log_id: int
    timestamp: float
    iso_time: str
    category: str
    severity: Literal["INFO", "WARN", "CRITICAL"]
    source: str
    asset: str
    summary: str
    reason: str
    metadata: dict[str, Any] = {}


class DemoState(BaseModel):
    active: bool = False
    current_step: int = 1
    completed_steps: list[int] = []
    funding_probe_decision_id: str | None = None
    step_note: str = ""


class ConductorSnapshot(BaseModel):
    data_mode: str = "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA"
    market_data_mode: Literal["SIMULATED", "LIVE_DELTA"] = "SIMULATED"
    feed_status: str = "SIMULATED_WALK"
    feed_last_updated: float | None = None
    feed_exchange_source: str = "SIMULATED_LOCAL"
    tick_count: int
    sim_elapsed_sec: int = 0
    sim_clock_iso: str = "2026-01-01T00:00:00Z"
    sim_running: bool
    sim_speed: float
    timestamp: float
    account: PortfolioAccountState
    assets: list[AssetState]
    market_history: list[MarketTickPoint]
    bots: list[BotState]
    manual_positions: list[ManualPosition]
    policy: RiskPolicy
    collision: CollisionReport
    recent_decisions: list[ArbitrationDecision]
    delayed_queue: list[DelayedSignalEntry]
    funding: FundingClockState
    black_swan: BlackSwanResult
    red_team: RedTeamResult
    guardrails: list[Guardrail]
    audit_logs: list[AuditLogEntry]
    demo: DemoState = Field(default_factory=DemoState)
