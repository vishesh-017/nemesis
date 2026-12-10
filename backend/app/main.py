from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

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


def create_app(db_path: str | Path | None = None) -> FastAPI:
    resolved_db = Path(
        db_path
        or os.environ.get(
            "CONDUCTOR_DB_PATH",
            str(Path(__file__).resolve().parent.parent / "data" / "conductor.db"),
        )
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
        while True:
            try:
                interval = max(0.2, 1.0 / max(engine.sim_speed, 0.5))
                await asyncio.sleep(interval)
                if engine.sim_running:
                    snap = engine.step_tick(force=False)
                    await ws_manager.broadcast_snapshot(snap)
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
        title="CONDUCTOR Control Tower API",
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
            "product": "CONDUCTOR",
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

    @app.post("/api/black-swan/run")
    async def run_black_swan(req: BlackSwanRunRequest) -> dict[str, Any]:
        cfg = BlackSwanConfig(**req.model_dump(exclude={"stream"}))
        prior = bg_tasks.get("black_swan")
        if prior is not None and not prior.done():
            prior.cancel()

        if not req.stream:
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

    @app.post("/api/red-team/run")
    async def run_red_team(req: RedTeamRunRequest) -> dict[str, Any]:
        cfg = RedTeamConfig(**req.model_dump(exclude={"stream"}))
        prior = bg_tasks.get("red_team")
        if prior is not None and not prior.done():
            prior.cancel()

        if not req.stream:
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

    return app


app = create_app()
