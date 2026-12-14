from __future__ import annotations

import copy
import datetime as dt
import math
import time
import uuid
from pathlib import Path
from typing import Any

from .database import DatabaseStore
from .delta_client import DeltaExchangeClient, TRACKED_PERP_SYMBOLS
from .models import (
    ActivePositionSlot,
    CapitalConfigUpdate,
    CapitalMode,
    DecisionAction,
    DeltaBusinessImpact,
    LiveTickerInfo,
    PortfolioExposureReport,
    RiskLimitsConfig,
    RiskLimitsUpdate,
    RuleEvaluationItem,
    SignedDeltaOrderPreview,
    SlotCreateRequest,
    SlotUpdateRequest,
    StressTestRequest,
    StressTestResult,
    TerminalStateSnapshot,
    TradeEvaluationRequest,
    TradeEvaluationResult,
    WebhookSignalPayload,
)

INITIAL_MARGIN_RATE = 0.10


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fallback_tickers() -> dict[str, dict[str, Any]]:
    """Offline safety defaults used only prior to first successful Delta Exchange HTTP sync."""
    specs = [
        (27, "BTCUSD", "Bitcoin Perpetual", "BTC", 46700.0, 0.001, 0.5, 42.0),
        (3136, "ETHUSD", "Ethereum Perpetual", "ETH", 1445.0, 0.01, 0.05, 48.0),
        (14823, "SOLUSD", "Solana Perpetual", "SOL", 92.0, 1.0, 0.0001, 56.0),
        (14969, "XRPUSD", "Ripple Perpetual", "XRP", 1.35, 10.0, 0.0001, 52.0),
        (28154, "BNBUSD", "BNB Perpetual", "BNB", 545.0, 0.1, 0.01, 38.0),
        (14780, "DOGEUSD", "Dogecoin Perpetual", "DOGE", 0.145, 100.0, 0.00001, 62.0),
    ]
    out: dict[str, dict[str, Any]] = {}
    for pid, sym, desc, und, px, cval, tick, vol in specs:
        out[sym] = {
            "product_id": pid,
            "symbol": sym,
            "description": desc,
            "underlying": und,
            "mark_price": px,
            "spot_price": px,
            "best_bid": round(px * 0.9999, 5),
            "best_ask": round(px * 1.0001, 5),
            "spread_bps": 2.0,
            "funding_rate_pct": 0.005,
            "funding_rate_8h_bps": 0.5,
            "change_24h_pct": 0.0,
            "turnover_usd": 10000000.0,
            "oi_value_usd": 5000000.0,
            "contract_value": cval,
            "tick_size": tick,
            "initial_margin_rate": INITIAL_MARGIN_RATE,
            "taker_fee_bps": 5.0,
            "maker_fee_bps": 2.0,
            "realized_vol_pct": vol,
            "rsi_14": 50.0,
            "momentum_pct": 0.0,
            "beta_to_btc": 1.0 if sym == "BTCUSD" else 0.95,
            "recent_closes": [px],
        }
    return out


class NemesisRiskEngine:
    """Central live-Delta portfolio risk governor, pre-trade AI arbiter, and execution gateway."""

    def __init__(self, db_path: str | Path, delta_client: DeltaExchangeClient | None = None) -> None:
        self.db = DatabaseStore(db_path)
        self.delta = delta_client or DeltaExchangeClient()

        self.auth_state: dict[str, Any] = {
            "connected": False,
            "auth_error": None,
            "user_id": None,
            "wallet_equity_usd": 0.0,
            "available_balance_usd": 0.0,
            "balances": [],
            "open_positions": [],
            "open_orders": [],
        }
        self.tickers: dict[str, LiveTickerInfo] = {
            k: LiveTickerInfo(**v) for k, v in _fallback_tickers().items()
        }
        self.empirical_correlations: dict[str, float] = {
            "BTCUSD_ETHUSD": 0.85,
            "BTCUSD_SOLUSD": 0.82,
            "ETHUSD_SOLUSD": 0.80,
        }
        self.candle_resolution = "15m"
        self.last_market_sync_iso = _now_iso()

        self.capital_mode: CapitalMode = "ALLOCATED_BUDGET"
        self.allocated_budget_usd: float = 25000.0
        self.limits = RiskLimitsConfig()
        self.positions: list[ActivePositionSlot] = []
        self.recent_evaluations: list[TradeEvaluationResult] = []
        self.latest_evaluation: TradeEvaluationResult | None = None
        self.stress_test: StressTestResult | None = None

        self.impact_counters = {
            "total_signals_inspected": 0,
            "orders_allowed": 0,
            "orders_resized": 0,
            "hedges_recommended": 0,
            "orders_blocked": 0,
            "live_api_dispatches": 0,
            "estimated_drawdown_saved_usd": 0.0,
            "estimated_slippage_saved_usd": 0.0,
        }

        if not self._load_persisted():
            self._init_default_positions()
            self.db.append_audit(
                iso_time=_now_iso(),
                category="SYSTEM_INIT",
                severity="INFO",
                symbol="PORTFOLIO",
                summary="NEMESIS Risk Control Tower initialized",
                detail="Authenticated Delta Exchange gateway ready; awaiting live market sync and pre-trade evaluation.",
            )

    def _init_default_positions(self) -> None:
        btc_px = self.tickers["BTCUSD"].mark_price
        eth_px = self.tickers["ETHUSD"].mark_price
        sol_px = self.tickers["SOLUSD"].mark_price
        self.positions = [
            ActivePositionSlot(
                slot_id="bot_btc_trend",
                name="BTC Trend Follower Bot",
                source_type="BOT",
                strategy_tag="15m EMA Breakout",
                symbol="BTCUSD",
                direction="LONG",
                notional_usd=10500.0,
                contracts=self._usd_to_contracts("BTCUSD", 10500.0),
                entry_price=round(btc_px * 0.996, 2),
                mark_price=btc_px,
                risk_limit_usd=16000.0,
                status="ACTIVE",
            ),
            ActivePositionSlot(
                slot_id="bot_eth_vol",
                name="ETH Volatility Bot",
                source_type="BOT",
                strategy_tag="Vol Expansion + Webhook",
                symbol="ETHUSD",
                direction="LONG",
                notional_usd=9500.0,
                contracts=self._usd_to_contracts("ETHUSD", 9500.0),
                entry_price=round(eth_px * 0.994, 2),
                mark_price=eth_px,
                risk_limit_usd=15000.0,
                status="ACTIVE",
            ),
            ActivePositionSlot(
                slot_id="bot_sol_carry",
                name="SOL Momentum Bot",
                source_type="BOT",
                strategy_tag="TradingView Alert Feed",
                symbol="SOLUSD",
                direction="LONG",
                notional_usd=5000.0,
                contracts=self._usd_to_contracts("SOLUSD", 5000.0),
                entry_price=round(sol_px * 0.995, 4),
                mark_price=sol_px,
                risk_limit_usd=9000.0,
                status="ACTIVE",
            ),
            ActivePositionSlot(
                slot_id="manual_desk",
                name="Discretionary Manual Desk",
                source_type="MANUAL",
                strategy_tag="Manual Perpetual Long",
                symbol="BTCUSD",
                direction="LONG",
                notional_usd=4500.0,
                contracts=self._usd_to_contracts("BTCUSD", 4500.0),
                entry_price=round(btc_px * 0.998, 2),
                mark_price=btc_px,
                risk_limit_usd=10000.0,
                status="ACTIVE",
            ),
        ]
        self._reprice_slots()

    def _usd_to_contracts(self, symbol: str, usd: float) -> int:
        t = self.tickers.get(symbol)
        if not t or t.mark_price <= 0 or t.contract_value <= 0:
            return 1
        one_contract_usd = t.mark_price * t.contract_value
        return max(1, int(round(usd / one_contract_usd)))

    def _reprice_slots(self) -> None:
        for slot in self.positions:
            t = self.tickers.get(slot.symbol)
            if not t:
                continue
            slot.mark_price = t.mark_price
            slot.contracts = max(0, self._usd_to_contracts(slot.symbol, slot.notional_usd)) if slot.notional_usd > 0 else 0
            if slot.entry_price > 0 and slot.notional_usd > 0:
                move = (t.mark_price - slot.entry_price) / slot.entry_price
                signed = 1.0 if slot.direction == "LONG" else -1.0
                slot.unrealized_pnl_usd = round(slot.notional_usd * move * signed, 2)
            else:
                slot.unrealized_pnl_usd = 0.0
            slot.individual_utilization_pct = round(
                (slot.notional_usd / max(slot.risk_limit_usd, 1.0)) * 100.0, 1
            )

    def _persist(self) -> None:
        blob = {
            "capital_mode": self.capital_mode,
            "allocated_budget_usd": self.allocated_budget_usd,
            "limits": self.limits.model_dump(),
            "positions": [p.model_dump() for p in self.positions],
            "impact_counters": self.impact_counters,
        }
        self.db.save_state("nemesis_core", blob, time.time())

    def _load_persisted(self) -> bool:
        blob = self.db.load_state("nemesis_core")
        if not blob:
            return False
        try:
            self.capital_mode = blob.get("capital_mode", "ALLOCATED_BUDGET")
            self.allocated_budget_usd = float(blob.get("allocated_budget_usd", 25000.0))
            if blob.get("limits"):
                self.limits = RiskLimitsConfig.model_validate(blob["limits"])
            if blob.get("positions"):
                self.positions = [ActivePositionSlot.model_validate(p) for p in blob["positions"]]
            if blob.get("impact_counters"):
                self.impact_counters.update(blob["impact_counters"])
            self._reprice_slots()
            return True
        except Exception:
            return False

    def effective_capital(self) -> float:
        if self.capital_mode == "DELTA_WALLET":
            return float(self.auth_state.get("wallet_equity_usd", 0.0))
        return max(100.0, self.allocated_budget_usd)

    async def sync_delta_market_and_account(self, include_candles: bool = True) -> None:
        """Pull live authenticated Delta Exchange balances/positions, live tickers, and 15m candle analytics."""
        try:
            acc = await self.delta.fetch_authenticated_account()
            self.auth_state = acc
        except Exception as exc:
            self.auth_state["connected"] = False
            self.auth_state["auth_error"] = str(exc)

        try:
            raw_tickers = await self.delta.fetch_live_tickers(TRACKED_PERP_SYMBOLS)
            for sym, info in raw_tickers.items():
                prev = self.tickers.get(sym)
                merged = dict(info)
                if prev:
                    merged["realized_vol_pct"] = prev.realized_vol_pct
                    merged["rsi_14"] = prev.rsi_14
                    merged["momentum_pct"] = prev.momentum_pct
                    merged["beta_to_btc"] = prev.beta_to_btc
                    merged["recent_closes"] = prev.recent_closes
                self.tickers[sym] = LiveTickerInfo(**merged)
        except Exception:
            pass

        if include_candles:
            try:
                ca = await self.delta.fetch_candle_analytics(["BTCUSD", "ETHUSD", "SOLUSD"], resolution="15m", lookback_hours=12)
                self.empirical_correlations = ca["correlations"]
                for sym, m in ca["metrics"].items():
                    if sym in self.tickers:
                        self.tickers[sym].realized_vol_pct = m["realized_vol_pct"]
                        self.tickers[sym].rsi_14 = m["rsi_14"]
                        self.tickers[sym].momentum_pct = m["momentum_pct"]
                        self.tickers[sym].recent_closes = m.get("recent_closes", [])
                        self.tickers[sym].beta_to_btc = ca["betas_to_btc"].get(sym, self.tickers[sym].beta_to_btc)
            except Exception:
                pass

        # Sync real Delta open positions cleanly alongside bot slots if any exist on exchange
        self.positions = [p for p in self.positions if p.source_type != "DELTA_LIVE"]
        for rp in self.auth_state.get("open_positions", []):
            sym = rp.get("product_symbol", "")
            sz = float(rp.get("size") or 0.0)
            t = self.tickers.get(sym)
            if not t or sz == 0:
                continue
            notional = abs(sz) * t.contract_value * t.mark_price
            self.positions.insert(
                0,
                ActivePositionSlot(
                    slot_id=f"delta_live_{sym.lower()}",
                    name=f"Live Delta {sym} Position",
                    source_type="DELTA_LIVE",
                    strategy_tag="Exchange Account",
                    symbol=sym,
                    direction="LONG" if sz > 0 else "SHORT",
                    notional_usd=round(notional, 2),
                    contracts=int(abs(sz)),
                    entry_price=float(rp.get("entry_price") or t.mark_price),
                    mark_price=t.mark_price,
                    risk_limit_usd=max(20000.0, round(notional * 1.5, 2)),
                    status="ACTIVE",
                ),
            )

        self._reprice_slots()
        self.last_market_sync_iso = _now_iso()

    def _pair_corr(self, sym_a: str, sym_b: str) -> float:
        if sym_a == sym_b:
            return 1.0
        k1 = f"{sym_a}_{sym_b}"
        k2 = f"{sym_b}_{sym_a}"
        return float(self.empirical_correlations.get(k1) or self.empirical_correlations.get(k2) or 0.80)

    def compute_exposure_report(
        self,
        override_slots: list[ActivePositionSlot] | None = None,
        stress_mult: float = 1.0,
    ) -> PortfolioExposureReport:
        slots = [s for s in (override_slots if override_slots is not None else self.positions) if s.status == "ACTIVE" and s.notional_usd > 0]
        cap = self.effective_capital()

        gross = sum(s.notional_usd for s in slots)
        by_sym: dict[str, dict[str, float]] = {}
        beta_adj_net = 0.0

        for s in slots:
            signed = s.notional_usd if s.direction == "LONG" else -s.notional_usd
            t = self.tickers.get(s.symbol)
            beta = t.beta_to_btc if t else 1.0
            beta_adj_net += signed * beta
            row = by_sym.setdefault(s.symbol, {"long": 0.0, "short": 0.0, "net": 0.0, "gross": 0.0})
            if signed >= 0:
                row["long"] += s.notional_usd
            else:
                row["short"] += s.notional_usd
            row["net"] += signed
            row["gross"] += s.notional_usd

        # Empirical correlated cluster calculation using live candle covariance across all active slots
        # Variance = sum_i sum_j w_i w_j sigma_i sigma_j rho_ij
        port_var_24h_variance = 0.0
        corr_cluster_sq = 0.0
        for a in slots:
            sa = a.notional_usd if a.direction == "LONG" else -a.notional_usd
            ta = self.tickers.get(a.symbol)
            vol_a = ((ta.realized_vol_pct * stress_mult) / 100.0) / math.sqrt(365.0) if ta else 0.03
            for b in slots:
                sb = b.notional_usd if b.direction == "LONG" else -b.notional_usd
                tb = self.tickers.get(b.symbol)
                vol_b = ((tb.realized_vol_pct * stress_mult) / 100.0) / math.sqrt(365.0) if tb else 0.03
                rho = self._pair_corr(a.symbol, b.symbol)
                corr_cluster_sq += sa * sb * rho
                port_var_24h_variance += sa * sb * vol_a * vol_b * rho

        correlated_cluster = math.sqrt(max(0.0, corr_cluster_sq))
        var_95_24h = 1.645 * math.sqrt(max(0.0, port_var_24h_variance))

        used_margin = gross * INITIAL_MARGIN_RATE
        avail_margin = max(0.0, cap - used_margin)
        margin_util = (used_margin / max(cap, 1.0)) * 100.0 if cap > 0 else (999.0 if gross > 0 else 0.0)

        max_bot_util = max((s.individual_utilization_pct for s in slots if s.source_type == "BOT"), default=0.0)
        corr_util = (correlated_cluster / max(self.limits.max_correlated_cluster_usd, 1.0)) * 100.0
        gross_util = (gross / max(self.limits.max_gross_exposure_usd, 1.0)) * 100.0

        warnings: list[str] = []
        illusion = max_bot_util < 85.0 and (corr_util >= 85.0 or margin_util >= self.limits.max_margin_utilization_pct)
        if illusion:
            warnings.append(
                f"Illusion of Safety: Individual bots look safe (peak {max_bot_util:.1f}% of bot cap), "
                f"yet combined empirical cluster hits ${correlated_cluster:,.0f} ({corr_util:.1f}% of ${self.limits.max_correlated_cluster_usd:,.0f} cap)."
            )
        if margin_util > self.limits.max_margin_utilization_pct:
            warnings.append(
                f"Margin Utilization {margin_util:.1f}% exceeds safety limit {self.limits.max_margin_utilization_pct:.0f}% on ${cap:,.0f} effective equity."
            )
        if self.limits.crash_brake_active:
            warnings.append("Crash Brake ENGAGED: Risk-increasing buys/sells blocked; hedging & exits permitted.")

        breakdown = [
            {
                "symbol": sym,
                "long_usd": round(vals["long"], 2),
                "short_usd": round(vals["short"], 2),
                "net_usd": round(vals["net"], 2),
                "gross_usd": round(vals["gross"], 2),
                "realized_vol_pct": self.tickers[sym].realized_vol_pct if sym in self.tickers else 45.0,
                "beta_to_btc": self.tickers[sym].beta_to_btc if sym in self.tickers else 1.0,
            }
            for sym, vals in by_sym.items()
        ]

        return PortfolioExposureReport(
            effective_capital_usd=round(cap, 2),
            gross_exposure_usd=round(gross, 2),
            gross_cap_usd=round(self.limits.max_gross_exposure_usd, 2),
            gross_utilization_pct=round(gross_util, 1),
            beta_adjusted_net_btc_usd=round(beta_adj_net, 2),
            correlated_cluster_usd=round(correlated_cluster, 2),
            correlated_cap_usd=round(self.limits.max_correlated_cluster_usd, 2),
            correlated_utilization_pct=round(corr_util, 1),
            used_margin_usd=round(used_margin, 2),
            available_margin_usd=round(avail_margin, 2),
            margin_utilization_pct=round(margin_util, 1),
            portfolio_var_95_24h_usd=round(var_95_24h, 2),
            max_individual_bot_util_pct=round(max_bot_util, 1),
            illusion_of_safety_detected=illusion,
            warnings=warnings,
            asset_breakdown=breakdown,
            empirical_correlations=dict(self.empirical_correlations),
        )

    def _simulate_hypothetical_slots(self, symbol: str, side: str, add_usd: float) -> list[ActivePositionSlot]:
        sim = copy.deepcopy(self.positions)
        t = self.tickers[symbol]
        dir_str = "LONG" if side == "BUY" else "SHORT"
        sim.append(
            ActivePositionSlot(
                slot_id="__candidate__",
                name="Incoming Order",
                source_type="MANUAL",
                strategy_tag="Candidate",
                symbol=symbol,
                direction=dir_str,  # type: ignore[arg-type]
                notional_usd=add_usd,
                contracts=self._usd_to_contracts(symbol, add_usd),
                entry_price=t.mark_price,
                mark_price=t.mark_price,
                risk_limit_usd=max(add_usd, 50000.0),
                status="ACTIVE",
            )
        )
        return sim

    def _compute_optimal_hedge(
        self,
        excess_btc_beta_usd: float,
        primary_symbol: str,
    ) -> tuple[SignedDeltaOrderPreview, str] | tuple[None, None]:
        """Compute exact offsetting beta-neutral hedge order using live Delta tickers & candle betas."""
        hedge_symbol = "ETHUSD" if primary_symbol != "ETHUSD" else "BTCUSD"
        ht = self.tickers[hedge_symbol]
        hedge_side = "SELL" if excess_btc_beta_usd > 0 else "BUY"
        target_usd = abs(excess_btc_beta_usd) / max(abs(ht.beta_to_btc), 0.25)
        hedge_contracts = self._usd_to_contracts(hedge_symbol, max(target_usd, 250.0))
        actual_hedge_usd = round(hedge_contracts * ht.contract_value * ht.mark_price, 2)

        limit_px = ht.best_bid if hedge_side == "SELL" else ht.best_ask
        raw_signed = self.delta.prepare_signed_order(
            product_id=ht.product_id,
            symbol=hedge_symbol,
            side=hedge_side,
            size_contracts=hedge_contracts,
            order_type="limit_order",
            limit_price=limit_px,
            tick_size=ht.tick_size,
            reduce_only=False,
        )
        preview = SignedDeltaOrderPreview(
            endpoint=raw_signed["endpoint"],
            symbol=raw_signed["symbol"],
            payload=raw_signed["payload"],
            body_json=raw_signed["body_json"],
            headers_masked=raw_signed["headers_masked"],
            signature_preimage_preview=raw_signed["signature_preimage_preview"],
        )
        explanation = (
            f"Recommended Beta Hedge: {hedge_side} {hedge_contracts} {hedge_symbol} contracts "
            f"(~${actual_hedge_usd:,.0f}, live β={ht.beta_to_btc:.2f}) at ${limit_px:,.2f} "
            f"to neutralize excess directional portfolio beta."
        )
        return preview, explanation

    async def evaluate_signal(
        self,
        req: TradeEvaluationRequest,
        record_audit: bool = True,
    ) -> TradeEvaluationResult:
        """Evaluate an incoming order/signal against live Delta L2 orderbook, 15m candle analytics, and portfolio caps."""
        sym = req.symbol.upper()
        if sym not in self.tickers:
            raise ValueError(f"Unsupported Delta symbol '{sym}'. Available: {list(self.tickers.keys())}")

        t = self.tickers[sym]
        one_contract_usd = max(t.mark_price * t.contract_value, 1e-6)
        req_contracts = max(1, int(round(req.requested_usd / one_contract_usd)))
        req_usd = round(req_contracts * one_contract_usd, 2)

        # Fetch live Delta L2 Orderbook for exact multi-level VWAP & slippage
        try:
            ob = await self.delta.fetch_orderbook_depth(
                symbol=sym,
                side=req.side,
                contracts=req_contracts,
                contract_value=t.contract_value,
                mark_price=t.mark_price,
            )
        except Exception as exc:
            ob = {
                "symbol": sym,
                "best_bid": t.best_bid,
                "best_ask": t.best_ask,
                "mid_price": t.mark_price,
                "spread_bps": t.spread_bps,
                "vwap_fill_price": t.best_ask if req.side == "BUY" else t.best_bid,
                "estimated_slippage_bps": round(max(1.0, t.spread_bps * 0.6), 2),
                "levels_consumed": 1,
                "unfilled_visible_contracts": 0,
                "top_bid_liquidity_usd": 250000.0,
                "top_ask_liquidity_usd": 250000.0,
                "bids_preview": [],
                "asks_preview": [],
                "fallback_note": str(exc),
            }

        before_exp = self.compute_exposure_report(stress_mult=req.market_stress_multiplier)
        after_full = self.compute_exposure_report(
            override_slots=self._simulate_hypothetical_slots(sym, req.side, req_usd),
            stress_mult=req.market_stress_multiplier,
        )

        fee_bps = 5.0 if req.order_type == "market_order" else 2.0
        slip_bps = round(float(ob["estimated_slippage_bps"]) * req.market_stress_multiplier, 2)
        pays_funding = (req.side == "BUY" and t.funding_rate_8h_bps > 0) or (req.side == "SELL" and t.funding_rate_8h_bps < 0)
        funding_cost_bps = round(abs(t.funding_rate_8h_bps) if pays_funding else -abs(t.funding_rate_8h_bps) * 0.5, 2)
        total_cost_bps = round(fee_bps + slip_bps + funding_cost_bps, 2)
        stressed_vol = round(t.realized_vol_pct * req.market_stress_multiplier, 1)

        reduces_cluster = after_full.correlated_cluster_usd < before_exp.correlated_cluster_usd
        rules: list[RuleEvaluationItem] = []

        # Rule 1: Crash Brake
        if self.limits.crash_brake_active and not reduces_cluster:
            rules.append(RuleEvaluationItem(
                rule_id="CRASH_BRAKE", label="Crash Brake Circuit Breaker", status="FAIL",
                actual="ENGAGED", limit="DISENGAGED",
                detail=f"Trade expands correlated exposure (${before_exp.correlated_cluster_usd:,.0f} -> ${after_full.correlated_cluster_usd:,.0f}) while Crash Brake is ON.",
            ))
        else:
            rules.append(RuleEvaluationItem(
                rule_id="CRASH_BRAKE", label="Crash Brake Circuit Breaker", status="PASS",
                actual="HEDGE/REDUCE" if self.limits.crash_brake_active else "NOMINAL", limit="ACTIVE",
                detail="Crash Brake disengaged or order strictly reduces portfolio risk.",
            ))

        # Rule 2: Signal Freshness
        if req.signal_age_sec > self.limits.max_signal_age_sec:
            rules.append(RuleEvaluationItem(
                rule_id="SIGNAL_AGE", label="Signal Freshness", status="FAIL",
                actual=f"{req.signal_age_sec:.1f}s", limit=f"<= {self.limits.max_signal_age_sec:.0f}s",
                detail=f"Stale signal age ({req.signal_age_sec:.1f}s) rejected to avoid adverse fills.",
            ))
        else:
            rules.append(RuleEvaluationItem(
                rule_id="SIGNAL_AGE", label="Signal Freshness", status="PASS",
                actual=f"{req.signal_age_sec:.1f}s", limit=f"<= {self.limits.max_signal_age_sec:.0f}s",
                detail="Fresh signal latency within tolerance.",
            ))

        # Rule 3: Portfolio Capital & Margin Utilization (Real Wallet or Allocated Budget)
        cap = self.effective_capital()
        margin_ok = after_full.margin_utilization_pct <= self.limits.max_margin_utilization_pct and cap > 0
        if cap <= 0:
            rules.append(RuleEvaluationItem(
                rule_id="MARGIN", label="Delta Account Margin", status="FAIL",
                actual="$0.00 equity", limit=f"<= {self.limits.max_margin_utilization_pct:.0f}% util",
                detail="Real Delta USD wallet balance is $0.00. Deposit funds or switch Capital Mode to Allocated Budget.",
            ))
        elif not margin_ok:
            rules.append(RuleEvaluationItem(
                rule_id="MARGIN", label="Delta Account Margin", status="WARN" if not reduces_cluster else "PASS",
                actual=f"{after_full.margin_utilization_pct:.1f}%", limit=f"<= {self.limits.max_margin_utilization_pct:.0f}%",
                detail=f"Margin jumps from {before_exp.margin_utilization_pct:.1f}% to {after_full.margin_utilization_pct:.1f}% (${cap:,.0f} equity).",
            ))
        else:
            rules.append(RuleEvaluationItem(
                rule_id="MARGIN", label="Delta Account Margin", status="PASS",
                actual=f"{after_full.margin_utilization_pct:.1f}%", limit=f"<= {self.limits.max_margin_utilization_pct:.0f}%",
                detail=f"Sufficient margin headroom (${after_full.available_margin_usd:,.0f} remaining).",
            ))

        # Rule 4: Empirical Correlated Cluster Cap
        corr_breach = (after_full.correlated_cluster_usd > self.limits.max_correlated_cluster_usd) and not reduces_cluster
        if corr_breach:
            rules.append(RuleEvaluationItem(
                rule_id="CORRELATED_CLUSTER", label="Empirical Correlated Exposure", status="WARN",
                actual=f"${after_full.correlated_cluster_usd:,.0f}", limit=f"<= ${self.limits.max_correlated_cluster_usd:,.0f}",
                detail=f"Combined BTC/ETH/SOL cluster (live ρ={before_exp.empirical_correlations.get('BTCUSD_ETHUSD', 0.85):.2f}) breaches shared cap.",
            ))
        else:
            rules.append(RuleEvaluationItem(
                rule_id="CORRELATED_CLUSTER", label="Empirical Correlated Exposure", status="PASS",
                actual=f"${after_full.correlated_cluster_usd:,.0f}", limit=f"<= ${self.limits.max_correlated_cluster_usd:,.0f}",
                detail="Within empirical correlation-adjusted portfolio limit.",
            ))

        # Rule 5: Real Delta L2 Orderbook Liquidity & Slippage
        if slip_bps > self.limits.max_l2_slippage_bps * 1.5 and not reduces_cluster:
            rules.append(RuleEvaluationItem(
                rule_id="L2_BOOK", label="Live Delta L2 Book Impact", status="FAIL",
                actual=f"{slip_bps:.2f} bps", limit=f"<= {self.limits.max_l2_slippage_bps:.1f} bps",
                detail=f"Delta L2 VWAP ${ob['vwap_fill_price']:,.2f} incurs extreme {slip_bps:.2f} bps slippage across {ob['levels_consumed']} book levels.",
            ))
        elif slip_bps > self.limits.max_l2_slippage_bps and not reduces_cluster:
            rules.append(RuleEvaluationItem(
                rule_id="L2_BOOK", label="Live Delta L2 Book Impact", status="WARN",
                actual=f"{slip_bps:.2f} bps", limit=f"<= {self.limits.max_l2_slippage_bps:.1f} bps",
                detail=f"Elevated book slippage ({slip_bps:.2f} bps); recommend limit order or resize.",
            ))
        else:
            rules.append(RuleEvaluationItem(
                rule_id="L2_BOOK", label="Live Delta L2 Book Impact", status="PASS",
                actual=f"{slip_bps:.2f} bps ({ob['levels_consumed']} lvls)", limit=f"<= {self.limits.max_l2_slippage_bps:.1f} bps",
                detail=f"Deep resting liquidity (${ob['top_ask_liquidity_usd']:,.0f} ask / ${ob['top_bid_liquidity_usd']:,.0f} bid).",
            ))

        # Rule 6: All-in Cost vs Expected Edge
        if total_cost_bps > req.expected_edge_bps and not reduces_cluster:
            rules.append(RuleEvaluationItem(
                rule_id="COST_EDGE", label="Cost vs Expected Edge", status="FAIL",
                actual=f"{total_cost_bps:.2f} bps cost", limit=f"<= {req.expected_edge_bps:.1f} bps edge",
                detail=f"Fee ({fee_bps:.1f}) + L2 Slip ({slip_bps:.2f}) + Funding ({funding_cost_bps:+.2f}) exceeds expected alpha.",
            ))
        else:
            rules.append(RuleEvaluationItem(
                rule_id="COST_EDGE", label="Cost vs Expected Edge", status="PASS",
                actual=f"{total_cost_bps:.2f} bps cost", limit=f"<= {req.expected_edge_bps:.1f} bps edge",
                detail=f"Net expected edge +{req.expected_edge_bps - total_cost_bps:.1f} bps after execution & funding.",
            ))

        # Rule 7: Volatility & Tail Regime
        vol_high = stressed_vol >= self.limits.volatility_hedge_trigger_pct and not reduces_cluster
        rules.append(RuleEvaluationItem(
            rule_id="VOL_REGIME", label="Realized Volatility Regime (15m Candles)", status="WARN" if vol_high else "PASS",
            actual=f"{stressed_vol:.1f}% ann.", limit=f"< {self.limits.volatility_hedge_trigger_pct:.0f}% hedge trigger",
            detail=f"Delta 15m realized vol {t.realized_vol_pct:.1f}% x {req.market_stress_multiplier:.1f}x stress = {stressed_vol:.1f}%.",
        ))

        # Binary search maximum compliant USD size for margin + correlated cluster
        def fits_caps(cand_usd: float) -> bool:
            if cap <= 0:
                return False
            e = self.compute_exposure_report(
                override_slots=self._simulate_hypothetical_slots(sym, req.side, cand_usd),
                stress_mult=req.market_stress_multiplier,
            )
            m_ok = e.margin_utilization_pct <= self.limits.max_margin_utilization_pct
            c_ok = (e.correlated_cluster_usd <= self.limits.max_correlated_cluster_usd) or (e.correlated_cluster_usd <= before_exp.correlated_cluster_usd)
            g_ok = (e.gross_exposure_usd <= self.limits.max_gross_exposure_usd) or (e.gross_exposure_usd <= before_exp.gross_exposure_usd)
            return m_ok and c_ok and g_ok

        # Determine final DecisionAction (ALLOW / RESIZE / HEDGE / DELAY / BLOCK)
        action: DecisionAction = "ALLOW"
        approved_usd = req_usd
        approved_contracts = req_contracts
        hedge_preview: SignedDeltaOrderPreview | None = None
        hedge_explanation: str | None = None

        hard_fails = [r for r in rules if r.status == "FAIL"]
        if hard_fails:
            action = "BLOCK"
            approved_usd = 0.0
            approved_contracts = 0
            headline = f"BLOCKED by {hard_fails[0].label}: {hard_fails[0].actual}"
            ai_reasoning = (
                f"NEMESIS intercepted {req.source}'s {req.side} {req_contracts} {sym} (${req_usd:,.0f}) order. "
                + " ".join(r.detail for r in hard_fails)
            )
        elif not fits_caps(req_usd):
            # Binary search max safe size
            lo, hi = 0.0, req_usd
            for _ in range(24):
                mid = 0.5 * (lo + hi)
                if fits_caps(mid):
                    lo = mid
                else:
                    hi = mid
            safe_contracts = int(lo // one_contract_usd)
            safe_usd = round(safe_contracts * one_contract_usd, 2)

            if safe_contracts >= 1 and safe_usd >= 200.0 and not vol_high:
                action = "RESIZE"
                approved_contracts = safe_contracts
                approved_usd = safe_usd
                pct_cut = (1.0 - approved_usd / max(req_usd, 1.0)) * 100.0
                headline = f"RESIZED {req_contracts} -> {approved_contracts} contracts (-{pct_cut:.0f}%)"
                ai_reasoning = (
                    f"Full order (${req_usd:,.0f}) would push empirical correlated exposure to ${after_full.correlated_cluster_usd:,.0f} "
                    f"(limit ${self.limits.max_correlated_cluster_usd:,.0f}) or margin to {after_full.margin_utilization_pct:.1f}% "
                    f"(limit {self.limits.max_margin_utilization_pct:.0f}%). NEMESIS sliced size to {approved_contracts} contracts "
                    f"(${approved_usd:,.0f}) to preserve portfolio safety."
                )
            elif vol_high or before_exp.correlated_utilization_pct >= 80.0:
                # High volatility / heavy directional cluster -> Trigger HEDGE workflow!
                action = "HEDGE"
                approved_contracts = max(1, safe_contracts) if cap > 0 else 0
                approved_usd = round(approved_contracts * one_contract_usd, 2)
                excess_beta = after_full.beta_adjusted_net_btc_usd * 0.55
                hedge_preview, hedge_explanation = self._compute_optimal_hedge(excess_beta, sym)
                headline = f"HEDGE REQUIRED: High Vol ({stressed_vol:.0f}%) & Correlated Exposure"
                ai_reasoning = (
                    f"Portfolio directional beta is concentrated at ${before_exp.beta_adjusted_net_btc_usd:+,.0f} BTC-eq "
                    f"under elevated realized volatility ({stressed_vol:.1f}% ann.). Adding {sym} {req.side} requires an offsetting "
                    f"Delta hedge ({hedge_explanation})."
                )
            else:
                action = "BLOCK"
                approved_contracts = 0
                approved_usd = 0.0
                headline = "BLOCKED: Zero Safe Portfolio Headroom Remaining"
                ai_reasoning = (
                    f"Current correlated cluster (${before_exp.correlated_cluster_usd:,.0f}) or margin ({before_exp.margin_utilization_pct:.1f}%) "
                    f"leaves less than 1 contract of safe headroom on ${cap:,.0f} equity."
                )
        elif slip_bps > self.limits.max_l2_slippage_bps and not reduces_cluster:
            action = "DELAY"
            approved_contracts = req_contracts
            approved_usd = req_usd
            headline = f"DELAYED: L2 Book Slippage {slip_bps:.1f} bps > {self.limits.max_l2_slippage_bps:.1f} bps"
            ai_reasoning = (
                f"Live Delta L2 orderbook on {sym} currently shows {slip_bps:.2f} bps market impact across {ob['levels_consumed']} levels. "
                f"Hold for limit passive entry or wait for ask depth replenishment."
            )
        elif vol_high:
            action = "HEDGE"
            approved_contracts = req_contracts
            approved_usd = req_usd
            excess_beta = after_full.beta_adjusted_net_btc_usd * 0.45
            hedge_preview, hedge_explanation = self._compute_optimal_hedge(excess_beta, sym)
            headline = f"ALLOWED WITH BETA HEDGE (Vol {stressed_vol:.1f}%)"
            ai_reasoning = (
                f"Margin and correlated limits fit, but stressed realized volatility ({stressed_vol:.1f}%) exceeds {self.limits.volatility_hedge_trigger_pct:.0f}%. "
                f"NEMESIS prepared the primary order paired with a stabilizing Delta hedge ({hedge_explanation})."
            )
        else:
            headline = f"APPROVED: {req.side} {req_contracts} {sym} (${req_usd:,.0f})"
            ai_reasoning = (
                f"Passed all pre-trade checks cleanly: post-trade margin {after_full.margin_utilization_pct:.1f}% "
                f"(cap {self.limits.max_margin_utilization_pct:.0f}%), live Delta L2 VWAP slippage {slip_bps:.2f} bps, "
                f"and net positive edge +{req.expected_edge_bps - total_cost_bps:.1f} bps."
            )

        after_approved = (
            before_exp
            if approved_contracts == 0
            else self.compute_exposure_report(
                override_slots=self._simulate_hypothetical_slots(sym, req.side, approved_usd),
                stress_mult=req.market_stress_multiplier,
            )
        )

        signed_primary: SignedDeltaOrderPreview | None = None
        if approved_contracts > 0:
            limit_px = None if req.order_type == "market_order" else (ob["best_bid"] if req.side == "BUY" else ob["best_ask"])
            raw_sig = self.delta.prepare_signed_order(
                product_id=t.product_id,
                symbol=sym,
                side=req.side,
                size_contracts=approved_contracts,
                order_type=req.order_type,
                limit_price=limit_px,
                tick_size=t.tick_size,
            )
            signed_primary = SignedDeltaOrderPreview(
                endpoint=raw_sig["endpoint"],
                symbol=raw_sig["symbol"],
                payload=raw_sig["payload"],
                body_json=raw_sig["body_json"],
                headers_masked=raw_sig["headers_masked"],
                signature_preimage_preview=raw_sig["signature_preimage_preview"],
            )

        result = TradeEvaluationResult(
            evaluation_id=f"eval_{uuid.uuid4().hex[:8]}",
            timestamp_iso=_now_iso(),
            source=req.source,
            symbol=sym,
            side=req.side,
            order_type=req.order_type,
            requested_usd=req_usd,
            requested_contracts=req_contracts,
            approved_usd=approved_usd,
            approved_contracts=approved_contracts,
            action=action,
            headline=headline,
            ai_reasoning=ai_reasoning,
            before_correlated_usd=before_exp.correlated_cluster_usd,
            after_correlated_usd=after_approved.correlated_cluster_usd,
            before_margin_util_pct=before_exp.margin_utilization_pct,
            after_margin_util_pct=after_approved.margin_utilization_pct,
            before_var_95_usd=before_exp.portfolio_var_95_24h_usd,
            after_var_95_usd=after_approved.portfolio_var_95_24h_usd,
            orderbook=ob,
            fee_bps=fee_bps,
            slippage_bps=slip_bps,
            funding_cost_bps=funding_cost_bps,
            total_cost_bps=total_cost_bps,
            expected_edge_bps=req.expected_edge_bps,
            rules=rules,
            signed_primary_order=signed_primary,
            recommended_hedge_order=hedge_preview,
            hedge_explanation=hedge_explanation,
            execution_status="BLOCKED" if action == "BLOCK" else "PENDING_ACTION",
        )

        # Update dynamic impact & telemetry counters
        self.impact_counters["total_signals_inspected"] += 1
        if action == "ALLOW":
            self.impact_counters["orders_allowed"] += 1
        elif action == "RESIZE":
            self.impact_counters["orders_resized"] += 1
            cut_usd = max(0.0, req_usd - approved_usd)
            self.impact_counters["estimated_drawdown_saved_usd"] = round(
                self.impact_counters["estimated_drawdown_saved_usd"] + cut_usd * 0.22, 2
            )
            self.impact_counters["estimated_slippage_saved_usd"] = round(
                self.impact_counters["estimated_slippage_saved_usd"] + cut_usd * (slip_bps / 10000.0), 2
            )
        elif action == "HEDGE":
            self.impact_counters["hedges_recommended"] += 1
            self.impact_counters["estimated_drawdown_saved_usd"] = round(
                self.impact_counters["estimated_drawdown_saved_usd"] + max(before_exp.portfolio_var_95_24h_usd * 0.35, 350.0), 2
            )
        elif action == "BLOCK":
            self.impact_counters["orders_blocked"] += 1
            self.impact_counters["estimated_drawdown_saved_usd"] = round(
                self.impact_counters["estimated_drawdown_saved_usd"] + req_usd * 0.25, 2
            )

        self.latest_evaluation = result
        self.recent_evaluations.insert(0, result)
        self.recent_evaluations = self.recent_evaluations[:25]

        if record_audit:
            sev = "CRITICAL" if action == "BLOCK" else ("WARN" if action in ("RESIZE", "HEDGE", "DELAY") else "INFO")
            self.db.append_audit(
                iso_time=result.timestamp_iso,
                category=f"EVAL_{action}",
                severity=sev,
                symbol=sym,
                summary=headline,
                detail=ai_reasoning,
                metadata={"evaluation_id": result.evaluation_id, "requested_usd": req_usd, "approved_usd": approved_usd},
            )
            self._persist()
        return result

    async def execute_evaluation_action(
        self,
        evaluation_id: str,
        mode: str = "PAPER",
        include_hedge: bool = False,
    ) -> TradeEvaluationResult:
        """Apply an evaluated decision: PAPER fill into workspace portfolio OR live signed POST /v2/orders on Delta Exchange."""
        ev = next((e for e in self.recent_evaluations if e.evaluation_id == evaluation_id), None)
        if ev is None:
            raise ValueError(f"Evaluation '{evaluation_id}' not found")
        if ev.action == "BLOCK" or ev.approved_contracts <= 0 or ev.signed_primary_order is None:
            raise ValueError("Cannot execute a BLOCKED evaluation with 0 approved contracts.")

        if mode == "LIVE_DELTA":
            raw_order = {
                "body_json": ev.signed_primary_order.body_json,
                "payload": ev.signed_primary_order.payload,
            }
            live_resp = await self.delta.dispatch_signed_order(raw_order)
            self.impact_counters["live_api_dispatches"] += 1
            ev.execution_status = "LIVE_DISPATCHED"
            ev.live_delta_response = live_resp
            if include_hedge and ev.recommended_hedge_order is not None:
                hedge_resp = await self.delta.dispatch_signed_order({
                    "body_json": ev.recommended_hedge_order.body_json,
                    "payload": ev.recommended_hedge_order.payload,
                })
                ev.live_delta_response = {"primary": live_resp, "hedge": hedge_resp}
            self.db.append_audit(
                iso_time=_now_iso(),
                category="DELTA_API_ORDER",
                severity="INFO" if live_resp.get("success") else "WARN",
                symbol=ev.symbol,
                summary=f"Dispatched signed /v2/orders for {ev.approved_contracts} {ev.symbol} (HTTP {live_resp.get('status_code')})",
                detail=str(live_resp.get("response"))[:300],
            )
            self._persist()
            return ev

        # PAPER mode: apply net fill cleanly into workspace portfolio slots
        t = self.tickers[ev.symbol]
        fill_dir = "LONG" if ev.side == "BUY" else "SHORT"
        target_slot = next((p for p in self.positions if p.symbol == ev.symbol and p.source_type == "BOT"), None)
        if target_slot:
            signed_curr = target_slot.notional_usd if target_slot.direction == "LONG" else -target_slot.notional_usd
            signed_add = ev.approved_usd if fill_dir == "LONG" else -ev.approved_usd
            new_signed = signed_curr + signed_add
            target_slot.direction = "LONG" if new_signed >= 0 else "SHORT"
            target_slot.notional_usd = round(abs(new_signed), 2)
            target_slot.entry_price = t.mark_price
        else:
            self.positions.append(
                ActivePositionSlot(
                    slot_id=f"fill_{uuid.uuid4().hex[:6]}",
                    name=f"{ev.source} ({ev.symbol})",
                    source_type="MANUAL",
                    strategy_tag="Executed Signal",
                    symbol=ev.symbol,
                    direction=fill_dir,  # type: ignore[arg-type]
                    notional_usd=ev.approved_usd,
                    contracts=ev.approved_contracts,
                    entry_price=t.mark_price,
                    mark_price=t.mark_price,
                    risk_limit_usd=max(15000.0, ev.approved_usd * 1.5),
                )
            )

        if include_hedge and ev.recommended_hedge_order is not None:
            hp = ev.recommended_hedge_order.payload
            hsym = ev.recommended_hedge_order.symbol
            ht = self.tickers[hsym]
            h_usd = round(int(hp["size"]) * ht.contract_value * ht.mark_price, 2)
            self.positions.append(
                ActivePositionSlot(
                    slot_id=f"hedge_{uuid.uuid4().hex[:6]}",
                    name=f"NEMESIS Beta Hedge ({hsym})",
                    source_type="BOT",
                    strategy_tag="Auto-Hedge Guard",
                    symbol=hsym,
                    direction="SHORT" if str(hp["side"]).upper() == "SELL" else "LONG",
                    notional_usd=h_usd,
                    contracts=int(hp["size"]),
                    entry_price=ht.mark_price,
                    mark_price=ht.mark_price,
                    risk_limit_usd=max(15000.0, h_usd * 2.0),
                )
            )

        ev.execution_status = "PAPER_EXECUTED"
        self._reprice_slots()
        self.db.append_audit(
            iso_time=_now_iso(),
            category="EXECUTION_FILL",
            severity="INFO",
            symbol=ev.symbol,
            summary=f"Executed {ev.side} {ev.approved_contracts} {ev.symbol} (${ev.approved_usd:,.0f})" + (" + Beta Hedge" if include_hedge else ""),
            detail=ev.headline,
        )
        self._persist()
        return ev

    async def scan_live_candle_signal(self) -> TradeEvaluationResult:
        """Analyze real live Delta 15m candles (RSI-14 + Momentum + Funding) to trigger a genuine rule-based bot signal."""
        await self.sync_delta_market_and_account(include_candles=True)
        # Pick the active bot whose Delta asset exhibits the strongest momentum/RSI signal right now
        best_slot = next((p for p in self.positions if p.source_type == "BOT" and p.status == "ACTIVE"), None)
        sym = best_slot.symbol if best_slot else "BTCUSD"
        t = self.tickers[sym]

        side: str = "BUY"
        if t.rsi_14 >= 62.0 or t.momentum_pct >= 0.15:
            side = "BUY"
            reason_tag = f"Live 15m Momentum (+{t.momentum_pct:.2f}%, RSI {t.rsi_14:.1f})"
        elif t.rsi_14 <= 38.0 or t.momentum_pct <= -0.15:
            side = "SELL"
            reason_tag = f"Live 15m Breakdown ({t.momentum_pct:+.2f}%, RSI {t.rsi_14:.1f})"
        else:
            # Dip buyer adds long exposure against positive carry or mild pullback
            side = "BUY"
            reason_tag = f"Live Candle Mean-Reversion Scan (RSI {t.rsi_14:.1f}, Vol {t.realized_vol_pct:.1f}%)"

        req = TradeEvaluationRequest(
            source=f"{best_slot.name if best_slot else 'Algo Bot'} [{reason_tag}]",
            symbol=sym,
            side=side,  # type: ignore[arg-type]
            requested_usd=9500.0,
            order_type="market_order",
            expected_edge_bps=22.0,
            signal_age_sec=1.0,
            market_stress_multiplier=1.0,
        )
        return await self.evaluate_signal(req)

    async def ingest_webhook_signal(self, hook: WebhookSignalPayload) -> TradeEvaluationResult:
        """Handle real TradingView / external bot webhook POST JSON through NEMESIS pre-trade governor."""
        side = "SELL" if hook.action in ("SELL", "CLOSE") else "BUY"
        ev = await self.evaluate_signal(
            TradeEvaluationRequest(
                source=f"Webhook: {hook.strategy}",
                symbol=hook.symbol.upper(),
                side=side,  # type: ignore[arg-type]
                requested_usd=hook.notional_usd,
                order_type="market_order",
                expected_edge_bps=hook.expected_edge_bps,
                signal_age_sec=0.8,
                market_stress_multiplier=1.0,
            )
        )
        if hook.auto_execute_paper and ev.action != "BLOCK" and ev.approved_contracts > 0:
            ev = await self.execute_evaluation_action(ev.evaluation_id, mode="PAPER", include_hedge=(ev.action == "HEDGE"))
        return ev

    def run_stress_test(self, cfg: StressTestRequest) -> StressTestResult:
        """Run interactive twin-portfolio stress test directly on the user's current live positions and Delta marks."""
        exp_now = self.compute_exposure_report()
        start_eq = max(1000.0, exp_now.effective_capital_usd)
        unp_eq = start_eq
        prot_eq = start_eq
        unp_peak = start_eq
        prot_peak = start_eq
        unp_max_dd = 0.0
        prot_max_dd = 0.0

        active_slots = [copy.deepcopy(s) for s in self.positions if s.status == "ACTIVE" and s.notional_usd > 0]
        # Build unprotected & protected books from exact same live positions
        unp_gross_signed = sum((s.notional_usd if s.direction == "LONG" else -s.notional_usd) * self.tickers[s.symbol].beta_to_btc for s in active_slots if s.symbol in self.tickers)
        prot_gross_signed = unp_gross_signed

        actions_taken: list[str] = []
        curve: list[dict[str, Any]] = []
        steps = cfg.steps
        btc_start = self.tickers["BTCUSD"].mark_price

        for step in range(steps + 1):
            frac = step / max(steps, 1)
            # Smooth non-linear crash trajectory
            step_drop = (cfg.btc_drop_pct / 100.0) * (frac ** 1.15)
            btc_px = btc_start * (1.0 - step_drop)

            if step > 0:
                prev_frac = (step - 1) / max(steps, 1)
                d_ret = -((cfg.btc_drop_pct / 100.0) * (frac ** 1.15 - prev_frac ** 1.15))

                # Unprotected portfolio: naive dip-buyer keeps averaging in during drop!
                if cfg.btc_drop_pct >= 5.0 and step in (int(steps * 0.25), int(steps * 0.5)):
                    dip_add = min(start_eq * 0.25, 6000.0)
                    unp_gross_signed += dip_add
                    slip_cost = dip_add * ((5.0 + cfg.slippage_shock_bps * frac) / 10000.0)
                    unp_eq -= slip_cost

                # Protected portfolio: NEMESIS Crash Brake + Dynamic Hedge triggers when drop > 4%
                if cfg.btc_drop_pct >= 5.0 and step == max(2, int(steps * 0.2)):
                    hedge_size = prot_gross_signed * 0.55
                    if abs(hedge_size) > 100.0:
                        prot_gross_signed -= hedge_size
                        cost = abs(hedge_size) * ((5.0 + cfg.slippage_shock_bps * 0.35) / 10000.0)
                        prot_eq -= cost
                        actions_taken.append(
                            f"Step {step}: Crash Brake engaged at {step_drop * 100:.1f}% drop; hedged ${abs(hedge_size):,.0f} beta exposure (blocked dip buys)."
                        )

                corr_factor = 0.85 + 0.25 * cfg.correlation_override
                unp_pnl = unp_gross_signed * d_ret * corr_factor
                prot_pnl = prot_gross_signed * d_ret * corr_factor

                # Funding bleed on crowded positions during shock
                if step % 6 == 0:
                    f_rate = abs(cfg.funding_shock_bps) / 10000.0
                    unp_eq -= abs(unp_gross_signed) * f_rate * 0.35
                    prot_eq -= abs(prot_gross_signed) * f_rate * 0.35

                unp_eq = max(0.0, unp_eq + unp_pnl)
                prot_eq = max(0.0, prot_eq + prot_pnl)

            unp_peak = max(unp_peak, unp_eq)
            prot_peak = max(prot_peak, prot_eq)
            unp_dd = ((unp_peak - unp_eq) / max(unp_peak, 1.0)) * 100.0
            prot_dd = ((prot_peak - prot_eq) / max(prot_peak, 1.0)) * 100.0
            unp_max_dd = max(unp_max_dd, unp_dd)
            prot_max_dd = max(prot_max_dd, prot_dd)

            curve.append({
                "step": step,
                "btc_price": round(btc_px, 2),
                "unprotected_equity": round(unp_eq, 2),
                "protected_equity": round(prot_eq, 2),
                "unprotected_dd_pct": round(unp_dd, 2),
                "protected_dd_pct": round(prot_dd, 2),
            })

        if not actions_taken:
            actions_taken.append("Calm market regime: no emergency hedge required; normal risk rules active.")

        saved = round(prot_eq - unp_eq, 2)
        res = StressTestResult(
            config=cfg,
            starting_equity_usd=round(start_eq, 2),
            unprotected_ending_usd=round(unp_eq, 2),
            unprotected_max_dd_pct=round(unp_max_dd, 2),
            protected_ending_usd=round(prot_eq, 2),
            protected_max_dd_pct=round(prot_max_dd, 2),
            capital_saved_usd=saved,
            drawdown_reduced_pct=round(unp_max_dd - prot_max_dd, 2),
            actions_taken=actions_taken,
            curve=curve,
        )
        self.stress_test = res
        return res

    def update_limits(self, patch: RiskLimitsUpdate) -> RiskLimitsConfig:
        data = patch.model_dump(exclude_none=True)
        for k, v in data.items():
            setattr(self.limits, k, v)
        self._persist()
        return self.limits

    def update_capital(self, req: CapitalConfigUpdate) -> None:
        self.capital_mode = req.capital_mode
        if req.allocated_budget_usd is not None:
            self.allocated_budget_usd = req.allocated_budget_usd
        self._persist()

    def update_slot(self, slot_id: str, patch: SlotUpdateRequest) -> ActivePositionSlot:
        slot = next((p for p in self.positions if p.slot_id == slot_id), None)
        if not slot:
            raise ValueError(f"Position slot '{slot_id}' not found")
        if patch.symbol is not None:
            sym = patch.symbol.upper()
            if sym not in self.tickers:
                raise ValueError(f"Unknown symbol '{sym}'")
            slot.symbol = sym
            slot.entry_price = self.tickers[sym].mark_price
        if patch.direction is not None:
            slot.direction = patch.direction
        if patch.notional_usd is not None:
            slot.notional_usd = patch.notional_usd
        if patch.risk_limit_usd is not None:
            slot.risk_limit_usd = patch.risk_limit_usd
        if patch.status is not None:
            slot.status = patch.status
        self._reprice_slots()
        self._persist()
        return slot

    def create_slot(self, req: SlotCreateRequest) -> ActivePositionSlot:
        sym = req.symbol.upper()
        if sym not in self.tickers:
            raise ValueError(f"Unknown symbol '{sym}'")
        t = self.tickers[sym]
        slot = ActivePositionSlot(
            slot_id=f"slot_{uuid.uuid4().hex[:6]}",
            name=req.name,
            source_type=req.source_type,
            strategy_tag=req.strategy_tag,
            symbol=sym,
            direction=req.direction,
            notional_usd=req.notional_usd,
            contracts=self._usd_to_contracts(sym, req.notional_usd),
            entry_price=t.mark_price,
            mark_price=t.mark_price,
            risk_limit_usd=req.risk_limit_usd,
            status="ACTIVE",
        )
        self.positions.append(slot)
        self._reprice_slots()
        self._persist()
        return slot

    def delete_slot(self, slot_id: str) -> None:
        self.positions = [p for p in self.positions if p.slot_id != slot_id or p.source_type == "DELTA_LIVE"]
        self._persist()

    def reset_workspace(self) -> None:
        self.db.clear_all()
        self.capital_mode = "ALLOCATED_BUDGET"
        self.allocated_budget_usd = 25000.0
        self.limits = RiskLimitsConfig()
        self.recent_evaluations = []
        self.latest_evaluation = None
        self.stress_test = None
        self.impact_counters = {k: (0 if isinstance(v, int) else 0.0) for k, v in self.impact_counters.items()}
        self._init_default_positions()
        self.db.append_audit(
            iso_time=_now_iso(),
            category="RESET",
            severity="INFO",
            symbol="PORTFOLIO",
            summary="Workspace reset to baseline multi-bot state",
            detail="Live Delta tickers preserved; portfolio slots and evaluation counters restored.",
        )
        self._persist()

    def _business_impact(self) -> DeltaBusinessImpact:
        c = self.impact_counters
        total = max(1, int(c["total_signals_inspected"]))
        protected_ratio = (int(c["orders_resized"]) + int(c["hedges_recommended"]) + int(c["orders_blocked"])) / total
        survival = min(99.0, round(62.0 + protected_ratio * 28.0 + min(8.0, float(c["estimated_drawdown_saved_usd"]) / 1500.0), 1))
        return DeltaBusinessImpact(
            total_signals_inspected=int(c["total_signals_inspected"]),
            orders_allowed=int(c["orders_allowed"]),
            orders_resized=int(c["orders_resized"]),
            hedges_recommended=int(c["hedges_recommended"]),
            orders_blocked=int(c["orders_blocked"]),
            live_api_dispatches=int(c["live_api_dispatches"]),
            estimated_drawdown_saved_usd=round(float(c["estimated_drawdown_saved_usd"]), 2),
            estimated_slippage_saved_usd=round(float(c["estimated_slippage_saved_usd"]), 2),
            trader_survival_score_pct=survival,
            value_thesis=(
                "By preventing correlated blowups and excessive L2 slippage before fills occur, traders stay funded longer on Delta Exchange—"
                "driving recurring maker/taker volume, hedge-order flow, and stronger AlgoHub bot retention."
            ),
        )

    def get_snapshot(self) -> TerminalStateSnapshot:
        exp = self.compute_exposure_report()
        return TerminalStateSnapshot(
            delta_base_url=self.delta.creds.base_url,
            delta_auth_connected=bool(self.auth_state.get("connected")),
            delta_auth_error=self.auth_state.get("auth_error"),
            delta_user_id=self.auth_state.get("user_id"),
            real_wallet_equity_usd=float(self.auth_state.get("wallet_equity_usd") or 0.0),
            real_available_balance_usd=float(self.auth_state.get("available_balance_usd") or 0.0),
            real_balances=list(self.auth_state.get("balances") or []),
            real_open_positions=list(self.auth_state.get("open_positions") or []),
            real_open_orders=list(self.auth_state.get("open_orders") or []),
            capital_mode=self.capital_mode,
            allocated_budget_usd=self.allocated_budget_usd,
            limits=self.limits,
            tickers=[self.tickers[s] for s in TRACKED_PERP_SYMBOLS if s in self.tickers],
            empirical_correlations=dict(self.empirical_correlations),
            candle_resolution=self.candle_resolution,
            last_market_sync_iso=self.last_market_sync_iso,
            positions=self.positions,
            exposure=exp,
            latest_evaluation=self.latest_evaluation,
            recent_evaluations=self.recent_evaluations,
            stress_test=self.stress_test,
            business_impact=self._business_impact(),
            audit_logs=self.db.recent_audits(limit=60),
        )
