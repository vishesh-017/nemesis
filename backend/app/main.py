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

from .delta_client import DeltaExchangeClient
from .models import (
    AuditRecord,
    CapitalConfigUpdate,
    RiskLimitsUpdate,
    SlotCreateRequest,
    SlotUpdateRequest,
    StressTestRequest,
    StressTestResult,
    TerminalStateSnapshot,
    TradeEvaluationRequest,
    TradeEvaluationResult,
    WebhookSignalPayload,
)
from .risk_engine import NemesisRiskEngine


class ConnectionManager:
    """Manages active WebSocket clients for real-time Delta market & risk broadcasts."""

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

    async def broadcast(self, snapshot: TerminalStateSnapshot) -> None:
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


class ExecuteActionRequest(BaseModel):
    mode: Literal["PAPER", "LIVE_DELTA"] = "PAPER"
    include_hedge: bool = False


def create_app(
    db_path: str | Path | None = None,
    delta_client: DeltaExchangeClient | None = None,
    enable_background_sync: bool = True,
) -> FastAPI:
    resolved_db = Path(
        db_path
        or os.environ.get("NEMESIS_DB_PATH")
        or str(Path(__file__).resolve().parent.parent / "data" / "nemesis.db")
    )
    engine = NemesisRiskEngine(resolved_db, delta_client=delta_client)
    ws_manager = ConnectionManager()
    sync_task: asyncio.Task[Any] | None = None

    async def broadcast_now() -> TerminalStateSnapshot:
        snap = engine.get_snapshot()
        await ws_manager.broadcast(snap)
        return snap

    async def live_sync_loop() -> None:
        tick = 0
        try:
            await engine.sync_delta_market_and_account(include_candles=True)
            await broadcast_now()
        except Exception:
            pass

        while True:
            try:
                await asyncio.sleep(3.0)
                tick += 1
                include_candles = (tick % 10 == 0)
                await engine.sync_delta_market_and_account(include_candles=include_candles)
                await broadcast_now()
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(2.0)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal sync_task
        if enable_background_sync:
            sync_task = asyncio.create_task(live_sync_loop())
        try:
            yield
        finally:
            if sync_task is not None and not sync_task.done():
                sync_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sync_task
            engine.db.close()

    app = FastAPI(
        title="NEMESIS — Live Delta Exchange Portfolio Risk Governor",
        description="Real-time pre-trade correlation, L2 orderbook slippage, and automated hedging gateway for Delta Exchange.",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.engine = engine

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
            "delta_auth_connected": bool(engine.auth_state.get("connected")),
            "delta_base_url": engine.delta.creds.base_url,
        }

    @app.get("/api/state", response_model=TerminalStateSnapshot)
    async def get_state() -> TerminalStateSnapshot:
        return engine.get_snapshot()

    @app.post("/api/sync", response_model=TerminalStateSnapshot)
    async def force_sync() -> TerminalStateSnapshot:
        await engine.sync_delta_market_and_account(include_candles=True)
        return await broadcast_now()

    @app.patch("/api/capital", response_model=TerminalStateSnapshot)
    async def update_capital(req: CapitalConfigUpdate) -> TerminalStateSnapshot:
        engine.update_capital(req)
        return await broadcast_now()

    @app.patch("/api/limits", response_model=TerminalStateSnapshot)
    async def update_limits(req: RiskLimitsUpdate) -> TerminalStateSnapshot:
        engine.update_limits(req)
        return await broadcast_now()

    @app.post("/api/positions", response_model=TerminalStateSnapshot)
    async def add_position(req: SlotCreateRequest) -> TerminalStateSnapshot:
        try:
            engine.create_slot(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return await broadcast_now()

    @app.patch("/api/positions/{slot_id}", response_model=TerminalStateSnapshot)
    async def update_position(slot_id: str, req: SlotUpdateRequest) -> TerminalStateSnapshot:
        try:
            engine.update_slot(slot_id, req)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return await broadcast_now()

    @app.delete("/api/positions/{slot_id}", response_model=TerminalStateSnapshot)
    async def remove_position(slot_id: str) -> TerminalStateSnapshot:
        engine.delete_slot(slot_id)
        return await broadcast_now()

    @app.post("/api/evaluate")
    async def evaluate_order(req: TradeEvaluationRequest) -> dict[str, Any]:
        try:
            ev: TradeEvaluationResult = await engine.evaluate_signal(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snap = await broadcast_now()
        return {"evaluation": ev.model_dump(), "snapshot": snap.model_dump()}

    @app.post("/api/bots/scan")
    async def scan_bots() -> dict[str, Any]:
        ev = await engine.scan_live_candle_signal()
        snap = await broadcast_now()
        return {"evaluation": ev.model_dump(), "snapshot": snap.model_dump()}

    @app.post("/api/webhook/signal")
    async def webhook_signal(req: WebhookSignalPayload) -> dict[str, Any]:
        try:
            ev = await engine.ingest_webhook_signal(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snap = await broadcast_now()
        return {"evaluation": ev.model_dump(), "snapshot": snap.model_dump()}

    @app.post("/api/execute/{evaluation_id}")
    async def execute_decision(evaluation_id: str, req: ExecuteActionRequest) -> dict[str, Any]:
        try:
            ev = await engine.execute_evaluation_action(
                evaluation_id, mode=req.mode, include_hedge=req.include_hedge
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snap = await broadcast_now()
        return {"evaluation": ev.model_dump(), "snapshot": snap.model_dump()}

    @app.post("/api/stress-test")
    async def run_stress(req: StressTestRequest) -> dict[str, Any]:
        res: StressTestResult = engine.run_stress_test(req)
        snap = await broadcast_now()
        return {"stress_test": res.model_dump(), "snapshot": snap.model_dump()}

    @app.get("/api/audit-logs", response_model=list[AuditRecord])
    async def audit_logs(
        limit: int = Query(default=60, ge=1, le=200),
        category: str | None = Query(default=None),
    ) -> list[AuditRecord]:
        return engine.db.recent_audits(limit=limit, category=category)

    @app.post("/api/reset", response_model=TerminalStateSnapshot)
    async def reset() -> TerminalStateSnapshot:
        engine.reset_workspace()
        return await broadcast_now()

    @app.websocket("/ws/stream")
    async def websocket_stream(ws: WebSocket) -> None:
        await ws_manager.connect(ws)
        try:
            await ws.send_json({"type": "SNAPSHOT", "payload": engine.get_snapshot().model_dump()})
            while True:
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
