from __future__ import annotations

import copy
import math
import random
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .arbitration import arbitrate_signal
from .black_swan import run_black_swan_sync, step_black_swan_generator
from .collision import compute_collision_report, compute_effective_caps
from .database import DatabaseStore
from .funding import compute_funding_clock_state
from .models import (
    ArbitrationDecision,
    AssetState,
    AuditLogEntry,
    BlackSwanConfig,
    BlackSwanResult,
    BotConfigUpdate,
    BotState,
    BotStatus,
    ConductorSnapshot,
    DecisionOutcome,
    DelayedSignalEntry,
    Direction,
    FundingConfigUpdate,
    Guardrail,
    GuardrailStatus,
    IncomingSignal,
    ManualPosition,
    ManualPositionCreate,
    ManualPositionUpdate,
    MarketTickPoint,
    RedTeamConfig,
    RedTeamResult,
    RiskPolicy,
    RiskPolicyUpdate,
    SignalProbeRequest,
)
from .portfolio_math import (
    apply_fill_to_bot,
    compute_account_state,
    reprice_positions,
    settle_funding_on_fleet,
)
from .red_team import (
    propose_guardrail_from_worst_case,
    run_red_team_sync,
    step_red_team_generator,
)


def _iso_now(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class SimulationEngine:
    """Central event-driven simulation engine for CONDUCTOR."""

    def __init__(self, db_path: str | Path) -> None:
        self._lock = threading.RLock()
        self.db = DatabaseStore(db_path)
        self._rng = random.Random(2026)

        self.initial_capital_usd: float = 250000.0
        self.cash_balance_usd: float = 250000.0
        self.peak_equity_usd: float = 250000.0
        self.max_drawdown_pct: float = 0.0
        self.tick_count: int = 0
        self.sim_running: bool = True
        self.sim_speed: float = 1.0

        self.assets: dict[str, AssetState] = {}
        self.bots: list[BotState] = []
        self.manual_positions: list[ManualPosition] = []
        self.policy: RiskPolicy = RiskPolicy()
        self.market_history: list[MarketTickPoint] = []
        self.delayed_queue: list[DelayedSignalEntry] = []
        self.recent_decisions: list[ArbitrationDecision] = []
        self.guardrails: list[Guardrail] = []

        self.funding_interval_seconds: int = 120
        self.funding_countdown_seconds: int = 120
        self.funding_settlement_count: int = 0
        self.last_funding_settlement_ts: float | None = None
        self.last_funding_settlement_net_usd: float = 0.0
        self.total_funding_settled_usd: float = 0.0
        self.total_fees_paid_usd: float = 0.0
        self.total_slippage_cost_usd: float = 0.0

        self.black_swan_result: BlackSwanResult = BlackSwanResult(
            run_id="bs_idle",
            status="IDLE",
            config=BlackSwanConfig(),
            current_step=0,
            total_steps=0,
            steps=[],
        )
        self.red_team_result: RedTeamResult = RedTeamResult(
            run_id="rt_idle",
            status="IDLE",
            config=RedTeamConfig(),
            current_generation=0,
            total_generations=0,
            generation_history=[],
            top_candidates=[],
            latest_candidates=[],
        )

        self._last_collision_warn_keys: set[str] = set()

        loaded = self._try_load_from_db()
        if not loaded:
            self._init_defaults(log_reset=False)
            self._log(
                category="SYSTEM_INIT",
                severity="INFO",
                source="CONDUCTOR_ENGINE",
                asset="PORTFOLIO",
                summary="Simulation engine initialized with 4 strategy bots and $250,000 capital",
                reason="Simulated environment initialized. No live exchange connection or real orders.",
                metadata={"initial_capital_usd": self.initial_capital_usd},
            )
            self._persist_state()

    def _init_defaults(self, log_reset: bool = False) -> None:
        now = time.time()
        self._rng = random.Random(2026)
        self.initial_capital_usd = 250000.0
        self.cash_balance_usd = 250000.0
        self.peak_equity_usd = 250000.0
        self.max_drawdown_pct = 0.0
        self.tick_count = 0
        self.sim_running = True
        self.sim_speed = 1.0

        self.assets = {
            "BTC-PERP": AssetState(
                symbol="BTC-PERP",
                mark_price=94500.0,
                index_price=94485.0,
                bid_price=94466.92,
                ask_price=94533.08,
                volatility_ann_pct=52.0,
                funding_rate_8h_bps=1.5,
                taker_fee_bps=5.0,
                maker_fee_bps=2.0,
                base_slippage_bps=3.5,
                session_open_price=93900.0,
                change_pct=0.64,
            ),
            "ETH-PERP": AssetState(
                symbol="ETH-PERP",
                mark_price=3320.0,
                index_price=3319.5,
                bid_price=3318.51,
                ask_price=3321.49,
                volatility_ann_pct=68.0,
                funding_rate_8h_bps=1.2,
                taker_fee_bps=5.0,
                maker_fee_bps=2.0,
                base_slippage_bps=4.5,
                session_open_price=3295.0,
                change_pct=0.76,
            ),
        }

        self.policy = RiskPolicy()
        self.bots = [
            BotState(
                bot_id="btc_trend_follower",
                name="BTC Trend Follower",
                strategy_type="Momentum / Trend Following",
                asset="BTC-PERP",
                direction=Direction.LONG,
                position_size_usd=80000.0,
                quantity=round(80000.0 / 94500.0, 8),
                entry_price=93800.0,
                risk_limit_usd=120000.0,
                status=BotStatus.ACTIVE,
                signal_frequency_sec=8,
                default_order_size_usd=25000.0,
                expected_edge_bps=22.0,
                last_signal_ts=now - 3.0,
            ),
            BotState(
                bot_id="btc_dip_buyer",
                name="BTC Dip Buyer",
                strategy_type="Mean Reversion / Pullback",
                asset="BTC-PERP",
                direction=Direction.LONG,
                position_size_usd=65000.0,
                quantity=round(65000.0 / 94500.0, 8),
                entry_price=94100.0,
                risk_limit_usd=100000.0,
                status=BotStatus.ACTIVE,
                signal_frequency_sec=10,
                default_order_size_usd=22000.0,
                expected_edge_bps=20.0,
                last_signal_ts=now - 5.0,
            ),
            BotState(
                bot_id="eth_volatility_strategy",
                name="ETH Volatility Strategy",
                strategy_type="Vol Breakout / Gamma Capture",
                asset="ETH-PERP",
                direction=Direction.LONG,
                position_size_usd=60000.0,
                quantity=round(60000.0 / 3320.0, 8),
                entry_price=3290.0,
                risk_limit_usd=90000.0,
                status=BotStatus.ACTIVE,
                signal_frequency_sec=12,
                default_order_size_usd=18000.0,
                expected_edge_bps=24.0,
                last_signal_ts=now - 6.0,
            ),
            BotState(
                bot_id="btc_carry_strategy",
                name="BTC Carry Strategy",
                strategy_type="Perp Funding Basis Carry",
                asset="BTC-PERP",
                direction=Direction.SHORT,
                position_size_usd=20000.0,
                quantity=round(20000.0 / 94500.0, 8),
                entry_price=94600.0,
                risk_limit_usd=80000.0,
                status=BotStatus.ACTIVE,
                signal_frequency_sec=15,
                default_order_size_usd=15000.0,
                expected_edge_bps=18.0,
                last_signal_ts=now - 7.0,
            ),
        ]

        self.manual_positions = [
            ManualPosition(
                position_id="manual_btc_desk",
                label="Discretionary Desk Long",
                asset="BTC-PERP",
                direction=Direction.LONG,
                position_size_usd=35000.0,
                quantity=round(35000.0 / 94500.0, 8),
                entry_price=94250.0,
                attributed=False,
            )
        ]

        reprice_positions(self.bots, self.manual_positions, self.assets)
        acc = compute_account_state(
            self.initial_capital_usd,
            self.cash_balance_usd,
            self.peak_equity_usd,
            self.max_drawdown_pct,
            self.bots,
            self.manual_positions,
            self.policy,
        )
        self.peak_equity_usd = acc.peak_equity_usd
        self.max_drawdown_pct = acc.max_drawdown_pct

        self.funding_interval_seconds = 120
        self.funding_countdown_seconds = 120
        self.funding_settlement_count = 0
        self.last_funding_settlement_ts = None
        self.last_funding_settlement_net_usd = 0.0
        self.total_funding_settled_usd = 0.0
        self.total_fees_paid_usd = 0.0
        self.total_slippage_cost_usd = 0.0

        self.delayed_queue = []
        self.recent_decisions = []
        self.guardrails = []

        self.black_swan_result = BlackSwanResult(
            run_id="bs_idle",
            status="IDLE",
            config=BlackSwanConfig(),
            current_step=0,
            total_steps=0,
            steps=[],
        )
        self.red_team_result = RedTeamResult(
            run_id="rt_idle",
            status="IDLE",
            config=RedTeamConfig(),
            current_generation=0,
            total_generations=0,
            generation_history=[],
            top_candidates=[],
            latest_candidates=[],
        )

        coll = compute_collision_report(
            self.bots, self.manual_positions, self.assets, self.policy, acc, self.guardrails
        )
        self._last_collision_warn_keys = {w.warning_id for w in coll.warnings}

        # Seed initial market tick point cleanly
        self.market_history = [
            MarketTickPoint(
                tick=0,
                timestamp=now,
                btc_price=self.assets["BTC-PERP"].mark_price,
                eth_price=self.assets["ETH-PERP"].mark_price,
                btc_vol_pct=self.assets["BTC-PERP"].volatility_ann_pct,
                eth_vol_pct=self.assets["ETH-PERP"].volatility_ann_pct,
                equity=acc.equity_usd,
                gross_exposure_usd=coll.total_gross_exposure_usd,
                correlated_exposure_usd=coll.correlated_directional_exposure_usd,
            )
        ]

        if log_reset:
            self._log(
                category="SYSTEM_RESET",
                severity="INFO",
                source="OPERATOR",
                asset="PORTFOLIO",
                summary="Simulation state reset to baseline configuration",
                reason="All positions, market prices, funding clocks, guardrails, and simulation runs restored to initial state.",
            )

    def _try_load_from_db(self) -> bool:
        blob = self.db.load_state_blob("core_state")
        if not blob:
            return False
        try:
            self.initial_capital_usd = float(blob["initial_capital_usd"])
            self.cash_balance_usd = float(blob["cash_balance_usd"])
            self.peak_equity_usd = float(blob["peak_equity_usd"])
            self.max_drawdown_pct = float(blob["max_drawdown_pct"])
            self.tick_count = int(blob["tick_count"])
            self.sim_running = bool(blob.get("sim_running", True))
            self.sim_speed = float(blob.get("sim_speed", 1.0))
            self.assets = {
                k: AssetState.model_validate(v) for k, v in blob["assets"].items()
            }
            self.bots = [BotState.model_validate(b) for b in blob["bots"]]
            self.manual_positions = [
                ManualPosition.model_validate(m) for m in blob["manual_positions"]
            ]
            self.policy = RiskPolicy.model_validate(blob["policy"])
            self.market_history = [
                MarketTickPoint.model_validate(pt) for pt in blob.get("market_history", [])
            ]
            self.delayed_queue = [
                DelayedSignalEntry.model_validate(d) for d in blob.get("delayed_queue", [])
            ]
            self.funding_interval_seconds = int(blob.get("funding_interval_seconds", 120))
            self.funding_countdown_seconds = int(blob.get("funding_countdown_seconds", 120))
            self.funding_settlement_count = int(blob.get("funding_settlement_count", 0))
            self.last_funding_settlement_ts = blob.get("last_funding_settlement_ts")
            self.last_funding_settlement_net_usd = float(
                blob.get("last_funding_settlement_net_usd", 0.0)
            )
            self.total_funding_settled_usd = float(blob.get("total_funding_settled_usd", 0.0))
            self.total_fees_paid_usd = float(blob.get("total_fees_paid_usd", 0.0))
            self.total_slippage_cost_usd = float(blob.get("total_slippage_cost_usd", 0.0))

            if blob.get("black_swan_result"):
                self.black_swan_result = BlackSwanResult.model_validate(blob["black_swan_result"])
            if blob.get("red_team_result"):
                self.red_team_result = RedTeamResult.model_validate(blob["red_team_result"])

            self.recent_decisions = self.db.load_recent_decisions(limit=80)
            self.guardrails = self.db.load_guardrails()
            return True
        except Exception:
            return False

    def _persist_state(self) -> None:
        now = time.time()
        payload = {
            "initial_capital_usd": self.initial_capital_usd,
            "cash_balance_usd": self.cash_balance_usd,
            "peak_equity_usd": self.peak_equity_usd,
            "max_drawdown_pct": self.max_drawdown_pct,
            "tick_count": self.tick_count,
            "sim_running": self.sim_running,
            "sim_speed": self.sim_speed,
            "assets": {k: v.model_dump() for k, v in self.assets.items()},
            "bots": [b.model_dump() for b in self.bots],
            "manual_positions": [m.model_dump() for m in self.manual_positions],
            "policy": self.policy.model_dump(),
            "market_history": [pt.model_dump() for pt in self.market_history[-120:]],
            "delayed_queue": [d.model_dump() for d in self.delayed_queue],
            "funding_interval_seconds": self.funding_interval_seconds,
            "funding_countdown_seconds": self.funding_countdown_seconds,
            "funding_settlement_count": self.funding_settlement_count,
            "last_funding_settlement_ts": self.last_funding_settlement_ts,
            "last_funding_settlement_net_usd": self.last_funding_settlement_net_usd,
            "total_funding_settled_usd": self.total_funding_settled_usd,
            "total_fees_paid_usd": self.total_fees_paid_usd,
            "total_slippage_cost_usd": self.total_slippage_cost_usd,
            "black_swan_result": self.black_swan_result.model_dump(),
            "red_team_result": self.red_team_result.model_dump(),
        }
        self.db.save_state_blob("core_state", payload, now)

    def _log(
        self,
        category: str,
        severity: str,
        source: str,
        asset: str,
        summary: str,
        reason: str,
        metadata: dict[str, Any] | None = None,
        ts: float | None = None,
    ) -> AuditLogEntry:
        t = ts or time.time()
        return self.db.insert_audit_log(
            timestamp=t,
            iso_time=_iso_now(t),
            category=category,
            severity=severity,
            source=source,
            asset=asset,
            summary=summary,
            reason=reason,
            metadata=metadata,
        )

    def _current_account(self) -> Any:
        reprice_positions(self.bots, self.manual_positions, self.assets)
        acc = compute_account_state(
            self.initial_capital_usd,
            self.cash_balance_usd,
            self.peak_equity_usd,
            self.max_drawdown_pct,
            self.bots,
            self.manual_positions,
            self.policy,
        )
        self.peak_equity_usd = acc.peak_equity_usd
        self.max_drawdown_pct = acc.max_drawdown_pct
        return acc

    def _check_collision_alerts(self, ts: float) -> None:
        acc = self._current_account()
        coll = compute_collision_report(
            self.bots, self.manual_positions, self.assets, self.policy, acc, self.guardrails
        )
        new_keys = {w.warning_id for w in coll.warnings}
        for w in coll.warnings:
            if w.warning_id not in self._last_collision_warn_keys:
                self._log(
                    category="RISK_WARNING",
                    severity=w.severity,
                    source="COLLISION_ENGINE",
                    asset="PORTFOLIO",
                    summary=w.title,
                    reason=w.explanation,
                    metadata={
                        "metric_actual": w.metric_actual,
                        "metric_limit": w.metric_limit,
                        "utilization_pct": w.utilization_pct,
                    },
                    ts=ts,
                )
        self._last_collision_warn_keys = new_keys

    def get_snapshot(self) -> ConductorSnapshot:
        with self._lock:
            acc = self._current_account()
            coll = compute_collision_report(
                self.bots,
                self.manual_positions,
                self.assets,
                self.policy,
                acc,
                self.guardrails,
            )
            funding = compute_funding_clock_state(
                bots=self.bots,
                manual_positions=self.manual_positions,
                assets=self.assets,
                interval_seconds=self.funding_interval_seconds,
                countdown_seconds=self.funding_countdown_seconds,
                settlement_count=self.funding_settlement_count,
                last_settlement_ts=self.last_funding_settlement_ts,
                last_settlement_net_usd=self.last_funding_settlement_net_usd,
                total_funding_settled_usd=self.total_funding_settled_usd,
                total_fees_paid_usd=self.total_fees_paid_usd,
                total_slippage_cost_usd=self.total_slippage_cost_usd,
            )
            logs = self.db.query_audit_logs(limit=150)
            return ConductorSnapshot(
                tick_count=self.tick_count,
                sim_running=self.sim_running,
                sim_speed=self.sim_speed,
                timestamp=time.time(),
                account=acc,
                assets=[self.assets["BTC-PERP"], self.assets["ETH-PERP"]],
                market_history=list(self.market_history[-120:]),
                bots=copy.deepcopy(self.bots),
                manual_positions=copy.deepcopy(self.manual_positions),
                policy=copy.deepcopy(self.policy),
                collision=coll,
                recent_decisions=list(self.recent_decisions[:60]),
                delayed_queue=copy.deepcopy(self.delayed_queue),
                funding=funding,
                black_swan=copy.deepcopy(self.black_swan_result),
                red_team=copy.deepcopy(self.red_team_result),
                guardrails=copy.deepcopy(self.guardrails),
                audit_logs=logs,
            )

    def _execute_decision(
        self,
        decision: ArbitrationDecision,
        re_eval: bool = False,
    ) -> ArbitrationDecision:
        now = decision.decided_at
        sig = decision.signal
        bot = next(b for b in self.bots if b.bot_id == sig.bot_id)

        if not re_eval:
            self._log(
                category="SIGNAL_RECEIVED",
                severity="INFO",
                source=sig.bot_name,
                asset=sig.asset,
                summary=f"{sig.bot_name} signal: {sig.direction.value} ${sig.requested_notional_usd:,.0f} {sig.asset}",
                reason=(
                    f"Source={sig.source}, Ref=${sig.reference_price:,.2f}, "
                    f"Edge={sig.expected_edge_bps:.1f} bps"
                ),
                metadata={"signal_id": sig.signal_id},
                ts=now,
            )

        if decision.outcome == DecisionOutcome.ALLOW:
            bot.signals_allowed += 1
            cat = "ARBITRATION_ALLOW"
            sev = "INFO"
        elif decision.outcome == DecisionOutcome.REDUCE:
            bot.signals_reduced += 1
            cat = "ARBITRATION_REDUCE"
            sev = "WARN"
        elif decision.outcome == DecisionOutcome.DELAY:
            bot.signals_delayed += 1
            cat = "ARBITRATION_DELAY"
            sev = "WARN"
        else:
            bot.signals_blocked += 1
            cat = "ARBITRATION_BLOCK"
            sev = "CRITICAL"

        self._log(
            category=cat,
            severity=sev,
            source=sig.bot_name,
            asset=sig.asset,
            summary=(
                f"{decision.outcome.value}: {sig.bot_name} {sig.direction.value} "
                f"${decision.approved_notional_usd:,.0f}/${sig.requested_notional_usd:,.0f}"
            ),
            reason=decision.reason,
            metadata={
                "decision_id": decision.decision_id,
                "approved_notional_usd": decision.approved_notional_usd,
                "total_cost_bps": decision.total_cost_bps,
                "re_evaluated": re_eval,
            },
            ts=now,
        )

        if decision.outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE) and decision.fill_price:
            mark = self.assets[sig.asset].mark_price
            self.cash_balance_usd, realized_delta, slip_usd = apply_fill_to_bot(
                bot=bot,
                signal_direction=sig.direction,
                approved_notional_usd=decision.approved_notional_usd,
                fill_price=decision.fill_price,
                mark_price=mark,
                fee_usd=decision.estimated_fee_usd,
                slippage_bps=decision.estimated_slippage_bps,
                cash_balance_usd=self.cash_balance_usd,
            )
            self.total_fees_paid_usd += decision.estimated_fee_usd
            self.total_slippage_cost_usd += slip_usd
            self._log(
                category="SIMULATED_FILL",
                severity="INFO",
                source=sig.bot_name,
                asset=sig.asset,
                summary=(
                    f"Simulated fill ${decision.approved_notional_usd:,.0f} @ ${decision.fill_price:,.2f} "
                    f"(fee ${decision.estimated_fee_usd:.2f})"
                ),
                reason=(
                    f"Slippage {decision.estimated_slippage_bps:.1f} bps (${slip_usd:.2f}); "
                    f"Realized P&L ${realized_delta:+,.2f}; New bot position ${bot.position_size_usd:,.0f} {bot.direction.value}"
                ),
                metadata={
                    "fill_price": decision.fill_price,
                    "fee_usd": decision.estimated_fee_usd,
                    "slippage_usd": slip_usd,
                    "realized_pnl_usd": realized_delta,
                },
                ts=now,
            )

        elif decision.outcome == DecisionOutcome.DELAY and not re_eval:
            self.delayed_queue.append(
                DelayedSignalEntry(
                    signal=sig,
                    delayed_since=now,
                    delay_reason=decision.primary_constraint,
                    retry_count=0,
                    last_checked_at=now,
                )
            )

        self.recent_decisions.insert(0, decision)
        self.recent_decisions = self.recent_decisions[:80]
        self.db.save_decision(decision)
        self._check_collision_alerts(now)
        self._persist_state()
        return decision

    def submit_signal(self, signal: IncomingSignal) -> ArbitrationDecision:
        with self._lock:
            now = time.time()
            acc = self._current_account()
            decision = arbitrate_signal(
                signal=signal,
                bots=self.bots,
                manual_positions=self.manual_positions,
                assets=self.assets,
                policy=self.policy,
                account=acc,
                guardrails=self.guardrails,
                now_ts=now,
                funding_interval_sec=self.funding_interval_seconds,
                funding_countdown_sec=self.funding_countdown_seconds,
                re_evaluated_from_delay=False,
            )
            return self._execute_decision(decision, re_eval=False)

    def submit_signal_probe(self, req: SignalProbeRequest) -> ArbitrationDecision:
        with self._lock:
            bot = next((b for b in self.bots if b.bot_id == req.bot_id), None)
            if bot is None:
                raise ValueError(f"Unknown bot_id: {req.bot_id}")
            now = time.time()
            mark = self.assets[bot.asset].mark_price
            ref_px = round(mark * (1.0 + req.price_offset_pct / 100.0), 2)
            signal = IncomingSignal(
                signal_id=f"probe_{uuid.uuid4().hex[:8]}",
                bot_id=bot.bot_id,
                bot_name=bot.name,
                asset=bot.asset,
                direction=req.direction,
                requested_notional_usd=req.requested_notional_usd,
                reference_price=ref_px,
                created_at=now - req.signal_age_sec,
                expires_at=now + req.ttl_sec,
                expected_edge_bps=(
                    req.expected_edge_bps
                    if req.expected_edge_bps is not None
                    else bot.expected_edge_bps
                ),
                source="MANUAL_PROBE",
            )
            return self.submit_signal(signal)

    def trigger_bot_signal(self, bot_id: str) -> ArbitrationDecision:
        with self._lock:
            bot = next((b for b in self.bots if b.bot_id == bot_id), None)
            if bot is None:
                raise ValueError(f"Unknown bot_id: {bot_id}")
            now = time.time()
            bot.last_signal_ts = now
            mark = self.assets[bot.asset].mark_price
            sig_dir = self._choose_bot_signal_direction(bot)
            signal = IncomingSignal(
                signal_id=f"sig_{uuid.uuid4().hex[:8]}",
                bot_id=bot.bot_id,
                bot_name=bot.name,
                asset=bot.asset,
                direction=sig_dir,
                requested_notional_usd=bot.default_order_size_usd,
                reference_price=round(mark, 2),
                created_at=now - 0.3,
                expires_at=now + 18.0,
                expected_edge_bps=bot.expected_edge_bps,
                source="AUTO",
            )
            return self.submit_signal(signal)

    def _choose_bot_signal_direction(self, bot: BotState) -> Direction:
        asset = self.assets[bot.asset]
        util = bot.position_size_usd / max(bot.risk_limit_usd, 1.0)
        if bot.bot_id == "btc_carry_strategy":
            if util >= 0.72:
                return Direction.LONG if bot.direction == Direction.SHORT else Direction.SHORT
            return Direction.SHORT if asset.funding_rate_8h_bps >= 0 else Direction.LONG
        if bot.bot_id == "btc_dip_buyer":
            # Take partial profit when heavily allocated; buy dips otherwise
            if util >= 0.78 and self._rng.random() < 0.65:
                return Direction.SHORT
            return Direction.LONG
        if bot.bot_id == "btc_trend_follower":
            if util >= 0.78 and self._rng.random() < 0.6:
                return Direction.SHORT
            if len(self.market_history) >= 3:
                prev = self.market_history[-3].btc_price
                return Direction.LONG if asset.mark_price >= prev * 0.9985 else Direction.SHORT
            return bot.direction
        # ETH Volatility Strategy: rebalances if heavily loaded
        if util >= 0.78 and self._rng.random() < 0.6:
            return Direction.SHORT if bot.direction == Direction.LONG else Direction.LONG
        return bot.direction

    def step_tick(self, force: bool = False) -> ConductorSnapshot:
        """Advance central simulation by 1 tick (market walk, funding clock, delayed signals, bot signals)."""
        with self._lock:
            if not self.sim_running and not force:
                return self.get_snapshot()

            now = time.time()
            self.tick_count += 1

            # Correlated BTC & ETH micro-return step
            btc = self.assets["BTC-PERP"]
            eth = self.assets["ETH-PERP"]
            corr = self.policy.btc_eth_correlation
            z1 = self._rng.gauss(0.0, 1.0)
            z2 = self._rng.gauss(0.0, 1.0)
            eps_btc = z1
            eps_eth = corr * z1 + math.sqrt(max(0.0, 1.0 - corr * corr)) * z2

            dt_scale = math.sqrt(1.0 / (365.0 * 24.0 * 60.0)) * 1.4
            btc_mean_rev = (94500.0 - btc.mark_price) / 94500.0 * 0.015
            eth_mean_rev = (3320.0 - eth.mark_price) / 3320.0 * 0.015

            btc_ret = btc_mean_rev + eps_btc * (btc.volatility_ann_pct / 100.0) * dt_scale
            eth_ret = eth_mean_rev + eps_eth * (eth.volatility_ann_pct / 100.0) * dt_scale

            btc.mark_price = round(max(5000.0, btc.mark_price * (1.0 + btc_ret)), 2)
            btc.index_price = round(btc.mark_price * (1.0 - btc.funding_rate_8h_bps / 100000.0), 2)
            btc.bid_price = round(btc.mark_price * (1.0 - btc.base_slippage_bps / 10000.0), 2)
            btc.ask_price = round(btc.mark_price * (1.0 + btc.base_slippage_bps / 10000.0), 2)
            btc.change_pct = round(
                ((btc.mark_price - btc.session_open_price) / btc.session_open_price) * 100.0, 2
            )

            eth.mark_price = round(max(200.0, eth.mark_price * (1.0 + eth_ret)), 2)
            eth.index_price = round(eth.mark_price * (1.0 - eth.funding_rate_8h_bps / 100000.0), 2)
            eth.bid_price = round(eth.mark_price * (1.0 - eth.base_slippage_bps / 10000.0), 2)
            eth.ask_price = round(eth.mark_price * (1.0 + eth.base_slippage_bps / 10000.0), 2)
            eth.change_pct = round(
                ((eth.mark_price - eth.session_open_price) / eth.session_open_price) * 100.0, 2
            )

            # Gentle simulated vol/funding drift
            btc.volatility_ann_pct = round(
                max(25.0, min(180.0, btc.volatility_ann_pct + self._rng.gauss(0.0, 0.35))), 2
            )
            eth.volatility_ann_pct = round(
                max(30.0, min(220.0, eth.volatility_ann_pct + self._rng.gauss(0.0, 0.45))), 2
            )

            acc = self._current_account()
            caps = compute_effective_caps(self.policy, self.assets, self.guardrails)

            # Check Crash Brake automatic trigger
            max_vol = max(btc.volatility_ann_pct, eth.volatility_ann_pct)
            if not self.policy.crash_brake_active and (
                acc.current_drawdown_pct >= caps["crash_dd_trigger_pct"]
                or max_vol >= self.policy.crash_brake_vol_trigger_pct
            ):
                self.policy.crash_brake_active = True
                self.policy.crash_brake_reason = (
                    f"Auto-triggered: DD {acc.current_drawdown_pct:.2f}% "
                    f"(limit {caps['crash_dd_trigger_pct']:.1f}%) / Vol {max_vol:.1f}%"
                )
                self._log(
                    category="CRASH_BRAKE_TRIGGERED",
                    severity="CRITICAL",
                    source="CONDUCTOR_ENGINE",
                    asset="PORTFOLIO",
                    summary="Crash Brake automatically engaged",
                    reason=self.policy.crash_brake_reason,
                    ts=now,
                )

            # Advance Funding Clock countdown
            self.funding_countdown_seconds = max(0, self.funding_countdown_seconds - 1)
            if self.funding_countdown_seconds == 0:
                self._execute_funding_settlement(now)

            # Re-evaluate delayed signals queue
            remaining_delayed: list[DelayedSignalEntry] = []
            for entry in list(self.delayed_queue):
                dec = arbitrate_signal(
                    signal=entry.signal,
                    bots=self.bots,
                    manual_positions=self.manual_positions,
                    assets=self.assets,
                    policy=self.policy,
                    account=self._current_account(),
                    guardrails=self.guardrails,
                    now_ts=now,
                    funding_interval_sec=self.funding_interval_seconds,
                    funding_countdown_sec=self.funding_countdown_seconds,
                    re_evaluated_from_delay=True,
                )
                if dec.outcome == DecisionOutcome.DELAY:
                    entry.retry_count += 1
                    entry.last_checked_at = now
                    entry.delay_reason = dec.primary_constraint
                    remaining_delayed.append(entry)
                else:
                    self._execute_decision(dec, re_eval=True)
            self.delayed_queue = remaining_delayed

            # Trigger scheduled bot signals
            for bot in self.bots:
                if bot.status != BotStatus.ACTIVE:
                    continue
                if (now - bot.last_signal_ts) >= bot.signal_frequency_sec:
                    self.trigger_bot_signal(bot.bot_id)

            acc_end = self._current_account()
            coll = compute_collision_report(
                self.bots,
                self.manual_positions,
                self.assets,
                self.policy,
                acc_end,
                self.guardrails,
            )
            self.market_history.append(
                MarketTickPoint(
                    tick=self.tick_count,
                    timestamp=now,
                    btc_price=btc.mark_price,
                    eth_price=eth.mark_price,
                    btc_vol_pct=btc.volatility_ann_pct,
                    eth_vol_pct=eth.volatility_ann_pct,
                    equity=acc_end.equity_usd,
                    gross_exposure_usd=coll.total_gross_exposure_usd,
                    correlated_exposure_usd=coll.correlated_directional_exposure_usd,
                )
            )
            self.market_history = self.market_history[-120:]
            self._check_collision_alerts(now)

            if self.tick_count % 5 == 0 or force:
                self._persist_state()

            return self.get_snapshot()

    def _execute_funding_settlement(self, ts: float) -> float:
        reprice_positions(self.bots, self.manual_positions, self.assets)
        self.cash_balance_usd, net_transfer = settle_funding_on_fleet(
            self.bots, self.manual_positions, self.assets, self.cash_balance_usd
        )
        self.funding_settlement_count += 1
        self.last_funding_settlement_ts = ts
        self.last_funding_settlement_net_usd = net_transfer
        self.total_funding_settled_usd = round(
            self.total_funding_settled_usd + net_transfer, 2
        )
        self.funding_countdown_seconds = self.funding_interval_seconds
        self._log(
            category="FUNDING_SETTLEMENT",
            severity="INFO",
            source="FUNDING_CLOCK",
            asset="PORTFOLIO",
            summary=f"Simulated funding settled: {net_transfer:+,.2f} USD",
            reason=(
                f"Settlement #{self.funding_settlement_count} applied simulated rates "
                f"(BTC {self.assets['BTC-PERP'].funding_rate_8h_bps:+.2f} bps, "
                f"ETH {self.assets['ETH-PERP'].funding_rate_8h_bps:+.2f} bps). "
                f"Cumulative funding net: ${self.total_funding_settled_usd:+,.2f}"
            ),
            metadata={"net_transfer_usd": net_transfer, "settlement_count": self.funding_settlement_count},
            ts=ts,
        )
        self._persist_state()
        return net_transfer

    def settle_funding_now(self) -> ConductorSnapshot:
        with self._lock:
            self._execute_funding_settlement(time.time())
            return self.get_snapshot()

    def update_funding_config(self, patch: FundingConfigUpdate) -> ConductorSnapshot:
        with self._lock:
            if patch.interval_seconds is not None:
                self.funding_interval_seconds = patch.interval_seconds
                if self.funding_countdown_seconds > patch.interval_seconds:
                    self.funding_countdown_seconds = patch.interval_seconds
            if patch.countdown_seconds is not None:
                self.funding_countdown_seconds = min(
                    patch.countdown_seconds, self.funding_interval_seconds
                )
            if patch.btc_funding_rate_8h_bps is not None:
                self.assets["BTC-PERP"].funding_rate_8h_bps = round(patch.btc_funding_rate_8h_bps, 2)
            if patch.eth_funding_rate_8h_bps is not None:
                self.assets["ETH-PERP"].funding_rate_8h_bps = round(patch.eth_funding_rate_8h_bps, 2)
            if patch.taker_fee_bps is not None:
                self.assets["BTC-PERP"].taker_fee_bps = round(patch.taker_fee_bps, 2)
                self.assets["ETH-PERP"].taker_fee_bps = round(patch.taker_fee_bps, 2)

            self._log(
                category="FUNDING_CONFIG_UPDATE",
                severity="INFO",
                source="OPERATOR",
                asset="PORTFOLIO",
                summary="Updated simulated funding clock & fee parameters",
                reason=(
                    f"Interval={self.funding_interval_seconds}s, Countdown={self.funding_countdown_seconds}s, "
                    f"BTC Rate={self.assets['BTC-PERP'].funding_rate_8h_bps:+.2f} bps, "
                    f"ETH Rate={self.assets['ETH-PERP'].funding_rate_8h_bps:+.2f} bps"
                ),
            )
            self._persist_state()
            return self.get_snapshot()

    def update_bot_config(self, bot_id: str, patch: BotConfigUpdate) -> ConductorSnapshot:
        with self._lock:
            bot = next((b for b in self.bots if b.bot_id == bot_id), None)
            if bot is None:
                raise ValueError(f"Unknown bot_id: {bot_id}")

            mark = self.assets[bot.asset].mark_price
            changes: list[str] = []

            if patch.direction is not None and patch.direction != bot.direction:
                changes.append(f"dir {bot.direction.value}->{patch.direction.value}")
                bot.direction = patch.direction
            if patch.entry_price is not None:
                changes.append(f"entry ${bot.entry_price:,.2f}->${patch.entry_price:,.2f}")
                bot.entry_price = round(patch.entry_price, 2)
            if patch.position_size_usd is not None:
                changes.append(f"size ${bot.position_size_usd:,.0f}->${patch.position_size_usd:,.0f}")
                bot.quantity = round(patch.position_size_usd / max(mark, 1.0), 8)
                bot.position_size_usd = round(patch.position_size_usd, 2)
            if patch.risk_limit_usd is not None:
                changes.append(f"limit ${bot.risk_limit_usd:,.0f}->${patch.risk_limit_usd:,.0f}")
                bot.risk_limit_usd = round(patch.risk_limit_usd, 2)
            if patch.status is not None and patch.status != bot.status:
                changes.append(f"status {bot.status.value}->{patch.status.value}")
                bot.status = patch.status
            if patch.signal_frequency_sec is not None:
                changes.append(f"freq {bot.signal_frequency_sec}s->{patch.signal_frequency_sec}s")
                bot.signal_frequency_sec = patch.signal_frequency_sec
            if patch.default_order_size_usd is not None:
                changes.append(f"order ${bot.default_order_size_usd:,.0f}->${patch.default_order_size_usd:,.0f}")
                bot.default_order_size_usd = patch.default_order_size_usd
            if patch.expected_edge_bps is not None:
                changes.append(f"edge {bot.expected_edge_bps:.1f}->{patch.expected_edge_bps:.1f} bps")
                bot.expected_edge_bps = patch.expected_edge_bps

            reprice_positions(self.bots, self.manual_positions, self.assets)
            now = time.time()
            self._log(
                category="BOT_CONFIG_UPDATE",
                severity="INFO",
                source="OPERATOR",
                asset=bot.asset,
                summary=f"Updated {bot.name} configuration",
                reason=", ".join(changes) if changes else "No parameters modified",
                metadata={"bot_id": bot_id},
                ts=now,
            )
            self._check_collision_alerts(now)
            self._persist_state()
            return self.get_snapshot()

    def add_manual_position(self, req: ManualPositionCreate) -> ConductorSnapshot:
        with self._lock:
            mark = self.assets[req.asset].mark_price
            entry = round(req.entry_price if req.entry_price else mark, 2)
            pos = ManualPosition(
                position_id=f"manual_{uuid.uuid4().hex[:8]}",
                label=req.label,
                asset=req.asset,
                direction=req.direction,
                position_size_usd=round(req.position_size_usd, 2),
                quantity=round(req.position_size_usd / max(mark, 1.0), 8),
                entry_price=entry,
                attributed=False,
            )
            self.manual_positions.append(pos)
            reprice_positions(self.bots, self.manual_positions, self.assets)
            now = time.time()
            self._log(
                category="POSITION_MANUAL_UPDATE",
                severity="WARN",
                source="DESK_MANUAL",
                asset=req.asset,
                summary=f"Added unattributed manual {req.direction.value} ${req.position_size_usd:,.0f} {req.asset}",
                reason=f"Label='{req.label}', Entry=${entry:,.2f}. Tracked separately from strategy bots in Collision Engine.",
                metadata={"position_id": pos.position_id},
                ts=now,
            )
            self._check_collision_alerts(now)
            self._persist_state()
            return self.get_snapshot()

    def update_manual_position(
        self, position_id: str, patch: ManualPositionUpdate
    ) -> ConductorSnapshot:
        with self._lock:
            pos = next((m for m in self.manual_positions if m.position_id == position_id), None)
            if pos is None:
                raise ValueError(f"Unknown position_id: {position_id}")
            mark = self.assets[pos.asset].mark_price
            if patch.label is not None:
                pos.label = patch.label
            if patch.direction is not None:
                pos.direction = patch.direction
            if patch.entry_price is not None:
                pos.entry_price = round(patch.entry_price, 2)
            if patch.position_size_usd is not None:
                if patch.position_size_usd <= 0:
                    self.manual_positions = [
                        m for m in self.manual_positions if m.position_id != position_id
                    ]
                else:
                    pos.quantity = round(patch.position_size_usd / max(mark, 1.0), 8)
                    pos.position_size_usd = round(patch.position_size_usd, 2)
            reprice_positions(self.bots, self.manual_positions, self.assets)
            now = time.time()
            self._log(
                category="POSITION_MANUAL_UPDATE",
                severity="INFO",
                source="DESK_MANUAL",
                asset=pos.asset,
                summary=f"Updated manual position '{pos.label}'",
                reason=f"Direction={pos.direction.value}, Notional=${pos.position_size_usd:,.0f}",
                ts=now,
            )
            self._check_collision_alerts(now)
            self._persist_state()
            return self.get_snapshot()

    def delete_manual_position(self, position_id: str) -> ConductorSnapshot:
        with self._lock:
            pos = next((m for m in self.manual_positions if m.position_id == position_id), None)
            if pos is None:
                raise ValueError(f"Unknown position_id: {position_id}")
            self.manual_positions = [
                m for m in self.manual_positions if m.position_id != position_id
            ]
            now = time.time()
            self._log(
                category="POSITION_MANUAL_UPDATE",
                severity="INFO",
                source="DESK_MANUAL",
                asset=pos.asset,
                summary=f"Closed unattributed manual position '{pos.label}'",
                reason=f"Removed ${pos.position_size_usd:,.0f} {pos.direction.value} {pos.asset} unattributed exposure.",
                ts=now,
            )
            self._check_collision_alerts(now)
            self._persist_state()
            return self.get_snapshot()

    def update_policy(self, patch: RiskPolicyUpdate) -> ConductorSnapshot:
        with self._lock:
            prev_cb = self.policy.crash_brake_active
            for field, val in patch.model_dump(exclude_none=True).items():
                setattr(self.policy, field, val)
            if patch.crash_brake_active is False and prev_cb:
                self.policy.crash_brake_reason = ""
                self._log(
                    category="CRASH_BRAKE_RESET",
                    severity="INFO",
                    source="OPERATOR",
                    asset="PORTFOLIO",
                    summary="Operator disengaged Crash Brake",
                    reason="Normal arbitration resumed by operator.",
                )
            elif patch.crash_brake_active is True and not prev_cb:
                self.policy.crash_brake_reason = "Manual operator Crash Brake engagement"
                self._log(
                    category="CRASH_BRAKE_TRIGGERED",
                    severity="CRITICAL",
                    source="OPERATOR",
                    asset="PORTFOLIO",
                    summary="Operator engaged Crash Brake",
                    reason="Risk-increasing signals blocked across all bots; hedging signals remain permitted.",
                )
            else:
                self._log(
                    category="POLICY_UPDATE",
                    severity="INFO",
                    source="OPERATOR",
                    asset="PORTFOLIO",
                    summary="Updated portfolio risk policy thresholds",
                    reason=(
                        f"CorrCap=${self.policy.max_correlated_directional_usd:,.0f}, "
                        f"GrossCap=${self.policy.max_gross_exposure_usd:,.0f}, "
                        f"MaxMargin={self.policy.max_margin_utilization_pct:.1f}%, "
                        f"Corr={self.policy.btc_eth_correlation:.2f}"
                    ),
                )
            self._check_collision_alerts(time.time())
            self._persist_state()
            return self.get_snapshot()

    def set_sim_playback(self, running: bool | None = None, speed: float | None = None) -> ConductorSnapshot:
        with self._lock:
            if running is not None:
                self.sim_running = running
            if speed is not None:
                self.sim_speed = max(0.5, min(5.0, speed))
            self._persist_state()
            return self.get_snapshot()

    def run_black_swan(self, config: BlackSwanConfig) -> BlackSwanResult:
        with self._lock:
            res = run_black_swan_sync(
                config=config,
                initial_assets=self.assets,
                initial_bots=self.bots,
                initial_manual=self.manual_positions,
                initial_cash=self.cash_balance_usd,
                initial_capital=self.initial_capital_usd,
                initial_policy=self.policy,
                guardrails=self.guardrails,
            )
            self.black_swan_result = res
            self._record_black_swan_completion(res)
            self._persist_state()
            return res

    def prepare_black_swan_running(self, config: BlackSwanConfig) -> ConductorSnapshot:
        with self._lock:
            self.black_swan_result = BlackSwanResult(
                run_id=f"bs_{uuid.uuid4().hex[:8]}",
                status="RUNNING",
                config=config,
                current_step=0,
                total_steps=config.crash_speed_steps + max(8, config.crash_speed_steps // 3),
                steps=[],
            )
            return self.get_snapshot()

    def prepare_red_team_running(self, config: RedTeamConfig) -> ConductorSnapshot:
        with self._lock:
            self.red_team_result = RedTeamResult(
                run_id=f"rt_{uuid.uuid4().hex[:8]}",
                status="RUNNING",
                config=config,
                current_generation=0,
                total_generations=config.generations,
                generation_history=[],
                top_candidates=[],
                latest_candidates=[],
            )
            return self.get_snapshot()

    def stream_black_swan_steps(self, config: BlackSwanConfig):
        """Prepare initial snapshot parameters under lock, then stream deterministic twin-fleet steps."""
        with self._lock:
            assets = copy.deepcopy(self.assets)
            bots = copy.deepcopy(self.bots)
            manual = copy.deepcopy(self.manual_positions)
            cash = self.cash_balance_usd
            cap = self.initial_capital_usd
            policy = copy.deepcopy(self.policy)
            guardrails = copy.deepcopy(self.guardrails)
            self._log(
                category="BLACK_SWAN_STARTED",
                severity="WARN",
                source="BLACK_SWAN_SIM",
                asset="PORTFOLIO",
                summary=f"Black Swan started (-{config.crash_depth_pct:.0f}% crash, {config.volatility_pct:.0f}% vol)",
                reason=(
                    f"Twin-fleet comparison running over {config.crash_speed_steps} crash steps: "
                    f"funding shock {config.funding_shock_bps:+.0f} bps, slippage +{config.slippage_shock_bps:.0f} bps."
                ),
            )

        for snap in step_black_swan_generator(
            config=config,
            initial_assets=assets,
            initial_bots=bots,
            initial_manual=manual,
            initial_cash=cash,
            initial_capital=cap,
            initial_policy=policy,
            guardrails=guardrails,
        ):
            with self._lock:
                self.black_swan_result = snap
                if snap.status == "COMPLETED":
                    self._record_black_swan_completion(snap)
                    self._persist_state()
            yield snap

    def _record_black_swan_completion(self, res: BlackSwanResult) -> None:
        unp = res.unprotected_summary
        prot = res.protected_summary
        if unp and prot:
            self._log(
                category="BLACK_SWAN_COMPLETED",
                severity="INFO",
                source="BLACK_SWAN_SIM",
                asset="PORTFOLIO",
                summary=(
                    f"Black Swan finished: Protected saved ${res.capital_saved_usd:+,.0f} "
                    f"(DD {prot.max_drawdown_pct:.1f}% vs {unp.max_drawdown_pct:.1f}%)"
                ),
                reason=(
                    f"Fleet A (Unprotected): P&L ${unp.net_pnl_usd:+,.0f}, MaxDD {unp.max_drawdown_pct:.1f}%, "
                    f"Liquidated={unp.liquidated}. Fleet B (CONDUCTOR): P&L ${prot.net_pnl_usd:+,.0f}, "
                    f"MaxDD {prot.max_drawdown_pct:.1f}%, Blocked={prot.signals_blocked}, Reduced={prot.signals_reduced}."
                ),
                metadata={"run_id": res.run_id, "capital_saved_usd": res.capital_saved_usd},
            )
            self.db.save_simulation_run(res.run_id, "BLACK_SWAN", time.time(), res.model_dump())

    def run_red_team(self, config: RedTeamConfig) -> RedTeamResult:
        with self._lock:
            res, proposal = run_red_team_sync(
                config=config,
                initial_assets=self.assets,
                initial_bots=self.bots,
                initial_manual=self.manual_positions,
                initial_cash=self.cash_balance_usd,
                initial_capital=self.initial_capital_usd,
                initial_policy=self.policy,
                guardrails=self.guardrails,
            )
            self.red_team_result = res
            self.guardrails.insert(0, proposal)
            self.db.save_guardrail(proposal)
            self._record_red_team_completion(res, proposal)
            self._persist_state()
            return res

    def stream_red_team_generations(self, config: RedTeamConfig):
        with self._lock:
            assets = copy.deepcopy(self.assets)
            bots = copy.deepcopy(self.bots)
            manual = copy.deepcopy(self.manual_positions)
            cash = self.cash_balance_usd
            cap = self.initial_capital_usd
            policy = copy.deepcopy(self.policy)
            guardrails = copy.deepcopy(self.guardrails)

        last_snap: RedTeamResult | None = None
        for snap in step_red_team_generator(
            config=config,
            initial_assets=assets,
            initial_bots=bots,
            initial_manual=manual,
            initial_cash=cash,
            initial_capital=cap,
            initial_policy=policy,
            guardrails=guardrails,
        ):
            last_snap = snap
            if snap.status == "COMPLETED" and snap.worst_case_scenario is not None:
                with self._lock:
                    proposal = propose_guardrail_from_worst_case(
                        snap.worst_case_scenario, self.policy, self.guardrails
                    )
                    snap.proposed_guardrail_id = proposal.guardrail_id
                    self.red_team_result = snap
                    self.guardrails.insert(0, proposal)
                    self.db.save_guardrail(proposal)
                    self._record_red_team_completion(snap, proposal)
                    self._persist_state()
            else:
                with self._lock:
                    self.red_team_result = snap
            yield snap

    def _record_red_team_completion(self, res: RedTeamResult, proposal: Guardrail) -> None:
        worst = res.worst_case_scenario
        if worst:
            self._log(
                category="RED_TEAM_RUN",
                severity="WARN",
                source="RED_TEAM_GA",
                asset="PORTFOLIO",
                summary=(
                    f"Red Team GA ({res.total_generations} gens) found worst-case score "
                    f"{worst.worst_case_score:.1f} ({worst.protected_drawdown_pct:.1f}% DD)"
                ),
                reason=(
                    f"Adversarial genome: -{worst.crash_depth_pct:.1f}% crash in {worst.crash_speed_steps} steps, "
                    f"{worst.volatility_pct:.0f}% vol, {worst.slippage_bps:.1f} bps slip, "
                    f"{worst.funding_rate_bps:+.1f} bps funding."
                ),
                metadata={"run_id": res.run_id, "worst_case_score": worst.worst_case_score},
            )
            self._log(
                category="GUARDRAIL_PROPOSED",
                severity="WARN",
                source="RED_TEAM_GA",
                asset="PORTFOLIO",
                summary=f"Proposed Guardrail (Awaiting Human Approval): {proposal.title}",
                reason=f"{proposal.description} Rationale: {proposal.rationale}",
                metadata={"guardrail_id": proposal.guardrail_id, "status": proposal.status.value},
            )
            self.db.save_simulation_run(res.run_id, "RED_TEAM", time.time(), res.model_dump())

    def review_guardrail(self, guardrail_id: str, approve: bool) -> ConductorSnapshot:
        with self._lock:
            gr = next((g for g in self.guardrails if g.guardrail_id == guardrail_id), None)
            if gr is None:
                raise ValueError(f"Unknown guardrail_id: {guardrail_id}")
            now = time.time()
            gr.status = GuardrailStatus.ACTIVE if approve else GuardrailStatus.REJECTED
            gr.reviewed_at = now
            gr.reviewed_by = "HUMAN_OPERATOR"
            self.db.save_guardrail(gr)

            self._log(
                category="GUARDRAIL_APPROVED" if approve else "GUARDRAIL_REJECTED",
                severity="INFO" if approve else "WARN",
                source="HUMAN_OPERATOR",
                asset="PORTFOLIO",
                summary=(
                    f"Human {'APPROVED' if approve else 'REJECTED'} guardrail: {gr.title}"
                ),
                reason=(
                    f"{gr.description} Status changed to {gr.status.value}. "
                    + (
                        "Guardrail is now actively enforced in Signal Arbitration and Black Swan protection."
                        if approve
                        else "Guardrail discarded and will not enforce."
                    )
                ),
                metadata={"guardrail_id": gr.guardrail_id, "rule_type": gr.rule_type.value},
                ts=now,
            )
            self._check_collision_alerts(now)
            self._persist_state()
            return self.get_snapshot()

    def query_audit_logs(
        self,
        limit: int = 200,
        category: str | None = None,
        severity: str | None = None,
        source: str | None = None,
        asset: str | None = None,
        search: str | None = None,
    ) -> list[AuditLogEntry]:
        return self.db.query_audit_logs(
            limit=limit,
            category=category,
            severity=severity,
            source=source,
            asset=asset,
            search=search,
        )

    def reset_simulation(self) -> ConductorSnapshot:
        with self._lock:
            self.db.clear_all_for_reset()
            self._init_defaults(log_reset=True)
            self._persist_state()
            return self.get_snapshot()
