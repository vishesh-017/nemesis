from __future__ import annotations

import email.utils
import hashlib
import hmac
import json
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

DEFAULT_DELTA_BASE_URL = "https://api.india.delta.exchange"
TRACKED_PERP_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "BNBUSD", "DOGEUSD"]


def load_env_file(env_path: Path) -> None:
    """Load key=value pairs from a local .env file without overriding existing environment variables."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


@dataclass
class DeltaCredentials:
    api_key: str
    api_secret: str
    base_url: str = DEFAULT_DELTA_BASE_URL

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_secret and "your_delta_" not in self.api_key)

    @classmethod
    def from_env(cls) -> "DeltaCredentials":
        backend_env = Path(__file__).resolve().parent.parent / ".env"
        load_env_file(backend_env)
        load_env_file(Path.cwd() / ".env")
        return cls(
            api_key=os.environ.get("DELTA_API_KEY", "").strip(),
            api_secret=os.environ.get("DELTA_API_SECRET", "").strip(),
            base_url=os.environ.get("DELTA_BASE_URL", DEFAULT_DELTA_BASE_URL).strip().rstrip("/"),
        )


class DeltaExchangeClient:
    """Real Delta Exchange REST client supporting HMAC-SHA256 auth, live tickers, L2 books, and candles."""

    def __init__(self, creds: DeltaCredentials | None = None) -> None:
        self.creds = creds or DeltaCredentials.from_env()
        self._clock_offset_sec: int = 0
        self._last_clock_sync: float = 0.0
        self._product_cache: dict[str, dict[str, Any]] = {}

    def sign_request(
        self,
        method: str,
        path: str,
        query_string: str = "",
        body_str: str = "",
        timestamp_sec: int | None = None,
    ) -> tuple[dict[str, str], str]:
        """Generate Delta Exchange HMAC-SHA256 headers and pre-hash signature string."""
        ts = str(timestamp_sec if timestamp_sec is not None else int(time.time()) - self._clock_offset_sec)
        sig_data = f"{method.upper()}{ts}{path}{query_string}{body_str}"
        signature = hmac.new(
            self.creds.api_secret.encode("utf-8"),
            sig_data.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        headers = {
            "api-key": self.creds.api_key,
            "timestamp": ts,
            "signature": signature,
            "Content-Type": "application/json",
            "User-Agent": "NEMESIS-Risk-Control-Tower/2.0",
        }
        return headers, sig_data

    async def _sync_server_clock(self, client: httpx.AsyncClient) -> None:
        now = time.time()
        if now - self._last_clock_sync < 60.0:
            return
        try:
            r = await client.get(f"{self.creds.base_url}/v2/tickers/BTCUSD", timeout=4.0)
            srv_date = r.headers.get("date")
            if srv_date:
                srv_ts = int(email.utils.parsedate_to_datetime(srv_date).timestamp())
                self._clock_offset_sec = int(time.time()) - srv_ts
                self._last_clock_sync = now
        except Exception:
            pass

    async def _auth_get(self, path: str, query_params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.creds.is_configured:
            return {"success": False, "error": {"code": "missing_credentials", "message": "Delta API keys not configured"}}

        query_string = ""
        if query_params:
            parts = [f"{k}={v}" for k, v in query_params.items()]
            query_string = "?" + "&".join(parts)

        async with httpx.AsyncClient(timeout=8.0) as client:
            await self._sync_server_clock(client)
            headers, _ = self.sign_request("GET", path, query_string=query_string, body_str="")
            resp = await client.get(f"{self.creds.base_url}{path}{query_string}", headers=headers)
            try:
                data = resp.json()
            except Exception:
                data = {"success": False, "error": {"code": f"http_{resp.status_code}", "message": resp.text[:240]}}
            data["_http_status"] = resp.status_code
            return data

    async def fetch_authenticated_account(self) -> dict[str, Any]:
        """Query live Delta wallet balances, margined positions, and open orders."""
        if not self.creds.is_configured:
            return {
                "connected": False,
                "auth_error": "DELTA_API_KEY / DELTA_API_SECRET not set",
                "user_id": None,
                "wallet_equity_usd": 0.0,
                "available_balance_usd": 0.0,
                "balances": [],
                "open_positions": [],
                "open_orders": [],
            }

        bal_res = await self._auth_get("/v2/wallet/balances")
        if not bal_res.get("success"):
            err = bal_res.get("error", {})
            msg = err.get("message") or err.get("code") or f"HTTP {bal_res.get('_http_status')}"
            if isinstance(err.get("context"), dict) and err["context"].get("client_ip"):
                msg = f"{msg} (client_ip={err['context']['client_ip']})"
            return {
                "connected": False,
                "auth_error": str(msg),
                "user_id": None,
                "wallet_equity_usd": 0.0,
                "available_balance_usd": 0.0,
                "balances": [],
                "open_positions": [],
                "open_orders": [],
            }

        pos_res = await self._auth_get("/v2/positions/margined")
        ord_res = await self._auth_get("/v2/orders", {"state": "open"})

        balances_raw = bal_res.get("result") or []
        meta = bal_res.get("meta") or {}
        user_id = balances_raw[0].get("user_id") if balances_raw else None
        net_equity = float(meta.get("net_equity") or 0.0)
        avail_usd = 0.0
        clean_balances = []
        for b in balances_raw:
            bal_val = float(b.get("balance") or 0.0)
            avail_val = float(b.get("available_balance") or 0.0)
            if b.get("asset_symbol") == "USD":
                avail_usd = avail_val
                if net_equity == 0.0:
                    net_equity = bal_val
            clean_balances.append(
                {
                    "asset_symbol": str(b.get("asset_symbol", "")),
                    "balance": round(bal_val, 4),
                    "available_balance": round(avail_val, 4),
                    "order_margin": round(float(b.get("order_margin") or 0.0), 4),
                    "position_margin": round(float(b.get("position_margin") or 0.0), 4),
                }
            )

        clean_positions = []
        for p in (pos_res.get("result") or []):
            size = float(p.get("size") or 0.0)
            if size == 0:
                continue
            clean_positions.append(
                {
                    "product_id": int(p.get("product_id") or 0),
                    "product_symbol": str(p.get("product_symbol") or ""),
                    "size": size,
                    "entry_price": float(p.get("entry_price") or 0.0),
                    "mark_price": float(p.get("mark_price") or 0.0),
                    "margin": float(p.get("margin") or 0.0),
                    "unrealized_pnl": float(p.get("unrealized_pnl") or 0.0),
                    "realized_pnl": float(p.get("realized_pnl") or 0.0),
                    "liquidation_price": float(p.get("liquidation_price") or 0.0) if p.get("liquidation_price") else None,
                }
            )

        return {
            "connected": True,
            "auth_error": None,
            "user_id": user_id,
            "wallet_equity_usd": round(net_equity, 4),
            "available_balance_usd": round(avail_usd, 4),
            "balances": clean_balances,
            "open_positions": clean_positions,
            "open_orders": ord_res.get("result") or [],
        }

    async def fetch_live_tickers(self, symbols: list[str] | None = None) -> dict[str, dict[str, Any]]:
        """Fetch live perpetual futures tickers from Delta Exchange public REST endpoint."""
        targets = symbols or TRACKED_PERP_SYMBOLS
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{self.creds.base_url}/v2/tickers",
                params={"contract_types": "perpetual_futures"},
            )
            resp.raise_for_status()
            payload = resp.json()

        raw_list = payload.get("result") or []
        by_sym: dict[str, dict[str, Any]] = {}
        for item in raw_list:
            sym = str(item.get("symbol") or "")
            if sym not in targets:
                continue
            quotes = item.get("quotes") or {}
            mark = float(item.get("mark_price") or item.get("close") or 0.0)
            spot = float(item.get("spot_price") or mark)
            best_bid = float(quotes.get("best_bid") or mark)
            best_ask = float(quotes.get("best_ask") or mark)
            funding_pct = float(item.get("funding_rate") or 0.0)
            contract_val = float(item.get("contract_value") or 0.001)
            tick_size = float(item.get("tick_size") or 0.5)
            spread_bps = ((best_ask - best_bid) / mark * 10000.0) if (mark > 0 and best_ask >= best_bid) else 0.0

            info = {
                "product_id": int(item.get("product_id") or 0),
                "symbol": sym,
                "description": str(item.get("description") or sym),
                "underlying": str(item.get("underlying_asset_symbol") or sym.replace("USD", "")),
                "mark_price": mark,
                "spot_price": spot,
                "best_bid": best_bid,
                "best_ask": best_ask,
                "spread_bps": round(spread_bps, 2),
                "funding_rate_pct": round(funding_pct, 5),
                "funding_rate_8h_bps": round(funding_pct * 100.0, 2),
                "change_24h_pct": round(float(item.get("mark_change_24h") or 0.0), 2),
                "turnover_usd": round(float(item.get("turnover_usd") or 0.0), 2),
                "oi_value_usd": round(float(item.get("oi_value_usd") or 0.0), 2),
                "contract_value": contract_val,
                "tick_size": tick_size,
                "initial_margin_rate": 0.10,
                "taker_fee_bps": 5.0,
                "maker_fee_bps": 2.0,
            }
            by_sym[sym] = info
            self._product_cache[sym] = info
        return by_sym

    async def fetch_orderbook_depth(
        self,
        symbol: str,
        side: str,
        contracts: int,
        contract_value: float,
        mark_price: float,
    ) -> dict[str, Any]:
        """Fetch live L2 orderbook from Delta Exchange and compute actual multi-level VWAP & slippage."""
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(f"{self.creds.base_url}/v2/l2orderbook/{symbol}")
            resp.raise_for_status()
            book = (resp.json() or {}).get("result") or {}

        bids = book.get("buy") or []
        asks = book.get("sell") or []
        levels = asks if side.upper() == "BUY" else bids

        best_bid = float(bids[0]["price"]) if bids else mark_price
        best_ask = float(asks[0]["price"]) if asks else mark_price
        mid = 0.5 * (best_bid + best_ask) if (best_bid > 0 and best_ask > 0) else mark_price
        spread_bps = ((best_ask - best_bid) / mid * 10000.0) if mid > 0 else 0.0

        remaining = max(1, int(contracts))
        filled_contracts = 0
        weighted_px_sum = 0.0
        levels_consumed = 0

        for lvl in levels:
            px = float(lvl.get("price") or 0.0)
            sz = int(float(lvl.get("size") or 0))
            if px <= 0 or sz <= 0:
                continue
            take = min(remaining, sz)
            filled_contracts += take
            weighted_px_sum += take * px
            remaining -= take
            levels_consumed += 1
            if remaining == 0:
                break

        vwap_px = (weighted_px_sum / filled_contracts) if filled_contracts > 0 else (best_ask if side.upper() == "BUY" else best_bid)
        if remaining > 0 and levels:
            # Extrapolate thin-book tail impact beyond visible L2 levels
            last_px = float(levels[-1]["price"])
            slip_bump = last_px * (0.0035 if side.upper() == "BUY" else -0.0035)
            vwap_px = (weighted_px_sum + remaining * (last_px + slip_bump)) / max(1, int(contracts))

        impact_bps = abs(vwap_px - mid) / max(mid, 1e-9) * 10000.0

        top5_bid_usd = sum(float(l["price"]) * float(l["size"]) * contract_value for l in bids[:8])
        top5_ask_usd = sum(float(l["price"]) * float(l["size"]) * contract_value for l in asks[:8])

        return {
            "symbol": symbol,
            "best_bid": round(best_bid, 4),
            "best_ask": round(best_ask, 4),
            "mid_price": round(mid, 4),
            "spread_bps": round(spread_bps, 2),
            "vwap_fill_price": round(vwap_px, 4),
            "estimated_slippage_bps": round(impact_bps, 2),
            "levels_consumed": levels_consumed,
            "unfilled_visible_contracts": remaining,
            "top_bid_liquidity_usd": round(top5_bid_usd, 2),
            "top_ask_liquidity_usd": round(top5_ask_usd, 2),
            "bids_preview": [{"price": float(l["price"]), "size": int(float(l["size"]))} for l in bids[:6]],
            "asks_preview": [{"price": float(l["price"]), "size": int(float(l["size"]))} for l in asks[:6]],
        }

    async def fetch_candle_analytics(
        self,
        symbols: list[str] | None = None,
        resolution: str = "15m",
        lookback_hours: int = 12,
    ) -> dict[str, Any]:
        """Fetch live 15m OHLC candles from Delta Exchange and compute realized volatility, RSI, trend, and empirical correlation."""
        targets = symbols or ["BTCUSD", "ETHUSD", "SOLUSD"]
        end_ts = int(time.time())
        start_ts = end_ts - lookback_hours * 3600

        series: dict[str, list[dict[str, Any]]] = {}
        metrics: dict[str, dict[str, Any]] = {}
        returns_map: dict[str, list[float]] = {}

        async with httpx.AsyncClient(timeout=8.0) as client:
            for sym in targets:
                try:
                    resp = await client.get(
                        f"{self.creds.base_url}/v2/history/candles",
                        params={"resolution": resolution, "symbol": sym, "start": start_ts, "end": end_ts},
                    )
                    resp.raise_for_status()
                    bars = (resp.json() or {}).get("result") or []
                    bars_sorted = sorted(bars, key=lambda x: int(x.get("time") or 0))
                    series[sym] = bars_sorted
                except Exception:
                    series[sym] = []

        # Bars per year for 15m resolution = 4 * 24 * 365 = 35040
        bars_per_year = 35040.0 if resolution == "15m" else 8760.0

        for sym, bars in series.items():
            closes = [float(b["close"]) for b in bars if float(b.get("close") or 0) > 0]
            if len(closes) < 4:
                metrics[sym] = {"realized_vol_pct": 55.0, "rsi_14": 50.0, "momentum_pct": 0.0, "bars": len(closes)}
                returns_map[sym] = []
                continue

            rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
            returns_map[sym] = rets
            mean_r = sum(rets) / len(rets)
            var_r = sum((r - mean_r) ** 2 for r in rets) / max(1, len(rets) - 1)
            ann_vol = math.sqrt(var_r * bars_per_year) * 100.0

            # RSI(14)
            recent = rets[-14:]
            gains = [r for r in recent if r > 0]
            losses = [-r for r in recent if r < 0]
            avg_g = sum(gains) / max(1, len(recent))
            avg_l = sum(losses) / max(1, len(recent))
            rs = (avg_g / avg_l) if avg_l > 1e-12 else 10.0
            rsi = 100.0 - (100.0 / (1.0 + rs))

            # Short momentum over last 6 bars (~90 mins)
            anchor = closes[max(0, len(closes) - 7)]
            mom_pct = ((closes[-1] - anchor) / anchor) * 100.0 if anchor > 0 else 0.0

            metrics[sym] = {
                "realized_vol_pct": round(ann_vol, 2),
                "rsi_14": round(rsi, 1),
                "momentum_pct": round(mom_pct, 3),
                "latest_close": round(closes[-1], 4),
                "bars": len(closes),
                "recent_closes": [round(c, 4) for c in closes[-20:]],
            }

        def pearson_and_beta(sym_a: str, sym_b: str) -> tuple[float, float]:
            ra = returns_map.get(sym_a, [])
            rb = returns_map.get(sym_b, [])
            n = min(len(ra), len(rb))
            if n < 5:
                return 0.80, 1.0
            xa = ra[-n:]
            xb = rb[-n:]
            ma = sum(xa) / n
            mb = sum(xb) / n
            cov = sum((xa[i] - ma) * (xb[i] - mb) for i in range(n))
            va = sum((xa[i] - ma) ** 2 for i in range(n))
            vb = sum((xb[i] - mb) ** 2 for i in range(n))
            denom = math.sqrt(va * vb)
            corr = max(-0.99, min(0.99, cov / denom)) if denom > 1e-15 else 0.80
            beta = (cov / vb) if vb > 1e-15 else 1.0
            return round(corr, 3), round(beta, 3)

        btc_eth_corr, eth_on_btc_beta = pearson_and_beta("ETHUSD", "BTCUSD")
        btc_sol_corr, sol_on_btc_beta = pearson_and_beta("SOLUSD", "BTCUSD")
        eth_sol_corr, _ = pearson_and_beta("SOLUSD", "ETHUSD")

        return {
            "resolution": resolution,
            "lookback_hours": lookback_hours,
            "metrics": metrics,
            "correlations": {
                "BTCUSD_ETHUSD": btc_eth_corr,
                "BTCUSD_SOLUSD": btc_sol_corr,
                "ETHUSD_SOLUSD": eth_sol_corr,
            },
            "betas_to_btc": {
                "ETHUSD": eth_on_btc_beta,
                "SOLUSD": sol_on_btc_beta,
                "BTCUSD": 1.0,
            },
        }

    def prepare_signed_order(
        self,
        product_id: int,
        symbol: str,
        side: str,
        size_contracts: int,
        order_type: str = "limit_order",
        limit_price: float | None = None,
        tick_size: float = 0.5,
        reduce_only: bool = False,
    ) -> dict[str, Any]:
        """Build an exact Delta Exchange /v2/orders payload and HMAC-SHA256 signature."""
        payload: dict[str, Any] = {
            "product_id": int(product_id),
            "size": max(1, int(size_contracts)),
            "side": side.lower(),
            "order_type": order_type,
            "reduce_only": bool(reduce_only),
        }
        if order_type == "limit_order" and limit_price is not None and limit_price > 0:
            snapped = round(round(limit_price / tick_size) * tick_size, 6)
            payload["limit_price"] = str(snapped)

        body_str = json.dumps(payload, separators=(",", ":"))
        headers, sig_data = self.sign_request("POST", "/v2/orders", query_string="", body_str=body_str)
        masked_headers = {
            "api-key": f"{headers['api-key'][:6]}...{headers['api-key'][-4:]}" if len(headers["api-key"]) > 10 else "***",
            "timestamp": headers["timestamp"],
            "signature": f"{headers['signature'][:16]}...{headers['signature'][-8:]}",
            "Content-Type": "application/json",
        }
        return {
            "endpoint": f"{self.creds.base_url}/v2/orders",
            "symbol": symbol,
            "payload": payload,
            "body_json": body_str,
            "headers_masked": masked_headers,
            "signature_preimage_preview": f"POST{headers['timestamp']}/v2/orders{body_str}",
            "headers_full": headers,
        }

    async def dispatch_signed_order(self, signed_order: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a live signed POST /v2/orders call to Delta Exchange matching engine."""
        if not self.creds.is_configured:
            return {"dispatched": False, "status_code": 401, "response": {"error": "Missing API keys"}}

        async with httpx.AsyncClient(timeout=8.0) as client:
            await self._sync_server_clock(client)
            # Re-sign fresh timestamp right before transmission (5s Delta validity window)
            body_str = signed_order["body_json"]
            headers, _ = self.sign_request("POST", "/v2/orders", query_string="", body_str=body_str)
            resp = await client.post(
                f"{self.creds.base_url}/v2/orders",
                headers=headers,
                content=body_str,
            )
            try:
                body = resp.json()
            except Exception:
                body = {"raw_text": resp.text[:400]}
            return {
                "dispatched": True,
                "status_code": resp.status_code,
                "success": bool(body.get("success")) if isinstance(body, dict) else False,
                "response": body,
            }
