from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.delta_client import DeltaCredentials, DeltaExchangeClient
from app.main import create_app


class FakeDeltaClient(DeltaExchangeClient):
    """Deterministic test double preserving real HMAC signing while mocking network I/O."""

    def __init__(self) -> None:
        super().__init__(
            DeltaCredentials(
                api_key="test_delta_key_123456",
                api_secret="test_delta_secret_abcdef",
                base_url="https://api.india.delta.exchange",
            )
        )
        self.dispatched_bodies: list[str] = []

    async def fetch_authenticated_account(self) -> dict[str, Any]:
        return {
            "connected": True,
            "auth_error": None,
            "user_id": 15487175,
            "wallet_equity_usd": 0.0,
            "available_balance_usd": 0.0,
            "balances": [{"asset_symbol": "USD", "balance": 0.0, "available_balance": 0.0, "order_margin": 0.0, "position_margin": 0.0}],
            "open_positions": [],
            "open_orders": [],
        }

    async def fetch_live_tickers(self, symbols: list[str] | None = None) -> dict[str, dict[str, Any]]:
        return {
            "BTCUSD": {
                "product_id": 27, "symbol": "BTCUSD", "description": "Bitcoin Perpetual", "underlying": "BTC",
                "mark_price": 46700.0, "spot_price": 46720.0, "best_bid": 46695.0, "best_ask": 46700.0,
                "spread_bps": 1.07, "funding_rate_pct": 0.004, "funding_rate_8h_bps": 0.4,
                "change_24h_pct": 1.25, "turnover_usd": 45000000.0, "oi_value_usd": 12000000.0,
                "contract_value": 0.001, "tick_size": 0.5, "initial_margin_rate": 0.10,
                "taker_fee_bps": 5.0, "maker_fee_bps": 2.0,
            },
            "ETHUSD": {
                "product_id": 3136, "symbol": "ETHUSD", "description": "Ethereum Perpetual", "underlying": "ETH",
                "mark_price": 1445.0, "spot_price": 1446.0, "best_bid": 1444.8, "best_ask": 1445.2,
                "spread_bps": 2.77, "funding_rate_pct": 0.005, "funding_rate_8h_bps": 0.5,
                "change_24h_pct": 0.92, "turnover_usd": 22000000.0, "oi_value_usd": 8000000.0,
                "contract_value": 0.01, "tick_size": 0.05, "initial_margin_rate": 0.10,
                "taker_fee_bps": 5.0, "maker_fee_bps": 2.0,
            },
            "SOLUSD": {
                "product_id": 14823, "symbol": "SOLUSD", "description": "Solana Perpetual", "underlying": "SOL",
                "mark_price": 92.0, "spot_price": 92.05, "best_bid": 91.98, "best_ask": 92.02,
                "spread_bps": 4.35, "funding_rate_pct": 0.003, "funding_rate_8h_bps": 0.3,
                "change_24h_pct": -0.4, "turnover_usd": 9000000.0, "oi_value_usd": 3000000.0,
                "contract_value": 1.0, "tick_size": 0.0001, "initial_margin_rate": 0.10,
                "taker_fee_bps": 5.0, "maker_fee_bps": 2.0,
            },
        }

    async def fetch_candle_analytics(self, symbols=None, resolution="15m", lookback_hours=12) -> dict[str, Any]:
        return {
            "resolution": resolution,
            "lookback_hours": lookback_hours,
            "metrics": {
                "BTCUSD": {"realized_vol_pct": 42.0, "rsi_14": 64.0, "momentum_pct": 0.35, "recent_closes": [46500.0, 46700.0]},
                "ETHUSD": {"realized_vol_pct": 48.0, "rsi_14": 61.0, "momentum_pct": 0.28, "recent_closes": [1438.0, 1445.0]},
                "SOLUSD": {"realized_vol_pct": 55.0, "rsi_14": 54.0, "momentum_pct": 0.10, "recent_closes": [91.5, 92.0]},
            },
            "correlations": {"BTCUSD_ETHUSD": 0.86, "BTCUSD_SOLUSD": 0.84, "ETHUSD_SOLUSD": 0.81},
            "betas_to_btc": {"BTCUSD": 1.0, "ETHUSD": 0.97, "SOLUSD": 1.08},
        }

    async def fetch_orderbook_depth(self, symbol: str, side: str, contracts: int, contract_value: float, mark_price: float) -> dict[str, Any]:
        slip = 1.8 if contracts <= 200 else 12.5
        return {
            "symbol": symbol,
            "best_bid": round(mark_price * 0.9999, 2),
            "best_ask": round(mark_price * 1.0001, 2),
            "mid_price": mark_price,
            "spread_bps": 2.0,
            "vwap_fill_price": round(mark_price * (1.0 + slip / 10000.0), 2),
            "estimated_slippage_bps": slip,
            "levels_consumed": 2 if contracts <= 200 else 5,
            "unfilled_visible_contracts": 0,
            "top_bid_liquidity_usd": 850000.0,
            "top_ask_liquidity_usd": 820000.0,
            "bids_preview": [{"price": mark_price - 1.0, "size": 500}],
            "asks_preview": [{"price": mark_price + 1.0, "size": 500}],
        }

    async def dispatch_signed_order(self, signed_order: dict[str, Any]) -> dict[str, Any]:
        self.dispatched_bodies.append(signed_order["body_json"])
        return {
            "dispatched": True,
            "status_code": 200,
            "success": True,
            "response": {"success": True, "result": {"id": 999001, "state": "open"}},
        }


def test_delta_hmac_sha256_signature_spec() -> None:
    client = DeltaExchangeClient(
        DeltaCredentials(api_key="mykey", api_secret="mysecret", base_url="https://api.india.delta.exchange")
    )
    body = '{"product_id":27,"size":5,"side":"buy","order_type":"market_order","reduce_only":false}'
    headers, sig_data = client.sign_request("POST", "/v2/orders", "", body, timestamp_sec=1700000000)
    expected_preimage = f"POST1700000000/v2/orders{body}"
    expected_sig = hmac.new(b"mysecret", expected_preimage.encode(), hashlib.sha256).hexdigest()

    assert sig_data == expected_preimage
    assert headers["signature"] == expected_sig
    assert headers["api-key"] == "mykey"
    assert headers["timestamp"] == "1700000000"


def test_pre_trade_allow_resize_hedge_block_and_webhook(tmp_path: Path) -> None:
    fake = FakeDeltaClient()
    app = create_app(db_path=tmp_path / "nemesis.db", delta_client=fake, enable_background_sync=False)

    with TestClient(app) as client:
        sync_res = client.post("/api/sync")
        assert sync_res.status_code == 200
        snap = sync_res.json()
        assert snap["delta_auth_connected"] is True
        assert snap["delta_user_id"] == 15487175
        assert snap["empirical_correlations"]["BTCUSD_ETHUSD"] == 0.86

        # 1. Small RISK-REDUCING SELL order should ALLOW cleanly
        r_allow = client.post("/api/evaluate", json={
            "source": "Manual Order", "symbol": "BTCUSD", "side": "SELL",
            "requested_usd": 3000.0, "order_type": "market_order", "expected_edge_bps": 24.0,
        })
        assert r_allow.status_code == 200
        assert r_allow.json()["evaluation"]["action"] == "ALLOW"

        # 2. Large BUY order pushing combined cluster past $32k cap should RESIZE cleanly
        r_resize = client.post("/api/evaluate", json={
            "source": "Trend Bot", "symbol": "BTCUSD", "side": "BUY",
            "requested_usd": 12000.0, "order_type": "market_order", "expected_edge_bps": 25.0,
        })
        ev_resize = r_resize.json()["evaluation"]
        assert ev_resize["action"] == "RESIZE"
        assert 0 < ev_resize["approved_usd"] < ev_resize["requested_usd"]
        assert ev_resize["signed_primary_order"]["payload"]["product_id"] == 27

        # 3. High stressed volatility triggers HEDGE recommendation with signed hedge payload
        r_hedge = client.post("/api/evaluate", json={
            "source": "ETH Breakout", "symbol": "ETHUSD", "side": "BUY",
            "requested_usd": 2000.0, "order_type": "market_order",
            "expected_edge_bps": 30.0, "market_stress_multiplier": 2.0,
        })
        ev_hedge = r_hedge.json()["evaluation"]
        assert ev_hedge["action"] == "HEDGE"
        assert ev_hedge["recommended_hedge_order"] is not None
        assert ev_hedge["recommended_hedge_order"]["symbol"] in ("BTCUSD", "ETHUSD")

        # Execute live dispatch mock on the resized order
        r_exec = client.post(f"/api/execute/{ev_resize['evaluation_id']}", json={"mode": "LIVE_DELTA", "include_hedge": False})
        assert r_exec.status_code == 200
        assert r_exec.json()["evaluation"]["execution_status"] == "LIVE_DISPATCHED"
        assert len(fake.dispatched_bodies) == 1

        # 4. TradingView webhook endpoint
        r_hook = client.post("/api/webhook/signal", json={
            "strategy": "TV_SuperTrend", "symbol": "SOLUSD", "action": "BUY",
            "notional_usd": 2000.0, "expected_edge_bps": 24.0, "auto_execute_paper": True,
        })
        assert r_hook.status_code == 200
        assert r_hook.json()["evaluation"]["symbol"] == "SOLUSD"

        # 5. Switch to real $0 DELTA_WALLET -> BLOCKS order with clear explanation
        client.patch("/api/capital", json={"capital_mode": "DELTA_WALLET"})
        r_block = client.post("/api/evaluate", json={
            "source": "Judge Probe", "symbol": "BTCUSD", "side": "BUY", "requested_usd": 2000.0,
        })
        assert r_block.json()["evaluation"]["action"] == "BLOCK"
        assert "$0.00" in r_block.json()["evaluation"]["ai_reasoning"]

        # 6. Stress test endpoint produces distinct crash vs calm outcomes
        client.patch("/api/capital", json={"capital_mode": "ALLOCATED_BUDGET", "allocated_budget_usd": 25000.0})
        r_stress = client.post("/api/stress-test", json={"btc_drop_pct": 25.0, "steps": 20})
        assert r_stress.status_code == 200
        st = r_stress.json()["stress_test"]
        assert st["protected_ending_usd"] > st["unprotected_ending_usd"]
