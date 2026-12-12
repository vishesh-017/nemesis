from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .delta_feed import fetch_delta_quotes
from .engine import SimulationEngine
from .models import (
    ArbitrationDecision,
    AuditLogEntry,
    BlackSwanConfig,
    BotConfigUpdate,
    ConductorSnapshot,
    FundingConfigUpdate,
    ManualPositionCreate,
    ManualPositionUpdate,
    RedTeamConfig,
    RiskPolicyUpdate,
    SignalProbeRequest,
)


class ConnectionManager:
    """Manages active WebSocket subscribers for live telemetry broadcasts."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def broadcast_snapshot(self, snapshot: ConductorSnapshot) -> None:
        async with self._lock:
            targets = list(self._connections)
        if not targets:
            return
        payload = {"type": "SNAPSHOT", "payload": snapshot.model_dump()}
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)


class PlaybackRequest(BaseModel):
    running: bool | None = None
    speed: float | None = None


class BlackSwanRunRequest(BlackSwanConfig):
    stream: bool = True


class RedTeamRunRequest(RedTeamConfig):
    stream: bool = True


class GuardrailReviewRequest(BaseModel):
    approve: bool


class DemoStepRequest(BaseModel):
    execute: bool = True
    stream: bool = True


class MarketDataModeRequest(BaseModel):
    mode: Literal["SIMULATED", "LIVE_DELTA"]


def create_app(db_path: str | Path | None = None) -> FastAPI:
    resolved_db = Path(
        db_path
        or os.environ.get("NEMESIS_DB_PATH")
        or os.environ.get("CONDUCTOR_DB_PATH")
        or str(Path(__file__).resolve().parent.parent / "data" / "nemesis.db")
    )
    engine = SimulationEngine(resolved_db)
    ws_manager = ConnectionManager()
    bg_tasks: dict[str, asyncio.Task[Any] | None] = {
        "ticker": None,
        "black_swan": None,
        "red_team": None,
    }

    async def broadcast_now() -> ConductorSnapshot:
        snap = engine.get_snapshot()
        await ws_manager.broadcast_snapshot(snap)
        return snap

    async def ticker_loop() -> None:
        last_delta_poll = 0.0
        while True:
            try:
                interval = max(0.125, 1.0 / max(engine.sim_speed, 0.25))
                await asyncio.sleep(interval)

                delta_updated = False
                if engine.market_data_mode == "LIVE_DELTA":
                    now_mono = asyncio.get_running_loop().time()
                    if (now_mono - last_delta_poll) >= 1.5:
                        last_delta_poll = now_mono
                        try:
                            quotes = await fetch_delta_quotes(timeout_sec=4.0)
                            engine.apply_live_delta_quotes(quotes, reanchor_positions=False)
                            delta_updated = True
                        except Exception as exc:
                            engine.set_feed_error(str(exc))

                if engine.sim_running:
                    snap = engine.step_tick(force=False)
                    await ws_manager.broadcast_snapshot(snap)
                elif delta_updated:
                    await broadcast_now()
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1.0)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        bg_tasks["ticker"] = asyncio.create_task(ticker_loop())
        try:
            yield
        finally:
            for key, task in bg_tasks.items():
                if task is not None and not task.done():
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            engine.db.close()

    app = FastAPI(
        title="NEMESIS Control Tower API",
        description="Portfolio-level algorithmic trading risk coordination engine (Simulated).",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.ws_manager = ws_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "product": "NEMESIS",
            "data_mode": "SIMULATED ENGINE — NOT LIVE EXCHANGE DATA",
            "tick_count": engine.tick_count,
        }

    @app.get("/api/state", response_model=ConductorSnapshot)
    async def get_state() -> ConductorSnapshot:
        return engine.get_snapshot()

    @app.post("/api/sim/playback", response_model=ConductorSnapshot)
    async def update_playback(req: PlaybackRequest) -> ConductorSnapshot:
        engine.set_sim_playback(running=req.running, speed=req.speed)
        return await broadcast_now()

    @app.post("/api/sim/step", response_model=ConductorSnapshot)
    async def step_simulation() -> ConductorSnapshot:
        snap = engine.step_tick(force=True)
        await ws_manager.broadcast_snapshot(snap)
        return snap

    @app.post("/api/sim/reset", response_model=ConductorSnapshot)
    async def reset_simulation() -> ConductorSnapshot:
        for key in ("black_swan", "red_team"):
            task = bg_tasks.get(key)
            if task is not None and not task.done():
                task.cancel()
        engine.reset_simulation()
        return await broadcast_now()

    @app.post("/api/market-data/mode", response_model=ConductorSnapshot)
    async def switch_market_data_mode(req: MarketDataModeRequest) -> ConductorSnapshot:
        if req.mode == "LIVE_DELTA":
            try:
                quotes = await fetch_delta_quotes(timeout_sec=5.0)
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Unable to fetch live Delta Exchange public market data: {exc}",
                ) from exc
            engine.set_market_data_mode("LIVE_DELTA", quotes)
        else:
            engine.set_market_data_mode("SIMULATED")
        return await broadcast_now()

    @app.patch("/api/bots/{bot_id}", response_model=ConductorSnapshot)
    async def patch_bot(bot_id: str, patch: BotConfigUpdate) -> ConductorSnapshot:
        try:
            engine.update_bot_config(bot_id, patch)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return await broadcast_now()

    @app.post("/api/bots/{bot_id}/signal")
    async def trigger_bot_signal(bot_id: str) -> dict[str, Any]:
        try:
            dec = engine.trigger_bot_signal(bot_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        snap = await broadcast_now()
        return {"decision": dec.model_dump(), "snapshot": snap.model_dump()}

    @app.post("/api/signals/probe")
    async def submit_signal_probe(req: SignalProbeRequest) -> dict[str, Any]:
        try:
            dec = engine.submit_signal_probe(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snap = await broadcast_now()
        return {"decision": dec.model_dump(), "snapshot": snap.model_dump()}

    @app.post("/api/manual-positions", response_model=ConductorSnapshot)
    async def create_manual_position(req: ManualPositionCreate) -> ConductorSnapshot:
        engine.add_manual_position(req)
        return await broadcast_now()

    @app.patch("/api/manual-positions/{position_id}", response_model=ConductorSnapshot)
    async def update_manual_position(
        position_id: str, patch: ManualPositionUpdate
    ) -> ConductorSnapshot:
        try:
            engine.update_manual_position(position_id, patch)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return await broadcast_now()

    @app.delete("/api/manual-positions/{position_id}", response_model=ConductorSnapshot)
    async def delete_manual_position(position_id: str) -> ConductorSnapshot:
        try:
            engine.delete_manual_position(position_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return await broadcast_now()

    @app.patch("/api/policy", response_model=ConductorSnapshot)
    async def patch_policy(patch: RiskPolicyUpdate) -> ConductorSnapshot:
        engine.update_policy(patch)
        return await broadcast_now()

    @app.patch("/api/funding", response_model=ConductorSnapshot)
    async def patch_funding(patch: FundingConfigUpdate) -> ConductorSnapshot:
        engine.update_funding_config(patch)
        return await broadcast_now()

    @app.post("/api/funding/settle", response_model=ConductorSnapshot)
    async def settle_funding_now() -> ConductorSnapshot:
        engine.settle_funding_now()
        return await broadcast_now()

    async def _launch_black_swan(cfg: BlackSwanConfig, stream: bool) -> dict[str, Any]:
        prior = bg_tasks.get("black_swan")
        if prior is not None and not prior.done():
            prior.cancel()

        if not stream:
            res = engine.run_black_swan(cfg)
            snap = await broadcast_now()
            return {"result": res.model_dump(), "snapshot": snap.model_dump()}

        running_snap = engine.prepare_black_swan_running(cfg)
        await ws_manager.broadcast_snapshot(running_snap)

        async def _stream_bs() -> None:
            gen = engine.stream_black_swan_steps(cfg)
            try:
                while True:
                    step_res = await asyncio.to_thread(next, gen, None)
                    if step_res is None:
                        break
                    await broadcast_now()
                    if step_res.status != "COMPLETED":
                        await asyncio.sleep(0.075)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                engine._log(
                    category="BLACK_SWAN_ERROR",
                    severity="CRITICAL",
                    source="BLACK_SWAN_SIM",
                    asset="PORTFOLIO",
                    summary="Black Swan simulation failed",
                    reason=str(exc),
                )
                await broadcast_now()

        bg_tasks["black_swan"] = asyncio.create_task(_stream_bs())
        return {"started": True, "snapshot": running_snap.model_dump()}

    async def _launch_red_team(cfg: RedTeamConfig, stream: bool) -> dict[str, Any]:
        prior = bg_tasks.get("red_team")
        if prior is not None and not prior.done():
            prior.cancel()

        if not stream:
            res = engine.run_red_team(cfg)
            snap = await broadcast_now()
            return {"result": res.model_dump(), "snapshot": snap.model_dump()}

        running_snap = engine.prepare_red_team_running(cfg)
        await ws_manager.broadcast_snapshot(running_snap)

        async def _stream_rt() -> None:
            gen = engine.stream_red_team_generations(cfg)
            try:
                while True:
                    gen_res = await asyncio.to_thread(next, gen, None)
                    if gen_res is None:
                        break
                    await broadcast_now()
                    if gen_res.status != "COMPLETED":
                        await asyncio.sleep(0.10)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                engine._log(
                    category="RED_TEAM_ERROR",
                    severity="CRITICAL",
                    source="RED_TEAM_GA",
                    asset="PORTFOLIO",
                    summary="Red Team GA evolution failed",
                    reason=str(exc),
                )
                await broadcast_now()

        bg_tasks["red_team"] = asyncio.create_task(_stream_rt())
        return {"started": True, "snapshot": running_snap.model_dump()}

    @app.post("/api/black-swan/run")
    async def run_black_swan(req: BlackSwanRunRequest) -> dict[str, Any]:
        cfg = BlackSwanConfig(**req.model_dump(exclude={"stream"}))
        return await _launch_black_swan(cfg, req.stream)

    @app.post("/api/red-team/run")
    async def run_red_team(req: RedTeamRunRequest) -> dict[str, Any]:
        cfg = RedTeamConfig(**req.model_dump(exclude={"stream"}))
        return await _launch_red_team(cfg, req.stream)

    @app.post("/api/demo/reset", response_model=ConductorSnapshot)
    async def reset_guided_demo() -> ConductorSnapshot:
        for key in ("black_swan", "red_team"):
            task = bg_tasks.get(key)
            if task is not None and not task.done():
                task.cancel()
        engine.start_or_reset_demo()
        return await broadcast_now()

    @app.post("/api/demo/exit", response_model=ConductorSnapshot)
    async def exit_guided_demo() -> ConductorSnapshot:
        engine.exit_demo()
        return await broadcast_now()

    @app.post("/api/demo/step/{step_num}")
    async def run_demo_step(step_num: int, req: DemoStepRequest | None = None) -> dict[str, Any]:
        body = req or DemoStepRequest()
        try:
            res = engine.prepare_demo_step(step_num, execute=body.execute)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        async_action = res.get("async_action")
        async_cfg = res.get("config")
        if async_action == "BLACK_SWAN" and async_cfg is not None:
            launched = await _launch_black_swan(async_cfg, body.stream)
            return {
                "async_started": "BLACK_SWAN" if body.stream else None,
                "snapshot": launched["snapshot"],
            }
        if async_action == "RED_TEAM" and async_cfg is not None:
            launched = await _launch_red_team(async_cfg, body.stream)
            return {
                "async_started": "RED_TEAM" if body.stream else None,
                "snapshot": launched["snapshot"],
            }

        snap = await broadcast_now()
        return {"async_started": None, "snapshot": snap.model_dump()}

    @app.post("/api/guardrails/{guardrail_id}/review", response_model=ConductorSnapshot)
    async def review_guardrail(
        guardrail_id: str, req: GuardrailReviewRequest
    ) -> ConductorSnapshot:
        try:
            engine.review_guardrail(guardrail_id, approve=req.approve)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return await broadcast_now()

    @app.get("/api/audit-logs", response_model=list[AuditLogEntry])
    async def get_audit_logs(
        limit: int = Query(default=200, ge=1, le=500),
        category: str | None = Query(default=None),
        severity: str | None = Query(default=None),
        source: str | None = Query(default=None),
        asset: str | None = Query(default=None),
        search: str | None = Query(default=None),
    ) -> list[AuditLogEntry]:
        return engine.query_audit_logs(
            limit=limit,
            category=category,
            severity=severity,
            source=source,
            asset=asset,
            search=search,
        )

    @app.websocket("/ws/stream")
    async def websocket_stream(ws: WebSocket) -> None:
        await ws_manager.connect(ws)
        try:
            await ws.send_json(
                {"type": "SNAPSHOT", "payload": engine.get_snapshot().model_dump()}
            )
            while True:
                # Keep socket open and support optional ping/step commands
                msg = await ws.receive_text()
                if msg == "PING":
                    await ws.send_text("PONG")
        except WebSocketDisconnect:
            await ws_manager.disconnect(ws)
        except Exception:
            await ws_manager.disconnect(ws)

    frontend_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if frontend_dist.is_dir():
        assets_dir = frontend_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/") or full_path.startswith("ws/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = frontend_dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(frontend_dist / "index.html")

    return app


app = create_app()
