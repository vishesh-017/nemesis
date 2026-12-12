from __future__ import annotations

import uuid

from .collision import compute_effective_caps
from .funding import estimate_slippage_bps
from .models import (
    ArbitrationDecision,
    AssetState,
    BotState,
    DecisionOutcome,
    Direction,
    Guardrail,
    IncomingSignal,
    ManualPosition,
    PortfolioAccountState,
    RiskPolicy,
    RuleCheckResult,
    RuleStatus,
    SignalAction,
)

MIN_ORDER_USD = 1000.0


def _portfolio_metrics_for_trade(
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    target_bot: BotState,
    signal: IncomingSignal,
    trade_usd: float,
    corr: float,
) -> dict[str, float]:
    """Compute exact BTC net, ETH net, gross, and correlated directional exposure for a given fill size."""
    sign = 1.0 if signal.direction == Direction.LONG else -1.0

    btc_net = 0.0
    eth_net = 0.0
    gross = 0.0

    for b in bots:
        b_signed = b.position_size_usd if b.direction == Direction.LONG else -b.position_size_usd
        if b.bot_id == target_bot.bot_id:
            b_signed += sign * trade_usd
        gross += abs(b_signed)
        if b.asset == "BTC-PERP":
            btc_net += b_signed
        else:
            eth_net += b_signed

    for m in manual_positions:
        m_signed = m.position_size_usd if m.direction == Direction.LONG else -m.position_size_usd
        gross += abs(m_signed)
        if m.asset == "BTC-PERP":
            btc_net += m_signed
        else:
            eth_net += m_signed

    correlated = max(
        abs(btc_net + corr * eth_net),
        abs(eth_net + corr * btc_net),
    )
    return {
        "btc_net": btc_net,
        "eth_net": eth_net,
        "gross": gross,
        "correlated": correlated,
    }


def _solve_max_feasible_size(
    max_n: float,
    predicate,
) -> float:
    """Binary search maximum feasible notional in [0, max_n] satisfying monotonic cap predicate."""
    if not predicate(0.0):
        return 0.0
    if predicate(max_n):
        return max_n
    lo, hi = 0.0, max_n
    for _ in range(28):
        mid = 0.5 * (lo + hi)
        if predicate(mid):
            lo = mid
        else:
            hi = mid
    # Snap cleanly to $100 increments without undershooting exact cap boundaries due to float eps
    snapped = float(int((lo + 1e-3) // 100.0) * 100.0)
    if snapped > 0.0 and predicate(snapped):
        return snapped
    return float(int(lo // 100.0) * 100.0)


def arbitrate_signal(
    signal: IncomingSignal,
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    assets: dict[str, AssetState],
    policy: RiskPolicy,
    account: PortfolioAccountState,
    guardrails: list[Guardrail],
    now_ts: float,
    funding_interval_sec: int,
    funding_countdown_sec: int,
    re_evaluated_from_delay: bool = False,
) -> ArbitrationDecision:
    """Deterministic 8-rule Signal Arbitration Engine."""
    target_bot = next((b for b in bots if b.bot_id == signal.bot_id), None)
    if target_bot is None:
        raise ValueError(f"Unknown bot_id: {signal.bot_id}")

    asset = assets[signal.asset]
    caps = compute_effective_caps(policy, assets, guardrails)
    req_n = signal.requested_notional_usd
    effective_corr = policy.btc_eth_correlation if policy.use_correlation_risk else 0.0

    contributing_positions = [
        (
            f"{b.name} · {b.asset} {b.direction.value} ${b.position_size_usd:,.0f} "
            f"({b.position_size_usd / max(b.risk_limit_usd, 1.0) * 100:.1f}% of ${b.risk_limit_usd:,.0f} cap)"
        )
        for b in bots
        if b.position_size_usd > 0
    ] + [
        f"[Unattributed] {m.label} · {m.asset} {m.direction.value} ${m.position_size_usd:,.0f}"
        for m in manual_positions
        if m.position_size_usd > 0
    ]

    # Fast-path deterministic verification for HOLD signals (still passes through NEMESIS)
    if signal.action == SignalAction.HOLD:
        signal_age = max(0.0, now_ts - signal.created_at)
        ttl_remaining = signal.expires_at - now_ts
        hold_checks = [
            RuleCheckResult(
                rule_id="CRASH_BRAKE",
                label="Crash Brake State",
                status=RuleStatus.PASS,
                actual_value="ENGAGED" if policy.crash_brake_active else "NOMINAL",
                threshold_value="NO NEW RISK",
                detail="HOLD emits $0 order; permitted regardless of Crash Brake state",
            ),
            RuleCheckResult(
                rule_id="SIGNAL_AGE",
                label="Signal Age",
                status=RuleStatus.PASS if signal_age <= policy.max_signal_age_sec else RuleStatus.FAIL,
                actual_value=f"{signal_age:.2f}s",
                threshold_value=f"<= {policy.max_signal_age_sec:.1f}s",
                detail=f"HOLD evaluation age {signal_age:.2f}s",
            ),
            RuleCheckResult(
                rule_id="SIGNAL_EXPIRY",
                label="Signal Expiry",
                status=RuleStatus.PASS if ttl_remaining > 0 else RuleStatus.FAIL,
                actual_value=f"{ttl_remaining:.2f}s TTL",
                threshold_value="> 0.0s",
                detail=f"{ttl_remaining:.2f}s TTL",
            ),
            RuleCheckResult(
                rule_id="PRICE_DEVIATION",
                label="Price Deviation",
                status=RuleStatus.PASS,
                actual_value="0.00%",
                threshold_value=f"<= {policy.max_price_deviation_pct:.2f}%",
                detail=f"Reference mark ${asset.mark_price:,.2f} (HOLD)",
            ),
            RuleCheckResult(
                rule_id="BOT_POSITION_LIMIT",
                label="Bot Position Limit",
                status=RuleStatus.PASS,
                actual_value=f"${target_bot.position_size_usd:,.0f}",
                threshold_value=f"<= ${target_bot.risk_limit_usd:,.0f}",
                detail="No change to bot position ($0 order)",
            ),
            RuleCheckResult(
                rule_id="PORTFOLIO_COLLISION_LIMITS",
                label="Combined & Correlated Limits",
                status=RuleStatus.PASS,
                actual_value="UNCHANGED",
                threshold_value=f"Corr <= ${caps['correlated_cap_usd']:,.0f}",
                detail="HOLD generates zero incremental portfolio exposure",
            ),
            RuleCheckResult(
                rule_id="AVAILABLE_MARGIN",
                label="Available Margin",
                status=RuleStatus.PASS,
                actual_value=f"{account.margin_utilization_pct:.1f}%",
                threshold_value=f"<= {caps['margin_cap_pct']:.1f}%",
                detail=f"Available margin ${account.available_margin_usd:,.0f} unchanged",
            ),
            RuleCheckResult(
                rule_id="FUNDING_AND_EXECUTION_COST",
                label="Funding & Execution Cost",
                status=RuleStatus.PASS,
                actual_value="0.0 bps",
                threshold_value="NO FILL",
                detail="Zero fee and slippage on HOLD",
            ),
        ]
        hold_reason = (
            f"HOLD acknowledged by NEMESIS: {signal.rule_reason or 'Rule thresholds not met'}. "
            f"Zero execution; exposure unchanged."
        )
        return ArbitrationDecision(
            decision_id=f"dec_{uuid.uuid4().hex[:10]}",
            signal=signal,
            outcome=DecisionOutcome.ALLOW,
            approved_notional_usd=0.0,
            fill_price=None,
            estimated_fee_usd=0.0,
            estimated_slippage_bps=0.0,
            estimated_funding_impact_bps=0.0,
            total_cost_bps=0.0,
            reason=hold_reason,
            primary_constraint=signal.rule_reason or "HOLD — no order submitted",
            arithmetic_summary=(
                f"HOLD $0: Bot {target_bot.name} ${target_bot.position_size_usd:,.0f} + $0 = "
                f"${target_bot.position_size_usd:,.0f} (Portfolio Gross ${account.used_margin_usd / max(policy.initial_margin_rate, 0.01):,.0f} unchanged)"
            ),
            contributing_positions=contributing_positions,
            rule_checks=hold_checks,
            decided_at=now_ts,
            re_evaluated_from_delay=re_evaluated_from_delay,
        )

    base_metrics = _portfolio_metrics_for_trade(
        bots, manual_positions, target_bot, signal, 0.0, effective_corr
    )
    full_metrics = _portfolio_metrics_for_trade(
        bots, manual_positions, target_bot, signal, req_n, effective_corr
    )

    reduces_correlated = full_metrics["correlated"] <= base_metrics["correlated"]
    reduces_gross = full_metrics["gross"] <= base_metrics["gross"]
    reduces_risk = (
        reduces_correlated
        and abs(full_metrics["btc_net"]) <= abs(base_metrics["btc_net"])
        and abs(full_metrics["eth_net"]) <= abs(base_metrics["eth_net"])
    ) or (signal.action == SignalAction.EXIT and reduces_gross and full_metrics["correlated"] <= caps["correlated_cap_usd"])

    rule_checks: list[RuleCheckResult] = []
    outcomes: list[DecisionOutcome] = []
    reduction_caps: list[tuple[str, float]] = []
    block_reasons: list[str] = []
    delay_reasons: list[str] = []

    # 1. Crash Brake State
    if policy.crash_brake_active and not reduces_risk:
        outcomes.append(DecisionOutcome.BLOCK)
        reason_cb = (
            f"Crash Brake active ({policy.crash_brake_reason or 'volatility/drawdown tripwire'}); "
            f"signal increases correlated exposure from ${base_metrics['correlated']:,.0f} "
            f"to ${full_metrics['correlated']:,.0f}"
        )
        block_reasons.append(reason_cb)
        rule_checks.append(
            RuleCheckResult(
                rule_id="CRASH_BRAKE",
                label="Crash Brake State",
                status=RuleStatus.FAIL,
                actual_value="ENGAGED",
                threshold_value="DISENGAGED",
                headroom_usd=0.0,
                detail=reason_cb,
            )
        )
    else:
        detail_cb = (
            "Crash Brake active, but signal is risk-reducing (hedge allowed)"
            if policy.crash_brake_active
            else "Crash Brake disengaged; normal execution regime"
        )
        rule_checks.append(
            RuleCheckResult(
                rule_id="CRASH_BRAKE",
                label="Crash Brake State",
                status=RuleStatus.PASS,
                actual_value="ENGAGED (HEDGE)" if policy.crash_brake_active else "NOMINAL",
                threshold_value=f"DD<{caps['crash_dd_trigger_pct']:.1f}% / Vol<{policy.crash_brake_vol_trigger_pct:.0f}%",
                detail=detail_cb,
            )
        )

    # 2. Signal Age
    signal_age = max(0.0, now_ts - signal.created_at)
    if signal_age > policy.max_signal_age_sec:
        outcomes.append(DecisionOutcome.BLOCK)
        reason_age = f"Signal age {signal_age:.1f}s exceeds max age {policy.max_signal_age_sec:.1f}s"
        block_reasons.append(reason_age)
        rule_checks.append(
            RuleCheckResult(
                rule_id="SIGNAL_AGE",
                label="Signal Age",
                status=RuleStatus.FAIL,
                actual_value=f"{signal_age:.2f}s",
                threshold_value=f"<= {policy.max_signal_age_sec:.1f}s",
                headroom_usd=0.0,
                detail=reason_age,
            )
        )
    else:
        rule_checks.append(
            RuleCheckResult(
                rule_id="SIGNAL_AGE",
                label="Signal Age",
                status=RuleStatus.PASS,
                actual_value=f"{signal_age:.2f}s",
                threshold_value=f"<= {policy.max_signal_age_sec:.1f}s",
                detail=f"Fresh signal ({signal_age:.2f}s <= {policy.max_signal_age_sec:.1f}s)",
            )
        )

    # 3. Signal Expiry
    ttl_remaining = signal.expires_at - now_ts
    if ttl_remaining <= 0.0:
        outcomes.append(DecisionOutcome.BLOCK)
        reason_exp = f"Signal expired ({ttl_remaining:.2f}s TTL remaining)"
        block_reasons.append(reason_exp)
        rule_checks.append(
            RuleCheckResult(
                rule_id="SIGNAL_EXPIRY",
                label="Signal Expiry",
                status=RuleStatus.FAIL,
                actual_value=f"{ttl_remaining:.2f}s",
                threshold_value="> 0.0s",
                headroom_usd=0.0,
                detail=reason_exp,
            )
        )
    else:
        rule_checks.append(
            RuleCheckResult(
                rule_id="SIGNAL_EXPIRY",
                label="Signal Expiry",
                status=RuleStatus.PASS,
                actual_value=f"{ttl_remaining:.2f}s TTL",
                threshold_value="> 0.0s",
                detail=f"{ttl_remaining:.2f}s remaining before expiry",
            )
        )

    # 4. Price Deviation
    dev_pct = abs(asset.mark_price - signal.reference_price) / max(signal.reference_price, 1e-6) * 100.0
    if dev_pct > policy.max_price_deviation_pct * 2.0:
        outcomes.append(DecisionOutcome.BLOCK)
        reason_dev = (
            f"Mark deviation {dev_pct:.2f}% (mark ${asset.mark_price:,.2f} vs ref ${signal.reference_price:,.2f}) "
            f"exceeds hard block threshold {policy.max_price_deviation_pct * 2.0:.2f}%"
        )
        block_reasons.append(reason_dev)
        rule_checks.append(
            RuleCheckResult(
                rule_id="PRICE_DEVIATION",
                label="Price Deviation",
                status=RuleStatus.FAIL,
                actual_value=f"{dev_pct:.2f}%",
                threshold_value=f"<= {policy.max_price_deviation_pct:.2f}%",
                headroom_usd=0.0,
                detail=reason_dev,
            )
        )
    elif dev_pct > policy.max_price_deviation_pct:
        if ttl_remaining > 2.0:
            outcomes.append(DecisionOutcome.DELAY)
            reason_dev = (
                f"Mark deviation {dev_pct:.2f}% exceeds {policy.max_price_deviation_pct:.2f}% band; "
                f"delayed pending spread reversion ({ttl_remaining:.1f}s TTL)"
            )
            delay_reasons.append(reason_dev)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="PRICE_DEVIATION",
                    label="Price Deviation",
                    status=RuleStatus.WARN,
                    actual_value=f"{dev_pct:.2f}%",
                    threshold_value=f"<= {policy.max_price_deviation_pct:.2f}%",
                    detail=reason_dev,
                )
            )
        else:
            outcomes.append(DecisionOutcome.BLOCK)
            reason_dev = (
                f"Mark deviation {dev_pct:.2f}% exceeds {policy.max_price_deviation_pct:.2f}% "
                f"with insufficient TTL ({ttl_remaining:.1f}s) to delay"
            )
            block_reasons.append(reason_dev)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="PRICE_DEVIATION",
                    label="Price Deviation",
                    status=RuleStatus.FAIL,
                    actual_value=f"{dev_pct:.2f}%",
                    threshold_value=f"<= {policy.max_price_deviation_pct:.2f}%",
                    headroom_usd=0.0,
                    detail=reason_dev,
                )
            )
    else:
        rule_checks.append(
            RuleCheckResult(
                rule_id="PRICE_DEVIATION",
                label="Price Deviation",
                status=RuleStatus.PASS,
                actual_value=f"{dev_pct:.2f}%",
                threshold_value=f"<= {policy.max_price_deviation_pct:.2f}%",
                detail=f"Mark ${asset.mark_price:,.2f} within {dev_pct:.2f}% of ref ${signal.reference_price:,.2f}",
            )
        )

    # 5. Bot Position Limit
    signed_bot = (
        target_bot.position_size_usd
        if target_bot.direction == Direction.LONG
        else -target_bot.position_size_usd
    )
    delta_bot = req_n if signal.direction == Direction.LONG else -req_n
    proj_bot_abs = abs(signed_bot + delta_bot)
    if proj_bot_abs <= target_bot.risk_limit_usd or proj_bot_abs <= target_bot.position_size_usd:
        rule_checks.append(
            RuleCheckResult(
                rule_id="BOT_POSITION_LIMIT",
                label="Bot Position Limit",
                status=RuleStatus.PASS,
                actual_value=f"${proj_bot_abs:,.0f}",
                threshold_value=f"<= ${target_bot.risk_limit_usd:,.0f}",
                headroom_usd=round(max(0.0, target_bot.risk_limit_usd - target_bot.position_size_usd), 2),
                detail=f"Projected bot exposure ${proj_bot_abs:,.0f} within ${target_bot.risk_limit_usd:,.0f} cap",
            )
        )
    else:
        if signal.direction == target_bot.direction:
            bot_headroom = max(0.0, target_bot.risk_limit_usd - target_bot.position_size_usd)
        else:
            bot_headroom = target_bot.position_size_usd + target_bot.risk_limit_usd
        bot_headroom = float(int(min(req_n, bot_headroom) // 100.0) * 100.0)
        if bot_headroom >= MIN_ORDER_USD:
            outcomes.append(DecisionOutcome.REDUCE)
            reduction_caps.append(
                (
                    f"Bot cap (${target_bot.risk_limit_usd:,.0f}) allows ${bot_headroom:,.0f} vs ${req_n:,.0f} requested",
                    bot_headroom,
                )
            )
            rule_checks.append(
                RuleCheckResult(
                    rule_id="BOT_POSITION_LIMIT",
                    label="Bot Position Limit",
                    status=RuleStatus.WARN,
                    actual_value=f"${proj_bot_abs:,.0f}",
                    threshold_value=f"<= ${target_bot.risk_limit_usd:,.0f}",
                    headroom_usd=bot_headroom,
                    detail=f"Exceeds bot limit by ${proj_bot_abs - target_bot.risk_limit_usd:,.0f}; clipped to ${bot_headroom:,.0f}",
                )
            )
        else:
            outcomes.append(DecisionOutcome.BLOCK)
            reason_bot = (
                f"{target_bot.name} exposure ${target_bot.position_size_usd:,.0f} has only "
                f"${bot_headroom:,.0f} headroom under ${target_bot.risk_limit_usd:,.0f} limit"
            )
            block_reasons.append(reason_bot)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="BOT_POSITION_LIMIT",
                    label="Bot Position Limit",
                    status=RuleStatus.FAIL,
                    actual_value=f"${proj_bot_abs:,.0f}",
                    threshold_value=f"<= ${target_bot.risk_limit_usd:,.0f}",
                    headroom_usd=bot_headroom,
                    detail=reason_bot,
                )
            )

    # 6. Combined Portfolio & Correlated Exposure Limits (+ Active Approved Guardrails)
    corr_cap = caps["correlated_cap_usd"]
    gross_cap = caps["gross_cap_usd"]
    net_btc_cap = caps["net_btc_cap_usd"]
    net_eth_cap = caps["net_eth_cap_usd"]

    def portfolio_compliant(x: float) -> bool:
        m = _portfolio_metrics_for_trade(
            bots, manual_positions, target_bot, signal, x, effective_corr
        )
        # Allow trades that strictly reduce an already-breached metric without breaching another
        corr_ok = (m["correlated"] <= corr_cap) or (m["correlated"] <= base_metrics["correlated"])
        gross_ok = (m["gross"] <= gross_cap) or (m["gross"] <= base_metrics["gross"])
        btc_ok = (abs(m["btc_net"]) <= net_btc_cap) or (abs(m["btc_net"]) <= abs(base_metrics["btc_net"]))
        eth_ok = (abs(m["eth_net"]) <= net_eth_cap) or (abs(m["eth_net"]) <= abs(base_metrics["eth_net"]))
        return corr_ok and gross_ok and btc_ok and eth_ok

    if portfolio_compliant(req_n):
        rule_checks.append(
            RuleCheckResult(
                rule_id="PORTFOLIO_COLLISION_LIMITS",
                label="Combined & Correlated Limits",
                status=RuleStatus.PASS,
                actual_value=f"Corr ${full_metrics['correlated']:,.0f} / Gross ${full_metrics['gross']:,.0f}",
                threshold_value=f"Corr <= ${corr_cap:,.0f} / Gross <= ${gross_cap:,.0f}",
                headroom_usd=round(max(0.0, corr_cap - full_metrics["correlated"]), 2),
                detail=(
                    f"Projected correlated exposure ${full_metrics['correlated']:,.0f} "
                    f"({full_metrics['correlated'] / max(corr_cap, 1.0) * 100:.1f}% of ${corr_cap:,.0f} cap)"
                ),
            )
        )
    else:
        port_headroom = _solve_max_feasible_size(req_n, portfolio_compliant)
        breaches = []
        if full_metrics["correlated"] > corr_cap and full_metrics["correlated"] > base_metrics["correlated"]:
            breaches.append(
                f"Correlated ${full_metrics['correlated']:,.0f} > ${corr_cap:,.0f}"
            )
        if abs(full_metrics["btc_net"]) > net_btc_cap and abs(full_metrics["btc_net"]) > abs(base_metrics["btc_net"]):
            breaches.append(
                f"BTC Net ${abs(full_metrics['btc_net']):,.0f} > ${net_btc_cap:,.0f}"
            )
        if abs(full_metrics["eth_net"]) > net_eth_cap and abs(full_metrics["eth_net"]) > abs(base_metrics["eth_net"]):
            breaches.append(
                f"ETH Net ${abs(full_metrics['eth_net']):,.0f} > ${net_eth_cap:,.0f}"
            )
        if full_metrics["gross"] > gross_cap and full_metrics["gross"] > base_metrics["gross"]:
            breaches.append(
                f"Gross ${full_metrics['gross']:,.0f} > ${gross_cap:,.0f}"
            )
        breach_summary = "; ".join(breaches)

        if port_headroom >= MIN_ORDER_USD:
            outcomes.append(DecisionOutcome.REDUCE)
            reduction_caps.append(
                (
                    f"Portfolio collision limits ({breach_summary}) leave ${port_headroom:,.0f} headroom",
                    port_headroom,
                )
            )
            rule_checks.append(
                RuleCheckResult(
                    rule_id="PORTFOLIO_COLLISION_LIMITS",
                    label="Combined & Correlated Limits",
                    status=RuleStatus.WARN,
                    actual_value=f"Corr ${full_metrics['correlated']:,.0f} / Gross ${full_metrics['gross']:,.0f}",
                    threshold_value=f"Corr <= ${corr_cap:,.0f} / Gross <= ${gross_cap:,.0f}",
                    headroom_usd=port_headroom,
                    detail=f"{breach_summary}; reduced to ${port_headroom:,.0f} portfolio headroom",
                )
            )
        else:
            outcomes.append(DecisionOutcome.BLOCK)
            reason_port = (
                f"Blocked by combined exposure ceiling ({breach_summary}); "
                f"available portfolio headroom ${port_headroom:,.0f} < ${MIN_ORDER_USD:,.0f} minimum slice"
            )
            block_reasons.append(reason_port)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="PORTFOLIO_COLLISION_LIMITS",
                    label="Combined & Correlated Limits",
                    status=RuleStatus.FAIL,
                    actual_value=f"Corr ${full_metrics['correlated']:,.0f} / Gross ${full_metrics['gross']:,.0f}",
                    threshold_value=f"Corr <= ${corr_cap:,.0f} / Gross <= ${gross_cap:,.0f}",
                    headroom_usd=port_headroom,
                    detail=reason_port,
                )
            )

    # 7. Available Margin
    margin_cap_pct = caps["margin_cap_pct"]

    def margin_compliant(x: float) -> bool:
        m = _portfolio_metrics_for_trade(
            bots, manual_positions, target_bot, signal, x, effective_corr
        )
        if m["gross"] <= base_metrics["gross"]:
            return True
        fee_x = x * (asset.taker_fee_bps / 10000.0)
        eq_after = max(account.equity_usd - fee_x, 1.0)
        used_m = m["gross"] * policy.initial_margin_rate
        util_pct = (used_m / eq_after) * 100.0
        return util_pct <= margin_cap_pct and used_m <= eq_after

    full_fee = req_n * (asset.taker_fee_bps / 10000.0)
    full_used_margin = full_metrics["gross"] * policy.initial_margin_rate
    full_margin_util = (full_used_margin / max(account.equity_usd - full_fee, 1.0)) * 100.0

    if margin_compliant(req_n):
        rule_checks.append(
            RuleCheckResult(
                rule_id="AVAILABLE_MARGIN",
                label="Available Margin",
                status=RuleStatus.PASS,
                actual_value=f"{full_margin_util:.1f}% util (${account.available_margin_usd:,.0f} free)",
                threshold_value=f"<= {margin_cap_pct:.1f}%",
                detail=f"Post-trade margin utilization {full_margin_util:.1f}% within {margin_cap_pct:.1f}% ceiling",
            )
        )
    else:
        margin_headroom = _solve_max_feasible_size(req_n, margin_compliant)
        if margin_headroom >= MIN_ORDER_USD:
            outcomes.append(DecisionOutcome.REDUCE)
            reduction_caps.append(
                (
                    f"Margin ceiling ({margin_cap_pct:.1f}%) caps size at ${margin_headroom:,.0f}",
                    margin_headroom,
                )
            )
            rule_checks.append(
                RuleCheckResult(
                    rule_id="AVAILABLE_MARGIN",
                    label="Available Margin",
                    status=RuleStatus.WARN,
                    actual_value=f"{full_margin_util:.1f}%",
                    threshold_value=f"<= {margin_cap_pct:.1f}%",
                    headroom_usd=margin_headroom,
                    detail=f"Post-trade margin {full_margin_util:.1f}% > {margin_cap_pct:.1f}%; clipped to ${margin_headroom:,.0f}",
                )
            )
        else:
            outcomes.append(DecisionOutcome.BLOCK)
            reason_m = (
                f"Insufficient margin headroom (${account.available_margin_usd:,.0f} free); "
                f"trade pushes margin utilization to {full_margin_util:.1f}% vs {margin_cap_pct:.1f}% cap"
            )
            block_reasons.append(reason_m)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="AVAILABLE_MARGIN",
                    label="Available Margin",
                    status=RuleStatus.FAIL,
                    actual_value=f"{full_margin_util:.1f}%",
                    threshold_value=f"<= {margin_cap_pct:.1f}%",
                    headroom_usd=margin_headroom,
                    detail=reason_m,
                )
            )

    # 8. Funding & Execution Costs
    fee_bps = asset.taker_fee_bps
    slippage_bps = estimate_slippage_bps(asset, req_n)
    funding_weight = (
        1.0
        if funding_countdown_sec <= 30
        else max(0.25, 1.0 - (funding_countdown_sec / max(funding_interval_sec, 1)) * 0.75)
    )
    pays_funding = (
        signal.direction == Direction.LONG and asset.funding_rate_8h_bps > 0
    ) or (signal.direction == Direction.SHORT and asset.funding_rate_8h_bps < 0)

    if pays_funding:
        funding_impact_bps = round(abs(asset.funding_rate_8h_bps) * funding_weight, 2)
    else:
        funding_impact_bps = round(-abs(asset.funding_rate_8h_bps) * funding_weight * 0.5, 2)

    total_cost_bps = round(fee_bps + slippage_bps + funding_impact_bps, 2)
    slippage_cap_bps = caps["slippage_cap_bps"]

    if slippage_bps > slippage_cap_bps * 1.5 and not reduces_risk:
        outcomes.append(DecisionOutcome.BLOCK)
        reason_cost = (
            f"Estimated slippage {slippage_bps:.1f} bps exceeds hard cap {slippage_cap_bps * 1.5:.1f} bps "
            f"(total cost {total_cost_bps:.1f} bps)"
        )
        block_reasons.append(reason_cost)
        rule_checks.append(
            RuleCheckResult(
                rule_id="FUNDING_AND_EXECUTION_COST",
                label="Funding & Execution Cost",
                status=RuleStatus.FAIL,
                actual_value=f"{total_cost_bps:.1f} bps (slip {slippage_bps:.1f})",
                threshold_value=f"Slip <= {slippage_cap_bps:.1f} / Edge >= {signal.expected_edge_bps:.1f} bps",
                headroom_usd=0.0,
                detail=reason_cost,
            )
        )
    elif slippage_bps > slippage_cap_bps and not reduces_risk:
        if ttl_remaining > 3.0:
            outcomes.append(DecisionOutcome.DELAY)
            reason_cost = (
                f"Slippage {slippage_bps:.1f} bps exceeds guardrail {slippage_cap_bps:.1f} bps; "
                f"delayed pending liquidity recovery"
            )
            delay_reasons.append(reason_cost)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="FUNDING_AND_EXECUTION_COST",
                    label="Funding & Execution Cost",
                    status=RuleStatus.WARN,
                    actual_value=f"{total_cost_bps:.1f} bps (slip {slippage_bps:.1f})",
                    threshold_value=f"Slip <= {slippage_cap_bps:.1f} / Edge >= {signal.expected_edge_bps:.1f} bps",
                    detail=reason_cost,
                )
            )
        else:
            outcomes.append(DecisionOutcome.BLOCK)
            reason_cost = (
                f"Slippage {slippage_bps:.1f} bps exceeds {slippage_cap_bps:.1f} bps with low TTL ({ttl_remaining:.1f}s)"
            )
            block_reasons.append(reason_cost)
            rule_checks.append(
                RuleCheckResult(
                    rule_id="FUNDING_AND_EXECUTION_COST",
                    label="Funding & Execution Cost",
                    status=RuleStatus.FAIL,
                    actual_value=f"{total_cost_bps:.1f} bps (slip {slippage_bps:.1f})",
                    threshold_value=f"Slip <= {slippage_cap_bps:.1f} bps",
                    headroom_usd=0.0,
                    detail=reason_cost,
                )
            )
    elif total_cost_bps > signal.expected_edge_bps and not reduces_risk:
        outcomes.append(DecisionOutcome.BLOCK)
        reason_cost = (
            f"All-in cost {total_cost_bps:.1f} bps (fee {fee_bps:.1f} + slip {slippage_bps:.1f} + "
            f"funding {funding_impact_bps:+.1f}) exceeds expected edge {signal.expected_edge_bps:.1f} bps"
        )
        block_reasons.append(reason_cost)
        rule_checks.append(
            RuleCheckResult(
                rule_id="FUNDING_AND_EXECUTION_COST",
                label="Funding & Execution Cost",
                status=RuleStatus.FAIL,
                actual_value=f"{total_cost_bps:.1f} bps",
                threshold_value=f"<= {signal.expected_edge_bps:.1f} bps edge",
                headroom_usd=0.0,
                detail=reason_cost,
            )
        )
    else:
        rule_checks.append(
            RuleCheckResult(
                rule_id="FUNDING_AND_EXECUTION_COST",
                label="Funding & Execution Cost",
                status=RuleStatus.PASS,
                actual_value=f"{total_cost_bps:.1f} bps",
                threshold_value=f"<= {signal.expected_edge_bps:.1f} bps edge",
                detail=(
                    f"Cost {total_cost_bps:.1f} bps (fee {fee_bps:.1f}, slip {slippage_bps:.1f}, "
                    f"funding {funding_impact_bps:+.1f}) <= {signal.expected_edge_bps:.1f} bps edge"
                ),
            )
        )

    # Final Outcome Synthesis (precedence: BLOCK > DELAY > REDUCE > ALLOW)
    if DecisionOutcome.BLOCK in outcomes:
        final_outcome = DecisionOutcome.BLOCK
        approved_n = 0.0
        primary_constraint = block_reasons[0]
        reason = " | ".join(block_reasons)
    elif DecisionOutcome.DELAY in outcomes:
        final_outcome = DecisionOutcome.DELAY
        approved_n = 0.0
        primary_constraint = delay_reasons[0]
        reason = " | ".join(delay_reasons)
    elif DecisionOutcome.REDUCE in outcomes:
        final_outcome = DecisionOutcome.REDUCE
        tightest_reason, tightest_cap = min(reduction_caps, key=lambda x: x[1])
        approved_n = tightest_cap
        if approved_n < MIN_ORDER_USD:
            final_outcome = DecisionOutcome.BLOCK
            approved_n = 0.0
            primary_constraint = tightest_reason
            reason = f"Reduced notional ${tightest_cap:,.0f} below ${MIN_ORDER_USD:,.0f} minimum; converted to BLOCK ({tightest_reason})"
        else:
            primary_constraint = tightest_reason
            reason = f"Reduced from ${req_n:,.0f} to ${approved_n:,.0f}: " + " | ".join(
                r for r, _ in reduction_caps
            )
    else:
        final_outcome = DecisionOutcome.ALLOW
        approved_n = req_n
        primary_constraint = "All 8 arbitration rules satisfied"
        reason = (
            f"Approved full ${approved_n:,.0f} {signal.direction.value} {signal.asset}: "
            f"corr ${full_metrics['correlated']:,.0f}/${corr_cap:,.0f}, "
            f"margin {full_margin_util:.1f}%/{margin_cap_pct:.1f}%, "
            f"cost {total_cost_bps:.1f}/{signal.expected_edge_bps:.1f} bps"
        )

    # Compute actual fill price & fee if executed
    fill_price = None
    est_fee_usd = 0.0
    final_slip_bps = estimate_slippage_bps(asset, approved_n) if approved_n > 0 else slippage_bps
    if final_outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE) and approved_n > 0:
        slip_mult = final_slip_bps / 10000.0
        fill_price = round(
            asset.mark_price * (1.0 + slip_mult if signal.direction == Direction.LONG else 1.0 - slip_mult),
            2,
        )
        est_fee_usd = round(approved_n * (asset.taker_fee_bps / 10000.0), 2)

    approved_metrics = _portfolio_metrics_for_trade(
        bots, manual_positions, target_bot, signal, approved_n, effective_corr
    )
    asset_before = (
        base_metrics["btc_net"] if signal.asset == "BTC-PERP" else base_metrics["eth_net"]
    )
    asset_after = (
        approved_metrics["btc_net"] if signal.asset == "BTC-PERP" else approved_metrics["eth_net"]
    )
    asset_cap = net_btc_cap if signal.asset == "BTC-PERP" else net_eth_cap
    signed_delta = approved_n if signal.direction == Direction.LONG else -approved_n
    bot_after_abs = abs(signed_bot + signed_delta)
    corr_headroom = max(0.0, corr_cap - approved_metrics["correlated"])
    arithmetic_summary = (
        f"Bot {target_bot.name}: ${target_bot.position_size_usd:,.0f} {target_bot.direction.value} "
        f"+ {signal.direction.value} ${req_n:,.0f} (Approved ${approved_n:,.0f}) -> ${bot_after_abs:,.0f} / ${target_bot.risk_limit_usd:,.0f} Bot Cap | "
        f"{signal.asset} Net: ${asset_before:+,.0f} -> ${asset_after:+,.0f} (Cap ${asset_cap:,.0f}) | "
        f"Gross: ${base_metrics['gross']:,.0f} -> ${approved_metrics['gross']:,.0f} (Cap ${gross_cap:,.0f}) | "
        f"Combined (ρ={effective_corr:.2f}): ${base_metrics['correlated']:,.0f} -> ${approved_metrics['correlated']:,.0f} / ${corr_cap:,.0f} "
        f"(Remaining Headroom ${corr_headroom:,.0f}) => {final_outcome.value}"
    )

    return ArbitrationDecision(
        decision_id=f"dec_{uuid.uuid4().hex[:10]}",
        signal=signal,
        outcome=final_outcome,
        approved_notional_usd=round(approved_n, 2),
        fill_price=fill_price,
        estimated_fee_usd=est_fee_usd,
        estimated_slippage_bps=final_slip_bps,
        estimated_funding_impact_bps=funding_impact_bps,
        total_cost_bps=round(fee_bps + final_slip_bps + funding_impact_bps, 2),
        reason=reason,
        primary_constraint=primary_constraint,
        arithmetic_summary=arithmetic_summary,
        contributing_positions=contributing_positions,
        rule_checks=rule_checks,
        decided_at=now_ts,
        re_evaluated_from_delay=re_evaluated_from_delay,
    )
