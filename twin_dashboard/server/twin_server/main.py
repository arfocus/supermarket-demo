"""HTTP and WebSocket server for the digital-twin dashboard.

REST:
  GET  /api/config                      source, scene id, robot list, camera list
  GET  /api/scene                       the scene manifest, as loaded
  GET  /api/inventory                   every slot, with its current stock flag
  GET  /api/inventory/summary           stock fill per aisle and per shelf
  GET  /api/robots                      live robot state
  POST /api/robots/{id}/commands        body: a command dict (see sources/base.py)
  GET  /api/events                      recent events, newest first
  GET  /api/cameras/{id}/snapshot.jpg   latest frame of one camera
  GET  /api/cameras/{id}/mjpeg?fps=5    MJPEG stream of one camera
WebSocket:
  /ws/state    JSON: one "hello" snapshot, then "tick", "event" and "inventory" messages
  /ws/cameras  client sends {"subscribe": {camera_id: fps}}; server sends binary
               frames: 4-byte little-endian header length, JSON header
               {id, seq, stamp}, then the JPEG bytes
The built frontend (web/dist) is served at /.

Run: python -m twin_server.main --config ../config/mock.yaml
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import struct
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import Config, apply_manifest_robots, load_config
from .hub import Hub
from .scene import Scene
from .sources.base import COMMAND_TYPES, Source


def make_source(cfg: Config, scene: Scene, hub: Hub) -> Source:
    if cfg.source == "mock":
        from .sources.mock import MockSource

        return MockSource(cfg, scene, hub)
    if cfg.source == "bridge":
        from .sources.foxglove_ws import FoxgloveSource

        return FoxgloveSource(cfg, scene, hub)
    if cfg.source == "ros2":
        from .sources.ros2 import Ros2Source

        return Ros2Source(cfg, scene, hub)
    raise SystemExit(f"unknown source {cfg.source!r} (expected mock, bridge or ros2)")


def create_app(cfg: Config) -> FastAPI:
    scene = Scene(cfg.scene_dir)
    apply_manifest_robots(cfg, scene.manifest)
    hub = Hub()
    source = make_source(cfg, scene, hub)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        hub.bind_loop(asyncio.get_running_loop())
        await source.start()
        ticker = asyncio.create_task(hub.state_loop(hz=20.0))
        yield
        ticker.cancel()
        await source.stop()

    app = FastAPI(title="Twin Dashboard", lifespan=lifespan)

    @app.get("/api/config")
    def get_config() -> dict[str, Any]:
        m = scene.manifest
        return {"source": cfg.source, "live": cfg.source != "mock", "scene_id": m.get("scene_id"), "frame_id": m.get("frame_id", "map"),
                "cameras": [{"id": c["id"], "name": c.get("name", c["id"])} for c in scene.cameras],
                "robots": [r.__dict__ for r in cfg.robots], "camera_max_fps": cfg.camera_max_fps}

    @app.get("/api/scene")
    def get_scene() -> dict[str, Any]:
        return scene.manifest

    @app.get("/api/inventory")
    def get_inventory() -> list[dict[str, Any]]:
        return scene.inventory

    @app.get("/api/inventory/summary")
    def get_summary() -> dict[str, Any]:
        return scene.summary()

    @app.get("/api/robots")
    def get_robots() -> list[dict[str, Any]]:
        return list(hub.robots.values())

    @app.post("/api/robots/{robot_id}/commands")
    async def post_command(robot_id: str, cmd: dict[str, Any] = Body(...)) -> dict[str, Any]:
        if robot_id not in hub.robots:
            raise HTTPException(404, f"unknown robot {robot_id}")
        if cmd.get("type") not in COMMAND_TYPES:
            raise HTTPException(400, f"type must be one of {', '.join(COMMAND_TYPES)}")
        if cmd["type"] == "go_to" and not all(isinstance(cmd.get(k), (int, float)) for k in ("x", "y")):
            raise HTTPException(400, "go_to needs numeric x and y")
        res = await source.command(robot_id, cmd)
        name = hub.robots[robot_id].get("name", robot_id)
        hub.add_event("info" if res["accepted"] else "warning",
                      f"Command {cmd['type']} → {name}: {res['message']}", source="operator", robot_id=robot_id)
        return res

    @app.get("/api/events")
    def get_events(limit: int = 100) -> list[dict[str, Any]]:
        return list(hub.events)[:limit]

    @app.get("/api/cameras/{cam_id}/snapshot.jpg")
    def snapshot(cam_id: str) -> Response:
        f = hub.frames.get(cam_id)
        if f is None:
            raise HTTPException(404, "no frame yet")
        return Response(f.jpeg, media_type="image/jpeg")

    @app.get("/api/cameras/{cam_id}/mjpeg")
    async def mjpeg(cam_id: str, fps: float = 5.0) -> StreamingResponse:
        if scene.camera(cam_id) is None:
            raise HTTPException(404, "unknown camera")

        async def gen():
            last = 0
            while True:
                f = hub.frames.get(cam_id)
                if f and f.seq != last:
                    last = f.seq
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                           + str(len(f.jpeg)).encode() + b"\r\n\r\n" + f.jpeg + b"\r\n")
                await asyncio.sleep(1.0 / max(0.5, min(fps, cfg.camera_max_fps)))

        return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")

    @app.websocket("/ws/state")
    async def ws_state(ws: WebSocket) -> None:
        await ws.accept()
        q = hub.subscribe()
        try:
            await ws.send_json({"type": "hello", "source": cfg.source, "connected": hub.source_connected,
                                "robots": list(hub.robots.values()), "events": list(hub.events)[:100],
                                "summary": scene.summary(), "clock": hub.clock, "t": time.time()})
            while True:
                await ws.send_json(await q.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unsubscribe(q)

    @app.websocket("/ws/cameras")
    async def ws_cameras(ws: WebSocket) -> None:
        await ws.accept()
        wanted: dict[str, float] = {}
        sent_seq: dict[str, int] = {}
        sent_at: dict[str, float] = {}

        async def reader() -> None:
            while True:
                msg = json.loads(await ws.receive_text())
                if "subscribe" in msg:
                    wanted.clear()
                    wanted.update({k: min(float(v), cfg.camera_max_fps) for k, v in msg["subscribe"].items()})
                    hub.set_camera_wants(id(ws), set(wanted))

        read_task = asyncio.create_task(reader())
        try:
            while not read_task.done():
                await hub.wait_frame(0.25)
                now = time.time()
                for cam_id, fps in list(wanted.items()):
                    f = hub.frames.get(cam_id)
                    if f is None or f.seq == sent_seq.get(cam_id) or now - sent_at.get(cam_id, 0) < 1.0 / max(fps, 0.1):
                        continue
                    if now - f.wall > 5.0:
                        continue  # a stale frame from a feed that stopped: the tile shows NO SIGNAL instead
                    header = json.dumps({"id": cam_id, "seq": f.seq, "stamp": f.stamp}).encode()
                    await ws.send_bytes(struct.pack("<I", len(header)) + header + f.jpeg)
                    sent_seq[cam_id], sent_at[cam_id] = f.seq, now
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.set_camera_wants(id(ws), None)
            read_task.cancel()
            if read_task.done() and not read_task.cancelled():
                read_task.exception()  # consumed so a disconnect is not logged as an unhandled error

    if cfg.web_dist.exists():
        app.mount("/assets", StaticFiles(directory=cfg.web_dist / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str) -> FileResponse:
            # Every non-API path gets index.html so client-side routes survive a reload.
            f = cfg.web_dist / path
            return FileResponse(f if path and f.is_file() else cfg.web_dist / "index.html")

    return app


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=os.environ.get("TWIN_CONFIG"))
    args = ap.parse_args()
    cfg = load_config(args.config)
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="info", ws_ping_interval=20)


if __name__ == "__main__":
    main()
