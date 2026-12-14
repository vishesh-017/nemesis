from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


DecisionAction = Literal["ALLOW", "RESIZE", "HEDGE", "DELAY", "BLOCK"]
CapitalMode = Literal["ALLOCATED_BUDGET", "DELTA_WALLET"]


class RiskLimitsConfig(BaseModel):
    max_correlated_cluster_usd: float = Field(default=32000.0, ge=2000.0, le=2000000.0)
    max_gross_exposure_usd: float = Field(default=55000.0, ge=2000.0, le=5000000.0)
    max_margin_utilization_pct: float = Field(default=70.0, ge=10.0, le=95.0)
    max_l2_slippage_bps: float = Field(default=25.0, ge=1.0, le=200.0)
    volatility_hedge_trigger_pct: float = Field(default=75.0, ge=20.0, le=300.0)
    max_signal_age_sec: float = Field(default=15.0, ge=1.0, le=120.0)
    crash_brake_active: bool = False


class RiskLimitsUpdate(BaseModel):
    max_correlated_cluster_usd: float | None = Field(default=None, ge=2000.0, le=2000000.0)
    max_gross_exposure_usd: float | None = Field(default=None, ge=2000.0, le=5000000.0)
    max_margin_utilization_pct: float | None = Field(default=None, ge=10.0, le=95.0)
    max_l2_slippage_bps: float | None = Field(default=None, ge=1.0, le=200.0)
    volatility_hedge_trigger_pct: float | None = Field(default=None, ge=20.0, le=300.0)
    max_signal_age_sec: float | None = Field(default=None, ge=1.0, le=120.0)
    crash_brake_active: bool | None = None


class CapitalConfigUpdate(BaseModel):
    capital_mode: CapitalMode
    allocated_budget_usd: float | None = Field(default=None, ge=0.0, le=2000000.0)


class LiveTickerInfo(BaseModel):
    product_id: int
    symbol: str
    description: str
    underlying: str
    mark_price: float
    spot_price: float
    best_bid: float
    best_ask: float
    spread_bps: float
    funding_rate_pct: float
    funding_rate_8h_bps: float
    change_24h_pct: float
    turnover_usd: float
    oi_value_usd: float
    contract_value: float
    tick_size: float
    realized_vol_pct: float = 45.0
    rsi_14: float = 50.0
    momentum_pct: float = 0.0
    beta_to_btc: float = 1.0
    recent_closes: list[float] = Field(default_factory=list)


class ActivePositionSlot(BaseModel):
    slot_id: str
    name: str
    source_type: Literal["BOT", "MANUAL", "DELTA_LIVE"]
    strategy_tag: str
    symbol: str
    direction: Literal["LONG", "SHORT"]
    notional_usd: float
    contracts: int
    entry_price: float
    mark_price: float
    risk_limit_usd: float
    status: Literal["ACTIVE", "PAUSED"] = "ACTIVE"
    unrealized_pnl_usd: float = 0.0
    individual_utilization_pct: float = 0.0


class SlotUpdateRequest(BaseModel):
    symbol: str | None = None
    direction: Literal["LONG", "SHORT"] | None = None
    notional_usd: float | None = Field(default=None, ge=0.0, le=1000000.0)
    risk_limit_usd: float | None = Field(default=None, ge=1000.0, le=1000000.0)
    status: Literal["ACTIVE", "PAUSED"] | None = None


class SlotCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    source_type: Literal["BOT", "MANUAL"] = "MANUAL"
    strategy_tag: str = "Discretionary Order"
    symbol: str = "BTCUSD"
    direction: Literal["LONG", "SHORT"] = "LONG"
    notional_usd: float = Field(default=4000.0, ge=100.0, le=500000.0)
    risk_limit_usd: float = Field(default=12000.0, ge=1000.0, le=500000.0)


class TradeEvaluationRequest(BaseModel):
    source: str = "Manual Order"
    symbol: str = "BTCUSD"
    side: Literal["BUY", "SELL"] = "BUY"
    requested_usd: float = Field(default=10000.0, ge=50.0, le=1000000.0)
    order_type: Literal["market_order", "limit_order"] = "market_order"
    expected_edge_bps: float = Field(default=22.0, ge=0.0, le=500.0)
    signal_age_sec: float = Field(default=1.2, ge=0.0, le=120.0)
    market_stress_multiplier: float = Field(default=1.0, ge=0.5, le=4.0)


class WebhookSignalPayload(BaseModel):
    strategy: str = "TradingView Alert"
    symbol: str = "BTCUSD"
    action: Literal["BUY", "SELL", "CLOSE"] = "BUY"
    notional_usd: float = Field(default=8000.0, ge=50.0, le=1000000.0)
    expected_edge_bps: float = Field(default=24.0, ge=0.0, le=500.0)
    auto_execute_paper: bool = False


class RuleEvaluationItem(BaseModel):
    rule_id: str
    label: str
    status: Literal["PASS", "WARN", "FAIL"]
    actual: str
    limit: str
    detail: str


class SignedDeltaOrderPreview(BaseModel):
    endpoint: str
    symbol: str
    payload: dict[str, Any]
    body_json: str
    headers_masked: dict[str, str]
    signature_preimage_preview: str


class TradeEvaluationResult(BaseModel):
    evaluation_id: str
    timestamp_iso: str
    source: str
    symbol: str
    side: Literal["BUY", "SELL"]
    order_type: str
    requested_usd: float
    requested_contracts: int
    approved_usd: float
    approved_contracts: int
    action: DecisionAction
    headline: str
    ai_reasoning: str
    before_correlated_usd: float
    after_correlated_usd: float
    before_margin_util_pct: float
    after_margin_util_pct: float
    before_var_95_usd: float
    after_var_95_usd: float
    orderbook: dict[str, Any]
    fee_bps: float
    slippage_bps: float
    funding_cost_bps: float
    total_cost_bps: float
    expected_edge_bps: float
    rules: list[RuleEvaluationItem]
    signed_primary_order: SignedDeltaOrderPreview | None = None
    recommended_hedge_order: SignedDeltaOrderPreview | None = None
    hedge_explanation: str | None = None
    execution_status: Literal["PENDING_ACTION", "PAPER_EXECUTED", "LIVE_DISPATCHED", "REJECTED", "BLOCKED"] = "PENDING_ACTION"
    live_delta_response: dict[str, Any] | None = None


class PortfolioExposureReport(BaseModel):
    effective_capital_usd: float
    gross_exposure_usd: float
    gross_cap_usd: float
    gross_utilization_pct: float
    beta_adjusted_net_btc_usd: float
    correlated_cluster_usd: float
    correlated_cap_usd: float
    correlated_utilization_pct: float
    used_margin_usd: float
    available_margin_usd: float
    margin_utilization_pct: float
    portfolio_var_95_24h_usd: float
    max_individual_bot_util_pct: float
    illusion_of_safety_detected: bool
    warnings: list[str]
    asset_breakdown: list[dict[str, Any]]
    empirical_correlations: dict[str, float]


class StressTestRequest(BaseModel):
    btc_drop_pct: float = Field(default=22.0, ge=0.0, le=70.0)
    volatility_spike_mult: float = Field(default=2.2, ge=1.0, le=5.0)
    correlation_override: float = Field(default=0.95, ge=0.1, le=0.99)
    funding_shock_bps: float = Field(default=-45.0, ge=-200.0, le=200.0)
    slippage_shock_bps: float = Field(default=40.0, ge=0.0, le=250.0)
    steps: int = Field(default=24, ge=8, le=60)


class StressTestResult(BaseModel):
    config: StressTestRequest
    starting_equity_usd: float
    unprotected_ending_usd: float
    unprotected_max_dd_pct: float
    protected_ending_usd: float
    protected_max_dd_pct: float
    capital_saved_usd: float
    drawdown_reduced_pct: float
    actions_taken: list[str]
    curve: list[dict[str, Any]]


class AuditRecord(BaseModel):
    record_id: str
    iso_time: str
    category: str
    severity: Literal["INFO", "WARN", "CRITICAL"]
    symbol: str
    summary: str
    detail: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeltaBusinessImpact(BaseModel):
    total_signals_inspected: int
    orders_allowed: int
    orders_resized: int
    hedges_recommended: int
    orders_blocked: int
    live_api_dispatches: int
    estimated_drawdown_saved_usd: float
    estimated_slippage_saved_usd: float
    trader_survival_score_pct: float
    value_thesis: str


class TerminalStateSnapshot(BaseModel):
    product: str = "NEMESIS"
    delta_base_url: str
    delta_auth_connected: bool
    delta_auth_error: str | None = None
    delta_user_id: int | None = None
    real_wallet_equity_usd: float
    real_available_balance_usd: float
    real_balances: list[dict[str, Any]]
    real_open_positions: list[dict[str, Any]]
    real_open_orders: list[dict[str, Any]]
    capital_mode: CapitalMode
    allocated_budget_usd: float
    limits: RiskLimitsConfig
    tickers: list[LiveTickerInfo]
    empirical_correlations: dict[str, float]
    candle_resolution: str
    last_market_sync_iso: str
    positions: list[ActivePositionSlot]
    exposure: PortfolioExposureReport
    latest_evaluation: TradeEvaluationResult | None = None
    recent_evaluations: list[TradeEvaluationResult] = Field(default_factory=list)
    stress_test: StressTestResult | None = None
    business_impact: DeltaBusinessImpact
    audit_logs: list[AuditRecord] = Field(default_factory=list)
