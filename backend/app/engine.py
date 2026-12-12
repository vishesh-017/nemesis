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
from .bot_rules import evaluate_bot_signal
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
    BotStrategyRules,
    ConductorSnapshot,
    DecisionOutcome,
    DelayedSignalEntry,
    DemoState,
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
    SignalAction,
    SignalProbeRequest,
)
from .portfolio_math import (
    apply_active_guardrail_derisking,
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


SIM_EPOCH_UNIX = 1767225600.0  # 2026-01-01T00:00:00Z deterministic simulation epoch


def _iso_now(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _fmt_sim_hms(elapsed_sec: int) -> str:
    hrs = elapsed_sec // 3600
    mins = (elapsed_sec % 3600) // 60
    secs = elapsed_sec % 60
    return f"T+{hrs:02d}:{mins:02d}:{secs:02d}"


class SimulationEngine:
    """Central event-driven simulation engine for NEMESIS."""

    def __init__(self, db_path: str | Path) -> None:
        self._lock = threading.RLock()
        self.db = DatabaseStore(db_path)
        self._rng = random.Random(2026)

        self.initial_capital_usd: float = 250000.0
        self.cash_balance_usd: float = 250000.0
        self.peak_equity_usd: float = 250000.0
        self.max_drawdown_pct: float = 0.0
        self.tick_count: int = 0
        self.sim_elapsed_sec: int = 0
        self.sim_running: bool = True
        self.sim_speed: float = 1.0
        self.market_data_mode: str = "SIMULATED"
        self.feed_status: str = "SIMULATED_WALK"
        self.feed_last_updated: float | None = None
        self.feed_exchange_source: str = "SIMULATED_LOCAL"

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
        self.demo: DemoState = DemoState()

        self._last_collision_warn_keys: set[str] = set()

        loaded = self._try_load_from_db()
        if not loaded:
            self._init_defaults(log_reset=False)
            self._log(
                category="SYSTEM_INIT",
                severity="INFO",
                source="NEMESIS_ENGINE",
                asset="PORTFOLIO",
                summary="Simulation engine initialized with 4 strategy bots and $250,000 capital",
                reason="Simulated environment initialized. No live exchange connection or real orders.",
                metadata={"initial_capital_usd": self.initial_capital_usd},
            )
            self._persist_state()

    def _sim_now(self) -> float:
        return SIM_EPOCH_UNIX + float(self.sim_elapsed_sec)

    def _sim_clock_iso(self) -> str:
        return datetime.fromtimestamp(self._sim_now(), tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def _init_defaults(self, log_reset: bool = False) -> None:
        self._rng = random.Random(2026)
        self.initial_capital_usd = 250000.0
        self.cash_balance_usd = 250000.0
        self.peak_equity_usd = 250000.0
        self.max_drawdown_pct = 0.0
        self.tick_count = 0
        self.sim_elapsed_sec = 0
        self.sim_running = True
        self.sim_speed = 1.0
        self.market_data_mode = "SIMULATED"
        self.feed_status = "SIMULATED_WALK"
        self.feed_last_updated = None
        self.feed_exchange_source = "SIMULATED_LOCAL"
        now = self._sim_now()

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
                signal_frequency_sec=6,
                default_order_size_usd=25000.0,
                expected_edge_bps=22.0,
                rules=BotStrategyRules(
                    lookback_ticks=4,
                    entry_threshold_pct=0.07,
                    carry_funding_threshold_bps=0.8,
                    take_profit_pct=1.60,
                    stop_loss_pct=1.20,
                    exit_on_reversal=True,
                ),
                last_signal_ts=now - 3.0,
                last_signal_sim_sec=-3,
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
                signal_frequency_sec=8,
                default_order_size_usd=22000.0,
                expected_edge_bps=20.0,
                rules=BotStrategyRules(
                    lookback_ticks=5,
                    entry_threshold_pct=0.08,
                    carry_funding_threshold_bps=0.8,
                    take_profit_pct=1.35,
                    stop_loss_pct=1.25,
                    exit_on_reversal=True,
                ),
                last_signal_ts=now - 5.0,
                last_signal_sim_sec=-4,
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
                signal_frequency_sec=10,
                default_order_size_usd=18000.0,
                expected_edge_bps=24.0,
                rules=BotStrategyRules(
                    lookback_ticks=4,
                    entry_threshold_pct=0.07,
                    carry_funding_threshold_bps=0.8,
                    take_profit_pct=1.50,
                    stop_loss_pct=1.25,
                    exit_on_reversal=True,
                ),
                last_signal_ts=now - 6.0,
                last_signal_sim_sec=-5,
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
                signal_frequency_sec=12,
                default_order_size_usd=15000.0,
                expected_edge_bps=18.0,
                rules=BotStrategyRules(
                    lookback_ticks=4,
                    entry_threshold_pct=0.10,
                    carry_funding_threshold_bps=0.80,
                    take_profit_pct=1.20,
                    stop_loss_pct=1.00,
                    exit_on_reversal=True,
                ),
                last_signal_ts=now - 7.0,
                last_signal_sim_sec=-6,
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
        self.demo = DemoState()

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
            self.sim_elapsed_sec = int(blob.get("sim_elapsed_sec", self.tick_count))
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
            self.demo = DemoState.model_validate(blob["demo"]) if blob.get("demo") else DemoState()
            self.market_data_mode = str(blob.get("market_data_mode", "SIMULATED"))
            self.feed_status = str(blob.get("feed_status", "SIMULATED_WALK"))
            self.feed_last_updated = blob.get("feed_last_updated")
            self.feed_exchange_source = str(blob.get("feed_exchange_source", "SIMULATED_LOCAL"))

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
            "sim_elapsed_sec": self.sim_elapsed_sec,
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
            "demo": self.demo.model_dump(),
            "market_data_mode": self.market_data_mode,
            "feed_status": self.feed_status,
            "feed_last_updated": self.feed_last_updated,
            "feed_exchange_source": self.feed_exchange_source,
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
        t = ts if ts is not None else self._sim_now()
        meta = dict(metadata) if metadata else {}
        meta.setdefault("sim_tick", self.tick_count)
        meta.setdefault("sim_clock", _fmt_sim_hms(self.sim_elapsed_sec))
        return self.db.insert_audit_log(
            timestamp=t,
            iso_time=_iso_now(t),
            category=category,
            severity=severity,
            source=source,
            asset=asset,
            summary=summary,
            reason=reason,
            metadata=meta,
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
            data_mode_label = (
                "LIVE DELTA EXCHANGE FEED (READ-ONLY) · PAPER EXECUTION — NO REAL ORDERS"
                if self.market_data_mode == "LIVE_DELTA"
                else "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA"
            )
            return ConductorSnapshot(
                data_mode=data_mode_label,
                market_data_mode="LIVE_DELTA" if self.market_data_mode == "LIVE_DELTA" else "SIMULATED",
                feed_status=self.feed_status,
                feed_last_updated=self.feed_last_updated,
                feed_exchange_source=self.feed_exchange_source,
                tick_count=self.tick_count,
                sim_elapsed_sec=self.sim_elapsed_sec,
                sim_clock_iso=self._sim_clock_iso(),
                sim_running=self.sim_running,
                sim_speed=self.sim_speed,
                timestamp=self._sim_now(),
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
                demo=copy.deepcopy(self.demo),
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
                summary=(
                    f"{sig.bot_name} [{sig.action.value}] signal: "
                    + (
                        f"HOLD ({sig.asset})"
                        if sig.action == SignalAction.HOLD
                        else f"{sig.direction.value} ${sig.requested_notional_usd:,.0f} {sig.asset}"
                    )
                ),
                reason=(
                    f"Source={sig.source}, Ref=${sig.reference_price:,.2f}, "
                    f"Edge={sig.expected_edge_bps:.1f} bps"
                    + (f" · Rule: {sig.rule_reason}" if sig.rule_reason else "")
                ),
                metadata={"signal_id": sig.signal_id, "action": sig.action.value},
                ts=now,
            )

        if sig.action == SignalAction.HOLD:
            bot.signals_hold += 1
            cat = "ARBITRATION_HOLD"
            sev = "INFO"
            log_summary = f"HOLD: {sig.bot_name} ({sig.asset}) — $0 execution"
        elif decision.outcome == DecisionOutcome.ALLOW:
            bot.signals_allowed += 1
            cat = "ARBITRATION_ALLOW"
            sev = "INFO"
            log_summary = (
                f"ALLOW [{sig.action.value}]: {sig.bot_name} {sig.direction.value} "
                f"${decision.approved_notional_usd:,.0f}/${sig.requested_notional_usd:,.0f}"
            )
        elif decision.outcome == DecisionOutcome.REDUCE:
            bot.signals_reduced += 1
            cat = "ARBITRATION_REDUCE"
            sev = "WARN"
            log_summary = (
                f"REDUCE [{sig.action.value}]: {sig.bot_name} {sig.direction.value} "
                f"${decision.approved_notional_usd:,.0f}/${sig.requested_notional_usd:,.0f}"
            )
        elif decision.outcome == DecisionOutcome.DELAY:
            bot.signals_delayed += 1
            cat = "ARBITRATION_DELAY"
            sev = "WARN"
            log_summary = (
                f"DELAY [{sig.action.value}]: {sig.bot_name} {sig.direction.value} "
                f"${sig.requested_notional_usd:,.0f}"
            )
        else:
            bot.signals_blocked += 1
            cat = "ARBITRATION_BLOCK"
            sev = "CRITICAL"
            log_summary = (
                f"BLOCK [{sig.action.value}]: {sig.bot_name} {sig.direction.value} "
                f"$0/${sig.requested_notional_usd:,.0f}"
            )

        self._log(
            category=cat,
            severity=sev,
            source=sig.bot_name,
            asset=sig.asset,
            summary=log_summary,
            reason=decision.reason,
            metadata={
                "decision_id": decision.decision_id,
                "action": sig.action.value,
                "approved_notional_usd": decision.approved_notional_usd,
                "total_cost_bps": decision.total_cost_bps,
                "re_evaluated": re_eval,
            },
            ts=now,
        )

        if (
            sig.action != SignalAction.HOLD
            and decision.outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE)
            and decision.fill_price
        ):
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
                is_full_exit=(
                    sig.action == SignalAction.EXIT
                    and decision.outcome == DecisionOutcome.ALLOW
                ),
            )
            self.total_fees_paid_usd += decision.estimated_fee_usd
            self.total_slippage_cost_usd += slip_usd
            post_acc = self._current_account()
            post_coll = compute_collision_report(
                self.bots,
                self.manual_positions,
                self.assets,
                self.policy,
                post_acc,
                self.guardrails,
            )
            pos_label = (
                "FLAT ($0)"
                if bot.position_size_usd < 1.0
                else f"${bot.position_size_usd:,.0f} {bot.direction.value} @ avg ${bot.entry_price:,.2f}"
            )
            self._log(
                category="SIMULATED_FILL",
                severity="INFO",
                source=sig.bot_name,
                asset=sig.asset,
                summary=(
                    f"Fill [{sig.action.value}] ${decision.approved_notional_usd:,.0f} @ ${decision.fill_price:,.2f} "
                    f"→ {pos_label}"
                ),
                reason=(
                    f"Fee ${decision.estimated_fee_usd:.2f}, Slip {decision.estimated_slippage_bps:.1f} bps (${slip_usd:.2f}) | "
                    f"Fill rPnL ${realized_delta:+,.2f} (Bot rPnL ${bot.realized_pnl_usd:+,.2f}, uPnL ${bot.unrealized_pnl_usd:+,.2f}) | "
                    f"Free Margin ${post_acc.available_margin_usd:,.0f}, Gross Exp ${post_coll.total_gross_exposure_usd:,.0f}, "
                    f"Corr Risk {post_coll.correlated_cap_utilization_pct:.1f}%"
                ),
                metadata={
                    "action": sig.action.value,
                    "fill_price": decision.fill_price,
                    "avg_entry_price": bot.entry_price,
                    "fee_usd": decision.estimated_fee_usd,
                    "slippage_usd": slip_usd,
                    "realized_pnl_usd": realized_delta,
                    "unrealized_pnl_usd": bot.unrealized_pnl_usd,
                    "available_margin_usd": post_acc.available_margin_usd,
                    "gross_exposure_usd": post_coll.total_gross_exposure_usd,
                    "correlated_utilization_pct": post_coll.correlated_cap_utilization_pct,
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
            now = self._sim_now()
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
            now = self._sim_now()
            mark = self.assets[bot.asset].mark_price
            ref_px = round(mark * (1.0 + req.price_offset_pct / 100.0), 2)
            action = req.action or (
                SignalAction.BUY if req.direction == Direction.LONG else SignalAction.SELL
            )
            req_usd = 0.0 if action == SignalAction.HOLD else req.requested_notional_usd
            signal = IncomingSignal(
                signal_id=f"probe_{uuid.uuid4().hex[:8]}",
                bot_id=bot.bot_id,
                bot_name=bot.name,
                asset=bot.asset,
                action=action,
                direction=req.direction,
                requested_notional_usd=req_usd,
                reference_price=ref_px,
                created_at=now - req.signal_age_sec,
                expires_at=now + req.ttl_sec,
                expected_edge_bps=(
                    req.expected_edge_bps
                    if req.expected_edge_bps is not None
                    else bot.expected_edge_bps
                ),
                rule_reason=f"Operator probe [{action.value}]",
                source="MANUAL_PROBE",
            )
            return self.submit_signal(signal)

    def trigger_bot_signal(self, bot_id: str) -> ArbitrationDecision:
        with self._lock:
            bot = next((b for b in self.bots if b.bot_id == bot_id), None)
            if bot is None:
                raise ValueError(f"Unknown bot_id: {bot_id}")
            now = self._sim_now()
            bot.last_signal_ts = now
            bot.last_signal_sim_sec = self.sim_elapsed_sec
            asset = self.assets[bot.asset]
            action, sig_dir, req_usd, rule_reason = evaluate_bot_signal(
                bot, asset, self.market_history
            )
            bot.last_signal_action = action
            bot.last_signal_reason = rule_reason
            signal = IncomingSignal(
                signal_id=f"sig_{uuid.uuid4().hex[:8]}",
                bot_id=bot.bot_id,
                bot_name=bot.name,
                asset=bot.asset,
                action=action,
                direction=sig_dir,
                requested_notional_usd=req_usd,
                reference_price=round(asset.mark_price, 2),
                created_at=now,
                expires_at=now + 18.0,
                expected_edge_bps=bot.expected_edge_bps,
                rule_reason=rule_reason,
                source="AUTO",
            )
            return self.submit_signal(signal)

    def step_tick(self, force: bool = False) -> ConductorSnapshot:
        """Advance central simulation clock by 1 tick (market walk, funding clock, delayed signals, rule-driven bots)."""
        with self._lock:
            if not self.sim_running and not force:
                return self.get_snapshot()

            self.tick_count += 1
            self.sim_elapsed_sec += 1
            now = self._sim_now()

            btc = self.assets["BTC-PERP"]
            eth = self.assets["ETH-PERP"]

            # Advance synthetic random walk ONLY in SIMULATED mode; LIVE_DELTA uses live exchange quotes
            if self.market_data_mode != "LIVE_DELTA":
                corr = self.policy.btc_eth_correlation
                z1 = self._rng.gauss(0.0, 1.0)
                z2 = self._rng.gauss(0.0, 1.0)
                eps_btc = z1
                eps_eth = corr * z1 + math.sqrt(max(0.0, 1.0 - corr * corr)) * z2

                dt_scale = math.sqrt(1.0 / (365.0 * 24.0 * 60.0)) * 2.2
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
            coll_pre = compute_collision_report(
                self.bots, self.manual_positions, self.assets, self.policy, acc, self.guardrails
            )
            # Append new market tick so bot rules evaluate latest price window
            self.market_history.append(
                MarketTickPoint(
                    tick=self.tick_count,
                    timestamp=now,
                    btc_price=btc.mark_price,
                    eth_price=eth.mark_price,
                    btc_vol_pct=btc.volatility_ann_pct,
                    eth_vol_pct=eth.volatility_ann_pct,
                    equity=acc.equity_usd,
                    gross_exposure_usd=coll_pre.total_gross_exposure_usd,
                    correlated_exposure_usd=coll_pre.correlated_directional_exposure_usd,
                )
            )
            self.market_history = self.market_history[-120:]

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
                    source="NEMESIS_ENGINE",
                    asset="PORTFOLIO",
                    summary="Crash Brake automatically engaged",
                    reason=self.policy.crash_brake_reason,
                    ts=now,
                )

            # Enforce human-approved active guardrails if live portfolio exceeds threshold
            if self.guardrails:
                self.cash_balance_usd, g_fee, g_slip, g_events = apply_active_guardrail_derisking(
                    self.bots,
                    self.manual_positions,
                    self.assets,
                    self.policy,
                    self.guardrails,
                    self.cash_balance_usd,
                )
                if g_events:
                    self.total_fees_paid_usd += g_fee
                    self.total_slippage_cost_usd += g_slip
                    for msg in g_events:
                        self._log(
                            category="SIMULATED_FILL",
                            severity="WARN",
                            source="APPROVED_GUARDRAIL",
                            asset="PORTFOLIO",
                            summary=msg,
                            reason=f"Active human-approved guardrail trimmed excess exposure (fee ${g_fee:.2f}, slip ${g_slip:.2f}).",
                            ts=now,
                        )

            # Advance Funding Clock countdown
            self.funding_countdown_seconds = max(0, self.funding_countdown_seconds - 1)
            if self.funding_countdown_seconds == 0:
                self._execute_funding_settlement(now)
                if self.demo.active and self.demo.current_step == 4:
                    # Pause automatically upon Step 4 funding settlement so accumulated collision state remains intact for Steps 5-9
                    self.sim_running = False

            # Re-evaluate delayed signals queue against simulation clock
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

            # Trigger scheduled bot rule evaluations using Simulation Clock (suppressed during Step 4 countdown hold)
            if not (self.demo.active and self.demo.current_step == 4):
                for bot in self.bots:
                    if bot.status != BotStatus.ACTIVE:
                        continue
                    if (self.sim_elapsed_sec - bot.last_signal_sim_sec) >= bot.signal_frequency_sec:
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
            # Update latest tick point with post-fill equity and exposure
            if self.market_history:
                self.market_history[-1].equity = acc_end.equity_usd
                self.market_history[-1].gross_exposure_usd = coll.total_gross_exposure_usd
                self.market_history[-1].correlated_exposure_usd = coll.correlated_directional_exposure_usd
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
            self._execute_funding_settlement(self._sim_now())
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
            if patch.rules is not None:
                for field, val in patch.rules.model_dump(exclude_none=True).items():
                    old_val = getattr(bot.rules, field)
                    if old_val != val:
                        changes.append(f"rule.{field} {old_val}->{val}")
                        setattr(bot.rules, field, val)

            reprice_positions(self.bots, self.manual_positions, self.assets)
            now = self._sim_now()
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
            now = self._sim_now()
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
            now = self._sim_now()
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
            now = self._sim_now()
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
            self._check_collision_alerts(self._sim_now())
            self._persist_state()
            return self.get_snapshot()

    def set_sim_playback(self, running: bool | None = None, speed: float | None = None) -> ConductorSnapshot:
        with self._lock:
            notes: list[str] = []
            if running is not None and running != self.sim_running:
                self.sim_running = running
                notes.append("RESUMED" if running else "PAUSED")
            if speed is not None:
                clamped = max(0.25, min(8.0, speed))
                if clamped != self.sim_speed:
                    self.sim_speed = clamped
                    notes.append(f"SPEED {clamped}x")
            if notes:
                self._log(
                    category="SIM_PLAYBACK",
                    severity="INFO",
                    source="OPERATOR",
                    asset="PORTFOLIO",
                    summary=f"Simulation clock {', '.join(notes)}",
                    reason=f"Sim clock at {_fmt_sim_hms(self.sim_elapsed_sec)} (tick {self.tick_count}), speed={self.sim_speed}x, running={self.sim_running}.",
                )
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
                total_steps=config.calm_steps + config.crash_speed_steps + max(6, config.crash_speed_steps // 3),
                calm_steps=config.calm_steps,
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
                summary=(
                    f"Black Swan started (BTC -{config.btc_crash_pct:.0f}% / ETH -{config.eth_crash_pct:.0f}%, "
                    f"{config.volatility_pct:.0f}% vol)"
                ),
                reason=(
                    f"Twin-portfolio path: {config.calm_steps} calm steps -> {config.crash_speed_steps} crash steps | "
                    f"Funding shock {config.funding_shock_bps:+.0f} bps, Slippage +{config.slippage_shock_bps:.0f} bps."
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
                    f"Black Swan finished: Net Delta ${res.capital_saved_usd:+,.0f} "
                    f"(Calm Sacrificed ${res.profit_sacrificed_calm_usd:+,.0f}, Crash Avoided ${res.losses_avoided_crash_usd:+,.0f})"
                ),
                reason=(
                    f"Portfolio A (Uncoordinated): P&L ${unp.net_pnl_usd:+,.0f} (Calm ${unp.calm_pnl_usd:+,.0f}, Crash ${unp.crash_pnl_usd:+,.0f}), "
                    f"MaxDD {unp.max_drawdown_pct:.1f}%, Liquidated={unp.liquidated}. "
                    f"Portfolio B (NEMESIS): P&L ${prot.net_pnl_usd:+,.0f} (Calm ${prot.calm_pnl_usd:+,.0f}, Crash ${prot.crash_pnl_usd:+,.0f}), "
                    f"MaxDD {prot.max_drawdown_pct:.1f}%, Blocked={prot.signals_blocked}, Reduced={prot.signals_reduced}."
                ),
                metadata={
                    "run_id": res.run_id,
                    "capital_saved_usd": res.capital_saved_usd,
                    "profit_sacrificed_calm_usd": res.profit_sacrificed_calm_usd,
                    "losses_avoided_crash_usd": res.losses_avoided_crash_usd,
                },
            )
            if self.demo.active:
                has_active_gr = any(g.status == GuardrailStatus.ACTIVE for g in self.guardrails)
                done_steps = [5, 6, 9] if has_active_gr else [5, 6]
                for s in done_steps:
                    if s not in self.demo.completed_steps:
                        self.demo.completed_steps.append(s)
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
                proposal = propose_guardrail_from_worst_case(
                    snap.worst_case_scenario,
                    policy,
                    guardrails,
                    initial_assets=assets,
                    initial_bots=bots,
                    initial_manual=manual,
                    initial_cash=cash,
                    initial_capital=cap,
                )
                with self._lock:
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
            if self.demo.active and 7 not in self.demo.completed_steps:
                self.demo.completed_steps.append(7)
            self.db.save_simulation_run(res.run_id, "RED_TEAM", time.time(), res.model_dump())

    def review_guardrail(self, guardrail_id: str, approve: bool) -> ConductorSnapshot:
        with self._lock:
            gr = next((g for g in self.guardrails if g.guardrail_id == guardrail_id), None)
            if gr is None:
                raise ValueError(f"Unknown guardrail_id: {guardrail_id}")
            now = self._sim_now()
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
            if self.demo.active and approve and 8 not in self.demo.completed_steps:
                self.demo.completed_steps.append(8)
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

    def start_or_reset_demo(self) -> ConductorSnapshot:
        """Restore clean Step 1 starting conditions for the 10-step Guided Judging Demo."""
        with self._lock:
            self.db.clear_all_for_reset()
            self._init_defaults(log_reset=False)
            self.sim_running = False
            self.sim_speed = 1.0
            self.manual_positions = []
            self.funding_interval_seconds = 120
            self.funding_countdown_seconds = 18

            # Initialize 4 individually safe bots with comfortable headroom & low shared exposure
            safe_sizes = {
                "btc_trend_follower": (40000.0, Direction.LONG, 93800.0, 120000.0),
                "btc_dip_buyer": (30000.0, Direction.LONG, 94100.0, 100000.0),
                "eth_volatility_strategy": (25000.0, Direction.LONG, 3290.0, 90000.0),
                "btc_carry_strategy": (18000.0, Direction.SHORT, 94600.0, 80000.0),
            }
            for b in self.bots:
                sz, d, entry, limit = safe_sizes[b.bot_id]
                mark = self.assets[b.asset].mark_price
                b.direction = d
                b.position_size_usd = sz
                b.quantity = round(sz / max(mark, 1.0), 8)
                b.entry_price = entry
                b.risk_limit_usd = limit
                b.status = BotStatus.ACTIVE
                b.last_signal_sim_sec = 0

            reprice_positions(self.bots, self.manual_positions, self.assets)
            acc = self._current_account()
            self.peak_equity_usd = acc.equity_usd
            self.max_drawdown_pct = 0.0
            coll = compute_collision_report(
                self.bots, self.manual_positions, self.assets, self.policy, acc, self.guardrails
            )
            self._last_collision_warn_keys = {w.warning_id for w in coll.warnings}
            self.market_history = [
                MarketTickPoint(
                    tick=0,
                    timestamp=self._sim_now(),
                    btc_price=self.assets["BTC-PERP"].mark_price,
                    eth_price=self.assets["ETH-PERP"].mark_price,
                    btc_vol_pct=self.assets["BTC-PERP"].volatility_ann_pct,
                    eth_vol_pct=self.assets["ETH-PERP"].volatility_ann_pct,
                    equity=acc.equity_usd,
                    gross_exposure_usd=coll.total_gross_exposure_usd,
                    correlated_exposure_usd=coll.correlated_directional_exposure_usd,
                )
            ]
            self.demo = DemoState(
                active=True,
                current_step=1,
                completed_steps=[],
                funding_probe_decision_id=None,
                step_note=(
                    f"Step 1 ready: 4 individually safe bots initialized "
                    f"(max bot util {coll.max_individual_bot_utilization_pct:.1f}%, "
                    f"shared cap {coll.correlated_cap_utilization_pct:.1f}%)."
                ),
            )
            self._log(
                category="SYSTEM_RESET",
                severity="INFO",
                source="GUIDED_DEMO",
                asset="PORTFOLIO",
                summary="Guided Demo reset: Step 1 — Four individually safe bots initialized",
                reason=(
                    f"Clean starting conditions restored: max individual bot cap {coll.max_individual_bot_utilization_pct:.1f}%, "
                    f"combined correlated exposure ${coll.correlated_directional_exposure_usd:,.0f} "
                    f"({coll.correlated_cap_utilization_pct:.1f}% of ${coll.correlated_cap_usd:,.0f} cap)."
                ),
                metadata={"demo_step": 1, "simulated": True},
            )
            self._persist_state()
            return self.get_snapshot()

    def exit_demo(self) -> ConductorSnapshot:
        with self._lock:
            self.demo.active = False
            self._persist_state()
            return self.get_snapshot()

    def _mark_demo_step_done(self, step: int) -> None:
        if step not in self.demo.completed_steps:
            self.demo.completed_steps.append(step)

    def prepare_demo_step(
        self,
        step_num: int,
        execute: bool = True,
    ) -> dict[str, Any]:
        """Execute deterministic state transitions for Guided Demo Steps 1-10."""
        if step_num < 1 or step_num > 10:
            raise ValueError(f"Invalid demo step {step_num}; must be 1..10")

        if step_num == 1 and execute:
            snap = self.start_or_reset_demo()
            return {"snapshot": snap, "async_action": None, "config": None}

        with self._lock:
            self.demo.active = True
            self.demo.current_step = step_num
            async_action: str | None = None
            async_cfg: Any = None

            if step_num == 2 and execute and 2 not in self.demo.completed_steps:
                self.sim_running = False
                for _ in range(2):
                    self.step_tick(force=True)
                for b_id, size_usd, edge in [
                    ("btc_trend_follower", 32000.0, 24.0),
                    ("btc_dip_buyer", 28000.0, 22.0),
                    ("eth_volatility_strategy", 30000.0, 25.0),
                ]:
                    b = next(bot for bot in self.bots if bot.bot_id == b_id)
                    self.submit_signal_probe(
                        SignalProbeRequest(
                            bot_id=b_id,
                            action=SignalAction.BUY,
                            direction=Direction.LONG,
                            requested_notional_usd=size_usd,
                            price_offset_pct=0.0,
                            signal_age_sec=0.3,
                            ttl_sec=20.0,
                            expected_edge_bps=edge,
                        )
                    )
                self.step_tick(force=True)
                coll = compute_collision_report(
                    self.bots,
                    self.manual_positions,
                    self.assets,
                    self.policy,
                    self._current_account(),
                    self.guardrails,
                )
                self._mark_demo_step_done(1)
                self._mark_demo_step_done(2)
                self.demo.step_note = (
                    f"Step 2 complete: 3 BUY signals executed; positions accumulated while every bot remains individually <= "
                    f"{coll.max_individual_bot_utilization_pct:.1f}% (shared cap {coll.correlated_cap_utilization_pct:.1f}%)."
                )

            elif step_num == 3 and execute and 3 not in self.demo.completed_steps:
                self.sim_running = False
                if 2 not in self.demo.completed_steps:
                    self.prepare_demo_step(2, execute=True)
                    self.demo.current_step = 3
                self.submit_signal_probe(
                    SignalProbeRequest(
                        bot_id="btc_dip_buyer",
                        action=SignalAction.BUY,
                        direction=Direction.LONG,
                        requested_notional_usd=18000.0,
                        price_offset_pct=0.0,
                        signal_age_sec=0.3,
                        ttl_sec=20.0,
                        expected_edge_bps=22.0,
                    )
                )
                self.submit_signal_probe(
                    SignalProbeRequest(
                        bot_id="btc_trend_follower",
                        action=SignalAction.BUY,
                        direction=Direction.LONG,
                        requested_notional_usd=20000.0,
                        price_offset_pct=0.0,
                        signal_age_sec=0.3,
                        ttl_sec=20.0,
                        expected_edge_bps=24.0,
                    )
                )
                if not self.manual_positions:
                    self.add_manual_position(
                        ManualPositionCreate(
                            label="Discretionary Desk Long",
                            asset="BTC-PERP",
                            direction=Direction.LONG,
                            position_size_usd=48000.0,
                        )
                    )
                self.step_tick(force=True)
                coll = compute_collision_report(
                    self.bots,
                    self.manual_positions,
                    self.assets,
                    self.policy,
                    self._current_account(),
                    self.guardrails,
                )
                self._mark_demo_step_done(3)
                self.demo.step_note = (
                    f"Step 3 collision revealed: Max individual bot cap is {coll.max_individual_bot_utilization_pct:.1f}% (safe), "
                    f"yet combined correlated exposure reached ${coll.correlated_directional_exposure_usd:,.0f} "
                    f"({coll.correlated_cap_utilization_pct:.1f}% of ${coll.correlated_cap_usd:,.0f} shared limit)."
                )

            elif step_num == 4 and execute:
                self.sim_running = False
                if 3 not in self.demo.completed_steps:
                    self.prepare_demo_step(3, execute=True)
                    self.demo.current_step = 4
                if 4 not in self.demo.completed_steps:
                    self.update_funding_config(
                        FundingConfigUpdate(
                            interval_seconds=120,
                            countdown_seconds=10,
                            btc_funding_rate_8h_bps=16.0,
                            eth_funding_rate_8h_bps=10.5,
                        )
                    )
                    dec = self.submit_signal_probe(
                        SignalProbeRequest(
                            bot_id="btc_trend_follower",
                            action=SignalAction.BUY,
                            direction=Direction.LONG,
                            requested_notional_usd=15000.0,
                            price_offset_pct=0.0,
                            signal_age_sec=0.4,
                            ttl_sec=20.0,
                            expected_edge_bps=18.0,
                        )
                    )
                    self.demo.funding_probe_decision_id = dec.decision_id
                    # Pause auto-bot noise briefly so countdown approaches 00:00 cleanly while signal stays focused
                    for b in self.bots:
                        b.last_signal_sim_sec = self.sim_elapsed_sec
                    self.sim_running = True
                    self.sim_speed = 1.0
                    self._mark_demo_step_done(4)
                    self.demo.step_note = (
                        f"Step 4 active: Funding countdown at {self.funding_countdown_seconds}s (<=30s snapshot window -> 100% weight); "
                        f"incoming BTC LONG cost {dec.total_cost_bps:.1f} bps vs 18.0 bps edge was {dec.outcome.value}."
                    )

            elif step_num == 5:
                self.sim_running = False
                if self.black_swan_result.status == "IDLE":
                    self.black_swan_result.config = BlackSwanConfig(
                        btc_crash_pct=30.0,
                        eth_crash_pct=36.0,
                        crash_speed_steps=30,
                        volatility_pct=195.0,
                        funding_shock_bps=-70.0,
                        slippage_shock_bps=80.0,
                        calm_steps=10,
                        btc_eth_correlation=0.92,
                        seed=42,
                    )
                self.demo.step_note = (
                    "Step 5: Configure BTC/ETH crash depth, speed, volatility, funding shock, and slippage, then press TRIGGER BLACK SWAN."
                )

            elif step_num == 6:
                self.sim_running = False
                if execute and self.black_swan_result.status == "IDLE":
                    async_action = "BLACK_SWAN"
                    async_cfg = copy.deepcopy(self.black_swan_result.config)
                    self.demo.step_note = "Step 6: Streaming twin-fleet Black Swan simulation (Portfolio A vs Portfolio B)..."
                else:
                    self.demo.step_note = "Step 6: Side-by-side comparison of Portfolio A (Uncoordinated) vs Portfolio B (NEMESIS)."

            elif step_num == 7:
                self.sim_running = False
                if execute and self.red_team_result.status == "IDLE":
                    async_action = "RED_TEAM"
                    async_cfg = copy.deepcopy(self.red_team_result.config)
                    async_cfg.generations = 8
                    self.demo.step_note = "Step 7: Running Red Team Genetic Algorithm to evolve worse bounded stress scenarios..."
                else:
                    self.demo.step_note = "Step 7: Configure and evolve bounded Red Team scenarios to discover worst-case vulnerabilities."

            elif step_num == 8:
                self.sim_running = False
                if execute and self.red_team_result.status == "IDLE":
                    async_action = "RED_TEAM"
                    async_cfg = copy.deepcopy(self.red_team_result.config)
                    async_cfg.generations = 8
                    self.demo.step_note = "Step 8: Running Red Team GA first to generate a verifiable guardrail proposal..."
                else:
                    pending = [g for g in self.guardrails if g.status == GuardrailStatus.PENDING_APPROVAL]
                    if pending:
                        self.demo.step_note = f"Step 8: Review '{pending[0].title}' crash test & calm opportunity cost, then click APPROVE GUARDRAIL."
                    else:
                        self.demo.step_note = "Step 8: Proposed guardrail governance ready."

            elif step_num == 9:
                self.sim_running = False
                active_gr = [g for g in self.guardrails if g.status == GuardrailStatus.ACTIVE]
                if not active_gr:
                    raise ValueError(
                        "Approve the proposed guardrail in Step 8 before replaying the scenario."
                    )
                if execute:
                    worst = self.red_team_result.worst_case_scenario
                    if worst is not None:
                        replay_cfg = BlackSwanConfig(
                            btc_crash_pct=worst.crash_depth_pct,
                            eth_crash_pct=min(80.0, round(worst.crash_depth_pct * 1.16, 1)),
                            crash_speed_steps=worst.crash_speed_steps,
                            volatility_pct=worst.volatility_pct,
                            funding_shock_bps=worst.funding_rate_bps,
                            slippage_shock_bps=worst.slippage_bps,
                            calm_steps=8,
                            btc_eth_correlation=worst.btc_eth_correlation,
                            seed=42,
                        )
                    else:
                        replay_cfg = copy.deepcopy(self.black_swan_result.config)
                    async_action = "BLACK_SWAN"
                    async_cfg = replay_cfg
                    self.demo.step_note = (
                        f"Step 9: Replaying stress scenario (-{replay_cfg.btc_crash_pct:.1f}% BTC) with human-approved guardrail ACTIVE."
                    )

            elif step_num == 10:
                self.sim_running = False
                self._mark_demo_step_done(10)
                self.demo.step_note = (
                    "Step 10: Final 3-way performance comparison (Uncoordinated vs Base NEMESIS vs Guardrail-Protected) and persistent SQLite Audit Trail."
                )

            self._persist_state()
            return {
                "snapshot": self.get_snapshot(),
                "async_action": async_action,
                "config": async_cfg,
            }

    def _reanchor_positions_for_mark(self, symbol: str, old_mark: float, new_mark: float) -> None:
        if old_mark <= 0 or new_mark <= 0:
            return
        scale = new_mark / old_mark
        for b in self.bots:
            if b.asset == symbol:
                b.entry_price = round(b.entry_price * scale, 2)
                b.quantity = round(b.position_size_usd / new_mark, 8)
        for m in self.manual_positions:
            if m.asset == symbol:
                m.entry_price = round(m.entry_price * scale, 2)
                m.quantity = round(m.position_size_usd / new_mark, 8)

    def apply_live_delta_quotes(
        self,
        quotes: dict[str, dict[str, Any]],
        reanchor_positions: bool = False,
    ) -> None:
        with self._lock:
            for sym in ("BTC-PERP", "ETH-PERP"):
                q = quotes.get(sym)
                if not q:
                    continue
                asset = self.assets[sym]
                old_mark = asset.mark_price
                new_mark = float(q["mark_price"])
                if reanchor_positions:
                    self._reanchor_positions_for_mark(sym, old_mark, new_mark)

                asset.mark_price = new_mark
                asset.index_price = float(q["index_price"])
                asset.bid_price = float(q["bid_price"])
                asset.ask_price = float(q["ask_price"])
                asset.funding_rate_8h_bps = float(q["funding_rate_8h_bps"])
                asset.change_pct = float(q["change_pct"])
                asset.base_slippage_bps = round(max(1.5, float(q["spread_bps"]) * 0.65), 2)
                asset.session_open_price = round(
                    new_mark / max(0.2, 1.0 + asset.change_pct / 100.0), 2
                )

            self.feed_status = "LIVE_DELTA_CONNECTED"
            self.feed_last_updated = time.time()
            self.feed_exchange_source = "api.india.delta.exchange (Read-Only)"
            reprice_positions(self.bots, self.manual_positions, self.assets)

    def set_feed_error(self, err: str) -> None:
        with self._lock:
            self.feed_status = f"LIVE_DELTA_ERROR: {err[:120]}"

    def set_market_data_mode(
        self,
        mode: str,
        initial_quotes: dict[str, dict[str, Any]] | None = None,
    ) -> ConductorSnapshot:
        with self._lock:
            if mode == "LIVE_DELTA":
                if not initial_quotes:
                    raise ValueError("Live Delta Exchange quotes required to enable LIVE_DELTA mode")
                self.market_data_mode = "LIVE_DELTA"
                self.apply_live_delta_quotes(initial_quotes, reanchor_positions=True)
                self._log(
                    category="DATA_MODE_CHANGE",
                    severity="INFO",
                    source="DELTA_FEED",
                    asset="PORTFOLIO",
                    summary="Switched to Live Delta Exchange public feed (Paper Execution)",
                    reason=(
                        f"Streaming live read-only BTCUSD (${self.assets['BTC-PERP'].mark_price:,.2f}, "
                        f"funding {self.assets['BTC-PERP'].funding_rate_8h_bps:+.2f} bps) and "
                        f"ETHUSD (${self.assets['ETH-PERP'].mark_price:,.2f}). Orders remain paper/simulated."
                    ),
                )
            else:
                self.market_data_mode = "SIMULATED"
                self.feed_status = "SIMULATED_WALK"
                self.feed_last_updated = None
                self.feed_exchange_source = "SIMULATED_LOCAL"
                for sym, base_px, base_open, base_fund, base_slip in [
                    ("BTC-PERP", 94500.0, 93900.0, 1.5, 3.5),
                    ("ETH-PERP", 3320.0, 3295.0, 1.2, 4.5),
                ]:
                    asset = self.assets[sym]
                    self._reanchor_positions_for_mark(sym, asset.mark_price, base_px)
                    asset.mark_price = base_px
                    asset.index_price = round(base_px * (1.0 - base_fund / 100000.0), 2)
                    asset.bid_price = round(base_px * (1.0 - base_slip / 10000.0), 2)
                    asset.ask_price = round(base_px * (1.0 + base_slip / 10000.0), 2)
                    asset.funding_rate_8h_bps = base_fund
                    asset.base_slippage_bps = base_slip
                    asset.session_open_price = base_open
                    asset.change_pct = round(((base_px - base_open) / base_open) * 100.0, 2)
                reprice_positions(self.bots, self.manual_positions, self.assets)
                self._log(
                    category="DATA_MODE_CHANGE",
                    severity="INFO",
                    source="NEMESIS_ENGINE",
                    asset="PORTFOLIO",
                    summary="Switched back to Pure Simulation Mode",
                    reason="Synthetic correlated random-walk ticks and simulated funding schedules restored.",
                )

            acc = self._current_account()
            coll = compute_collision_report(
                self.bots, self.manual_positions, self.assets, self.policy, acc, self.guardrails
            )
            if self.market_history:
                self.market_history.append(
                    MarketTickPoint(
                        tick=self.tick_count,
                        timestamp=self._sim_now(),
                        btc_price=self.assets["BTC-PERP"].mark_price,
                        eth_price=self.assets["ETH-PERP"].mark_price,
                        btc_vol_pct=self.assets["BTC-PERP"].volatility_ann_pct,
                        eth_vol_pct=self.assets["ETH-PERP"].volatility_ann_pct,
                        equity=acc.equity_usd,
                        gross_exposure_usd=coll.total_gross_exposure_usd,
                        correlated_exposure_usd=coll.correlated_directional_exposure_usd,
                    )
                )
            self._persist_state()
            return self.get_snapshot()
