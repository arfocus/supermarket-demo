"""Live state shared between data sources and browser connections.

A data source (mock or ROS 2) writes into the Hub: camera JPEG frames, robot
state, events, stock changes and the sim clock. WebSocket handlers read from
it. Sources may call the Hub from other threads (the ROS executor, the mock
renderer pool); every method that reaches asyncio objects hops onto the event
loop with call_soon_threadsafe.
"""

from __future__ import annotations

import asyncio
import itertools
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any


# Matches ws(s):// and http(s):// URLs and bare IPv4 addresses, with an optional port.
_ADDRESS = re.compile(r"\b(?:wss?|https?)://\S+|\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")


@dataclass
class Frame:
    seq: int
    stamp: float  # source time of the image, seconds (sim time when available)
    wall: float  # wall-clock time the server received the frame, seconds
    jpeg: bytes


class Hub:
    def __init__(self) -> None:
        self.frames: dict[str, Frame] = {}
        self.robots: dict[str, dict[str, Any]] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=300)
        self.clock: float | None = None
        self.source_name = "none"
        self.source_connected = False
        self._seq = itertools.count(1)
        self._event_ids = itertools.count(1)
        self._lock = threading.Lock()
        self._dirty_robots: set[str] = set()
        self._subs: set[asyncio.Queue] = set()
        # Cameras each /ws/cameras connection currently shows, keyed by connection. Sources may
        # read camera_demand() to subscribe only to feeds someone is watching.
        self._camera_wants: dict[int, set[str]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        # Resolved and replaced whenever any camera gets a new frame, so every stream loop wakes.
        self._frame_future: asyncio.Future | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self._frame_future = loop.create_future()

    # ---- camera frames -------------------------------------------------
    def publish_frame(self, cam_id: str, jpeg: bytes, stamp: float | None = None) -> None:
        now = time.time()
        self.frames[cam_id] = Frame(next(self._seq), stamp if stamp is not None else now, now, jpeg)
        if self.loop:
            self.loop.call_soon_threadsafe(self._wake_frame_waiters)

    def _wake_frame_waiters(self) -> None:
        assert self.loop is not None
        fut, self._frame_future = self._frame_future, self.loop.create_future()
        if fut is not None and not fut.done():
            fut.set_result(None)

    def set_camera_wants(self, conn: int, cams: set[str] | None) -> None:
        if cams is None:
            self._camera_wants.pop(conn, None)
        else:
            self._camera_wants[conn] = set(cams)

    def camera_demand(self) -> set[str]:
        """Union of the cameras every connected browser is showing."""
        return set().union(*self._camera_wants.values()) if self._camera_wants else set()

    async def wait_frame(self, timeout: float) -> None:
        """Sleep until any camera gets a new frame, or timeout seconds pass."""
        assert self._frame_future is not None
        try:
            await asyncio.wait_for(asyncio.shield(self._frame_future), timeout)
        except asyncio.TimeoutError:
            pass

    # ---- robots ----------------------------------------------------------
    def set_robot(self, robot_id: str, **fields: Any) -> None:
        """Merge fields into a robot's state. Changes go out on the next state tick."""
        with self._lock:
            r = self.robots.setdefault(robot_id, {"id": robot_id})
            r.update(fields)
            r["updated"] = time.time()
            self._dirty_robots.add(robot_id)

    def take_dirty_robots(self) -> list[dict[str, Any]]:
        with self._lock:
            out = [dict(self.robots[i]) for i in self._dirty_robots if i in self.robots]
            self._dirty_robots.clear()
        return out

    # ---- events, inventory, clock -----------------------------------------
    def add_event(self, level: str, message: str, source: str = "system", **extra: Any) -> dict[str, Any]:
        """Record an alert/event (level: info | warning | critical) and push it to every client.

        IP addresses and ws:// URLs are masked: the event feed is shown on screen and in recordings.
        """
        message = _ADDRESS.sub("<address>", message)
        ev = {"id": next(self._event_ids), "t": time.time(), "level": level,
              "source": source, "message": message, **extra}
        self.events.appendleft(ev)
        self.broadcast({"type": "event", "event": ev})
        return ev

    def inventory_changed(self, items: list[dict[str, Any]], summary: dict[str, Any]) -> None:
        self.broadcast({"type": "inventory", "items": items, "summary": summary})

    def set_clock(self, t: float) -> None:
        self.clock = t

    # ---- subscribers -----------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def broadcast(self, msg: dict[str, Any]) -> None:
        """Queue msg for every state subscriber. Safe to call from any thread."""
        if self.loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._fanout(msg)
        else:
            self.loop.call_soon_threadsafe(self._fanout, msg)

    def _fanout(self, msg: dict[str, Any]) -> None:
        for q in list(self._subs):
            if q.full():
                # A stalled client drops its oldest message, so one slow browser never blocks the others.
                q.get_nowait()
            q.put_nowait(msg)

    async def state_loop(self, hz: float = 10.0) -> None:
        """Push changed robots and the clock to subscribers at a fixed rate."""
        while True:
            await asyncio.sleep(1.0 / hz)
            robots = self.take_dirty_robots()
            msg: dict[str, Any] = {"type": "tick", "t": time.time(), "clock": self.clock,
                                   "source": self.source_name, "connected": self.source_connected}
            if robots:
                msg["robots"] = robots
            self._fanout(msg)
