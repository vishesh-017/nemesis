from __future__ import annotations

from .models import (
    AssetState,
    BotState,
    Direction,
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
) -> tuple[float, float, float]:
    """Execute a simulated fill against a bot position, updating cash, fees, and realized P&L."""
    if approved_notional_usd <= 0 or fill_price <= 0:
        return cash_balance_usd, 0.0, 0.0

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
