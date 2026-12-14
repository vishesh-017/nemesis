# NEMESIS — Live Delta Exchange Portfolio Risk Governor

> **"Your bots may be independent. Their risk isn't."**

NEMESIS is a live pre-trade portfolio risk governor, L2 orderbook liquidity analyzer, and automated hedging gateway built for **Delta Exchange** (`AlgoHub`: **Trading Bot** + **Algo Marketplace / APIs**).

---

## 1. The Problem It Solves

Delta Exchange traders increasingly run multiple automated bots (TradingView webhooks, Algo Marketplace strategies, breakout bots) alongside manual positions. However, each bot checks only its own individual limits:
- **Correlated Portfolio Stacking ("Illusion of Safety")**: Three bots on `BTCUSD`, `ETHUSD`, and `SOLUSD` can each sit safely under individual caps while empirical 15m market correlations (`ρ ≈ 0.82–0.88`) stack leveraged directional exposure far past safe limits.
- **Blind Slippage & Edge Erosion**: Standard webhook bots execute market orders without inspecting live L2 orderbook depth, real VWAP market impact, or live 8h funding rates.
- **No Pre-Trade Intervention or Hedge Generation**: Traders need a supervisor that intercepts signals *before* execution—approving, resizing, pairing a beta-weighted hedge, or blocking toxic orders—backed by transparent arithmetic.

---

## 2. Live Delta Exchange Integrations

NEMESIS authenticates via HMAC-SHA256 (`METHOD + timestamp + path + query_string + body`) directly against `https://api.india.delta.exchange`:

| Delta Endpoint | How NEMESIS Uses It Live |
|---|---|
| `GET /v2/wallet/balances` & `/v2/positions/margined` & `/v2/orders` | Syncs live account equity, available margin, balances, open orders, and exchange positions. |
| `GET /v2/tickers` | Streams live mark, spot, best bid/ask, 24h change, contract size, tick size, and funding rates (`BTCUSD`, `ETHUSD`, `SOLUSD`, `XRPUSD`, `BNBUSD`, `DOGEUSD`). |
| `GET /v2/l2orderbook/{symbol}` | Walks resting bid/ask depth levels to compute real multi-level VWAP fill price and exact L2 slippage bps. |
| `GET /v2/history/candles` (`15m`) | Computes live empirical Pearson correlation matrix (`ρ`), regression betas (`β`), realized annualized volatility (`σ`), and RSI-14 momentum. |
| `POST /v2/orders` | Builds exact HMAC-SHA256 signed primary and beta-hedge payloads ready for paper execution or live Delta Exchange API dispatch. |

---

## 3. Interactive 4-Step Trader Journey

1. **Step 1 — Active Fleet & Portfolio Exposure**: View real Delta wallet/positions alongside editable bot and manual positions, adjust risk caps or margin budget (`Real Delta Wallet` or `Allocated Margin Budget`), and detect combined empirical VaR and *"Illusion of Safety"* warnings.
2. **Step 2 — Signal / Order / Webhook Input**: Submit any contract (`BTCUSD`, `ETHUSD`, `SOLUSD`, etc.), direction, notional USD, expected edge, or **Market Volatility Shock Multiplier** — or run **Auto-Scan Live 15m Candles** / send a live **TradingView Webhook** (`POST /api/webhook/signal`).
3. **Step 3 — Real-Time AI Detection & Decision**: NEMESIS evaluates 7 deterministic checks (Margin, Correlated Cluster, Live Delta L2 Slippage, Cost vs. Edge, Realized Candle Vol, Signal Freshness, Crash Brake) and outputs **`ALLOW`**, **`RESIZE`**, **`HEDGE`**, **`DELAY`**, or **`BLOCK`** with plain-English reasoning and Before/After VaR comparison.
4. **Step 4 — Signed Delta `/v2/orders` Action**: Inspect the HMAC-SHA256 signed order (and paired beta hedge when triggered), execute a paper fill, or **Dispatch Live to Delta `/v2/orders`**, with all events persisted in SQLite.

---

## 4. Value for Delta Exchange

- **Higher Account Survival & Retention**: Prevents correlated wipeouts during sudden volatility regimes so traders stay funded longer.
- **Healthier Execution & Order Volume**: Instead of bluntly turning bots off, NEMESIS **resizes** excess orders and generates offsetting **beta hedge orders**, preserving sustained maker/taker flow on Delta Exchange.
- **Ready to Ship Inside AlgoHub**: Built cleanly in Python FastAPI + React/TypeScript with standard REST/WebSocket Delta API integration and zero heavy external infrastructure.

---

## 5. Run Locally

### Backend (FastAPI + Authenticated Delta Client)
1. Configure API credentials in `backend/.env` (see `backend/.env.example`):
   ```env
   DELTA_API_KEY=your_delta_api_key
   DELTA_API_SECRET=your_delta_api_secret
   DELTA_BASE_URL=https://api.india.delta.exchange
   ```
2. Install dependencies & run server:
   ```bash
   cd backend
   python -m venv .venv
   .\.venv\Scripts\activate      # Windows
   pip install -r requirements.txt
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
3. Run tests:
   ```bash
   cd backend
   python -m pytest -v
   ```

### Frontend (React + TypeScript)
```bash
cd frontend
npm ci
npm run dev
```
Open **http://127.0.0.1:5173/** in your browser.

### Production / Render Deployment
NEMESIS includes a single-origin [Dockerfile](Dockerfile) and [render.yaml](render.yaml). Set `DELTA_API_KEY` and `DELTA_API_SECRET` as secret environment variables in Render (and whitelist your server outbound IP in Delta API settings if using authenticated wallet/order calls).
