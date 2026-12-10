from __future__ import annotations

from typing import Literal

from .models import (
    AssetState,
    BotState,
    Direction,
    FundingAssetBreakdown,
    FundingClockState,
    ManualPosition,
)


def estimate_slippage_bps(asset: AssetState, notional_usd: float) -> float:
    """Deterministic book slippage model from base spread, volatility, and order size."""
    if notional_usd <= 0.0:
        return round(asset.base_slippage_bps, 2)
    vol_component = max(0.0, asset.volatility_ann_pct - 45.0) * 0.14
    size_impact = (notional_usd / 100000.0) * 4.0
    return round(asset.base_slippage_bps + vol_component + size_impact, 2)


def compute_funding_clock_state(
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    assets: dict[str, AssetState],
    interval_seconds: int,
    countdown_seconds: int,
    settlement_count: int,
    last_settlement_ts: float | None,
    last_settlement_net_usd: float,
    total_funding_settled_usd: float,
    total_fees_paid_usd: float,
    total_slippage_cost_usd: float,
) -> FundingClockState:
    symbols: list[Literal["BTC-PERP", "ETH-PERP"]] = ["BTC-PERP", "ETH-PERP"]
    breakdowns: list[FundingAssetBreakdown] = []

    net_funding = 0.0
    total_close_fees = 0.0
    total_slippage = 0.0

    for sym in symbols:
        asset = assets[sym]
        long_notional = sum(
            b.position_size_usd
            for b in bots
            if b.asset == sym and b.direction == Direction.LONG
        ) + sum(
            m.position_size_usd
            for m in manual_positions
            if m.asset == sym and m.direction == Direction.LONG
        )
        short_notional = sum(
            b.position_size_usd
            for b in bots
            if b.asset == sym and b.direction == Direction.SHORT
        ) + sum(
            m.position_size_usd
            for m in manual_positions
            if m.asset == sym and m.direction == Direction.SHORT
        )

        net_notional = long_notional - short_notional
        gross_notional = long_notional + short_notional

        rate_8h_bps = asset.funding_rate_8h_bps
        apr_pct = (rate_8h_bps / 10000.0) * 3.0 * 365.0 * 100.0

        # Longs pay positive funding, shorts receive positive funding
        est_funding_transfer = -net_notional * (rate_8h_bps / 10000.0)
        est_close_fee = gross_notional * (asset.taker_fee_bps / 10000.0)
        slippage_bps = estimate_slippage_bps(asset, gross_notional)
        est_slippage_usd = gross_notional * (slippage_bps / 10000.0)
        total_friction = est_close_fee + est_slippage_usd - est_funding_transfer

        net_funding += est_funding_transfer
        total_close_fees += est_close_fee
        total_slippage += est_slippage_usd

        breakdowns.append(
            FundingAssetBreakdown(
                asset=sym,
                long_notional_usd=round(long_notional, 2),
                short_notional_usd=round(short_notional, 2),
                net_notional_usd=round(net_notional, 2),
                gross_notional_usd=round(gross_notional, 2),
                simulated_rate_8h_bps=round(rate_8h_bps, 2),
                simulated_rate_interval_bps=round(rate_8h_bps, 2),
                annualized_apr_pct=round(apr_pct, 2),
                estimated_funding_transfer_usd=round(est_funding_transfer, 2),
                estimated_close_fee_usd=round(est_close_fee, 2),
                estimated_slippage_usd=round(est_slippage_usd, 2),
                estimated_slippage_bps=slippage_bps,
                total_projected_friction_usd=round(total_friction, 2),
            )
        )

    return FundingClockState(
        interval_seconds=interval_seconds,
        countdown_seconds=countdown_seconds,
        settlement_count=settlement_count,
        last_settlement_ts=last_settlement_ts,
        last_settlement_net_usd=round(last_settlement_net_usd, 2),
        total_funding_settled_usd=round(total_funding_settled_usd, 2),
        total_fees_paid_usd=round(total_fees_paid_usd, 2),
        total_slippage_cost_usd=round(total_slippage_cost_usd, 2),
        assets=breakdowns,
        net_projected_funding_usd=round(net_funding, 2),
        total_projected_close_fees_usd=round(total_close_fees, 2),
        total_projected_slippage_usd=round(total_slippage, 2),
    )
