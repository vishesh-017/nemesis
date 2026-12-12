from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.arbitration import arbitrate_signal
from app.collision import compute_collision_report
from app.main import create_app
from app.models import (
    AssetState,
    BotState,
    BotStatus,
    DecisionOutcome,
    Direction,
    IncomingSignal,
    ManualPosition,
    PortfolioAccountState,
    RiskPolicy,
    SignalAction,
)


def _sample_assets() -> dict[str, AssetState]:
    return {
        "BTC-PERP": AssetState(
            symbol="BTC-PERP",
            mark_price=95000.0,
            index_price=95000.0,
            bid_price=94970.0,
            ask_price=95030.0,
            volatility_ann_pct=50.0,
            funding_rate_8h_bps=1.0,
            taker_fee_bps=5.0,
            maker_fee_bps=2.0,
            base_slippage_bps=3.0,
            session_open_price=95000.0,
        ),
        "ETH-PERP": AssetState(
            symbol="ETH-PERP",
            mark_price=3300.0,
            index_price=3300.0,
            bid_price=3298.5,
            ask_price=3301.5,
            volatility_ann_pct=55.0,
            funding_rate_8h_bps=1.0,
            taker_fee_bps=5.0,
            maker_fee_bps=2.0,
            base_slippage_bps=4.0,
            session_open_price=3300.0,
        ),
    }


def _make_bot(
    bot_id: str,
    name: str,
    asset: str,
    direction: Direction,
    notional: float,
    limit: float,
) -> BotState:
    px = 95000.0 if asset == "BTC-PERP" else 3300.0
    return BotState(
        bot_id=bot_id,
        name=name,
        strategy_type="Test",
        asset=asset,  # type: ignore[arg-type]
        direction=direction,
        position_size_usd=notional,
        quantity=round(notional / px, 8),
        entry_price=px,
        risk_limit_usd=limit,
        status=BotStatus.ACTIVE,
        signal_frequency_sec=10,
        default_order_size_usd=20000.0,
        expected_edge_bps=25.0,
        individual_utilization_pct=round((notional / limit) * 100.0, 2),
    )


def _sample_account(gross: float, equity: float = 250000.0) -> PortfolioAccountState:
    used_m = gross * 0.10
    return PortfolioAccountState(
        initial_capital_usd=equity,
        cash_balance_usd=equity,
        unrealized_pnl_usd=0.0,
        realized_pnl_usd=0.0,
        equity_usd=equity,
        peak_equity_usd=equity,
        max_drawdown_pct=0.0,
        current_drawdown_pct=0.0,
        used_margin_usd=used_m,
        available_margin_usd=equity - used_m,
        margin_utilization_pct=round((used_m / equity) * 100.0, 2),
        leverage=round(gross / equity, 2),
    )


def test_gross_and_net_exposure_by_asset_direction_and_strategy() -> None:
    assets = _sample_assets()
    bots = [
        _make_bot("b1", "Bot Long BTC 1", "BTC-PERP", Direction.LONG, 70000.0, 120000.0),
        _make_bot("b2", "Bot Long BTC 2", "BTC-PERP", Direction.LONG, 50000.0, 100000.0),
        _make_bot("b3", "Bot Short BTC", "BTC-PERP", Direction.SHORT, 30000.0, 80000.0),
        _make_bot("b4", "Bot Long ETH", "ETH-PERP", Direction.LONG, 60000.0, 90000.0),
    ]
    manual = [
        ManualPosition(
            position_id="m1",
            label="Manual BTC Desk",
            asset="BTC-PERP",
            direction=Direction.LONG,
            position_size_usd=25000.0,
            quantity=round(25000.0 / 95000.0, 8),
            entry_price=95000.0,
            attributed=False,
        ),
        ManualPosition(
            position_id="m2",
            label="Manual ETH Short",
            asset="ETH-PERP",
            direction=Direction.SHORT,
            position_size_usd=10000.0,
            quantity=round(10000.0 / 3300.0, 8),
            entry_price=3300.0,
            attributed=False,
        ),
    ]
    policy = RiskPolicy()
    gross_total = 70000 + 50000 + 30000 + 60000 + 25000 + 10000
    report = compute_collision_report(
        bots, manual, assets, policy, _sample_account(gross_total), []
    )

    btc = next(a for a in report.assets if a.asset == "BTC-PERP")
    eth = next(a for a in report.assets if a.asset == "ETH-PERP")

    assert btc.strategy_long_usd == 120000.0
    assert btc.strategy_short_usd == 30000.0
    assert btc.manual_long_usd == 25000.0
    assert btc.manual_short_usd == 0.0
    assert btc.net_exposure_usd == 115000.0  # 120k + 25k - 30k
    assert btc.gross_exposure_usd == 175000.0

    assert eth.strategy_long_usd == 60000.0
    assert eth.manual_short_usd == 10000.0
    assert eth.net_exposure_usd == 50000.0
    assert eth.gross_exposure_usd == 70000.0

    assert report.strategy_attributed_gross_usd == 210000.0
    assert report.unattributed_manual_gross_usd == 35000.0
    assert report.total_gross_exposure_usd == 245000.0
    assert len(report.strategy_breakdown) == 6
    assert len(report.arithmetic_breakdown) == 4
    assert any("Bot Long BTC 1" in item for item in btc.contributing_bots)
    assert any("[Unattributed] Manual BTC Desk" in item for item in btc.contributing_bots)


def test_separate_btc_eth_and_optional_correlation_assumption() -> None:
    assets = _sample_assets()
    bots = [
        _make_bot("b1", "BTC Bot", "BTC-PERP", Direction.LONG, 120000.0, 150000.0),
        _make_bot("b2", "ETH Bot", "ETH-PERP", Direction.LONG, 80000.0, 100000.0),
    ]
    account = _sample_account(200000.0)

    # Independent mode (use_correlation_risk=False)
    policy_indep = RiskPolicy(use_correlation_risk=False, btc_eth_correlation=0.85)
    r_indep = compute_collision_report(bots, [], assets, policy_indep, account, [])
    assert r_indep.use_correlation_risk is False
    assert r_indep.effective_correlation == 0.0
    assert r_indep.correlated_directional_exposure_usd == 120000.0  # max(|120k|, |80k|)

    # Positive correlation mode (0.85): 120k + 0.85 * 80k = 188k
    policy_pos = RiskPolicy(use_correlation_risk=True, btc_eth_correlation=0.85)
    r_pos = compute_collision_report(bots, [], assets, policy_pos, account, [])
    assert r_pos.effective_correlation == 0.85
    assert r_pos.correlated_directional_exposure_usd == 188000.0

    # Negative correlation assumption (-0.75): max(|120k - 60k|, |80k - 90k|) = 60k
    policy_neg = RiskPolicy(use_correlation_risk=True, btc_eth_correlation=-0.75)
    r_neg = compute_collision_report(bots, [], assets, policy_neg, account, [])
    assert r_neg.correlated_directional_exposure_usd == 60000.0


def test_independent_bots_pass_while_exceeding_shared_portfolio_limit() -> None:
    assets = _sample_assets()
    # Every bot is strictly <= 70% of its own risk limit (PASS individually)
    bots = [
        _make_bot("b1", "BTC Trend", "BTC-PERP", Direction.LONG, 84000.0, 120000.0),
        _make_bot("b2", "BTC Dip", "BTC-PERP", Direction.LONG, 70000.0, 100000.0),
        _make_bot("b3", "ETH Vol", "ETH-PERP", Direction.LONG, 63000.0, 90000.0),
    ]
    manual = [
        ManualPosition(
            position_id="m_desk",
            label="Unattributed Desk",
            asset="BTC-PERP",
            direction=Direction.LONG,
            position_size_usd=45000.0,
            quantity=round(45000.0 / 95000.0, 8),
            entry_price=95000.0,
            attributed=False,
        )
    ]
    # Shared correlated cap = $240,000, BTC Net Cap = $200,000
    # Combined BTC Net = 84k + 70k + 45k = $199k
    # Correlated Cluster = 199k + 0.85 * 63k = $252,550 > $240,000 shared cap!
    policy = RiskPolicy(
        max_correlated_directional_usd=240000.0,
        btc_eth_correlation=0.85,
        use_correlation_risk=True,
    )
    report = compute_collision_report(
        bots, manual, assets, policy, _sample_account(262000.0), []
    )
    assert all(
        row.individual_status == "PASS"
        for row in report.strategy_breakdown
        if row.attributed
    )
    assert report.max_individual_bot_utilization_pct == 70.0
    assert report.correlated_directional_exposure_usd == 252550.0
    assert report.correlated_cap_utilization_pct > 100.0
    assert report.illusion_of_safety_detected is True
    assert any(w.category == "CORRELATED_CLUSTER" and w.severity == "CRITICAL" for w in report.warnings)


def test_arbitration_allow_reduce_delay_block_with_arithmetic() -> None:
    assets = _sample_assets()
    bots = [
        _make_bot("b_btc", "BTC Trend Follower", "BTC-PERP", Direction.LONG, 130000.0, 200000.0),
        _make_bot("b_eth", "ETH Volatility Strategy", "ETH-PERP", Direction.LONG, 100000.0, 150000.0),
    ]
    # Base correlated exposure with rho=0.80: 130k + 0.80 * 100k = $210,000 (Cap $240k -> $30,000 headroom)
    policy = RiskPolicy(
        max_correlated_directional_usd=240000.0,
        max_net_btc_exposure_usd=200000.0,
        max_gross_exposure_usd=400000.0,
        btc_eth_correlation=0.80,
        use_correlation_risk=True,
        max_price_deviation_pct=1.25,
        max_signal_age_sec=15.0,
    )
    account = _sample_account(230000.0)
    now = 1000.0

    # 1. REDUCE: $50k BTC LONG signal exceeds $30k correlated headroom -> clipped to $30,000
    sig_reduce = IncomingSignal(
        signal_id="s1",
        bot_id="b_btc",
        bot_name="BTC Trend Follower",
        asset="BTC-PERP",
        action=SignalAction.BUY,
        direction=Direction.LONG,
        requested_notional_usd=50000.0,
        reference_price=95000.0,
        created_at=now - 0.5,
        expires_at=now + 20.0,
        expected_edge_bps=25.0,
    )
    dec_reduce = arbitrate_signal(
        sig_reduce, bots, [], assets, policy, account, [], now, 120, 90
    )
    assert dec_reduce.outcome == DecisionOutcome.REDUCE
    assert dec_reduce.approved_notional_usd == 30000.0
    assert "$210,000 -> $240,000" in dec_reduce.arithmetic_summary
    assert len(dec_reduce.contributing_positions) == 2

    # 2. Disabling correlation risk expands headroom ($130k vs $200k BTC cap -> full $50k ALLOWED!)
    policy_no_corr = policy.model_copy(update={"use_correlation_risk": False})
    dec_allow = arbitrate_signal(
        sig_reduce, bots, [], assets, policy_no_corr, account, [], now, 120, 90
    )
    assert dec_allow.outcome == DecisionOutcome.ALLOW
    assert dec_allow.approved_notional_usd == 50000.0

    # 3. DELAY: Moderate price deviation (1.8% > 1.25% band) on valid size
    sig_delay = sig_reduce.model_copy(
        update={
            "signal_id": "s2",
            "requested_notional_usd": 15000.0,
            "reference_price": round(95000.0 * 1.018, 2),
        }
    )
    dec_delay = arbitrate_signal(
        sig_delay, bots, [], assets, policy, account, [], now, 120, 90
    )
    assert dec_delay.outcome == DecisionOutcome.DELAY

    # 4. BLOCK: Crash Brake active blocks risk-increasing BUY, but ALLOWs risk-reducing SELL hedge
    policy_cb = policy.model_copy(update={"crash_brake_active": True})
    sig_add = sig_reduce.model_copy(update={"signal_id": "s3", "requested_notional_usd": 15000.0})
    dec_block_cb = arbitrate_signal(
        sig_add, bots, [], assets, policy_cb, account, [], now, 120, 90
    )
    assert dec_block_cb.outcome == DecisionOutcome.BLOCK

    sig_hedge = sig_add.model_copy(
        update={
            "signal_id": "s4",
            "action": SignalAction.SELL,
            "direction": Direction.SHORT,
            "requested_notional_usd": 20000.0,
        }
    )
    dec_hedge = arbitrate_signal(
        sig_hedge, bots, [], assets, policy_cb, account, [], now, 120, 90
    )
    assert dec_hedge.outcome == DecisionOutcome.ALLOW
    assert dec_hedge.approved_notional_usd == 20000.0


def test_api_correlation_toggle_and_configurable_caps(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "test_coll_api.db")
    with TestClient(app) as client:
        client.post("/api/sim/playback", json={"running": False})

        # Baseline has correlation ON (0.82)
        s0 = client.get("/api/state").json()
        assert s0["collision"]["use_correlation_risk"] is True
        corr_on_exp = s0["collision"]["correlated_directional_exposure_usd"]
        assert len(s0["collision"]["strategy_breakdown"]) == 5  # 4 bots + 1 manual
        assert len(s0["collision"]["arithmetic_breakdown"]) == 4

        # Toggle correlation risk OFF -> combined risk drops to max(|BTC|, |ETH|)
        s1 = client.patch(
            "/api/policy",
            json={"use_correlation_risk": False, "max_correlated_directional_usd": 210000.0},
        ).json()
        assert s1["collision"]["use_correlation_risk"] is False
        assert s1["collision"]["effective_correlation"] == 0.0
        assert s1["collision"]["correlated_directional_exposure_usd"] < corr_on_exp
        assert s1["collision"]["correlated_cap_usd"] == 210000.0
