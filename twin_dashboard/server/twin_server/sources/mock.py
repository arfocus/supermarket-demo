"""In-process mock source: no ROS, no simulator, runs anywhere.

It steps a MockWorld at 20 Hz and renders every manifest camera with the
software CCTV renderer at mock.camera_fps. Rendering runs in a thread pool
so the event loop stays responsive.

Options (config key "mock"):
  camera_fps            frames per second per camera (default 5)
  frame_width/height    rendered frame size in pixels (default 640 x 360)
  default_missions      {robot_id: "patrol" | "idle"} applied at start
  stock_events, stock_event_period, motion_events, motion_event_period, seed
"""

from __future__ import annotations

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .base import Source
from .mock_render import CctvRenderer
from .mock_world import MockWorld


class MockSource(Source):
    name = "mock"

    async def start(self) -> None:
        opts = self.cfg.mock
        self.world = MockWorld(self.scene, self.cfg.robots, opts)
        self.robot_meta()
        self.hub.source_name, self.hub.source_connected = "mock", True
        w, h = int(opts.get("frame_width", 640)), int(opts.get("frame_height", 360))
        self.renderer = CctvRenderer(self.scene.manifest, self.scene.inventory, w, h, self.cfg.camera_jpeg_quality)
        self.pool = ThreadPoolExecutor(max_workers=int(opts.get("render_threads", 2)), thread_name_prefix="cctv")
        for rid, mission in (opts.get("default_missions") or {}).items():
            if mission != "idle":
                self.world.command(rid, {"type": mission})
        self._publish_robots()
        self.t0 = time.time()
        self.tasks = [asyncio.create_task(self._sim_loop()), asyncio.create_task(self._camera_loop())]
        self.hub.add_event("info", f"Mock source online · {len(self.scene.cameras)} cameras, "
                                   f"{len(self.cfg.robots)} robots", source="system")

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        self.pool.shutdown(wait=False, cancel_futures=True)

    async def command(self, robot_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.world.command(robot_id, cmd)
        self._publish_robots()
        return {"accepted": ok, "message": msg}

    def _publish_robots(self) -> None:
        for rid, r in self.world.robots.items():
            self.hub.set_robot(rid, **r.state())

    async def _sim_loop(self) -> None:
        dt = 0.05
        while True:
            await asyncio.sleep(dt)
            for ev in self.world.step(dt):
                item = ev.pop("item", None)
                self.hub.add_event(ev.pop("level"), ev.pop("message"), **ev)
                if item is not None:
                    self.hub.inventory_changed([item], self.scene.summary())
            self._publish_robots()
            self.hub.set_clock(time.time() - self.t0)

    async def _camera_loop(self) -> None:
        """Render every camera once per period. A slow round delays the next one, so renders never queue up."""
        period = 1.0 / float(self.cfg.mock.get("camera_fps", 5))
        loop = asyncio.get_running_loop()
        while True:
            t = time.time()
            robots = [{**r.state(), "color": r.cfg.color, "kind": r.cfg.kind, "payload": r.cfg.payload} for r in self.world.robots.values()]
            jobs = [loop.run_in_executor(self.pool, self._render_one, cam, robots) for cam in self.scene.cameras]
            await asyncio.gather(*jobs)
            await asyncio.sleep(max(0.0, period - (time.time() - t)))

    def _render_one(self, cam: dict[str, Any], robots: list[dict[str, Any]]) -> None:
        jpeg = self.renderer.render(cam, robots)
        self.hub.publish_frame(cam["id"], jpeg)
