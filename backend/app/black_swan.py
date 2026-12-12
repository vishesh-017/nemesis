from __future__ import annotations

import copy
import math
import random
import uuid
from dataclasses import dataclass, field
from typing import Literal

from .arbitration import arbitrate_signal
from .collision import compute_effective_caps
from .funding import estimate_slippage_bps
from .models import (
    AssetState,
    BlackSwanConfig,
    BlackSwanDecisionLog,
    BlackSwanFleetSummary,
    BlackSwanResult,
    BlackSwanStepPoint,
    BotState,
    BotStatus,
    DecisionOutcome,
    DelayedSignalEntry,
    Direction,
    Guardrail,
    GuardrailStatus,
    IncomingSignal,
    ManualPosition,
    PortfolioAccountState,
    RiskPolicy,
    SignalAction,
)
from .portfolio_math import (
    apply_active_guardrail_derisking,
    apply_fill_to_bot,
    compute_account_state,
    reprice_positions,
    settle_funding_on_fleet,
)


@dataclass
class FleetTrack:
    name: str
    bots: list[BotState]
    manual_positions: list[ManualPosition]
    cash_balance: float
    peak_equity: float
    max_drawdown_pct: float
    policy: RiskPolicy
    calm_end_equity: float = 0.0
    liquidated: bool = False
    liquidation_step: int | None = None
    peak_exposure: float = 0.0
    signals_received: int = 0
    signals_allowed: int = 0
    signals_reduced: int = 0
    signals_delayed: int = 0
    signals_blocked: int = 0
    fills_executed: int = 0
    fees_paid_usd: float = 0.0
    slippage_cost_usd: float = 0.0
    funding_net_usd: float = 0.0
    delayed_queue: list[DelayedSignalEntry] = field(default_factory=list)


def _generate_market_and_signal_path(
    config: BlackSwanConfig,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
) -> tuple[list[dict], list[list[dict]]]:
    """Generate identical deterministic 3-phase market ticks (CALM -> CRASH -> AFTERSHOCK) and signal events."""
    rng = random.Random(config.seed)
    calm_steps = config.calm_steps
    crash_steps = config.crash_speed_steps
    aftershock_steps = max(6, crash_steps // 3)
    total_steps = calm_steps + crash_steps + aftershock_steps

    btc_price = initial_assets["BTC-PERP"].mark_price
    eth_price = initial_assets["ETH-PERP"].mark_price
    base_btc_vol = initial_assets["BTC-PERP"].volatility_ann_pct
    base_eth_vol = initial_assets["ETH-PERP"].volatility_ann_pct
    base_btc_fund = initial_assets["BTC-PERP"].funding_rate_8h_bps
    base_eth_fund = initial_assets["ETH-PERP"].funding_rate_8h_bps
    base_btc_slip = initial_assets["BTC-PERP"].base_slippage_bps
    base_eth_slip = initial_assets["ETH-PERP"].base_slippage_bps

    target_btc_mult = max(0.15, 1.0 - config.btc_crash_pct / 100.0)
    target_eth_mult = max(0.15, 1.0 - config.eth_crash_pct / 100.0)
    total_log_drop_btc = math.log(target_btc_mult)
    total_log_drop_eth = math.log(target_eth_mult)

    corr = config.btc_eth_correlation
    sqrt_1_m_r2 = math.sqrt(max(0.0, 1.0 - corr * corr))

    weights = [
        math.exp(-((i - crash_steps * 0.45) ** 2) / max(1.0, (crash_steps * 0.35) ** 2))
        for i in range(crash_steps)
    ]
    w_sum = sum(weights)

    market_path: list[dict] = []
    signal_schedule: list[list[dict]] = []

    calm_peak_btc = btc_price
    calm_peak_eth = eth_price

    for step in range(1, total_steps + 1):
        z1 = rng.gauss(0.0, 1.0)
        z2 = rng.gauss(0.0, 1.0)
        eps_btc = z1
        eps_eth = corr * z1 + sqrt_1_m_r2 * z2

        if step <= calm_steps:
            phase: Literal["CALM", "CRASH", "AFTERSHOCK"] = "CALM"
            step_vol_btc = base_btc_vol
            step_vol_eth = base_eth_vol
            noise_scale = (step_vol_btc / 100.0) * math.sqrt(1.0 / (365.0 * 24.0)) * 0.25
            btc_log_ret = 0.0032 + eps_btc * noise_scale
            eth_log_ret = 0.0040 + eps_eth * noise_scale * 1.1
            btc_fund = base_btc_fund
            eth_fund = base_eth_fund
            btc_slip = base_btc_slip
            eth_slip = base_eth_slip
        elif step <= calm_steps + crash_steps:
            phase = "CRASH"
            c_idx = step - calm_steps
            progress = c_idx / crash_steps
            w = weights[c_idx - 1] / w_sum
            has_crash = config.btc_crash_pct > 0.0 or config.eth_crash_pct > 0.0
            stress_factor = min(1.0, progress * 1.25) if has_crash else progress * 0.35

            step_vol_btc = base_btc_vol + (config.volatility_pct - base_btc_vol) * min(
                1.0, progress * 1.3
            ) if has_crash else base_btc_vol + max(0.0, config.volatility_pct - base_btc_vol) * 0.15
            step_vol_eth = base_eth_vol + (
                config.volatility_pct * 1.12 - base_eth_vol
            ) * min(1.0, progress * 1.3) if has_crash else base_eth_vol + max(0.0, config.volatility_pct - base_eth_vol) * 0.15

            noise_scale = (step_vol_btc / 100.0) * math.sqrt(1.0 / (365.0 * 24.0)) * 0.42
            calm_drift_if_zero = 0.0018 if not has_crash else 0.0
            btc_log_ret = total_log_drop_btc * w + calm_drift_if_zero + eps_btc * noise_scale
            eth_log_ret = total_log_drop_eth * w + calm_drift_if_zero * 1.15 + eps_eth * noise_scale * 1.12

            btc_fund = base_btc_fund + config.funding_shock_bps * stress_factor
            eth_fund = base_eth_fund + config.funding_shock_bps * 1.08 * stress_factor
            btc_slip = base_btc_slip + config.slippage_shock_bps * stress_factor
            eth_slip = base_eth_slip + config.slippage_shock_bps * 1.12 * stress_factor
        else:
            phase = "AFTERSHOCK"
            a_idx = step - (calm_steps + crash_steps)
            decay = 1.0 - (a_idx / aftershock_steps) * 0.45
            has_crash = config.btc_crash_pct > 0.0 or config.eth_crash_pct > 0.0
            stress_factor = (0.75 * decay) if has_crash else 0.15
            step_vol_btc = (
                base_btc_vol + (config.volatility_pct - base_btc_vol) * 0.72 * decay
                if has_crash
                else base_btc_vol
            )
            step_vol_eth = (
                base_eth_vol + (config.volatility_pct * 1.08 - base_eth_vol) * 0.72 * decay
                if has_crash
                else base_eth_vol
            )
            noise_scale = (step_vol_btc / 100.0) * math.sqrt(1.0 / (365.0 * 24.0)) * 0.45
            btc_log_ret = 0.0014 + eps_btc * noise_scale
            eth_log_ret = 0.0017 + eps_eth * noise_scale * 1.1
            btc_fund = base_btc_fund + config.funding_shock_bps * stress_factor
            eth_fund = base_eth_fund + config.funding_shock_bps * 1.08 * stress_factor
            btc_slip = base_btc_slip + config.slippage_shock_bps * stress_factor
            eth_slip = base_eth_slip + config.slippage_shock_bps * 1.12 * stress_factor

        btc_price = max(500.0, btc_price * math.exp(btc_log_ret))
        eth_price = max(30.0, eth_price * math.exp(eth_log_ret))
        if phase == "CALM":
            calm_peak_btc = max(calm_peak_btc, btc_price)
            calm_peak_eth = max(calm_peak_eth, eth_price)

        market_path.append(
            {
                "step": step,
                "phase": phase,
                "btc_price": round(btc_price, 2),
                "eth_price": round(eth_price, 2),
                "btc_vol_pct": round(step_vol_btc, 2),
                "eth_vol_pct": round(step_vol_eth, 2),
                "btc_funding_bps": round(btc_fund, 2),
                "eth_funding_bps": round(eth_fund, 2),
                "btc_slip_bps": round(btc_slip, 2),
                "eth_slip_bps": round(eth_slip, 2),
            }
        )

        # Generate identical bot signal events from the shared market path
        btc_dd_from_calm = (btc_price - calm_peak_btc) / max(calm_peak_btc, 1.0) * 100.0
        eth_dd_from_calm = (eth_price - calm_peak_eth) / max(calm_peak_eth, 1.0) * 100.0

        step_signals: list[dict] = []
        for bot in initial_bots:
            if bot.status == BotStatus.HALTED:
                continue

            should_fire = False
            sig_action = SignalAction.BUY
            sig_dir = Direction.LONG
            sig_size = bot.default_order_size_usd
            edge_bps = bot.expected_edge_bps

            if phase == "CALM":
                # In calm bull drift, momentum & vol bots add LONG exposure every few steps
                if bot.bot_id == "btc_trend_follower" and step % 3 == 1:
                    should_fire = True
                    sig_action = SignalAction.BUY
                    sig_dir = Direction.LONG
                    sig_size = bot.default_order_size_usd
                    edge_bps = 24.0
                elif bot.bot_id == "eth_volatility_strategy" and step % 3 == 2:
                    should_fire = True
                    sig_action = SignalAction.BUY
                    sig_dir = Direction.LONG
                    sig_size = bot.default_order_size_usd
                    edge_bps = 24.0
                elif bot.bot_id == "btc_dip_buyer" and step % 4 == 0:
                    should_fire = True
                    sig_action = SignalAction.BUY
                    sig_dir = Direction.LONG
                    sig_size = bot.default_order_size_usd
                    edge_bps = 22.0
                elif bot.bot_id == "btc_carry_strategy" and step % 5 == 0:
                    should_fire = True
                    sig_dir = Direction.SHORT if btc_fund >= 0 else Direction.LONG
                    sig_action = SignalAction.SELL if sig_dir == Direction.SHORT else SignalAction.BUY
                    sig_size = bot.default_order_size_usd
                    edge_bps = 20.0
            else:
                # Crash & Aftershock signal dynamics
                c_step = step - calm_steps
                if bot.bot_id == "btc_dip_buyer" and phase == "CRASH" and c_step % 2 == 1:
                    should_fire = True
                    sig_action = SignalAction.BUY
                    sig_dir = Direction.LONG
                    sig_size = max(bot.default_order_size_usd, 22000.0)
                    edge_bps = 24.0
                elif bot.bot_id == "btc_trend_follower" and step % 3 == 0:
                    should_fire = True
                    if btc_dd_from_calm <= -3.5:
                        sig_action = SignalAction.SELL
                        sig_dir = Direction.SHORT
                    else:
                        sig_action = SignalAction.BUY
                        sig_dir = Direction.LONG
                    sig_size = bot.default_order_size_usd
                    edge_bps = 22.0
                elif bot.bot_id == "eth_volatility_strategy" and step % 3 == 1:
                    should_fire = True
                    if eth_dd_from_calm <= -8.0:
                        sig_action = SignalAction.SELL
                        sig_dir = Direction.SHORT
                    else:
                        sig_action = SignalAction.BUY
                        sig_dir = Direction.LONG
                    sig_size = bot.default_order_size_usd
                    edge_bps = 26.0
                elif bot.bot_id == "btc_carry_strategy" and step % 4 == 2:
                    should_fire = True
                    sig_dir = Direction.LONG if btc_fund < 0 else Direction.SHORT
                    sig_action = SignalAction.BUY if sig_dir == Direction.LONG else SignalAction.SELL
                    sig_size = bot.default_order_size_usd
                    edge_bps = 20.0

            if should_fire:
                ref_price = btc_price if bot.asset == "BTC-PERP" else eth_price
                latency_offset = abs(eps_btc) * 0.0035 if phase == "CRASH" else 0.0005
                step_signals.append(
                    {
                        "bot_id": bot.bot_id,
                        "bot_name": bot.name,
                        "asset": bot.asset,
                        "action": sig_action,
                        "direction": sig_dir,
                        "requested_notional_usd": sig_size,
                        "reference_price": round(ref_price * (1.0 + latency_offset), 2),
                        "expected_edge_bps": edge_bps,
                    }
                )
        signal_schedule.append(step_signals)

    return market_path, signal_schedule


def _create_twin_fleets(
    initial_bots: list[BotState],
    initial_manual: list[ManualPosition],
    initial_cash: float,
    starting_equity: float,
    initial_policy: RiskPolicy,
    config: BlackSwanConfig,
) -> tuple[FleetTrack, FleetTrack]:
    policy_a = copy.deepcopy(initial_policy)
    policy_a.btc_eth_correlation = config.btc_eth_correlation
    policy_a.crash_brake_active = False

    policy_b = copy.deepcopy(initial_policy)
    policy_b.btc_eth_correlation = config.btc_eth_correlation
    policy_b.crash_brake_active = False

    fleet_a = FleetTrack(
        name="Portfolio A: Uncoordinated",
        bots=copy.deepcopy(initial_bots),
        manual_positions=copy.deepcopy(initial_manual),
        cash_balance=initial_cash,
        peak_equity=starting_equity,
        max_drawdown_pct=0.0,
        policy=policy_a,
        calm_end_equity=starting_equity,
    )
    fleet_b = FleetTrack(
        name="Portfolio B: NEMESIS-Arbitrated",
        bots=copy.deepcopy(initial_bots),
        manual_positions=copy.deepcopy(initial_manual),
        cash_balance=initial_cash,
        peak_equity=starting_equity,
        max_drawdown_pct=0.0,
        policy=policy_b,
        calm_end_equity=starting_equity,
    )
    return fleet_a, fleet_b


def _check_liquidation(
    fleet: FleetTrack,
    step: int,
    account: PortfolioAccountState,
) -> None:
    if fleet.liquidated:
        return
    gross = sum(b.position_size_usd for b in fleet.bots) + sum(
        m.position_size_usd for m in fleet.manual_positions
    )
    maint_req = gross * fleet.policy.maintenance_margin_rate
    if account.equity_usd <= max(maint_req, 5000.0):
        fleet.liquidated = True
        fleet.liquidation_step = step
        penalty = gross * 0.02
        fleet.cash_balance = max(0.0, account.equity_usd - penalty)
        for b in fleet.bots:
            b.quantity = 0.0
            b.position_size_usd = 0.0
            b.unrealized_pnl_usd = 0.0
        for m in fleet.manual_positions:
            m.quantity = 0.0
            m.position_size_usd = 0.0
            m.unrealized_pnl_usd = 0.0


def _build_fleet_summary(
    fleet: FleetTrack,
    starting_equity: float,
    account: PortfolioAccountState,
) -> BlackSwanFleetSummary:
    ending_eq = max(0.0, account.equity_usd if not fleet.liquidated else fleet.cash_balance)
    net_pnl = ending_eq - starting_equity
    net_pnl_pct = (net_pnl / max(starting_equity, 1.0)) * 100.0
    calm_pnl = fleet.calm_end_equity - starting_equity
    crash_pnl = ending_eq - fleet.calm_end_equity
    ending_exp = sum(b.position_size_usd for b in fleet.bots) + sum(
        m.position_size_usd for m in fleet.manual_positions
    )
    return BlackSwanFleetSummary(
        fleet_name=fleet.name,
        starting_equity_usd=round(starting_equity, 2),
        calm_end_equity_usd=round(fleet.calm_end_equity, 2),
        ending_equity_usd=round(ending_eq, 2),
        calm_pnl_usd=round(calm_pnl, 2),
        crash_pnl_usd=round(crash_pnl, 2),
        net_pnl_usd=round(net_pnl, 2),
        net_pnl_pct=round(net_pnl_pct, 2),
        max_drawdown_pct=round(fleet.max_drawdown_pct, 2),
        peak_exposure_usd=round(fleet.peak_exposure, 2),
        ending_exposure_usd=round(ending_exp, 2),
        signals_received=fleet.signals_received,
        signals_allowed=fleet.signals_allowed,
        signals_reduced=fleet.signals_reduced,
        signals_delayed=fleet.signals_delayed,
        signals_blocked=fleet.signals_blocked,
        fills_executed=fleet.fills_executed,
        liquidated=fleet.liquidated,
        liquidation_step=fleet.liquidation_step,
        fees_paid_usd=round(fleet.fees_paid_usd, 2),
        slippage_cost_usd=round(fleet.slippage_cost_usd, 2),
        fees_and_slippage_usd=round(fleet.fees_paid_usd + fleet.slippage_cost_usd, 2),
        funding_net_usd=round(fleet.funding_net_usd, 2),
        realized_pnl_usd=round(account.realized_pnl_usd, 2),
        unrealized_pnl_usd=round(account.unrealized_pnl_usd, 2),
    )


def _build_fleet_track_clone(
    fleet: FleetTrack,
    name: str,
) -> FleetTrack:
    return FleetTrack(
        name=name,
        bots=copy.deepcopy(fleet.bots),
        manual_positions=copy.deepcopy(fleet.manual_positions),
        cash_balance=fleet.cash_balance,
        peak_equity=fleet.peak_equity,
        max_drawdown_pct=fleet.max_drawdown_pct,
        policy=copy.deepcopy(fleet.policy),
        calm_end_equity=fleet.calm_end_equity,
        peak_exposure=fleet.peak_exposure,
    )


def _advance_protected_fleet(
    fleet: FleetTrack,
    assets: dict[str, AssetState],
    starting_equity: float,
    guardrails: list[Guardrail],
    step: int,
    step_signals: list[dict],
    settle_funding: bool,
    btc_vol_pct: float,
    eth_vol_pct: float,
    record_decisions: bool = False,
) -> tuple[PortfolioAccountState, list[str], list[dict]]:
    """Advance one NEMESIS-protected fleet track for a single step."""
    notes: list[str] = []
    decision_payloads: list[dict] = []

    if not fleet.liquidated:
        reprice_positions(fleet.bots, fleet.manual_positions, assets)

    if settle_funding and not fleet.liquidated:
        fleet.cash_balance, f_b = settle_funding_on_fleet(
            fleet.bots, fleet.manual_positions, assets, fleet.cash_balance
        )
        fleet.funding_net_usd += f_b

    acc = compute_account_state(
        starting_equity,
        fleet.cash_balance,
        fleet.peak_equity,
        fleet.max_drawdown_pct,
        fleet.bots,
        fleet.manual_positions,
        fleet.policy,
    )
    fleet.peak_equity = acc.peak_equity_usd
    fleet.max_drawdown_pct = acc.max_drawdown_pct

    caps = compute_effective_caps(fleet.policy, assets, guardrails)
    if not fleet.policy.crash_brake_active and (
        acc.current_drawdown_pct >= caps["crash_dd_trigger_pct"]
        or max(btc_vol_pct, eth_vol_pct) >= fleet.policy.crash_brake_vol_trigger_pct
    ):
        fleet.policy.crash_brake_active = True
        fleet.policy.crash_brake_reason = (
            f"DD {acc.current_drawdown_pct:.1f}% / Vol {max(btc_vol_pct, eth_vol_pct):.0f}%"
        )
        notes.append(f"NEMESIS Crash Brake engaged ({fleet.policy.crash_brake_reason})")

    if not fleet.liquidated and guardrails:
        fleet.cash_balance, g_fee, g_slip, g_events = apply_active_guardrail_derisking(
            fleet.bots,
            fleet.manual_positions,
            assets,
            fleet.policy,
            guardrails,
            fleet.cash_balance,
        )
        if g_events:
            fleet.fills_executed += len(g_events)
            fleet.fees_paid_usd += g_fee
            fleet.slippage_cost_usd += g_slip
            notes.extend(g_events)

    if not fleet.liquidated and fleet.delayed_queue:
        rem_delayed: list[DelayedSignalEntry] = []
        for entry in fleet.delayed_queue:
            reprice_positions(fleet.bots, fleet.manual_positions, assets)
            acc_q = compute_account_state(
                starting_equity,
                fleet.cash_balance,
                fleet.peak_equity,
                fleet.max_drawdown_pct,
                fleet.bots,
                fleet.manual_positions,
                fleet.policy,
            )
            dec_q = arbitrate_signal(
                signal=entry.signal,
                bots=fleet.bots,
                manual_positions=fleet.manual_positions,
                assets=assets,
                policy=fleet.policy,
                account=acc_q,
                guardrails=guardrails,
                now_ts=float(step),
                funding_interval_sec=120,
                funding_countdown_sec=30 if step % 8 == 7 else 90,
                re_evaluated_from_delay=True,
            )
            if dec_q.outcome == DecisionOutcome.DELAY:
                entry.retry_count += 1
                entry.last_checked_at = float(step)
                rem_delayed.append(entry)
            elif dec_q.outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE) and dec_q.fill_price:
                if dec_q.outcome == DecisionOutcome.ALLOW:
                    fleet.signals_allowed += 1
                else:
                    fleet.signals_reduced += 1
                bot_b = next(b for b in fleet.bots if b.bot_id == entry.signal.bot_id)
                fleet.cash_balance, _, slip_usd = apply_fill_to_bot(
                    bot_b,
                    entry.signal.direction,
                    dec_q.approved_notional_usd,
                    dec_q.fill_price,
                    assets[entry.signal.asset].mark_price,
                    dec_q.estimated_fee_usd,
                    dec_q.estimated_slippage_bps,
                    fleet.cash_balance,
                )
                fleet.fills_executed += 1
                fleet.fees_paid_usd += dec_q.estimated_fee_usd
                fleet.slippage_cost_usd += slip_usd
            else:
                fleet.signals_blocked += 1
        fleet.delayed_queue = rem_delayed

    for sig_spec in step_signals:
        sig = IncomingSignal(
            signal_id=f"bs_sig_{step}_{sig_spec['bot_id']}",
            bot_id=sig_spec["bot_id"],
            bot_name=sig_spec["bot_name"],
            asset=sig_spec["asset"],
            action=sig_spec["action"],
            direction=sig_spec["direction"],
            requested_notional_usd=sig_spec["requested_notional_usd"],
            reference_price=sig_spec["reference_price"],
            created_at=float(step),
            expires_at=float(step + 15),
            expected_edge_bps=sig_spec["expected_edge_bps"],
            source="AUTO",
        )
        prot_action = "SKIP"
        prot_fill = 0.0
        prot_fill_px = None
        prot_fee = 0.0
        prot_slip_usd = 0.0
        prot_reason = ""

        if not fleet.liquidated:
            fleet.signals_received += 1
            reprice_positions(fleet.bots, fleet.manual_positions, assets)
            acc_now = compute_account_state(
                starting_equity,
                fleet.cash_balance,
                fleet.peak_equity,
                fleet.max_drawdown_pct,
                fleet.bots,
                fleet.manual_positions,
                fleet.policy,
            )
            dec = arbitrate_signal(
                signal=sig,
                bots=fleet.bots,
                manual_positions=fleet.manual_positions,
                assets=assets,
                policy=fleet.policy,
                account=acc_now,
                guardrails=guardrails,
                now_ts=float(step),
                funding_interval_sec=120,
                funding_countdown_sec=30 if step % 8 == 7 else 90,
            )
            prot_action = dec.outcome.value
            prot_fill = dec.approved_notional_usd
            prot_fill_px = dec.fill_price
            prot_fee = dec.estimated_fee_usd
            prot_reason = dec.primary_constraint

            if dec.outcome == DecisionOutcome.ALLOW:
                fleet.signals_allowed += 1
            elif dec.outcome == DecisionOutcome.REDUCE:
                fleet.signals_reduced += 1
            elif dec.outcome == DecisionOutcome.DELAY:
                fleet.signals_delayed += 1
                fleet.delayed_queue.append(
                    DelayedSignalEntry(
                        signal=sig,
                        delayed_since=float(step),
                        delay_reason=dec.primary_constraint,
                        retry_count=0,
                        last_checked_at=float(step),
                    )
                )
            else:
                fleet.signals_blocked += 1

            if dec.outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE) and dec.fill_price:
                bot_b = next(b for b in fleet.bots if b.bot_id == sig.bot_id)
                fleet.cash_balance, _, prot_slip_usd = apply_fill_to_bot(
                    bot_b,
                    sig.direction,
                    dec.approved_notional_usd,
                    dec.fill_price,
                    assets[sig.asset].mark_price,
                    dec.estimated_fee_usd,
                    dec.estimated_slippage_bps,
                    fleet.cash_balance,
                )
                fleet.fills_executed += 1
                fleet.fees_paid_usd += dec.estimated_fee_usd
                fleet.slippage_cost_usd += prot_slip_usd

        if record_decisions:
            decision_payloads.append(
                {
                    "sig": sig,
                    "prot_action": prot_action,
                    "prot_fill": round(prot_fill, 2),
                    "prot_fill_px": prot_fill_px,
                    "prot_fee": prot_fee,
                    "prot_slip_usd": round(prot_slip_usd, 2),
                    "prot_reason": prot_reason,
                }
            )

    if not fleet.liquidated:
        reprice_positions(fleet.bots, fleet.manual_positions, assets)
    acc_end = compute_account_state(
        starting_equity,
        fleet.cash_balance,
        fleet.peak_equity,
        fleet.max_drawdown_pct,
        fleet.bots,
        fleet.manual_positions,
        fleet.policy,
    )
    fleet.peak_equity = acc_end.peak_equity_usd
    fleet.max_drawdown_pct = acc_end.max_drawdown_pct
    exp_end = sum(b.position_size_usd for b in fleet.bots) + sum(
        m.position_size_usd for m in fleet.manual_positions
    )
    fleet.peak_exposure = max(fleet.peak_exposure, exp_end)
    return acc_end, notes, decision_payloads


def step_black_swan_generator(
    config: BlackSwanConfig,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
    initial_manual: list[ManualPosition],
    initial_cash: float,
    initial_capital: float,
    initial_policy: RiskPolicy,
    guardrails: list[Guardrail],
):
    """Yield incremental BlackSwanResult snapshots step-by-step for real-time visualization."""
    run_id = f"bs_{uuid.uuid4().hex[:8]}"
    assets = copy.deepcopy(initial_assets)
    bots_init = copy.deepcopy(initial_bots)
    manual_init = copy.deepcopy(initial_manual)
    reprice_positions(bots_init, manual_init, assets)
    start_acc = compute_account_state(
        initial_capital,
        initial_cash,
        initial_capital,
        0.0,
        bots_init,
        manual_init,
        initial_policy,
    )
    starting_equity = start_acc.equity_usd

    active_guardrails = [g for g in guardrails if g.status == GuardrailStatus.ACTIVE]
    active_guardrail_titles = [g.title for g in active_guardrails]

    fleet_a, fleet_b = _create_twin_fleets(
        bots_init, manual_init, initial_cash, starting_equity, initial_policy, config
    )
    fleet_b_base: FleetTrack | None = (
        _build_fleet_track_clone(fleet_b, "Portfolio B: Baseline NEMESIS (No Guardrails)")
        if active_guardrails
        else None
    )

    market_path, signal_schedule = _generate_market_and_signal_path(
        config, initial_assets, bots_init
    )
    total_steps = len(market_path)

    init_gross = sum(b.position_size_usd for b in fleet_a.bots) + sum(
        m.position_size_usd for m in fleet_a.manual_positions
    )
    fleet_a.peak_exposure = init_gross
    fleet_b.peak_exposure = init_gross
    if fleet_b_base is not None:
        fleet_b_base.peak_exposure = init_gross

    steps_out: list[BlackSwanStepPoint] = [
        BlackSwanStepPoint(
            step=0,
            phase="CALM" if config.calm_steps > 0 else "CRASH",
            btc_price=assets["BTC-PERP"].mark_price,
            eth_price=assets["ETH-PERP"].mark_price,
            volatility_pct=assets["BTC-PERP"].volatility_ann_pct,
            funding_rate_8h_bps=assets["BTC-PERP"].funding_rate_8h_bps,
            slippage_bps=assets["BTC-PERP"].base_slippage_bps,
            unprotected_equity=round(starting_equity, 2),
            protected_equity=round(starting_equity, 2),
            baseline_protected_equity=round(starting_equity, 2) if fleet_b_base is not None else None,
            unprotected_pnl_usd=0.0,
            protected_pnl_usd=0.0,
            unprotected_drawdown_pct=0.0,
            protected_drawdown_pct=0.0,
            baseline_protected_drawdown_pct=0.0 if fleet_b_base is not None else None,
            unprotected_exposure_usd=round(init_gross, 2),
            protected_exposure_usd=round(init_gross, 2),
            baseline_protected_exposure_usd=round(init_gross, 2) if fleet_b_base is not None else None,
            unprotected_liquidated=False,
            protected_crash_brake=False,
            event_note="Initial snapshot synchronized identically across comparison portfolios",
        )
    ]
    decision_logs: list[BlackSwanDecisionLog] = []

    for idx, tick in enumerate(market_path):
        step = tick["step"]
        phase: Literal["CALM", "CRASH", "AFTERSHOCK"] = tick["phase"]
        settle_now = step % 8 == 0

        assets["BTC-PERP"].mark_price = tick["btc_price"]
        assets["BTC-PERP"].index_price = tick["btc_price"]
        assets["BTC-PERP"].volatility_ann_pct = tick["btc_vol_pct"]
        assets["BTC-PERP"].funding_rate_8h_bps = tick["btc_funding_bps"]
        assets["BTC-PERP"].base_slippage_bps = tick["btc_slip_bps"]

        assets["ETH-PERP"].mark_price = tick["eth_price"]
        assets["ETH-PERP"].index_price = tick["eth_price"]
        assets["ETH-PERP"].volatility_ann_pct = tick["eth_vol_pct"]
        assets["ETH-PERP"].funding_rate_8h_bps = tick["eth_funding_bps"]
        assets["ETH-PERP"].base_slippage_bps = tick["eth_slip_bps"]

        if not fleet_a.liquidated:
            reprice_positions(fleet_a.bots, fleet_a.manual_positions, assets)

        event_notes: list[str] = []
        if step == config.calm_steps + 1 and config.calm_steps > 0:
            event_notes.append("Regime shift: CALM -> BLACK SWAN CRASH")

        if settle_now:
            if not fleet_a.liquidated:
                fleet_a.cash_balance, f_a = settle_funding_on_fleet(
                    fleet_a.bots, fleet_a.manual_positions, assets, fleet_a.cash_balance
                )
                fleet_a.funding_net_usd += f_a
            event_notes.append(f"Funding settlement ({tick['btc_funding_bps']:+.1f} bps/8h)")

        acc_a = compute_account_state(
            starting_equity,
            fleet_a.cash_balance,
            fleet_a.peak_equity,
            fleet_a.max_drawdown_pct,
            fleet_a.bots,
            fleet_a.manual_positions,
            fleet_a.policy,
        )
        fleet_a.peak_equity = acc_a.peak_equity_usd
        fleet_a.max_drawdown_pct = acc_a.max_drawdown_pct
        _check_liquidation(fleet_a, step, acc_a)
        if fleet_a.liquidation_step == step:
            event_notes.append("Portfolio A LIQUIDATED (maintenance margin breach)")

        step_signals = signal_schedule[idx]

        # Advance Portfolio B (full NEMESIS + approved guardrails)
        acc_b, prot_notes, prot_decisions = _advance_protected_fleet(
            fleet=fleet_b,
            assets=assets,
            starting_equity=starting_equity,
            guardrails=active_guardrails,
            step=step,
            step_signals=step_signals,
            settle_funding=settle_now,
            btc_vol_pct=tick["btc_vol_pct"],
            eth_vol_pct=tick["eth_vol_pct"],
            record_decisions=True,
        )
        event_notes.extend(prot_notes)

        # Optionally advance baseline Portfolio B (without approved Red-Team guardrails)
        acc_b_base: PortfolioAccountState | None = None
        if fleet_b_base is not None:
            acc_b_base, _, _ = _advance_protected_fleet(
                fleet=fleet_b_base,
                assets=assets,
                starting_equity=starting_equity,
                guardrails=[],
                step=step,
                step_signals=step_signals,
                settle_funding=settle_now,
                btc_vol_pct=tick["btc_vol_pct"],
                eth_vol_pct=tick["eth_vol_pct"],
                record_decisions=False,
            )

        # Process Portfolio A signals and zip with recorded Portfolio B decisions
        for sig_spec, prot_dec in zip(step_signals, prot_decisions):
            sig = prot_dec["sig"]
            unp_action = "SKIP (LIQ)"
            unp_fill = 0.0
            unp_fill_px = None
            unp_fee = 0.0
            unp_slip_usd = 0.0

            if not fleet_a.liquidated:
                fleet_a.signals_received += 1
                bot_a = next(b for b in fleet_a.bots if b.bot_id == sig.bot_id)
                asset_a = assets[sig.asset]
                signed_a = (
                    bot_a.position_size_usd
                    if bot_a.direction == Direction.LONG
                    else -bot_a.position_size_usd
                )
                delta_a = (
                    sig.requested_notional_usd
                    if sig.direction == Direction.LONG
                    else -sig.requested_notional_usd
                )
                proj_a = abs(signed_a + delta_a)
                if proj_a <= bot_a.risk_limit_usd or proj_a <= bot_a.position_size_usd:
                    unp_fill = sig.requested_notional_usd
                    slip_a = estimate_slippage_bps(asset_a, unp_fill)
                    unp_fill_px = round(
                        asset_a.mark_price
                        * (
                            1.0 + slip_a / 10000.0
                            if sig.direction == Direction.LONG
                            else 1.0 - slip_a / 10000.0
                        ),
                        2,
                    )
                    unp_fee = round(unp_fill * (asset_a.taker_fee_bps / 10000.0), 2)
                    fleet_a.cash_balance, _, unp_slip_usd = apply_fill_to_bot(
                        bot_a,
                        sig.direction,
                        unp_fill,
                        unp_fill_px,
                        asset_a.mark_price,
                        unp_fee,
                        slip_a,
                        fleet_a.cash_balance,
                    )
                    fleet_a.fills_executed += 1
                    fleet_a.fees_paid_usd += unp_fee
                    fleet_a.slippage_cost_usd += unp_slip_usd
                    fleet_a.signals_allowed += 1
                    unp_action = "ALLOW"
                else:
                    fleet_a.signals_blocked += 1
                    unp_action = "BLOCK (BOT CAP)"

            decision_logs.append(
                BlackSwanDecisionLog(
                    step=step,
                    phase=phase,
                    bot_name=sig.bot_name,
                    asset=sig.asset,
                    action=sig.action.value,
                    direction=sig.direction.value,
                    requested_usd=sig.requested_notional_usd,
                    unprotected_action=unp_action,
                    unprotected_fill_usd=round(unp_fill, 2),
                    unprotected_fill_price=unp_fill_px,
                    unprotected_fee_usd=unp_fee,
                    unprotected_slippage_usd=round(unp_slip_usd, 2),
                    protected_action=prot_dec["prot_action"],
                    protected_fill_usd=prot_dec["prot_fill"],
                    protected_fill_price=prot_dec["prot_fill_px"],
                    protected_fee_usd=prot_dec["prot_fee"],
                    protected_slippage_usd=prot_dec["prot_slip_usd"],
                    protected_reason=prot_dec["prot_reason"],
                )
            )

        # End-of-step reprice, equity, calm checkpoint, & liquidation check for Fleet A
        if not fleet_a.liquidated:
            reprice_positions(fleet_a.bots, fleet_a.manual_positions, assets)

        acc_a = compute_account_state(
            starting_equity,
            fleet_a.cash_balance,
            fleet_a.peak_equity,
            fleet_a.max_drawdown_pct,
            fleet_a.bots,
            fleet_a.manual_positions,
            fleet_a.policy,
        )
        fleet_a.peak_equity = acc_a.peak_equity_usd
        fleet_a.max_drawdown_pct = acc_a.max_drawdown_pct
        _check_liquidation(fleet_a, step, acc_a)

        eq_a_now = round(acc_a.equity_usd if not fleet_a.liquidated else fleet_a.cash_balance, 2)
        eq_b_now = round(acc_b.equity_usd, 2)
        eq_b_base_now = round(acc_b_base.equity_usd, 2) if acc_b_base is not None else None

        if step == config.calm_steps:
            fleet_a.calm_end_equity = eq_a_now
            fleet_b.calm_end_equity = eq_b_now
            if fleet_b_base is not None and eq_b_base_now is not None:
                fleet_b_base.calm_end_equity = eq_b_base_now
            event_notes.append(
                f"Calm period end: Port A {eq_a_now - starting_equity:+,.0f} vs Port B {eq_b_now - starting_equity:+,.0f}"
            )

        exp_a = sum(b.position_size_usd for b in fleet_a.bots) + sum(
            m.position_size_usd for m in fleet_a.manual_positions
        )
        exp_b = sum(b.position_size_usd for b in fleet_b.bots) + sum(
            m.position_size_usd for m in fleet_b.manual_positions
        )
        exp_b_base = (
            sum(b.position_size_usd for b in fleet_b_base.bots)
            + sum(m.position_size_usd for m in fleet_b_base.manual_positions)
            if fleet_b_base is not None
            else None
        )
        fleet_a.peak_exposure = max(fleet_a.peak_exposure, exp_a)

        steps_out.append(
            BlackSwanStepPoint(
                step=step,
                phase=phase,
                btc_price=tick["btc_price"],
                eth_price=tick["eth_price"],
                volatility_pct=tick["btc_vol_pct"],
                funding_rate_8h_bps=tick["btc_funding_bps"],
                slippage_bps=tick["btc_slip_bps"],
                unprotected_equity=eq_a_now,
                protected_equity=eq_b_now,
                baseline_protected_equity=eq_b_base_now,
                unprotected_pnl_usd=round(eq_a_now - starting_equity, 2),
                protected_pnl_usd=round(eq_b_now - starting_equity, 2),
                unprotected_drawdown_pct=round(fleet_a.max_drawdown_pct, 2),
                protected_drawdown_pct=round(fleet_b.max_drawdown_pct, 2),
                baseline_protected_drawdown_pct=(
                    round(fleet_b_base.max_drawdown_pct, 2) if fleet_b_base is not None else None
                ),
                unprotected_exposure_usd=round(exp_a, 2),
                protected_exposure_usd=round(exp_b, 2),
                baseline_protected_exposure_usd=(
                    round(exp_b_base, 2) if exp_b_base is not None else None
                ),
                unprotected_liquidated=fleet_a.liquidated,
                protected_crash_brake=fleet_b.policy.crash_brake_active,
                event_note=" | ".join(event_notes) if event_notes else None,
            )
        )

        unp_sum = _build_fleet_summary(fleet_a, starting_equity, acc_a)
        prot_sum = _build_fleet_summary(fleet_b, starting_equity, acc_b)
        base_prot_sum = (
            _build_fleet_summary(fleet_b_base, starting_equity, acc_b_base)
            if fleet_b_base is not None and acc_b_base is not None
            else None
        )

        profit_sacrificed_calm = round(unp_sum.calm_pnl_usd - prot_sum.calm_pnl_usd, 2)
        losses_avoided_crash = round(prot_sum.crash_pnl_usd - unp_sum.crash_pnl_usd, 2)
        gr_delta = (
            round(prot_sum.ending_equity_usd - base_prot_sum.ending_equity_usd, 2)
            if base_prot_sum is not None
            else 0.0
        )
        gr_dd_red = (
            round(base_prot_sum.max_drawdown_pct - prot_sum.max_drawdown_pct, 2)
            if base_prot_sum is not None
            else 0.0
        )

        yield BlackSwanResult(
            run_id=run_id,
            status="COMPLETED" if step == total_steps else "RUNNING",
            config=config,
            current_step=step,
            total_steps=total_steps,
            calm_steps=config.calm_steps,
            steps=list(steps_out),
            unprotected_summary=unp_sum,
            protected_summary=prot_sum,
            baseline_protected_summary=base_prot_sum,
            active_guardrail_titles=active_guardrail_titles,
            decision_comparisons=list(decision_logs[-80:]),
            profit_sacrificed_calm_usd=profit_sacrificed_calm,
            losses_avoided_crash_usd=losses_avoided_crash,
            capital_saved_usd=round(prot_sum.ending_equity_usd - unp_sum.ending_equity_usd, 2),
            drawdown_reduction_pct=round(unp_sum.max_drawdown_pct - prot_sum.max_drawdown_pct, 2),
            guardrail_delta_usd=gr_delta,
            guardrail_drawdown_reduction_pct=gr_dd_red,
        )


def run_black_swan_sync(
    config: BlackSwanConfig,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
    initial_manual: list[ManualPosition],
    initial_cash: float,
    initial_capital: float,
    initial_policy: RiskPolicy,
    guardrails: list[Guardrail],
) -> BlackSwanResult:
    """Execute full Black Swan simulation synchronously and return final result."""
    final_res: BlackSwanResult | None = None
    for snap in step_black_swan_generator(
        config=config,
        initial_assets=initial_assets,
        initial_bots=initial_bots,
        initial_manual=initial_manual,
        initial_cash=initial_cash,
        initial_capital=initial_capital,
        initial_policy=initial_policy,
        guardrails=guardrails,
    ):
        final_res = snap
    assert final_res is not None
    return final_res
