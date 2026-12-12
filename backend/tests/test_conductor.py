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
                "btc_crash_pct": 32.0,
                "eth_crash_pct": 38.0,
                "volatility_pct": 210.0,
                "crash_speed_steps": 30,
                "funding_shock_bps": -80.0,
                "slippage_shock_bps": 85.0,
                "calm_steps": 10,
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

        # Exact financial accounting identities:
        # Total Net P&L = Calm P&L + Crash P&L
        assert abs((unp["calm_pnl_usd"] + unp["crash_pnl_usd"]) - unp["net_pnl_usd"]) < 0.05
        assert abs((prot["calm_pnl_usd"] + prot["crash_pnl_usd"]) - prot["net_pnl_usd"]) < 0.05
        # Calm profit sacrificed (Port A - Port B in calm) & Crash losses avoided (Port B - Port A in crash)
        assert res["profit_sacrificed_calm_usd"] > 0.0
        assert res["losses_avoided_crash_usd"] > 0.0
        assert abs(
            (res["losses_avoided_crash_usd"] - res["profit_sacrificed_calm_usd"])
            - res["capital_saved_usd"]
        ) < 0.05
        # Fills include actual prices, fees, and slippage
        assert any(d["unprotected_fill_price"] is not None and d["unprotected_fee_usd"] > 0 for d in res["decision_comparisons"])


def test_black_swan_zero_crash_calm_market_not_hardcoded(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        client.post("/api/sim/playback", json={"running": False})
        r = client.post(
            "/api/black-swan/run",
            json={
                "btc_crash_pct": 0.0,
                "eth_crash_pct": 0.0,
                "volatility_pct": 52.0,
                "crash_speed_steps": 15,
                "funding_shock_bps": 1.5,
                "slippage_shock_bps": 0.0,
                "calm_steps": 12,
                "btc_eth_correlation": 0.82,
                "seed": 42,
                "stream": False,
            },
        )
        assert r.status_code == 200
        res = r.json()["result"]
        unp = res["unprotected_summary"]
        prot = res["protected_summary"]
        # With 0% crash in a calm uptrend, Portfolio A makes MORE money because CONDUCTOR caps stack risk!
        assert unp["net_pnl_usd"] > prot["net_pnl_usd"]
        assert res["profit_sacrificed_calm_usd"] > 0.0
        assert res["capital_saved_usd"] < 0.0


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
        assert len(rt["generations_detail"]) == 10
        # Monotonic non-decreasing best_score from real elitism (not fabricated)
        scores = [g["best_score"] for g in rt["generation_history"]]
        assert all(scores[i] <= scores[i + 1] for i in range(len(scores) - 1))

        worst = rt["worst_case_scenario"]
        assert worst is not None
        assert worst["fitness_breakdown"] is not None
        # Bounded parameter verification
        assert 10.0 <= worst["crash_depth_pct"] <= 52.0
        assert 6 <= worst["crash_speed_steps"] <= 48
        assert 75.0 <= worst["volatility_pct"] <= 300.0
        assert -120.0 <= worst["funding_rate_bps"] <= 120.0
        assert 8.0 <= worst["slippage_bps"] <= 180.0

        gr_id = rt["proposed_guardrail_id"]
        assert gr_id is not None

        # Proposed guardrail MUST start as PENDING_APPROVAL and carry crash + calm counterfactual report
        gr = next(g for g in snap["guardrails"] if g["guardrail_id"] == gr_id)
        assert gr["status"] == "PENDING_APPROVAL"
        imp = gr["impact_report"]
        assert imp is not None
        assert imp["drawdown_improvement_pct"] > 0.0
        assert imp["crash_capital_saved_usd"] > 0.0
        assert imp["calm_opportunity_cost_usd"] > 0.0
        assert abs(
            (imp["baseline_crash_drawdown_pct"] - imp["guarded_crash_drawdown_pct"])
            - imp["drawdown_improvement_pct"]
        ) < 0.05
        assert abs(
            (imp["baseline_calm_net_pnl_usd"] - imp["guarded_calm_net_pnl_usd"])
            - imp["calm_opportunity_cost_usd"]
        ) < 0.05

        # Human approves guardrail
        r_app = client.post(f"/api/guardrails/{gr_id}/review", json={"approve": True})
        assert r_app.status_code == 200
        snap_after = r_app.json()
        gr_after = next(g for g in snap_after["guardrails"] if g["guardrail_id"] == gr_id)
        assert gr_after["status"] == "ACTIVE"
        assert gr_after["reviewed_by"] == "HUMAN_OPERATOR"

        # Re-running Red Team GA with approved guardrail active yields genuinely lower worst-case score
        r2 = client.post(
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
        assert r2.status_code == 200
        rt2 = r2.json()["result"]
        assert rt2["worst_case_scenario"]["worst_case_score"] < worst["worst_case_score"]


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


def test_simulation_clock_rules_buy_sell_exit_hold_and_post_fill_updates(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Pause and verify simulation clock freezes & playback speed controls work
        p = client.post("/api/sim/playback", json={"running": False, "speed": 4.0})
        assert p.status_code == 200
        assert p.json()["sim_running"] is False
        assert p.json()["sim_speed"] == 4.0
        assert p.json()["sim_elapsed_sec"] == 0

        s_slow = client.post("/api/sim/playback", json={"speed": 0.25})
        assert s_slow.status_code == 200
        assert s_slow.json()["sim_speed"] == 0.25

        # Step +1 tick advances sim clock by exactly 1s
        st = client.post("/api/sim/step")
        assert st.status_code == 200
        assert st.json()["sim_elapsed_sec"] == 1

        # 1. HOLD via large threshold on BTC Trend Follower
        client.patch(
            "/api/bots/btc_trend_follower",
            json={"rules": {"entry_threshold_pct": 8.0, "take_profit_pct": 25.0}},
        )
        sig_hold = client.post("/api/bots/btc_trend_follower/signal").json()
        assert sig_hold["decision"]["signal"]["action"] == "HOLD"
        assert sig_hold["decision"]["approved_notional_usd"] == 0.0
        hold_bot = next(
            b for b in sig_hold["snapshot"]["bots"] if b["bot_id"] == "btc_trend_follower"
        )
        assert hold_bot["signals_hold"] >= 1

        # 2. SELL via BTC Carry Strategy (funding +1.5 bps >= 0.80 bps carry threshold)
        before_snap = client.get("/api/state").json()
        carry_before = next(
            b for b in before_snap["bots"] if b["bot_id"] == "btc_carry_strategy"
        )
        avail_margin_before = before_snap["account"]["available_margin_usd"]
        gross_before = before_snap["collision"]["total_gross_exposure_usd"]

        sig_sell = client.post("/api/bots/btc_carry_strategy/signal").json()
        assert sig_sell["decision"]["signal"]["action"] == "SELL"
        assert sig_sell["decision"]["outcome"] == "ALLOW"
        after_snap = sig_sell["snapshot"]
        carry_after = next(
            b for b in after_snap["bots"] if b["bot_id"] == "btc_carry_strategy"
        )
        assert carry_after["position_size_usd"] > carry_before["position_size_usd"]
        assert carry_after["entry_price"] != carry_before["entry_price"]
        assert after_snap["collision"]["total_gross_exposure_usd"] > gross_before
        assert after_snap["account"]["available_margin_usd"] < avail_margin_before

        # 3. EXIT via BTC Carry Strategy when simulated funding collapses into neutral band
        client.patch("/api/funding", json={"btc_funding_rate_8h_bps": 0.1})
        sig_exit = client.post("/api/bots/btc_carry_strategy/signal").json()
        assert sig_exit["decision"]["signal"]["action"] == "EXIT"
        assert sig_exit["decision"]["outcome"] == "ALLOW"
        exit_snap = sig_exit["snapshot"]
        carry_exit = next(
            b for b in exit_snap["bots"] if b["bot_id"] == "btc_carry_strategy"
        )
        assert carry_exit["position_size_usd"] == 0.0
        assert carry_exit["realized_pnl_usd"] != 0.0

        # 4. BUY via BTC Carry Strategy when funding flips deeply negative
        # Since Carry exited its SHORT hedge, portfolio correlated exposure is ~$229k / $240k cap,
        # so CONDUCTOR arbitrates the $15k LONG BUY down to available headroom (REDUCE).
        client.patch("/api/funding", json={"btc_funding_rate_8h_bps": -2.0})
        sig_buy = client.post("/api/bots/btc_carry_strategy/signal").json()
        assert sig_buy["decision"]["signal"]["action"] == "BUY"
        assert sig_buy["decision"]["outcome"] in ("ALLOW", "REDUCE")
        assert sig_buy["decision"]["approved_notional_usd"] > 0.0
        buy_snap = sig_buy["snapshot"]
        carry_buy = next(
            b for b in buy_snap["bots"] if b["bot_id"] == "btc_carry_strategy"
        )
        assert carry_buy["direction"] == "LONG"
        assert carry_buy["position_size_usd"] > 0.0

        # 5. Live event feed / audit logs record HOLD, BUY, SELL, EXIT, and fills with sim timestamps
        logs = client.get("/api/audit-logs?limit=50").json()
        categories = {l["category"] for l in logs}
        assert "ARBITRATION_HOLD" in categories
        assert "SIMULATED_FILL" in categories
        assert "SIM_PLAYBACK" in categories


def test_guided_demo_full_10_step_sequence_and_reset(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Step 1: Reset demo -> 4 individually safe bots, low shared cap utilization
        r1 = client.post("/api/demo/reset")
        assert r1.status_code == 200
        s1 = r1.json()
        assert s1["demo"]["active"] is True
        assert s1["demo"]["current_step"] == 1
        assert s1["collision"]["illusion_of_safety_detected"] is False
        assert s1["collision"]["max_individual_bot_utilization_pct"] < 40.0
        assert s1["collision"]["correlated_cap_utilization_pct"] < 45.0

        # Step 2: Inject signals & accumulate positions cleanly
        r2 = client.post("/api/demo/step/2", json={"execute": True, "stream": False})
        assert r2.status_code == 200
        s2 = r2.json()["snapshot"]
        assert s2["demo"]["current_step"] == 2
        assert s2["collision"]["total_gross_exposure_usd"] > s1["collision"]["total_gross_exposure_usd"] + 70000.0
        assert s2["collision"]["max_individual_bot_utilization_pct"] < 70.0

        # Step 3: Reveal combined BTC exposure collision
        r3 = client.post("/api/demo/step/3", json={"execute": True, "stream": False})
        assert r3.status_code == 200
        s3 = r3.json()["snapshot"]
        assert s3["demo"]["current_step"] == 3
        assert s3["collision"]["illusion_of_safety_detected"] is True
        assert s3["collision"]["correlated_cap_utilization_pct"] >= 98.0
        assert len(s3["collision"]["warnings"]) >= 1

        # Step 4: Funding countdown near snapshot + signal approaching snapshot
        r4 = client.post("/api/demo/step/4", json={"execute": True, "stream": False})
        assert r4.status_code == 200
        s4 = r4.json()["snapshot"]
        assert s4["demo"]["current_step"] == 4
        assert s4["funding"]["countdown_seconds"] <= 15
        probe_id = s4["demo"]["funding_probe_decision_id"]
        assert probe_id is not None
        probe_dec = next(d for d in s4["recent_decisions"] if d["decision_id"] == probe_id)
        rule_ids = {rc["rule_id"]: rc for rc in probe_dec["rule_checks"]}
        assert rule_ids["FUNDING_AND_EXECUTION_COST"]["status"] == "FAIL"

        # Step 5 & 6: Configure Black Swan -> Run twin fleets side-by-side
        r5 = client.post("/api/demo/step/5", json={"execute": True, "stream": False})
        assert r5.status_code == 200
        r6 = client.post("/api/demo/step/6", json={"execute": True, "stream": False})
        assert r6.status_code == 200
        s6 = r6.json()["snapshot"]
        bs1 = s6["black_swan"]
        assert bs1["status"] == "COMPLETED"
        assert bs1["protected_summary"]["ending_equity_usd"] > bs1["unprotected_summary"]["ending_equity_usd"]

        # Step 7 & 8: Red Team discovers worse scenario -> proposes PENDING_APPROVAL guardrail
        r7 = client.post("/api/demo/step/7", json={"execute": True, "stream": False})
        assert r7.status_code == 200
        s7 = r7.json()["snapshot"]
        assert s7["red_team"]["status"] == "COMPLETED"
        gr_id = s7["red_team"]["proposed_guardrail_id"]
        assert gr_id is not None

        r8 = client.post("/api/demo/step/8", json={"execute": True, "stream": False})
        assert r8.status_code == 200
        s8 = r8.json()["snapshot"]
        pending_gr = next(g for g in s8["guardrails"] if g["guardrail_id"] == gr_id)
        assert pending_gr["status"] == "PENDING_APPROVAL"

        # Step 9 blocked cleanly before human approval
        r9_blocked = client.post("/api/demo/step/9", json={"execute": True, "stream": False})
        assert r9_blocked.status_code == 400

        # Human approves guardrail
        r_app = client.post(f"/api/guardrails/{gr_id}/review", json={"approve": True})
        assert r_app.status_code == 200
        assert next(g for g in r_app.json()["guardrails"] if g["guardrail_id"] == gr_id)["status"] == "ACTIVE"

        # Step 9: Replay discovered worse scenario with approved guardrail -> 3-way comparison
        r9 = client.post("/api/demo/step/9", json={"execute": True, "stream": False})
        assert r9.status_code == 200
        s9 = r9.json()["snapshot"]
        bs_replay = s9["black_swan"]
        assert bs_replay["status"] == "COMPLETED"
        assert bs_replay["baseline_protected_summary"] is not None
        assert len(bs_replay["active_guardrail_titles"]) >= 1
        assert bs_replay["protected_summary"]["ending_equity_usd"] >= bs_replay["baseline_protected_summary"]["ending_equity_usd"]

        # Step 10: Final summary & persistent SQLite audit log
        r10 = client.post("/api/demo/step/10", json={"execute": True, "stream": False})
        assert r10.status_code == 200
        s10 = r10.json()["snapshot"]
        assert s10["demo"]["current_step"] == 10
        cats = {entry["category"] for entry in s10["audit_logs"]}
        assert {"SYSTEM_RESET", "ARBITRATION_ALLOW", "RISK_WARNING", "BLACK_SWAN_COMPLETED", "RED_TEAM_RUN", "GUARDRAIL_PROPOSED", "GUARDRAIL_APPROVED"} <= cats

        # Reset Demo restores clean Step 1 baseline conditions
        r_rst = client.post("/api/demo/reset")
        assert r_rst.status_code == 200
        s_rst = r_rst.json()
        assert s_rst["demo"]["current_step"] == 1
        assert s_rst["tick_count"] == 0
        assert s_rst["guardrails"] == []
        assert s_rst["black_swan"]["status"] == "IDLE"
        assert s_rst["red_team"]["status"] == "IDLE"
        assert s_rst["collision"]["illusion_of_safety_detected"] is False


def test_live_delta_feed_mode_switch_and_simulation_fallback(tmp_path: Path, monkeypatch) -> None:
    async def fake_delta_quotes(timeout_sec: float = 5.0):
        return {
            "BTC-PERP": {
                "exchange_symbol": "BTCUSD",
                "mark_price": 47650.0,
                "index_price": 47665.0,
                "bid_price": 47649.5,
                "ask_price": 47650.5,
                "spread_bps": 0.5,
                "funding_rate_8h_bps": -0.83,
                "change_pct": 1.72,
                "fetched_at": 1767225600.0,
            },
            "ETH-PERP": {
                "exchange_symbol": "ETHUSD",
                "mark_price": 1462.0,
                "index_price": 1462.5,
                "bid_price": 1461.95,
                "ask_price": 1462.05,
                "spread_bps": 0.68,
                "funding_rate_8h_bps": 2.04,
                "change_pct": 0.13,
                "fetched_at": 1767225600.0,
            },
        }

    monkeypatch.setattr("app.main.fetch_delta_quotes", fake_delta_quotes)

    with _make_client(tmp_path) as client:
        client.post("/api/sim/playback", json={"running": False})
        s0 = client.get("/api/state").json()
        assert s0["market_data_mode"] == "SIMULATED"
        assert s0["data_mode"] == "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA"
        eq0 = s0["account"]["equity_usd"]

        # Switch to LIVE_DELTA read-only public feed
        r_live = client.post("/api/market-data/mode", json={"mode": "LIVE_DELTA"})
        assert r_live.status_code == 200
        s_live = r_live.json()
        assert s_live["market_data_mode"] == "LIVE_DELTA"
        assert s_live["feed_status"] == "LIVE_DELTA_CONNECTED"
        assert "LIVE DELTA EXCHANGE FEED" in s_live["data_mode"]
        btc_live = next(a for a in s_live["assets"] if a["symbol"] == "BTC-PERP")
        assert btc_live["mark_price"] == 47650.0
        assert btc_live["funding_rate_8h_bps"] == -0.83
        # Re-anchoring preserves portfolio equity continuity without fabricated jump PnL
        assert abs(s_live["account"]["equity_usd"] - eq0) < 5.0

        # Step tick in LIVE_DELTA preserves live exchange mark price (does not overwrite with random walk)
        s_step = client.post("/api/sim/step").json()
        btc_after_step = next(a for a in s_step["assets"] if a["symbol"] == "BTC-PERP")
        assert btc_after_step["mark_price"] == 47650.0

        # Switch back cleanly to SIMULATED mode
        r_sim = client.post("/api/market-data/mode", json={"mode": "SIMULATED"})
        assert r_sim.status_code == 200
        s_sim = r_sim.json()
        assert s_sim["market_data_mode"] == "SIMULATED"
        assert s_sim["data_mode"] == "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA"
        btc_sim = next(a for a in s_sim["assets"] if a["symbol"] == "BTC-PERP")
        assert btc_sim["mark_price"] == 94500.0



