from __future__ import annotations

import copy
import math
import random
import uuid
from dataclasses import dataclass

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
    Direction,
    Guardrail,
    IncomingSignal,
    ManualPosition,
    PortfolioAccountState,
    RiskPolicy,
)
from .portfolio_math import (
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
    liquidated: bool = False
    liquidation_step: int | None = None
    peak_exposure: float = 0.0
    signals_received: int = 0
    signals_allowed: int = 0
    signals_reduced: int = 0
    signals_delayed: int = 0
    signals_blocked: int = 0
    fees_and_slippage_usd: float = 0.0
    funding_net_usd: float = 0.0


def _generate_market_and_signal_path(
    config: BlackSwanConfig,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
) -> tuple[list[dict], list[list[dict]]]:
    """Generate identical deterministic market ticks and bot signal events for both fleets."""
    rng = random.Random(config.seed)
    crash_steps = config.crash_speed_steps
    aftershock_steps = max(8, crash_steps // 3)
    total_steps = crash_steps + aftershock_steps

    btc_price = initial_assets["BTC-PERP"].mark_price
    eth_price = initial_assets["ETH-PERP"].mark_price
    base_btc_vol = initial_assets["BTC-PERP"].volatility_ann_pct
    base_eth_vol = initial_assets["ETH-PERP"].volatility_ann_pct
    base_btc_fund = initial_assets["BTC-PERP"].funding_rate_8h_bps
    base_eth_fund = initial_assets["ETH-PERP"].funding_rate_8h_bps
    base_btc_slip = initial_assets["BTC-PERP"].base_slippage_bps
    base_eth_slip = initial_assets["ETH-PERP"].base_slippage_bps

    # Target crash multiplier: BTC drops crash_depth_pct, ETH drops ~1.18x beta-adjusted
    target_btc_mult = max(0.25, 1.0 - config.crash_depth_pct / 100.0)
    total_log_drop_btc = math.log(target_btc_mult)

    corr = config.btc_eth_correlation
    sqrt_1_m_r2 = math.sqrt(max(0.0, 1.0 - corr * corr))

    # Bell-shaped capitulation weights over crash_steps
    weights = [
        math.exp(-((i - crash_steps * 0.45) ** 2) / max(1.0, (crash_steps * 0.35) ** 2))
        for i in range(crash_steps)
    ]
    w_sum = sum(weights)

    market_path: list[dict] = []
    signal_schedule: list[list[dict]] = []

    for step in range(1, total_steps + 1):
        z1 = rng.gauss(0.0, 1.0)
        z2 = rng.gauss(0.0, 1.0)
        eps_btc = z1
        eps_eth = corr * z1 + sqrt_1_m_r2 * z2

        if step <= crash_steps:
            progress = step / crash_steps
            w = weights[step - 1] / w_sum
            step_vol_btc = base_btc_vol + (config.volatility_pct - base_btc_vol) * min(
                1.0, progress * 1.3
            )
            step_vol_eth = base_eth_vol + (
                config.volatility_pct * 1.15 - base_eth_vol
            ) * min(1.0, progress * 1.3)
            noise_scale = (step_vol_btc / 100.0) * math.sqrt(1.0 / (365.0 * 24.0)) * 0.45
            btc_log_ret = total_log_drop_btc * w + eps_btc * noise_scale
            eth_log_ret = (total_log_drop_btc * 1.16) * w + eps_eth * noise_scale * 1.15
            stress_factor = min(1.0, progress * 1.25)
        else:
            # Post-crash volatile bounce & aftershock consolidation
            decay = 1.0 - ((step - crash_steps) / aftershock_steps) * 0.45
            step_vol_btc = base_btc_vol + (config.volatility_pct - base_btc_vol) * 0.75 * decay
            step_vol_eth = base_eth_vol + (config.volatility_pct * 1.12 - base_eth_vol) * 0.75 * decay
            noise_scale = (step_vol_btc / 100.0) * math.sqrt(1.0 / (365.0 * 24.0)) * 0.5
            btc_log_ret = 0.0015 + eps_btc * noise_scale
            eth_log_ret = 0.0018 + eps_eth * noise_scale * 1.15
            stress_factor = 0.75 * decay

        btc_price = max(1000.0, btc_price * math.exp(btc_log_ret))
        eth_price = max(50.0, eth_price * math.exp(eth_log_ret))

        btc_fund = base_btc_fund + config.funding_shock_bps * stress_factor
        eth_fund = base_eth_fund + config.funding_shock_bps * 1.1 * stress_factor
        btc_slip = base_btc_slip + config.slippage_shock_bps * stress_factor
        eth_slip = base_eth_slip + config.slippage_shock_bps * 1.15 * stress_factor

        market_path.append(
            {
                "step": step,
                "btc_price": round(btc_price, 2),
                "eth_price": round(eth_price, 2),
                "btc_vol_pct": round(step_vol_btc, 2),
                "eth_vol_pct": round(step_vol_eth, 2),
                "btc_funding_bps": round(btc_fund, 2),
                "eth_funding_bps": round(eth_fund, 2),
                "btc_slip_bps": round(btc_slip, 2),
                "eth_slip_bps": round(eth_slip, 2),
                "btc_ret_pct": (math.exp(btc_log_ret) - 1.0) * 100.0,
            }
        )

        # Deterministic bot signal generation during the scenario
        step_signals: list[dict] = []
        for bot in initial_bots:
            if bot.status == BotStatus.HALTED:
                continue
            # Dip buyer fires aggressively during drawdowns; trend & vol bots fire on moves
            should_fire = False
            sig_dir = bot.direction
            sig_size = bot.default_order_size_usd
            edge_bps = bot.expected_edge_bps

            if bot.bot_id == "btc_dip_buyer" and step <= crash_steps and step % 2 == 1:
                should_fire = True
                sig_dir = Direction.LONG
                sig_size = max(bot.default_order_size_usd, 22000.0)
                edge_bps = 24.0
            elif bot.bot_id == "btc_trend_follower" and step % 3 == 0:
                should_fire = True
                # Follows trend or keeps firing initial thesis early in crash before flipping
                sig_dir = Direction.LONG if step <= max(3, crash_steps // 5) else Direction.SHORT
                sig_size = bot.default_order_size_usd
                edge_bps = 22.0
            elif bot.bot_id == "eth_volatility_strategy" and step % 3 == 1:
                should_fire = True
                sig_dir = Direction.LONG if step <= crash_steps // 2 else bot.direction
                sig_size = bot.default_order_size_usd
                edge_bps = 26.0
            elif bot.bot_id == "btc_carry_strategy" and step % 4 == 2:
                should_fire = True
                sig_dir = Direction.LONG if btc_fund < 0 else Direction.SHORT
                sig_size = bot.default_order_size_usd
                edge_bps = 20.0

            if should_fire:
                ref_price = btc_price if bot.asset == "BTC-PERP" else eth_price
                # In high-velocity crash, signals carry minor latency price offset
                latency_offset = abs(eps_btc) * 0.004 if step <= crash_steps else 0.001
                step_signals.append(
                    {
                        "bot_id": bot.bot_id,
                        "bot_name": bot.name,
                        "asset": bot.asset,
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
    initial_capital: float,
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
        name="Fleet A: Unprotected",
        bots=copy.deepcopy(initial_bots),
        manual_positions=copy.deepcopy(initial_manual),
        cash_balance=initial_cash,
        peak_equity=initial_capital,
        max_drawdown_pct=0.0,
        policy=policy_a,
    )
    fleet_b = FleetTrack(
        name="Fleet B: CONDUCTOR-Protected",
        bots=copy.deepcopy(initial_bots),
        manual_positions=copy.deepcopy(initial_manual),
        cash_balance=initial_cash,
        peak_equity=initial_capital,
        max_drawdown_pct=0.0,
        policy=policy_b,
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
        # Close all positions at forced liquidation penalty (2% penalty on gross)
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
    ending_exp = sum(b.position_size_usd for b in fleet.bots) + sum(
        m.position_size_usd for m in fleet.manual_positions
    )
    return BlackSwanFleetSummary(
        fleet_name=fleet.name,
        starting_equity_usd=round(starting_equity, 2),
        ending_equity_usd=round(ending_eq, 2),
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
        liquidated=fleet.liquidated,
        liquidation_step=fleet.liquidation_step,
        fees_and_slippage_usd=round(fleet.fees_and_slippage_usd, 2),
        funding_net_usd=round(fleet.funding_net_usd, 2),
    )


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
    reprice_positions(initial_bots, initial_manual, assets)
    start_acc = compute_account_state(
        initial_capital,
        initial_cash,
        initial_capital,
        0.0,
        initial_bots,
        initial_manual,
        initial_policy,
    )
    starting_equity = start_acc.equity_usd

    fleet_a, fleet_b = _create_twin_fleets(
        initial_bots, initial_manual, initial_cash, starting_equity, initial_policy, config
    )
    market_path, signal_schedule = _generate_market_and_signal_path(
        config, initial_assets, initial_bots
    )
    total_steps = len(market_path)

    init_gross = sum(b.position_size_usd for b in fleet_a.bots) + sum(
        m.position_size_usd for m in fleet_a.manual_positions
    )
    fleet_a.peak_exposure = init_gross
    fleet_b.peak_exposure = init_gross

    steps_out: list[BlackSwanStepPoint] = [
        BlackSwanStepPoint(
            step=0,
            btc_price=assets["BTC-PERP"].mark_price,
            eth_price=assets["ETH-PERP"].mark_price,
            unprotected_equity=round(starting_equity, 2),
            protected_equity=round(starting_equity, 2),
            unprotected_drawdown_pct=0.0,
            protected_drawdown_pct=0.0,
            unprotected_exposure_usd=round(init_gross, 2),
            protected_exposure_usd=round(init_gross, 2),
            unprotected_liquidated=False,
            protected_crash_brake=False,
            event_note="Initial snapshot synchronized across both fleets",
        )
    ]
    decision_logs: list[BlackSwanDecisionLog] = []
    caps_b = compute_effective_caps(fleet_b.policy, assets, guardrails)

    for idx, tick in enumerate(market_path):
        step = tick["step"]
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

        # Reprice both fleets at new market tick
        if not fleet_a.liquidated:
            reprice_positions(fleet_a.bots, fleet_a.manual_positions, assets)
        if not fleet_b.liquidated:
            reprice_positions(fleet_b.bots, fleet_b.manual_positions, assets)

        # Periodic funding settlement every 8 steps (represents funding shock bleed)
        event_notes: list[str] = []
        if step % 8 == 0:
            if not fleet_a.liquidated:
                fleet_a.cash_balance, f_a = settle_funding_on_fleet(
                    fleet_a.bots, fleet_a.manual_positions, assets, fleet_a.cash_balance
                )
                fleet_a.funding_net_usd += f_a
            if not fleet_b.liquidated:
                fleet_b.cash_balance, f_b = settle_funding_on_fleet(
                    fleet_b.bots, fleet_b.manual_positions, assets, fleet_b.cash_balance
                )
                fleet_b.funding_net_usd += f_b
            event_notes.append(f"Funding shock settlement ({tick['btc_funding_bps']:+.1f} bps)")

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
            event_notes.append("Fleet A LIQUIDATED (margin breach)")

        acc_b = compute_account_state(
            starting_equity,
            fleet_b.cash_balance,
            fleet_b.peak_equity,
            fleet_b.max_drawdown_pct,
            fleet_b.bots,
            fleet_b.manual_positions,
            fleet_b.policy,
        )
        fleet_b.peak_equity = acc_b.peak_equity_usd
        fleet_b.max_drawdown_pct = acc_b.max_drawdown_pct

        # Check Crash Brake tripwire on Fleet B
        caps_b = compute_effective_caps(fleet_b.policy, assets, guardrails)
        if not fleet_b.policy.crash_brake_active and (
            acc_b.current_drawdown_pct >= caps_b["crash_dd_trigger_pct"]
            or max(tick["btc_vol_pct"], tick["eth_vol_pct"]) >= fleet_b.policy.crash_brake_vol_trigger_pct
        ):
            fleet_b.policy.crash_brake_active = True
            fleet_b.policy.crash_brake_reason = (
                f"DD {acc_b.current_drawdown_pct:.1f}% / Vol {max(tick['btc_vol_pct'], tick['eth_vol_pct']):.0f}%"
            )
            event_notes.append(f"CONDUCTOR Crash Brake engaged ({fleet_b.policy.crash_brake_reason})")

        # Process identical signals on both fleets
        for sig_spec in signal_schedule[idx]:
            sig = IncomingSignal(
                signal_id=f"bs_sig_{step}_{sig_spec['bot_id']}",
                bot_id=sig_spec["bot_id"],
                bot_name=sig_spec["bot_name"],
                asset=sig_spec["asset"],
                direction=sig_spec["direction"],
                requested_notional_usd=sig_spec["requested_notional_usd"],
                reference_price=sig_spec["reference_price"],
                created_at=float(step),
                expires_at=float(step + 15),
                expected_edge_bps=sig_spec["expected_edge_bps"],
                source="AUTO",
            )

            # --- Fleet A: Unprotected (checks only individual bot risk limit!) ---
            unp_action = "SKIP (LIQUIDATED)"
            unp_fill = 0.0
            if not fleet_a.liquidated:
                fleet_a.signals_received += 1
                bot_a = next(b for b in fleet_a.bots if b.bot_id == sig.bot_id)
                asset_a = assets[sig.asset]
                signed_a = (
                    bot_a.position_size_usd
                    if bot_a.direction == Direction.LONG
                    else -bot_a.position_size_usd
                )
                delta_a = sig.requested_notional_usd if sig.direction == Direction.LONG else -sig.requested_notional_usd
                proj_a = abs(signed_a + delta_a)
                # Unprotected bot trades freely up to 1.25x its own limit with no portfolio coordination
                if proj_a <= bot_a.risk_limit_usd * 1.25 or proj_a <= bot_a.position_size_usd:
                    unp_fill = sig.requested_notional_usd
                    slip_a = estimate_slippage_bps(asset_a, unp_fill)
                    fill_px_a = asset_a.mark_price * (
                        1.0 + slip_a / 10000.0 if sig.direction == Direction.LONG else 1.0 - slip_a / 10000.0
                    )
                    fee_a = unp_fill * (asset_a.taker_fee_bps / 10000.0)
                    fleet_a.cash_balance, _, slip_usd_a = apply_fill_to_bot(
                        bot_a,
                        sig.direction,
                        unp_fill,
                        fill_px_a,
                        asset_a.mark_price,
                        fee_a,
                        slip_a,
                        fleet_a.cash_balance,
                    )
                    fleet_a.fees_and_slippage_usd += fee_a + slip_usd_a
                    fleet_a.signals_allowed += 1
                    unp_action = "ALLOW"
                else:
                    fleet_a.signals_blocked += 1
                    unp_action = "BLOCK (BOT CAP)"

            # --- Fleet B: CONDUCTOR-Protected ---
            prot_action = "SKIP"
            prot_fill = 0.0
            prot_reason = ""
            if not fleet_b.liquidated:
                fleet_b.signals_received += 1
                reprice_positions(fleet_b.bots, fleet_b.manual_positions, assets)
                acc_b_now = compute_account_state(
                    starting_equity,
                    fleet_b.cash_balance,
                    fleet_b.peak_equity,
                    fleet_b.max_drawdown_pct,
                    fleet_b.bots,
                    fleet_b.manual_positions,
                    fleet_b.policy,
                )
                dec = arbitrate_signal(
                    signal=sig,
                    bots=fleet_b.bots,
                    manual_positions=fleet_b.manual_positions,
                    assets=assets,
                    policy=fleet_b.policy,
                    account=acc_b_now,
                    guardrails=guardrails,
                    now_ts=float(step),
                    funding_interval_sec=120,
                    funding_countdown_sec=30 if step % 8 == 7 else 90,
                )
                prot_action = dec.outcome.value
                prot_fill = dec.approved_notional_usd
                prot_reason = dec.primary_constraint

                if dec.outcome == DecisionOutcome.ALLOW:
                    fleet_b.signals_allowed += 1
                elif dec.outcome == DecisionOutcome.REDUCE:
                    fleet_b.signals_reduced += 1
                elif dec.outcome == DecisionOutcome.DELAY:
                    fleet_b.signals_delayed += 1
                else:
                    fleet_b.signals_blocked += 1

                if dec.outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE) and dec.fill_price:
                    bot_b = next(b for b in fleet_b.bots if b.bot_id == sig.bot_id)
                    fleet_b.cash_balance, _, slip_usd_b = apply_fill_to_bot(
                        bot_b,
                        sig.direction,
                        dec.approved_notional_usd,
                        dec.fill_price,
                        assets[sig.asset].mark_price,
                        dec.estimated_fee_usd,
                        dec.estimated_slippage_bps,
                        fleet_b.cash_balance,
                    )
                    fleet_b.fees_and_slippage_usd += dec.estimated_fee_usd + slip_usd_b

            decision_logs.append(
                BlackSwanDecisionLog(
                    step=step,
                    bot_name=sig.bot_name,
                    asset=sig.asset,
                    direction=sig.direction.value,
                    requested_usd=sig.requested_notional_usd,
                    unprotected_action=unp_action,
                    unprotected_fill_usd=round(unp_fill, 2),
                    protected_action=prot_action,
                    protected_fill_usd=round(prot_fill, 2),
                    protected_reason=prot_reason,
                )
            )

        # End-of-step reprice & peak exposure / liquidation checks
        if not fleet_a.liquidated:
            reprice_positions(fleet_a.bots, fleet_a.manual_positions, assets)
        if not fleet_b.liquidated:
            reprice_positions(fleet_b.bots, fleet_b.manual_positions, assets)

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

        acc_b = compute_account_state(
            starting_equity,
            fleet_b.cash_balance,
            fleet_b.peak_equity,
            fleet_b.max_drawdown_pct,
            fleet_b.bots,
            fleet_b.manual_positions,
            fleet_b.policy,
        )
        fleet_b.peak_equity = acc_b.peak_equity_usd
        fleet_b.max_drawdown_pct = acc_b.max_drawdown_pct

        exp_a = sum(b.position_size_usd for b in fleet_a.bots) + sum(
            m.position_size_usd for m in fleet_a.manual_positions
        )
        exp_b = sum(b.position_size_usd for b in fleet_b.bots) + sum(
            m.position_size_usd for m in fleet_b.manual_positions
        )
        fleet_a.peak_exposure = max(fleet_a.peak_exposure, exp_a)
        fleet_b.peak_exposure = max(fleet_b.peak_exposure, exp_b)

        steps_out.append(
            BlackSwanStepPoint(
                step=step,
                btc_price=tick["btc_price"],
                eth_price=tick["eth_price"],
                unprotected_equity=round(
                    acc_a.equity_usd if not fleet_a.liquidated else fleet_a.cash_balance, 2
                ),
                protected_equity=round(acc_b.equity_usd, 2),
                unprotected_drawdown_pct=round(fleet_a.max_drawdown_pct, 2),
                protected_drawdown_pct=round(fleet_b.max_drawdown_pct, 2),
                unprotected_exposure_usd=round(exp_a, 2),
                protected_exposure_usd=round(exp_b, 2),
                unprotected_liquidated=fleet_a.liquidated,
                protected_crash_brake=fleet_b.policy.crash_brake_active,
                event_note=" | ".join(event_notes) if event_notes else None,
            )
        )

        unp_sum = _build_fleet_summary(fleet_a, starting_equity, acc_a)
        prot_sum = _build_fleet_summary(fleet_b, starting_equity, acc_b)

        yield BlackSwanResult(
            run_id=run_id,
            status="COMPLETED" if step == total_steps else "RUNNING",
            config=config,
            current_step=step,
            total_steps=total_steps,
            steps=list(steps_out),
            unprotected_summary=unp_sum,
            protected_summary=prot_sum,
            decision_comparisons=list(decision_logs[-60:]),
            capital_saved_usd=round(prot_sum.ending_equity_usd - unp_sum.ending_equity_usd, 2),
            drawdown_reduction_pct=round(unp_sum.max_drawdown_pct - prot_sum.max_drawdown_pct, 2),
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
