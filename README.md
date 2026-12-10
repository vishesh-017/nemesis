# CONDUCTOR

> **"Your bots may be independent. Their risk isn't."**

CONDUCTOR is a portfolio-level algorithmic trading control tower that coordinates multiple automated trading bots and prevents individually safe strategies from creating dangerous combined portfolio exposure.

> **Simulation Notice**: All market feeds, funding schedules, funding rates, slippage calculations, fills, and stress scenarios are produced by a central deterministic simulation engine (`SIMULATED ENGINE — NOT LIVE EXCHANGE DATA`). CONDUCTOR never connects to live exchange accounts and never sends real orders.

---

## Architecture

- **`backend/` (Python + FastAPI + WebSockets + SQLite)**
  - `app/engine.py`: Central event-driven simulation engine coordinating live market random-walk ticks, automated bot signal scheduling, delayed signal re-evaluation, funding settlements, and SQLite state persistence.
  - `app/collision.py`: Asset & directional exposure aggregation, cross-asset correlation cluster calculation (`BTC-PERP` / `ETH-PERP`), strategy-attributed vs. unattributed manual desk exposure separation, and "Illusion of Safety" warning synthesis.
  - `app/arbitration.py`: Deterministic 8-rule Signal Arbitration Engine evaluating `ALLOW`, `REDUCE`, `DELAY`, and `BLOCK` across Crash Brake state, signal age, signal expiry, price deviation, bot position limits, combined & correlated portfolio limits, available margin, and funding/execution costs.
  - `app/funding.py`: Configurable simulated funding countdown clock, per-asset funding transfer calculations, maker/taker fees, and volatility/size-based book slippage estimator.
  - `app/black_swan.py`: Twin-fleet Black Swan simulator executing identical starting portfolio state and market events across **Fleet A (Unprotected)** and **Fleet B (CONDUCTOR-Protected)**.
  - `app/red_team.py`: Genetic Algorithm (GA) adversarial scenario search across bounded stress parameters (`crash_depth_pct`, `crash_speed_steps`, `volatility_pct`, `funding_rate_bps`, `slippage_bps`, `btc_eth_correlation`) with **human-in-the-loop guardrail approval**.
  - `app/database.py`: SQLite WAL persistence (`backend/data/conductor.db`) for durable state, arbitration decisions, guardrails, simulation runs, and filterable audit logs.

- **`frontend/` (React + TypeScript + Vite + Recharts)**
  - Institutional charcoal terminal UI with live WebSocket telemetry streaming, inline bot controls, interactive Signal Probe tester, twin-fleet Black Swan charts, Red Team GA convergence/guardrail governance, and filterable SQLite Audit Log inspector.

---

## Running Locally

### 1. Start the Backend (FastAPI + WebSocket Server)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Start the Frontend (React + Vite Dev Server)

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open **http://127.0.0.1:5173** in your browser. Vite proxies `/api/*` and `/ws/*` to `http://127.0.0.1:8000`.

### 3. Run Automated Backend Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
