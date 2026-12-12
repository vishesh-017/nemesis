from __future__ import annotations

from .funding import estimate_slippage_bps
from .models import (
    AssetState,
    BotState,
    Direction,
    Guardrail,
    GuardrailRuleType,
    GuardrailStatus,
    ManualPosition,
    PortfolioAccountState,
    RiskPolicy,
)


def reprice_positions(
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    assets: dict[str, AssetState],
) -> None:
    """Update mark-to-market notionals, unrealized P&L, and individual bot utilization."""
    for bot in bots:
        mark = assets[bot.asset].mark_price
        bot.position_size_usd = round(bot.quantity * mark, 2)
        sign = 1.0 if bot.direction == Direction.LONG else -1.0
        bot.unrealized_pnl_usd = round(
            (mark - bot.entry_price) * bot.quantity * sign, 2
        )
        bot.individual_utilization_pct = round(
            (bot.position_size_usd / max(bot.risk_limit_usd, 1.0)) * 100.0, 2
        )

    for pos in manual_positions:
        mark = assets[pos.asset].mark_price
        pos.position_size_usd = round(pos.quantity * mark, 2)
        sign = 1.0 if pos.direction == Direction.LONG else -1.0
        pos.unrealized_pnl_usd = round(
            (mark - pos.entry_price) * pos.quantity * sign, 2
        )


def compute_account_state(
    initial_capital_usd: float,
    cash_balance_usd: float,
    peak_equity_usd: float,
    max_drawdown_pct: float,
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    policy: RiskPolicy,
) -> PortfolioAccountState:
    """Compute portfolio equity, margin, leverage, and drawdown metrics."""
    unrealized = sum(b.unrealized_pnl_usd for b in bots) + sum(
        m.unrealized_pnl_usd for m in manual_positions
    )
    realized = sum(b.realized_pnl_usd for b in bots)
    equity = cash_balance_usd + unrealized
    peak = max(peak_equity_usd, equity)
    curr_dd = ((peak - equity) / max(peak, 1.0)) * 100.0 if peak > 0 else 0.0
    max_dd = max(max_drawdown_pct, curr_dd)

    gross = sum(b.position_size_usd for b in bots) + sum(
        m.position_size_usd for m in manual_positions
    )
    used_margin = gross * policy.initial_margin_rate
    avail_margin = equity - used_margin
    margin_util = (used_margin / max(equity, 1.0)) * 100.0 if equity > 0 else 999.0
    leverage = gross / max(equity, 1.0) if equity > 0 else 99.0

    return PortfolioAccountState(
        initial_capital_usd=round(initial_capital_usd, 2),
        cash_balance_usd=round(cash_balance_usd, 2),
        unrealized_pnl_usd=round(unrealized, 2),
        realized_pnl_usd=round(realized, 2),
        equity_usd=round(equity, 2),
        peak_equity_usd=round(peak, 2),
        max_drawdown_pct=round(max_dd, 2),
        current_drawdown_pct=round(curr_dd, 2),
        used_margin_usd=round(used_margin, 2),
        available_margin_usd=round(avail_margin, 2),
        margin_utilization_pct=round(margin_util, 2),
        leverage=round(leverage, 2),
    )


def apply_fill_to_bot(
    bot: BotState,
    signal_direction: Direction,
    approved_notional_usd: float,
    fill_price: float,
    mark_price: float,
    fee_usd: float,
    slippage_bps: float,
    cash_balance_usd: float,
    is_full_exit: bool = False,
) -> tuple[float, float, float]:
    """Execute a simulated fill against a bot position, updating cash, fees, and realized P&L."""
    if approved_notional_usd <= 0 or fill_price <= 0:
        return cash_balance_usd, 0.0, 0.0

    if is_full_exit and bot.quantity > 0 and bot.direction != signal_direction:
        fill_qty = bot.quantity
    else:
        fill_qty = approved_notional_usd / fill_price
    slippage_cost_usd = round(approved_notional_usd * (slippage_bps / 10000.0), 2)
    cash_balance_usd -= fee_usd
    bot.fees_paid_usd = round(bot.fees_paid_usd + fee_usd, 2)
    realized_delta = 0.0

    if bot.quantity <= 1e-9 or bot.direction == signal_direction:
        total_qty = bot.quantity + fill_qty
        if total_qty > 0:
            bot.entry_price = round(
                (bot.quantity * bot.entry_price + fill_qty * fill_price) / total_qty, 2
            )
        bot.quantity = total_qty
        bot.direction = signal_direction
    else:
        closed_qty = min(bot.quantity, fill_qty)
        pnl_sign = 1.0 if bot.direction == Direction.LONG else -1.0
        realized_delta = round(closed_qty * (fill_price - bot.entry_price) * pnl_sign, 2)
        cash_balance_usd += realized_delta
        bot.realized_pnl_usd = round(bot.realized_pnl_usd + realized_delta, 2)

        if fill_qty > bot.quantity:
            bot.quantity = fill_qty - bot.quantity
            bot.direction = signal_direction
            bot.entry_price = round(fill_price, 2)
        else:
            bot.quantity -= closed_qty
            if bot.quantity <= 1e-9:
                bot.quantity = 0.0
                bot.entry_price = round(mark_price, 2)

    bot.position_size_usd = round(bot.quantity * mark_price, 2)
    return cash_balance_usd, realized_delta, slippage_cost_usd


def settle_funding_on_fleet(
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    assets: dict[str, AssetState],
    cash_balance_usd: float,
) -> tuple[float, float]:
    """Settle simulated funding transfers across all bot and manual positions."""
    net_transfer = 0.0
    for bot in bots:
        asset = assets[bot.asset]
        signed_notional = (
            bot.position_size_usd
            if bot.direction == Direction.LONG
            else -bot.position_size_usd
        )
        transfer = -signed_notional * (asset.funding_rate_8h_bps / 10000.0)
        bot.funding_paid_usd = round(bot.funding_paid_usd - transfer, 2)
        net_transfer += transfer

    for pos in manual_positions:
        asset = assets[pos.asset]
        signed_notional = (
            pos.position_size_usd
            if pos.direction == Direction.LONG
            else -pos.position_size_usd
        )
        transfer = -signed_notional * (asset.funding_rate_8h_bps / 10000.0)
        net_transfer += transfer

    cash_balance_usd += net_transfer
    return cash_balance_usd, round(net_transfer, 2)


def apply_active_guardrail_derisking(
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    assets: dict[str, AssetState],
    policy: RiskPolicy,
    guardrails: list[Guardrail],
    cash_balance_usd: float,
) -> tuple[float, float, float, list[str]]:
    """Trim open strategy exposure when an approved active guardrail ceiling is exceeded."""
    active = [g for g in guardrails if g.status == GuardrailStatus.ACTIVE]
    if not active:
        return cash_balance_usd, 0.0, 0.0, []

    reprice_positions(bots, manual_positions, assets)
    btc_net = sum(
        (b.position_size_usd if b.direction == Direction.LONG else -b.position_size_usd)
        for b in bots
        if b.asset == "BTC-PERP"
    ) + sum(
        (m.position_size_usd if m.direction == Direction.LONG else -m.position_size_usd)
        for m in manual_positions
        if m.asset == "BTC-PERP"
    )
    eth_net = sum(
        (b.position_size_usd if b.direction == Direction.LONG else -b.position_size_usd)
        for b in bots
        if b.asset == "ETH-PERP"
    ) + sum(
        (m.position_size_usd if m.direction == Direction.LONG else -m.position_size_usd)
        for m in manual_positions
        if m.asset == "ETH-PERP"
    )

    corr = policy.btc_eth_correlation if policy.use_correlation_risk else 0.0
    correlated_exp = max(abs(btc_net + corr * eth_net), abs(eth_net + corr * btc_net))
    max_vol = max(assets["BTC-PERP"].volatility_ann_pct, assets["ETH-PERP"].volatility_ann_pct)

    target_trim_usd = 0.0
    trim_asset: str | None = None
    trim_reasons: list[str] = []

    for g in active:
        if g.rule_type == GuardrailRuleType.CORRELATED_VOL_CAP:
            trig = g.secondary_threshold if g.secondary_threshold is not None else 90.0
            if max_vol >= trig and correlated_exp > g.threshold_value:
                excess = correlated_exp - g.threshold_value
                if excess > target_trim_usd:
                    target_trim_usd = excess
                    trim_asset = None
                    trim_reasons.append(f"Vol-Regime Cap (${g.threshold_value:,.0f})")
        elif g.rule_type == GuardrailRuleType.MAX_NET_BTC_USD:
            if abs(btc_net) > g.threshold_value:
                excess = abs(btc_net) - g.threshold_value
                if excess > target_trim_usd:
                    target_trim_usd = excess
                    trim_asset = "BTC-PERP"
                    trim_reasons.append(f"BTC Net Cap (${g.threshold_value:,.0f})")
        elif g.rule_type == GuardrailRuleType.CRASH_BRAKE_DRAWDOWN and policy.crash_brake_active:
            floor_cap = policy.max_correlated_directional_usd * 0.55
            if correlated_exp > floor_cap:
                excess = min(35000.0, (correlated_exp - floor_cap) * 0.40)
                if excess > target_trim_usd:
                    target_trim_usd = excess
                    trim_asset = None
                    trim_reasons.append(f"Crash Brake De-risk ({g.threshold_value:.1f}% DD)")

    if target_trim_usd < 1000.0:
        return cash_balance_usd, 0.0, 0.0, []

    dom_btc_dir = Direction.LONG if btc_net >= 0 else Direction.SHORT
    dom_eth_dir = Direction.LONG if eth_net >= 0 else Direction.SHORT

    eligible = [
        b
        for b in bots
        if b.position_size_usd >= 1000.0
        and (trim_asset is None or b.asset == trim_asset)
        and (
            (b.asset == "BTC-PERP" and b.direction == dom_btc_dir)
            or (b.asset == "ETH-PERP" and b.direction == dom_eth_dir)
        )
    ]
    if not eligible:
        return cash_balance_usd, 0.0, 0.0, []

    eligible.sort(key=lambda b: b.position_size_usd, reverse=True)
    total_fees = 0.0
    total_slip = 0.0
    remaining_trim = target_trim_usd
    events: list[str] = []

    for bot in eligible:
        if remaining_trim < 1000.0:
            break
        trim_amt = min(bot.position_size_usd, remaining_trim)
        if trim_amt < 1000.0:
            continue
        asset = assets[bot.asset]
        close_dir = Direction.SHORT if bot.direction == Direction.LONG else Direction.LONG
        slip_bps = estimate_slippage_bps(asset, trim_amt)
        fill_px = round(
            asset.mark_price * (1.0 + slip_bps / 10000.0 if close_dir == Direction.LONG else 1.0 - slip_bps / 10000.0),
            2,
        )
        fee_usd = round(trim_amt * (asset.taker_fee_bps / 10000.0), 2)
        cash_balance_usd, _, slip_usd = apply_fill_to_bot(
            bot=bot,
            signal_direction=close_dir,
            approved_notional_usd=trim_amt,
            fill_price=fill_px,
            mark_price=asset.mark_price,
            fee_usd=fee_usd,
            slippage_bps=slip_bps,
            cash_balance_usd=cash_balance_usd,
            is_full_exit=(trim_amt >= bot.position_size_usd * 0.999),
        )
        total_fees += fee_usd
        total_slip += slip_usd
        remaining_trim -= trim_amt
        events.append(f"Guardrail trim {bot.name} ${trim_amt:,.0f} @ ${fill_px:,.2f} ({', '.join(trim_reasons)})")

    reprice_positions(bots, manual_positions, assets)
    return cash_balance_usd, round(total_fees, 2), round(total_slip, 2), events
