<div align="center">

# CONDUCTOR

### *"Your bots may be independent. Their risk isn't."*

**Portfolio-Level Algorithmic Trading Risk Control Tower & Deterministic Arbitration Engine**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.166-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?style=for-the-badge&logo=react&logoColor=0B0F17)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.8-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![SQLite WAL](https://img.shields.io/badge/SQLite-WAL_Mode-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/wal.html)
[![Tests](https://img.shields.io/badge/Pytest-8%2F8_Passing-10B981?style=for-the-badge&logo=pytest&logoColor=white)](./backend/tests/test_conductor.py)

[Overview](#-why-conductor-the-illusion-of-safety) · [Architecture](#-system-architecture) · [8-Rule Arbitration](#-8-rule-signal-arbitration-engine) · [Stress Testing](#-black-swan--adversarial-red-team) · [Terminal UI](#-control-tower-terminal) · [API Reference](#-rest--websocket-api) · [Quick Start](#-quick-start)

</div>

---

> [!NOTE]
> **Simulation Notice (`SIMULATED ENGINE — NOT LIVE EXCHANGE DATA`)**
> All market random-walk ticks, funding schedules, funding rates, orderbook slippage estimates, fills, and adversarial stress scenarios are produced by a central deterministic simulation engine. **CONDUCTOR** never connects to live exchange accounts and never routes real orders.

---

## 🎯 Why CONDUCTOR? The "Illusion of Safety"

In multi-strategy trading desks, individual bots often enforce strict local risk caps yet silently stack directional exposure across correlated assets — while remaining completely blind to discretionary desk trades.

**CONDUCTOR** boots directly into this exact failure mode on a `$250,000` simulated portfolio:

| Book Source | Strategy / Desk Role | Asset | Side | Notional | Local Cap | Local Util |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `btc_trend_follower` | Momentum / Trend Following | `BTC-PERP` | `LONG` | `$80,000` | `$120,000` | `66.7%` |
| `btc_dip_buyer` | Mean Reversion / Pullback | `BTC-PERP` | `LONG` | `$65,000` | `$100,000` | `65.0%` |
| `eth_volatility_strategy` | Vol Breakout / Gamma Capture | `ETH-PERP` | `LONG` | `$60,000` | `$90,000` | `66.7%` |
| `btc_carry_strategy` | Perp Funding Basis Carry | `BTC-PERP` | `SHORT` | `$20,000` | `$80,000` | `25.0%` |
| `manual_btc_desk` | Discretionary Desk *(Unattributed)* | `BTC-PERP` | `LONG` | `$35,000` | — | *Invisible to bots* |

- **What each bot sees:** Every strategy is comfortably under `67%` of its individual risk budget (`max_individual_bot_utilization_pct < 85%`).
- **What the portfolio actually holds:** Net `BTC-PERP` of `+$160,000` and net `ETH-PERP` of `+$60,000` (`$260,000` gross). At cross-asset correlation $\rho = 0.82$, effective correlated directional exposure hits **`$209,200`** — already **`87.2%`** of the `$240,000` portfolio limit.
- **CONDUCTOR's response:** Flags `illusion_of_safety_detected = true` immediately and intercepts every incoming signal through a central portfolio-aware arbitration gate before capital is committed.

---

## 🏗 System Architecture

```mermaid
flowchart LR
    subgraph Sources["Signal & Position Sources"]
        BOTS["4 Strategy Bots\n(AUTO / Manual Trigger)"]
        PROBE["Interactive Signal Probe\n(MANUAL_PROBE)"]
        DESK["Discretionary Desk\n(Unattributed Positions)"]
    end

    subgraph Core["CONDUCTOR Core Engine (backend/app)"]
        COLL["Collision Engine\n(collision.py)"]
        ARB["8-Rule Signal Arbitrator\n(arbitration.py)"]
        QUEUE["Delayed Signal Queue\n(Re-evaluated per Tick)"]
        FUND["Funding & Slippage Clock\n(funding.py)"]
        BS["Twin-Fleet Black Swan\n(black_swan.py)"]
        RT["Red Team GA Search\n(red_team.py)"]
        GR["Guardrail Governance\n(PENDING -> HUMAN_OPERATOR)"]
        DB[("SQLite WAL Store\nconductor.db")]
    end

    subgraph Delivery["Real-Time Control Tower"]
        API["FastAPI + WebSocket\n(/api/* & /ws/stream)"]
        UI["React + TypeScript Terminal\n(Dark Institutional UI)"]
    end

    BOTS --> ARB
    PROBE --> ARB
    DESK --> COLL
    COLL --> ARB
    GR -->|"Active Caps"| COLL
    ARB -->|"ALLOW / REDUCE"| FUND
    ARB -->|"DELAY"| QUEUE
    QUEUE -->|"Re-check on Tick"| ARB
    ARB -->|"Log Decision"| DB
    RT -->|"Proposes"| GR
    BS --> DB
    FUND --> DB
    Core --> API
    API <-->|"Live Snapshots"| UI
```

---

## 🛡 8-Rule Signal Arbitration Engine

Every strategy signal (`AUTO` or `MANUAL_PROBE`) passes deterministically through `arbitrate_signal()` in [`backend/app/arbitration.py`](backend/app/arbitration.py). Outcomes resolve with strict precedence: **`BLOCK > DELAY > REDUCE > ALLOW`**.

| # | Rule ID | Check | Default Threshold | Action on Violation |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `CRASH_BRAKE` | Portfolio Crash Brake state | Disengaged (`DD < 4.5%`, `Vol < 120%`) | `BLOCK` risk-increasing signals; `ALLOW` risk-reducing hedges |
| **2** | `SIGNAL_AGE` | Signal staleness (`now - created_at`) | `<= 15.0s` | `BLOCK` stale signals |
| **3** | `SIGNAL_EXPIRY` | Remaining TTL (`expires_at - now`) | `> 0.0s` | `BLOCK` expired signals |
| **4** | `PRICE_DEVIATION` | Mark vs. reference price drift | `<= 1.25%` (`2.50%` hard block) | `DELAY` if `1.25%–2.50%` and `TTL > 2s`; else `BLOCK` |
| **5** | `BOT_POSITION_LIMIT` | Projected per-bot exposure | `<= Bot risk_limit_usd` | `REDUCE` via headroom clipping (`>= $1,000`), else `BLOCK` |
| **6** | `PORTFOLIO_COLLISION_LIMITS` | Correlated, Net BTC/ETH & Gross caps + Guardrails | Corr `$240k` · Gross `$360k` · BTC `$200k` · ETH `$140k` | Binary-search feasible slice (`$100` increments) -> `REDUCE` or `BLOCK` |
| **7** | `AVAILABLE_MARGIN` | Post-trade initial margin (`10%` IMR) | `<= 70.0%` utilization | Binary-search margin headroom -> `REDUCE` or `BLOCK` |
| **8** | `FUNDING_AND_EXECUTION_COST` | Taker fee + book slippage + funding vs. edge | Slip `<= 35 bps` (`52.5 bps` hard), Cost `<= Edge` | `DELAY` on elevated slippage with TTL; `BLOCK` if negative expectancy |

---

## ⚡ Core Subsystems

### 1. Portfolio Collision Engine ([`collision.py`](backend/app/collision.py))
Continuously aggregates strategy-attributed exposure alongside unattributed manual positions and computes cross-asset correlated directional exposure:

$$
E_{\text{corr}} = \max\Big(\big|N_{\text{BTC}} + \rho \cdot N_{\text{ETH}}\big|,\; \big|N_{\text{ETH}} + \rho \cdot N_{\text{BTC}}\big|\Big)
$$

Synthesizes live `WARN` and `CRITICAL` alerts across six risk categories: `CORRELATED_CLUSTER`, `UNATTRIBUTED_EXPOSURE`, `ASSET_NET_CAP`, `GROSS_EXPOSURE`, `MARGIN_UTILIZATION`, and `CRASH_BRAKE`.

### 2. Simulated Funding Clock & Slippage Model ([`funding.py`](backend/app/funding.py))
- Tracks an interactive simulated 8-hour funding countdown (`interval_seconds = 120` by default) with manual **"Settle Now"** triggers and editable rates.
- Estimates realistic orderbook slippage deterministically from spread, annualized volatility, and order size:

$$
\text{Slippage (bps)} = \text{base\_slippage\_bps} + \max(0,\, \sigma_{\text{ann}} - 45) \times 0.14 + \frac{\text{notional}}{100{,}000} \times 4.0
$$

### 3. Black Swan Twin-Fleet Simulator & Red Team GA

<details>
<summary><strong>Twin-Fleet Black Swan Stress Engine (<code>black_swan.py</code>)</strong></summary>

Clones the exact current portfolio state, market trajectory, and scheduled bot signals across two parallel tracks:
- **Fleet A — Unprotected:** Executes raw bot signals against local bot limits only, continuing to buy dips during cascading drawdowns until margin collapse or forced liquidation (`5%` maintenance margin).
- **Fleet B — CONDUCTOR-Protected:** Routes every signal through the 8-Rule Arbitrator, automatically engaging the **Crash Brake** when drawdown or volatility tripwires fire, blocking risk-increasing adds while permitting hedging flows, and reporting **Capital Saved (USD)** and **Drawdown Reduction (%)** step-by-step over WebSocket.

</details>

<details>
<summary><strong>Adversarial Genetic Algorithm & Human-in-the-Loop Guardrails (<code>red_team.py</code>)</strong></summary>

Evolves populations (`8–32` candidates across `3–25` generations) over bounded stress parameters:
- `crash_depth_pct`, `crash_speed_steps`, `volatility_pct`, `funding_rate_bps`, `slippage_bps`, `btc_eth_correlation`

From the worst-case evolved scenario, CONDUCTOR synthesizes a targeted guardrail proposal (`CRASH_BRAKE_DRAWDOWN`, `CORRELATED_VOL_CAP`, `MAX_SLIPPAGE_BPS`, or `MAX_MARGIN_UTIL_PCT`).
> **Human Governance Guarantee:** Every GA-proposed guardrail initializes in `PENDING_APPROVAL` and **never activates automatically** — it requires explicit `HUMAN_OPERATOR` approval via `/api/guardrails/{guardrail_id}/review`.

</details>

---

## 🖥 Control Tower Terminal

Built with **React 19 + TypeScript + Recharts** in a dark institutional charcoal theme (`#07080b` void canvas, JetBrains Mono telemetry):

| Module Tab | Capabilities |
| :--- | :--- |
| **Control Tower** | Inline bot parameter tuning (`PLAY`/`PAUSE`/`HALT`, notional, limits, signal cadence), live dual-axis market & exposure chart, collision panel, and recent decisions |
| **Collision & Arbitration** | Full asset/correlation breakdown, discretionary manual position CRUD, policy sliders, interactive **Signal Probe** tester, and live Delayed Signal Queue |
| **Funding Clock** | Live countdown clock, annualized funding APRs, projected net transfer, closing fees, slippage friction, and instant settlement trigger |
| **Black Swan Sim** | Configurable crash depth/speed/volatility/correlation shocks with twin-fleet equity & drawdown comparison charts and per-signal decision diffs |
| **Red Team & Guardrails** | Real-time GA fitness convergence chart, top adversarial stress genomes, and human `APPROVE` / `REJECT` guardrail review queue |
| **Audit Log** | Filterable SQLite WAL event inspector across categories, severities, sources, assets, and keyword search |

Always-on **Header Bar** & **7-Cell Telemetry Strip** provide instant `PLAY/PAUSE`, single-tick `STEP`, `0.5x–4x` playback speed, emergency `CRASH BRAKE` toggle, and full simulation `RESET`.

---

## 🔌 REST & WebSocket API

<details>
<summary><strong>Complete FastAPI Endpoint Reference (<code>backend/app/main.py</code>)</strong></summary>

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `WS` | `/ws/stream` | Streams live `SNAPSHOT` payloads on market ticks, mutations, and simulations (`PING`/`PONG` supported) |
| `GET` | `/api/health` | Engine health, simulation banner (`SIMULATED ENGINE — NOT LIVE EXCHANGE DATA`), and tick count |
| `GET` | `/api/state` | Full current `ConductorSnapshot` |
| `POST` | `/api/sim/playback` | Toggle running state (`running`) or simulation speed (`speed`) |
| `POST` | `/api/sim/step` | Advance deterministic simulation by exactly 1 tick |
| `POST` | `/api/sim/reset` | Cancel active runs and restore baseline `$250k` seeded portfolio |
| `PATCH` | `/api/bots/{bot_id}` | Update bot direction, notional, entry price, risk cap, status, cadence, or expected edge |
| `POST` | `/api/bots/{bot_id}/signal` | Immediately fire a signal from the specified bot through the arbitrator |
| `POST` | `/api/signals/probe` | Submit a synthetic probe signal with custom notional, price offset, age, TTL, and edge |
| `POST` | `/api/manual-positions` | Create an unattributed discretionary desk position |
| `PATCH` / `DELETE` | `/api/manual-positions/{position_id}` | Modify or remove an unattributed discretionary desk position |
| `PATCH` | `/api/policy` | Update portfolio exposure caps, correlation, deviation/age limits, or Crash Brake toggle |
| `PATCH` | `/api/funding` | Adjust simulated funding countdown, interval, 8h rates, or taker fee bps |
| `POST` | `/api/funding/settle` | Trigger immediate simulated funding settlement across the fleet |
| `POST` | `/api/black-swan/run` | Execute Twin-Fleet Black Swan simulation (`stream: true` for WebSocket step streaming) |
| `POST` | `/api/red-team/run` | Execute Adversarial GA search (`stream: true` for generation streaming) |
| `POST` | `/api/guardrails/{guardrail_id}/review` | Human operator approval/rejection (`{"approve": true \| false}`) |
| `GET` | `/api/audit-logs` | Query SQLite audit logs by `limit`, `category`, `severity`, `source`, `asset`, and `search` |

</details>

---

## 📁 Project Structure

```text
nemesis/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app, REST endpoints, WebSocket stream & ticker loop
│   │   ├── engine.py            # Central event-driven SimulationEngine & state coordinator
│   │   ├── arbitration.py       # Deterministic 8-rule Signal Arbitration Engine
│   │   ├── collision.py         # Asset/correlation exposure aggregation & Illusion of Safety alerts
│   │   ├── funding.py           # Simulated 8h funding clock & volatility/size slippage estimator
│   │   ├── portfolio_math.py    # Mark-to-market repricing, fills, account margin & funding settlement
│   │   ├── black_swan.py        # Twin-fleet (Unprotected vs. CONDUCTOR) crash simulator
│   │   ├── red_team.py          # Genetic Algorithm stress search & guardrail synthesis
│   │   ├── database.py          # SQLite WAL persistence (engine_state, audit_logs, guardrails, runs)
│   │   └── models.py            # Pydantic v2 schemas for telemetry, policy, probes & simulations
│   ├── tests/
│   │   └── test_conductor.py    # 8 end-to-end API, arbitration, funding, stress & WebSocket tests
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── App.tsx              # 6-tab Control Tower terminal shell
    │   ├── components/          # FleetMonitor, CollisionEngine, SignalArbitration, FundingClock,
    │   │                        # BlackSwanSimulator, RedTeamModule, AuditLog, TelemetryStrip, etc.
    │   ├── hooks/
    │   │   └── useConductorSocket.ts
    │   ├── types/
    │   │   └── conductor.ts
    │   └── utils/
    │       └── format.ts
    ├── package.json
    └── vite.config.ts           # Dev server on 127.0.0.1:5173 proxying /api and /ws -> :8000
```

---

## 🚀 Quick Start

### 1. Start the Backend (FastAPI + WebSocket Server)

<details open>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

</details>

<details>
<summary><strong>macOS / Linux</strong></summary>

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

</details>

### 2. Start the Frontend (React + Vite Dev Server)

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open **[http://127.0.0.1:5173](http://127.0.0.1:5173)** in your browser. Vite proxies `/api/*` and `/ws/*` to `http://127.0.0.1:8000`, and SQLite state automatically initializes in `backend/data/conductor.db`.

---

## 🧪 Running Automated Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

```text
tests/test_conductor.py::test_initial_state_and_illusion_of_safety           PASSED
tests/test_conductor.py::test_bot_config_and_manual_position_collision_updates PASSED
tests/test_conductor.py::test_signal_arbitration_all_four_outcomes           PASSED
tests/test_conductor.py::test_funding_clock_calculation_and_settlement       PASSED
tests/test_conductor.py::test_black_swan_twin_fleet_protection               PASSED
tests/test_conductor.py::test_red_team_ga_and_human_guardrail_approval       PASSED
tests/test_conductor.py::test_audit_log_filtering_and_reset                  PASSED
tests/test_conductor.py::test_websocket_stream_and_step_tick_resolution      PASSED
======================== 8 passed in 10.66s ========================
```
