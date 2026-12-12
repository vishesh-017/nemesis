from __future__ import annotations

from .models import (
    AssetState,
    BotState,
    Direction,
    MarketTickPoint,
    SignalAction,
)


def evaluate_bot_signal(
    bot: BotState,
    asset: AssetState,
    market_history: list[MarketTickPoint],
) -> tuple[SignalAction, Direction, float, str]:
    """Evaluate a bot's configurable rules against simulation state to produce BUY/SELL/EXIT/HOLD."""
    rules = bot.rules
    curr_px = asset.mark_price

    lookback = max(2, rules.lookback_ticks)
    window = market_history[-lookback:] if market_history else []
    prices = [
        pt.btc_price if bot.asset == "BTC-PERP" else pt.eth_price
        for pt in window
    ]
    if not prices:
        prices = [curr_px]

    base_px = prices[0]
    rolling_high = max(prices)
    rolling_low = min(prices)
    ret_pct = ((curr_px - base_px) / max(base_px, 1e-6)) * 100.0
    pullback_pct = ((curr_px - rolling_high) / max(rolling_high, 1e-6)) * 100.0
    range_pct = ((rolling_high - rolling_low) / max(rolling_low, 1e-6)) * 100.0

    has_pos = bot.quantity > 1e-8 and bot.position_size_usd >= 100.0
    close_dir = Direction.SHORT if bot.direction == Direction.LONG else Direction.LONG
    pos_return_pct = 0.0
    if has_pos and bot.entry_price > 0:
        dir_sign = 1.0 if bot.direction == Direction.LONG else -1.0
        pos_return_pct = ((curr_px - bot.entry_price) / bot.entry_price) * 100.0 * dir_sign

        # Universal Take-Profit & Stop-Loss EXIT checks
        if pos_return_pct >= rules.take_profit_pct:
            return (
                SignalAction.EXIT,
                close_dir,
                round(bot.position_size_usd, 2),
                (
                    f"Take-Profit EXIT: {bot.direction.value} return {pos_return_pct:+.2f}% "
                    f">= +{rules.take_profit_pct:.2f}% target (mark ${curr_px:,.2f} vs avg entry ${bot.entry_price:,.2f})"
                ),
            )
        if pos_return_pct <= -rules.stop_loss_pct:
            return (
                SignalAction.EXIT,
                close_dir,
                round(bot.position_size_usd, 2),
                (
                    f"Stop-Loss EXIT: {bot.direction.value} return {pos_return_pct:+.2f}% "
                    f"<= -{rules.stop_loss_pct:.2f}% limit (mark ${curr_px:,.2f} vs avg entry ${bot.entry_price:,.2f})"
                ),
            )

    util = bot.position_size_usd / max(bot.risk_limit_usd, 1.0)

    # 1. BTC Trend Follower
    if bot.bot_id == "btc_trend_follower":
        if ret_pct >= rules.entry_threshold_pct:
            if has_pos and bot.direction == Direction.SHORT and rules.exit_on_reversal:
                return (
                    SignalAction.EXIT,
                    Direction.LONG,
                    round(bot.position_size_usd, 2),
                    f"Trend reversal EXIT: {len(prices)}-tick return {ret_pct:+.3f}% >= +{rules.entry_threshold_pct:.2f}% while SHORT",
                )
            if util >= 0.85:
                return (
                    SignalAction.HOLD,
                    bot.direction,
                    0.0,
                    f"HOLD at {util * 100:.1f}% bot limit: uptrend {ret_pct:+.3f}% active, waiting for room/TP",
                )
            return (
                SignalAction.BUY,
                Direction.LONG,
                bot.default_order_size_usd,
                f"Momentum BUY: {len(prices)}-tick BTC return {ret_pct:+.3f}% >= +{rules.entry_threshold_pct:.2f}% rule threshold",
            )
        if ret_pct <= -rules.entry_threshold_pct:
            if has_pos and bot.direction == Direction.LONG and rules.exit_on_reversal:
                return (
                    SignalAction.EXIT,
                    Direction.SHORT,
                    round(bot.position_size_usd, 2),
                    f"Trend breakdown EXIT: {len(prices)}-tick BTC return {ret_pct:+.3f}% <= -{rules.entry_threshold_pct:.2f}% while LONG",
                )
            if util >= 0.85:
                return (
                    SignalAction.HOLD,
                    bot.direction,
                    0.0,
                    f"HOLD at {util * 100:.1f}% bot limit: downtrend {ret_pct:+.3f}% active",
                )
            return (
                SignalAction.SELL,
                Direction.SHORT,
                bot.default_order_size_usd,
                f"Momentum SELL: {len(prices)}-tick BTC return {ret_pct:+.3f}% <= -{rules.entry_threshold_pct:.2f}% rule threshold",
            )
        return (
            SignalAction.HOLD,
            bot.direction,
            0.0,
            f"HOLD: {len(prices)}-tick BTC return {ret_pct:+.3f}% inside ±{rules.entry_threshold_pct:.2f}% trend deadband",
        )

    # 2. BTC Dip Buyer
    if bot.bot_id == "btc_dip_buyer":
        if pullback_pct <= -rules.entry_threshold_pct:
            if has_pos and bot.direction == Direction.SHORT and rules.exit_on_reversal:
                return (
                    SignalAction.EXIT,
                    Direction.LONG,
                    round(bot.position_size_usd, 2),
                    f"Dip-buy reversal EXIT: pullback {pullback_pct:.3f}% <= -{rules.entry_threshold_pct:.2f}% while SHORT",
                )
            return (
                SignalAction.BUY,
                Direction.LONG,
                bot.default_order_size_usd,
                f"Dip BUY: pullback {pullback_pct:.3f}% from {len(prices)}-tick high (${rolling_high:,.2f}) <= -{rules.entry_threshold_pct:.2f}%",
            )
        if has_pos and bot.direction == Direction.LONG and pos_return_pct >= rules.take_profit_pct * 0.45 and ret_pct >= rules.entry_threshold_pct * 0.8:
            trim_size = min(bot.default_order_size_usd, bot.position_size_usd)
            return (
                SignalAction.SELL,
                Direction.SHORT,
                round(trim_size, 2),
                f"Rebound trim SELL: position {pos_return_pct:+.2f}% in profit on +{ret_pct:.3f}% bounce",
            )
        return (
            SignalAction.HOLD,
            bot.direction,
            0.0,
            f"HOLD: pullback {pullback_pct:.3f}% shallower than -{rules.entry_threshold_pct:.2f}% dip threshold",
        )

    # 3. ETH Volatility Strategy
    if bot.bot_id == "eth_volatility_strategy":
        if ret_pct >= rules.entry_threshold_pct:
            if has_pos and bot.direction == Direction.SHORT and rules.exit_on_reversal:
                return (
                    SignalAction.EXIT,
                    Direction.LONG,
                    round(bot.position_size_usd, 2),
                    f"ETH upside vol breakout EXIT: +{ret_pct:.3f}% while SHORT",
                )
            return (
                SignalAction.BUY,
                Direction.LONG,
                bot.default_order_size_usd,
                f"ETH Vol Breakout BUY: move {ret_pct:+.3f}% (range {range_pct:.3f}%) >= +{rules.entry_threshold_pct:.2f}%",
            )
        if ret_pct <= -rules.entry_threshold_pct:
            if has_pos and bot.direction == Direction.LONG and rules.exit_on_reversal:
                return (
                    SignalAction.EXIT,
                    Direction.SHORT,
                    round(bot.position_size_usd, 2),
                    f"ETH downside vol breakdown EXIT: {ret_pct:+.3f}% while LONG",
                )
            return (
                SignalAction.SELL,
                Direction.SHORT,
                bot.default_order_size_usd,
                f"ETH Vol Breakdown SELL: move {ret_pct:+.3f}% (range {range_pct:.3f}%) <= -{rules.entry_threshold_pct:.2f}%",
            )
        if has_pos and len(prices) >= lookback and range_pct < rules.entry_threshold_pct * 0.30:
            return (
                SignalAction.EXIT,
                close_dir,
                round(bot.position_size_usd, 2),
                f"Vol compression EXIT: {len(prices)}-tick range {range_pct:.3f}% < {rules.entry_threshold_pct * 0.35:.3f}% floor",
            )
        return (
            SignalAction.HOLD,
            bot.direction,
            0.0,
            f"HOLD: ETH move {ret_pct:+.3f}% (range {range_pct:.3f}%) inside ±{rules.entry_threshold_pct:.2f}% breakout band",
        )

    # 4. BTC Carry Strategy
    fund = asset.funding_rate_8h_bps
    carry_thresh = rules.carry_funding_threshold_bps
    if has_pos and abs(fund) < carry_thresh * 0.4:
        return (
            SignalAction.EXIT,
            close_dir,
            round(bot.position_size_usd, 2),
            f"Carry compression EXIT: simulated funding {fund:+.2f} bps inside ±{carry_thresh * 0.4:.2f} bps neutral zone",
        )
    if fund >= carry_thresh:
        if has_pos and bot.direction == Direction.LONG and rules.exit_on_reversal:
            return (
                SignalAction.EXIT,
                Direction.SHORT,
                round(bot.position_size_usd, 2),
                f"Funding flip EXIT: positive funding {fund:+.2f} bps >= +{carry_thresh:.2f} bps while LONG",
            )
        if util >= 0.70:
            return (
                SignalAction.HOLD,
                Direction.SHORT,
                0.0,
                f"HOLD carry SHORT: collecting +{fund:.2f} bps/8h funding at {util * 100:.1f}% bot limit",
            )
        return (
            SignalAction.SELL,
            Direction.SHORT,
            bot.default_order_size_usd,
            f"Carry Harvest SELL: positive funding {fund:+.2f} bps >= +{carry_thresh:.2f} bps threshold",
        )
    if fund <= -carry_thresh:
        if has_pos and bot.direction == Direction.SHORT and rules.exit_on_reversal:
            return (
                SignalAction.EXIT,
                Direction.LONG,
                round(bot.position_size_usd, 2),
                f"Funding flip EXIT: negative funding {fund:+.2f} bps <= -{carry_thresh:.2f} bps while SHORT",
            )
        if util >= 0.70:
            return (
                SignalAction.HOLD,
                Direction.LONG,
                0.0,
                f"HOLD carry LONG: collecting {abs(fund):.2f} bps/8h negative funding at {util * 100:.1f}% bot limit",
            )
        return (
            SignalAction.BUY,
            Direction.LONG,
            bot.default_order_size_usd,
            f"Carry Harvest BUY: negative funding {fund:+.2f} bps <= -{carry_thresh:.2f} bps threshold",
        )
    return (
        SignalAction.HOLD,
        bot.direction,
        0.0,
        f"HOLD: simulated funding {fund:+.2f} bps within ±{carry_thresh:.2f} bps carry threshold",
    )
