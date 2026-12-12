from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

DELTA_BASE_URL = "https://api.india.delta.exchange/v2/tickers"
DELTA_SYMBOL_MAP = {
    "BTC-PERP": "BTCUSD",
    "ETH-PERP": "ETHUSD",
}


async def _fetch_one_ticker(client: httpx.AsyncClient, internal_symbol: str, delta_symbol: str) -> tuple[str, dict[str, Any]]:
    url = f"{DELTA_BASE_URL}/{delta_symbol}"
    resp = await client.get(url)
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("success") or not isinstance(payload.get("result"), dict):
        raise ValueError(f"Unexpected Delta Exchange response for {delta_symbol}: {payload}")

    res = payload["result"]
    mark = float(res["mark_price"])
    spot = float(res.get("spot_price") or mark)
    quotes = res.get("quotes") or {}
    raw_bid = quotes.get("best_bid")
    raw_ask = quotes.get("best_ask")
    bid = float(raw_bid) if raw_bid is not None else round(mark * 0.9998, 2)
    ask = float(raw_ask) if raw_ask is not None else round(mark * 1.0002, 2)
    mid = max(0.01, (bid + ask) / 2.0)
    spread_bps = max(0.5, ((ask - bid) / mid) * 10000.0)

    # Delta ticker funding_rate is expressed in percentage (e.g., 0.01 => 0.01% => 1.0 bps)
    raw_funding_pct = res.get("funding_rate")
    funding_bps = round(float(raw_funding_pct) * 100.0, 2) if raw_funding_pct is not None else 0.0

    raw_change = res.get("mark_change_24h")
    change_pct = round(float(raw_change), 2) if raw_change is not None else 0.0

    return internal_symbol, {
        "exchange_symbol": delta_symbol,
        "mark_price": round(mark, 2),
        "index_price": round(spot, 2),
        "bid_price": round(bid, 2),
        "ask_price": round(ask, 2),
        "spread_bps": round(spread_bps, 2),
        "funding_rate_8h_bps": funding_bps,
        "change_pct": change_pct,
        "fetched_at": time.time(),
    }


async def fetch_delta_quotes(timeout_sec: float = 5.0) -> dict[str, dict[str, Any]]:
    """Fetch read-only public BTCUSD and ETHUSD perpetual quotes from Delta Exchange."""
    async with httpx.AsyncClient(timeout=timeout_sec) as client:
        tasks = [
            _fetch_one_ticker(client, internal_sym, delta_sym)
            for internal_sym, delta_sym in DELTA_SYMBOL_MAP.items()
        ]
        results = await asyncio.gather(*tasks)
    return dict(results)
