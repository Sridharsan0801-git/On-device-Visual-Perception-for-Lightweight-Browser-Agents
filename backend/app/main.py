"""FastAPI entry point for the local privacy-preserving browser agent."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, HttpUrl

from .config import settings
from .controller import AgentController
from .models import AgentEvent, AgentStatus, BenchmarkResult
from .privacy_audit import canary_leak_self_test


ROOT = Path(__file__).resolve().parents[2]
app = FastAPI(title="On-Device Visual Perception Agent", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.mount("/demos", StaticFiles(directory=ROOT / "demo_pages", html=True), name="demos")


class RunRequest(BaseModel):
    target_url: str = Field(min_length=8, max_length=2048)
    goal: str = Field(min_length=1, max_length=500)
    visible: bool = True
    planner_mode: str = "local_only"
    perception_profile: str = "balanced_cpu"


@dataclass
class RunSession:
    controller: AgentController
    events: list[AgentEvent] = field(default_factory=list)
    subscribers: set[asyncio.Queue[AgentEvent]] = field(default_factory=set)
    task: asyncio.Task[None] | None = None

    async def publish(self, event: AgentEvent) -> None:
        self.events.append(event)
        self.events[:] = self.events[-200:]
        for subscriber in list(self.subscribers):
            try:
                subscriber.put_nowait(event)
            except asyncio.QueueFull:
                pass


sessions: dict[str, RunSession] = {}


@app.get("/api/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "planner_modes": ["local_only", "sanitized_llm"],
            "local_only": settings.local_only, "profiles": ["fast_cpu", "balanced_cpu", "high_accuracy_cpu", "auto_adaptive"],
            "max_steps": 10}


@app.get("/api/privacy/self-test")
async def privacy_self_test() -> dict[str, object]:
    return canary_leak_self_test()


@app.post("/api/runs", status_code=202)
async def start_run(request: RunRequest) -> dict[str, str]:
    if request.planner_mode not in {"local_only", "sanitized_llm", "deterministic", "llm"}:
        raise HTTPException(422, "planner_mode must be local_only or sanitized_llm")
    if request.planner_mode in {"sanitized_llm", "llm"} and settings.local_only:
        raise HTTPException(403, "LOCAL_ONLY is enabled; sanitized LLM planning is disabled")
    if request.perception_profile not in {"fast_cpu", "balanced_cpu", "high_accuracy_cpu", "auto_adaptive"}:
        raise HTTPException(422, "Unsupported CPU perception profile")
    if not request.target_url.startswith(("http://", "https://")):
        raise HTTPException(422, "target_url must use HTTP or HTTPS")
    controller = AgentController(lambda event: session.publish(event))
    controller.run_id = uuid.uuid4().hex[:12]
    session = RunSession(controller)
    sessions[controller.run_id] = session
    session.task = asyncio.create_task(controller.run(request.target_url, request.goal, request.visible,
                                                       request.planner_mode, request.perception_profile))
    return {"run_id": controller.run_id, "events_url": f"/api/runs/{controller.run_id}/events"}


@app.post("/api/runs/{run_id}/stop")
async def stop_run(run_id: str) -> dict[str, str]:
    session = sessions.get(run_id)
    if not session:
        raise HTTPException(404, "Run not found")
    await session.controller.stop()
    return {"status": "STOPPING"}


@app.post("/api/runs/{run_id}/pause")
async def pause_run(run_id: str) -> dict[str, str]:
    session = sessions.get(run_id)
    if not session:
        raise HTTPException(404, "Run not found")
    session.controller.pause()
    await session.publish(AgentEvent(type="status", run_id=run_id, timestamp=time.time(), status=AgentStatus.PAUSED))
    return {"status": "PAUSED"}


@app.post("/api/runs/{run_id}/resume")
async def resume_run(run_id: str) -> dict[str, str]:
    session = sessions.get(run_id)
    if not session:
        raise HTTPException(404, "Run not found")
    session.controller.resume()
    await session.publish(AgentEvent(type="status", run_id=run_id, timestamp=time.time(), status=AgentStatus.RUNNING))
    return {"status": "RUNNING"}


@app.websocket("/api/runs/{run_id}/events")
async def run_events(websocket: WebSocket, run_id: str) -> None:
    session = sessions.get(run_id)
    if not session:
        await websocket.close(code=4404)
        return
    await websocket.accept()
    queue: asyncio.Queue[AgentEvent] = asyncio.Queue(maxsize=100)
    session.subscribers.add(queue)
    try:
        for event in session.events:
            await websocket.send_text(event.model_dump_json())
        while True:
            event = await queue.get()
            await websocket.send_text(event.model_dump_json())
    except WebSocketDisconnect:
        pass
    finally:
        session.subscribers.discard(queue)


@app.get("/api/benchmarks/latest", response_model=BenchmarkResult)
async def latest_benchmark() -> BenchmarkResult:
    adaptive_path = ROOT / "benchmarks" / "results" / "adaptive_latest.json"
    path = adaptive_path if adaptive_path.exists() else ROOT / "benchmarks" / "results" / "latest.json"
    if not path.exists():
        raise HTTPException(404, "No benchmark has been run yet")
    try:
        return BenchmarkResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(500, "Benchmark result does not match the shared schema") from error
