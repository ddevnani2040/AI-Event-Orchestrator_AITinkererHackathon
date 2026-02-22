"""FastAPI server for The Bouncer web UI.

Routes:
    GET  /              -> index.html
    GET  /map           -> room activity map
    GET  /compare       -> pool comparison page
    GET  /static/*      -> CSS/JS files
    WS   /ws            -> real-time state stream
    POST /api/start     -> begin warmup -> bouncer mode
    POST /api/admit     -> admit current person
    POST /api/reject    -> reject current person
    POST /api/toggle    -> play/pause
    GET  /api/state     -> current full state (poll fallback)
    GET  /api/attendees -> all attendees for comparison
    POST /api/compare   -> run pool comparison simulation
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src.web.engine import SimulationEngine

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="The Bouncer", docs_url=None, redoc_url=None)

# Global engine instance
engine = SimulationEngine()

# Connected WebSocket clients
_clients: set[WebSocket] = set()


async def broadcast(state: dict) -> None:
    """Push state to all connected WebSocket clients."""
    global _clients
    if not _clients:
        return
    data = json.dumps(state)
    disconnected = set()
    for ws in _clients:
        try:
            await ws.send_text(data)
        except Exception:
            disconnected.add(ws)
    _clients -= disconnected


# Wire engine -> broadcast
engine.on_state_changed = broadcast


# --- Static files ---

@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/map")
async def map_page():
    return FileResponse(STATIC_DIR / "map.html")


@app.get("/compare")
async def compare_page():
    return FileResponse(STATIC_DIR / "compare.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# --- WebSocket ---

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    _clients.add(ws)
    logger.info("WebSocket client connected (%d total)", len(_clients))

    # Send current state immediately
    try:
        state = engine.get_full_state()
        await ws.send_text(json.dumps(state))
    except Exception:
        pass

    try:
        while True:
            # Keep connection alive; handle client messages
            data = await ws.receive_text()
            try:
                msg = json.loads(data)
                action = msg.get("action")
                if action == "admit":
                    engine.admit()
                elif action == "reject":
                    engine.reject()
                elif action == "toggle":
                    engine.toggle_pause()
                elif action == "start":
                    asyncio.create_task(_start_engine(msg))
                # Send updated state after action
                await ws.send_text(json.dumps(engine.get_full_state()))
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        _clients.discard(ws)
        logger.info("WebSocket client disconnected (%d remaining)", len(_clients))


# --- REST API ---

@app.post("/api/start")
async def api_start(body: dict | None = None):
    body = body or {}
    asyncio.create_task(_start_engine(body))
    return JSONResponse({"status": "starting"})


@app.post("/api/admit")
async def api_admit():
    ok = engine.admit()
    state = engine.get_full_state()
    await broadcast(state)
    return JSONResponse({"status": "admitted" if ok else "no_action", **state})


@app.post("/api/reject")
async def api_reject():
    ok = engine.reject()
    state = engine.get_full_state()
    await broadcast(state)
    return JSONResponse({"status": "rejected" if ok else "no_action", **state})


@app.post("/api/toggle")
async def api_toggle():
    paused = engine.toggle_pause()
    state = engine.get_full_state()
    await broadcast(state)
    return JSONResponse({"status": "paused" if paused else "playing", **state})


@app.get("/api/state")
async def api_state():
    return JSONResponse(engine.get_full_state())


@app.get("/api/attendees")
async def api_attendees():
    return JSONResponse(engine.get_all_attendees_for_comparison())


@app.post("/api/compare")
async def api_compare(body: dict):
    result = engine.simulate_comparison(
        body["pool_a"],
        body["pool_b"],
        body.get("num_ticks", 10),
    )
    return JSONResponse(result)


# --- Engine lifecycle ---

async def _start_engine(params: dict) -> None:
    """Initialize and start the simulation."""
    try:
        await engine.initialize(
            config_path=params.get("config_path", ""),
            csv_path=params.get("csv_path", ""),
            mock_mode=True,
            auto_seed_count=params.get("auto_seed_count", 30),
            warmup_ticks=params.get("warmup_ticks", 6),
            max_capacity=params.get("max_capacity", 60),
        )
        await broadcast(engine.get_full_state())
        await engine.start()
    except Exception:
        logger.exception("Engine start failed")
