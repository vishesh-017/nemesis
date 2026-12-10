from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    app = create_app(db_path=tmp_path / "test_conductor.db")
    return TestClient(app)


def test_initial_state_and_illusion_of_safety(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        res = client.get("/api/state")
        assert res.status_code == 200
        snap = res.json()

        assert snap["data_mode"] == "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA"
        assert len(snap["bots"]) == 4
        bot_names = {b["name"] for b in snap["bots"]}
        assert bot_names == {
            "BTC Trend Follower",
            "BTC Dip Buyer",
            "ETH Volatility Strategy",
            "BTC Carry Strategy",
        }
        assert len(snap["manual_positions"]) == 1
        assert snap["collision"]["unattributed_manual_gross_usd"] == 35000.0
        assert snap["collision"]["illusion_of_safety_detected"] is True
        assert snap["collision"]["max_individual_bot_utilization_pct"] < 80.0
        assert snap["collision"]["correlated_cap_utilization_pct"] >= 80.0


def test_bot_config_and_manual_position_collision_updates(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Update BTC Dip Buyer config
        r1 = client.patch(
            "/api/bots/btc_dip_buyer",
            json={
                "position_size_usd": 75000.0,
                "risk_limit_usd": 110000.0,
                "signal_frequency_sec": 6,
                "status": "PAUSED",
            },
        )
        assert r1.status_code == 200
        snap1 = r1.json()
        dip = next(b for b in snap1["bots"] if b["bot_id"] == "btc_dip_buyer")
        assert abs(dip["position_size_usd"] - 75000.0) < 5.0
        assert dip["risk_limit_usd"] == 110000.0
        assert dip["signal_frequency_sec"] == 6
        assert dip["status"] == "PAUSED"

        # Add unattributed manual position and verify collision updates
        r2 = client.post(
            "/api/manual-positions",
            json={
                "label": "Manual ETH Hedge",
                "asset": "ETH-PERP",
                "direction": "SHORT",
                "position_size_usd": 40000.0,
            },
        )
        assert r2.status_code == 200
        snap2 = r2.json()
        assert len(snap2["manual_positions"]) == 2
        assert snap2["collision"]["unattributed_manual_gross_usd"] >= 74900.0


def test_signal_arbitration_all_four_outcomes(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Pause simulation ticks for deterministic testing
        client.post("/api/sim/playback", json={"running": False})

        # 1. ALLOW: BTC Carry Strategy short is risk-reducing against net BTC long
        r_allow = client.post(
            "/api/signals/probe",
            json={
                "bot_id": "btc_carry_strategy",
                "direction": "SHORT",
                "requested_notional_usd": 12000.0,
                "price_offset_pct": 0.0,
                "signal_age_sec": 0.5,
                "ttl_sec": 20.0,
                "expected_edge_bps": 25.0,
            },
        )
        assert r_allow.status_code == 200
        dec_allow = r_allow.json()["decision"]
        assert dec_allow["outcome"] == "ALLOW"
        assert dec_allow["approved_notional_usd"] == 12000.0

        # 2. REDUCE: Request oversized BTC Trend Follower LONG exceeding correlated cap headroom
        r_reduce = client.post(
            "/api/signals/probe",
            json={
                "bot_id": "btc_trend_follower",
                "direction": "LONG",
                "requested_notional_usd": 55000.0,
                "price_offset_pct": 0.0,
                "signal_age_sec": 0.5,
                "ttl_sec": 20.0,
                "expected_edge_bps": 30.0,
            },
        )
        assert r_reduce.status_code == 200
        dec_reduce = r_reduce.json()["decision"]
        assert dec_reduce["outcome"] == "REDUCE"
        assert 1000.0 <= dec_reduce["approved_notional_usd"] < 55000.0

        # 3. DELAY: Moderate price deviation (1.8% > 1.25% threshold, < 2.5% hard block)
        r_delay = client.post(
            "/api/signals/probe",
            json={
                "bot_id": "btc_carry_strategy",
                "direction": "SHORT",
                "requested_notional_usd": 10000.0,
                "price_offset_pct": 1.8,
                "signal_age_sec": 0.5,
                "ttl_sec": 15.0,
                "expected_edge_bps": 30.0,
            },
        )
        assert r_delay.status_code == 200
        dec_delay = r_delay.json()["decision"]
        assert dec_delay["outcome"] == "DELAY"
        assert len(r_delay.json()["snapshot"]["delayed_queue"]) == 1

        # 4. BLOCK: Stale signal age (> 15s) and expired signal
        r_block_age = client.post(
            "/api/signals/probe",
            json={
                "bot_id": "btc_carry_strategy",
                "direction": "SHORT",
                "requested_notional_usd": 10000.0,
                "price_offset_pct": 0.0,
                "signal_age_sec": 25.0,
                "ttl_sec": 20.0,
                "expected_edge_bps": 30.0,
            },
        )
        assert r_block_age.status_code == 200
        assert r_block_age.json()["decision"]["outcome"] == "BLOCK"

        # 5. BLOCK: Engage Crash Brake -> risk-increasing long blocked
        client.patch("/api/policy", json={"crash_brake_active": True})
        r_block_cb = client.post(
            "/api/signals/probe",
            json={
                "bot_id": "eth_volatility_strategy",
                "direction": "LONG",
                "requested_notional_usd": 10000.0,
                "price_offset_pct": 0.0,
                "signal_age_sec": 0.5,
                "ttl_sec": 20.0,
                "expected_edge_bps": 30.0,
            },
        )
        assert r_block_cb.status_code == 200
        assert r_block_cb.json()["decision"]["outcome"] == "BLOCK"


def test_funding_clock_calculation_and_settlement(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        client.post("/api/sim/playback", json={"running": False})
        s0 = client.get("/api/state").json()
        cash_before = s0["account"]["cash_balance_usd"]
        expected_net_funding = s0["funding"]["net_projected_funding_usd"]
        # Net LONG portfolio with positive funding pays funding
        assert expected_net_funding < 0

        r_settle = client.post("/api/funding/settle")
        assert r_settle.status_code == 200
        s1 = r_settle.json()
        assert s1["funding"]["settlement_count"] == 1
        assert abs(s1["account"]["cash_balance_usd"] - (cash_before + expected_net_funding)) < 0.5


def test_black_swan_twin_fleet_protection(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        client.post("/api/sim/playback", json={"running": False})
        r = client.post(
            "/api/black-swan/run",
            json={
                "crash_depth_pct": 34.0,
                "volatility_pct": 210.0,
                "crash_speed_steps": 30,
                "funding_shock_bps": -80.0,
                "slippage_shock_bps": 85.0,
                "btc_eth_correlation": 0.94,
                "seed": 42,
                "stream": False,
            },
        )
        assert r.status_code == 200
        res = r.json()["result"]
        assert res["status"] == "COMPLETED"
        unp = res["unprotected_summary"]
        prot = res["protected_summary"]
        assert unp["starting_equity_usd"] == prot["starting_equity_usd"]
        assert prot["ending_equity_usd"] > unp["ending_equity_usd"]
        assert prot["max_drawdown_pct"] < unp["max_drawdown_pct"]
        assert prot["signals_blocked"] + prot["signals_reduced"] > 0
        assert res["capital_saved_usd"] > 0


def test_red_team_ga_and_human_guardrail_approval(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        client.post("/api/sim/playback", json={"running": False})
        r = client.post(
            "/api/red-team/run",
            json={
                "population_size": 16,
                "generations": 10,
                "mutation_rate": 0.25,
                "min_crash_speed_steps": 6,
                "seed": 77,
                "stream": False,
            },
        )
        assert r.status_code == 200
        payload = r.json()
        rt = payload["result"]
        snap = payload["snapshot"]
        assert rt["status"] == "COMPLETED"
        assert len(rt["generation_history"]) == 10
        assert rt["worst_case_scenario"] is not None
        gr_id = rt["proposed_guardrail_id"]
        assert gr_id is not None

        # Proposed guardrail MUST start as PENDING_APPROVAL (never auto-active)
        gr = next(g for g in snap["guardrails"] if g["guardrail_id"] == gr_id)
        assert gr["status"] == "PENDING_APPROVAL"

        # Human approves guardrail
        r_app = client.post(f"/api/guardrails/{gr_id}/review", json={"approve": True})
        assert r_app.status_code == 200
        snap_after = r_app.json()
        gr_after = next(g for g in snap_after["guardrails"] if g["guardrail_id"] == gr_id)
        assert gr_after["status"] == "ACTIVE"
        assert gr_after["reviewed_by"] == "HUMAN_OPERATOR"


def test_audit_log_filtering_and_reset(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        client.post("/api/sim/playback", json={"running": False})
        client.post("/api/bots/btc_trend_follower/signal")
        logs_res = client.get("/api/audit-logs?category=SIGNAL_RECEIVED")
        assert logs_res.status_code == 200
        assert len(logs_res.json()) >= 1

        # Reset simulation restores clean state
        r_reset = client.post("/api/sim/reset")
        assert r_reset.status_code == 200
        snap = r_reset.json()
        assert snap["tick_count"] == 0
        assert snap["funding"]["settlement_count"] == 0
        assert len(snap["guardrails"]) == 0
        assert snap["black_swan"]["status"] == "IDLE"
        assert snap["red_team"]["status"] == "IDLE"
        assert any(l["category"] == "SYSTEM_RESET" for l in snap["audit_logs"])


def test_websocket_stream_and_step_tick_resolution(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        with client.websocket_connect("/ws/stream") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "SNAPSHOT"
            assert msg["payload"]["data_mode"] == "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA"

            # Pause and advance a single step via REST
            client.post("/api/sim/playback", json={"running": False})
            step_res = client.post("/api/sim/step")
            assert step_res.status_code == 200
            assert step_res.json()["tick_count"] >= 1

