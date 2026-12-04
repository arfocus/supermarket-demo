"""Bridge source: reads the simulator through a foxglove_bridge WebSocket.

No ROS install is needed on this machine. The source connects to the bridge
URL (config bridge.url, or the TWIN_BRIDGE_URL environment variable), speaks
the Foxglove WebSocket protocol (subprotocol foxglove.sdk.v1, or the older
foxglove.websocket.v1) and subscribes to:
  - <image_topic>/compressed per camera, only while a browser shows that camera
    (bridge.camera_subscribe "all" subscribes to every camera). JPEG frames go to
    browsers unchanged; other formats are re-encoded to JPEG.
  - /clock, /tf (map -> <ns>/base_link), and per robot its odom and joint_states.
Video and telemetry use two separate bridge connections, so robot poses are not
queued behind camera frames when the link is saturated.
Messages arrive CDR-encoded and are decoded by sources/cdr.py.
Robot commands are sent as client publications in JSON (needs the bridge's
clientPublish capability). When the bridge goes away the source retries every
2 s; camera tiles show NO SIGNAL until frames return.
"""

from __future__ import annotations

import asyncio
import io
import json
import math
import os
import struct
import time
from typing import Any, Callable

from PIL import Image as PILImage

from . import cdr
from .base import Source

SUBPROTOCOLS = ["foxglove.sdk.v1", "foxglove.websocket.v1"]
DEFAULTS = {
    "url": "ws://<sim-host-address>:8790",
    "label": "sim host",  # how the UI names the bridge's host
    "image_transport": "compressed",  # compressed | raw
    "camera_subscribe": "on_demand",  # on_demand | all
    "pose_topic": "/{ns}/odom",
    "joint_states_topic": "/{ns}/joint_states",
    "goal_topic": "/{ns}/goal_pose",
    "mission_topic": "/{ns}/mission",
    "cmd_vel_topic": "/{ns}/cmd_vel",
    "tf_topic": "/tf",
    "clock_topic": "/clock",
    "stale_after": 5.0,  # seconds without a pose before a robot shows as offline
}
OP_MESSAGE_DATA = 0x01  # server -> client message, and client -> server publish


class _Conn:
    """One bridge WebSocket: its advertised channels and our subscriptions on it."""

    def __init__(self, name: str, wanted: Callable[[], dict[str, tuple[str, str]]]):
        self.name = name
        self.wanted = wanted  # topics to be subscribed now -> (decoder, target)
        self._ids = 0
        self.reset()

    def reset(self) -> None:
        self.ws = None
        self.channels: dict[str, dict[str, Any]] = {}  # topic -> advertised channel
        self.subs: dict[str, int] = {}  # topic -> our subscription id
        self.sub_kind: dict[int, tuple[str, str]] = {}  # subscription id -> (decoder, target id)
        self.client_channels: dict[str, int] = {}  # topic -> our publishing channel id
        self.capabilities: set[str] = set()

    def new_id(self) -> int:
        self._ids += 1
        return self._ids

    async def sync(self) -> None:
        """Subscribe to wanted topics the bridge advertises, and unsubscribe from the rest."""
        if self.ws is None:
            return
        want = {t: k for t, k in self.wanted().items() if t in self.channels}
        drop = [t for t in self.subs if t not in want]
        if drop:
            ids = [self.subs.pop(t) for t in drop]
            for i in ids:
                self.sub_kind.pop(i, None)
            await self.ws.send(json.dumps({"op": "unsubscribe", "subscriptionIds": ids}))
        add = []
        for t, kind in want.items():
            if t not in self.subs:
                sid = self.new_id()
                self.subs[t], self.sub_kind[sid] = sid, kind
                add.append({"id": sid, "channelId": self.channels[t]["id"]})
        if add:
            await self.ws.send(json.dumps({"op": "subscribe", "subscriptions": add}))


class FoxgloveSource(Source):
    name = "bridge"

    async def start(self) -> None:
        self.opts = {**DEFAULTS, **(self.cfg.bridge or {})}
        self.url = os.environ.get("TWIN_BRIDGE_URL") or self.opts["url"]
        # The UI shows this name, never the URL: console screenshots must not reveal the host's address.
        self.label = self.opts["label"]
        self.robot_meta()
        self.hub.source_name = "bridge"
        self.video = _Conn("video", self._wanted_video)
        self.telemetry = _Conn("telemetry", self._wanted_telemetry)
        self.last_pose: dict[str, float] = {}
        self.last_joints: dict[str, float] = {}
        self._build_topic_map()
        self.tasks = [asyncio.create_task(self._run(self.video)), asyncio.create_task(self._run(self.telemetry))]
        self.watch = asyncio.create_task(self._watchdog())
        self.hub.add_event("info", f"Bridge source started · {self.label}", source="system")

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        self.watch.cancel()

    # ---- topic bookkeeping --------------------------------------------------------
    def _build_topic_map(self) -> None:
        """Which topics feed which camera or robot, from the manifest and robot config."""
        suffix = "/compressed" if self.opts["image_transport"] == "compressed" else ""
        self.cam_topics = {}
        for cam in self.scene.cameras:
            t = cam.get("image_topic")
            if t:
                self.cam_topics[cam["id"]] = t if t.endswith("/compressed") else t + suffix
        self.robot_topics: dict[str, tuple[str, str]] = {}  # topic -> (decoder, robot id)
        self.base_frames: dict[str, str] = {}  # tf child frame -> robot id
        for r in self.cfg.robots:
            ns = r.namespace or r.id
            self.robot_topics[r.odom_topic or self.opts["pose_topic"].format(ns=ns)] = ("odom", r.id)
            self.robot_topics[r.joint_states_topic or self.opts["joint_states_topic"].format(ns=ns)] = ("joints", r.id)
            self.base_frames[f"{ns}/base_link"] = r.id

    def _wanted_video(self) -> dict[str, tuple[str, str]]:
        """Camera topics to be subscribed now -> (decoder, camera id)."""
        cams = set(self.cam_topics) if self.opts["camera_subscribe"] == "all" else self.hub.camera_demand()
        want: dict[str, tuple[str, str]] = {}
        for cid in cams:
            t = self.cam_topics.get(cid)
            if t:
                want[t] = ("compressed" if t.endswith("/compressed") else "image", cid)
        return want

    def _wanted_telemetry(self) -> dict[str, tuple[str, str]]:
        """Robot, TF and clock topics -> (decoder, robot id or "")."""
        want = dict(self.robot_topics)
        want[self.opts["tf_topic"]] = ("tf", "")
        want[self.opts["clock_topic"]] = ("clock", "")
        return want

    # ---- connection ---------------------------------------------------------------
    async def _run(self, conn: _Conn) -> None:
        from websockets.asyncio.client import connect

        warned = False
        while True:
            try:
                async with connect(self.url, subprotocols=SUBPROTOCOLS, max_size=None, open_timeout=5,
                                   ping_interval=20) as ws:
                    conn.ws = ws
                    warned = False
                    self.hub.add_event("info", f"Bridge {conn.name} connected · {ws.subprotocol}", source="system")
                    syncer = asyncio.create_task(self._sync_loop(conn))
                    try:
                        async for msg in ws:
                            if isinstance(msg, bytes):
                                self._on_binary(conn, msg)
                            else:
                                await self._on_json(conn, json.loads(msg))
                    finally:
                        syncer.cancel()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # connection refused, reset, bad handshake: retry
                if not warned:
                    self.hub.add_event("warning", f"Bridge {conn.name} unreachable at {self.label} "
                                                  f"({type(e).__name__}); retrying", source="system")
                    warned = True
            conn.reset()
            self.hub.source_connected = False
            await asyncio.sleep(2.0)

    async def _sync_loop(self, conn: _Conn) -> None:
        while True:
            await conn.sync()
            await asyncio.sleep(0.5)

    async def _on_json(self, conn: _Conn, msg: dict[str, Any]) -> None:
        op = msg.get("op")
        if op == "advertise":
            for ch in msg.get("channels", []):
                conn.channels[ch["topic"]] = ch
            await conn.sync()
        elif op == "unadvertise":
            gone = set(msg.get("channelIds", []))
            for t in [t for t, ch in conn.channels.items() if ch["id"] in gone]:
                conn.channels.pop(t)
                sid = conn.subs.pop(t, None)
                if sid is not None:
                    conn.sub_kind.pop(sid, None)
        elif op == "serverInfo":
            conn.capabilities = set(msg.get("capabilities", []))
        elif op == "status" and msg.get("level", 0) >= 2:
            self.hub.add_event("warning", f"Bridge: {msg.get('message')}", source="system")

    def _on_binary(self, conn: _Conn, data: bytes) -> None:
        if not data or data[0] != OP_MESSAGE_DATA:
            return
        sid, _ts = struct.unpack_from("<IQ", data, 1)
        kind = conn.sub_kind.get(sid)
        if kind is None:
            return
        payload = data[13:]
        decoder, target = kind
        try:
            if decoder == "compressed":
                self._on_compressed(target, cdr.compressed_image(payload))
            elif decoder == "image":
                self._on_image(target, cdr.image(payload))
            elif decoder == "odom":
                m = cdr.odometry(payload)
                self._set_pose(target, m["pose"]["position"], m["pose"]["orientation"])
            elif decoder == "joints":
                self._on_joints(target, cdr.joint_state(payload))
            elif decoder == "tf":
                for t in cdr.tf_message(payload):
                    rid = self.base_frames.get(t["child_frame_id"].lstrip("/"))
                    if rid and t["frame_id"].lstrip("/") == self.scene.manifest.get("frame_id", "map"):
                        self._set_pose(rid, t["translation"], t["rotation"])
            elif decoder == "clock":
                self.hub.set_clock(cdr.clock(payload))
        except (struct.error, ValueError, IndexError) as e:
            self.hub.add_event("warning", f"Cannot decode {decoder} message: {e}", source="system")

    # ---- message handlers ---------------------------------------------------------
    def _on_compressed(self, cam_id: str, m: dict[str, Any]) -> None:
        fmt = m["format"].lower()
        if "jpeg" in fmt or "jpg" in fmt:
            self.hub.publish_frame(cam_id, m["data"], m["stamp"])  # passed on as is, no re-encode
        else:
            self._publish_pil(cam_id, PILImage.open(io.BytesIO(m["data"])).convert("RGB"), m["stamp"])
        self.hub.source_connected = True

    def _on_image(self, cam_id: str, m: dict[str, Any]) -> None:
        mode = {"rgb8": "RGB", "bgr8": "BGR", "rgba8": "RGBA", "bgra8": "BGRA", "mono8": "L"}.get(m["encoding"])
        if mode is None:
            return
        # PIL decodes BGR(A) as a raw mode of an RGB(A) image.
        pil_mode = {"BGR": "RGB", "BGRA": "RGBA"}.get(mode, mode)
        img = PILImage.frombuffer(pil_mode, (m["width"], m["height"]), m["data"], "raw", mode, m["step"], 1)
        self._publish_pil(cam_id, img.convert("RGB"), m["stamp"])
        self.hub.source_connected = True

    def _publish_pil(self, cam_id: str, img: PILImage.Image, stamp: float) -> None:
        if img.width > self.cfg.camera_max_width:
            img = img.resize((self.cfg.camera_max_width, round(img.height * self.cfg.camera_max_width / img.width)))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.cfg.camera_jpeg_quality)
        self.hub.publish_frame(cam_id, buf.getvalue(), stamp)

    def _set_pose(self, robot_id: str, p: list[float], q: list[float]) -> None:
        now = time.time()
        if now - self.last_pose.get(robot_id, 0.0) < 0.04:  # odom and tf both arrive at ~30 Hz
            return
        x, y, z, w = q
        yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
        fields: dict[str, Any] = {"pose": {"x": p[0], "y": p[1], "yaw": yaw}}
        if self.hub.robots.get(robot_id, {}).get("status") in (None, "offline"):
            fields["status"] = "online"
        self.last_pose[robot_id] = now
        self.hub.set_robot(robot_id, **fields)
        self.hub.source_connected = True

    def _on_joints(self, robot_id: str, m: dict[str, Any]) -> None:
        now = time.time()
        if now - self.last_joints.get(robot_id, 0.0) < 0.05:
            return
        self.last_joints[robot_id] = now
        joints = dict(self.hub.robots.get(robot_id, {}).get("joints") or {})
        joints.update({n: round(v, 4) for n, v in zip(m["name"], m["position"])})
        self.hub.set_robot(robot_id, joints=joints)

    async def _watchdog(self) -> None:
        """Mark robots offline when their pose stops, and the source disconnected when nothing arrives."""
        while True:
            await asyncio.sleep(1.0)
            now = time.time()
            for rid, t in self.last_pose.items():
                if now - t > self.opts["stale_after"] and self.hub.robots.get(rid, {}).get("status") != "offline":
                    self.hub.set_robot(rid, status="offline")
                    self.hub.add_event("warning", f"{self.hub.robots[rid].get('name', rid)} pose lost",
                                       source=rid, robot_id=rid)
            fresh = any(now - f.wall < 5.0 for f in self.hub.frames.values())
            live = self.video.ws is not None or self.telemetry.ws is not None
            self.hub.source_connected = live and (fresh or any(now - t < 5.0 for t in self.last_pose.values()))

    # ---- commands -----------------------------------------------------------------
    async def _publish(self, topic: str, schema: str, msg: dict[str, Any]) -> None:
        """Publish a JSON message on a ROS topic through the telemetry connection."""
        conn = self.telemetry
        if conn.ws is None:
            raise ConnectionError("bridge not connected")
        if "clientPublish" not in conn.capabilities:
            raise ConnectionError("bridge does not accept client publishing")
        cid = conn.client_channels.get(topic)
        if cid is None:
            cid = conn.client_channels[topic] = conn.new_id()
            await conn.ws.send(json.dumps({"op": "advertise", "channels": [
                {"id": cid, "topic": topic, "encoding": "json", "schemaName": schema}]}))
        await conn.ws.send(struct.pack("<BI", OP_MESSAGE_DATA, cid) + json.dumps(msg).encode())

    async def command(self, robot_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        rc = next((r for r in self.cfg.robots if r.id == robot_id), None)
        if rc is None:
            return {"accepted": False, "message": f"unknown robot {robot_id}"}
        ns, kind = rc.namespace or rc.id, cmd.get("type")
        try:
            if kind == "go_to":
                yaw = float(cmd.get("yaw") or 0.0)
                topic = self.opts["goal_topic"].format(ns=ns)
                await self._publish(topic, "geometry_msgs/msg/PoseStamped", {
                    "header": {"frame_id": self.scene.manifest.get("frame_id", "map"), "stamp": {"sec": 0, "nanosec": 0}},
                    "pose": {"position": {"x": float(cmd["x"]), "y": float(cmd["y"]), "z": 0.0},
                             "orientation": {"x": 0.0, "y": 0.0, "z": math.sin(yaw / 2), "w": math.cos(yaw / 2)}}})
                self.hub.set_robot(robot_id, goal=[cmd["x"], cmd["y"]], mission=f"Go to ({cmd['x']:.1f}, {cmd['y']:.1f})")
            elif kind in ("patrol", "dock"):
                topic = self.opts["mission_topic"].format(ns=ns)
                await self._publish(topic, "std_msgs/msg/String", {"data": json.dumps(cmd)})
                self.hub.set_robot(robot_id, mission="Patrol" if kind == "patrol" else "Return to dock")
            elif kind == "stop":
                topic = self.opts["cmd_vel_topic"].format(ns=ns)
                zero = {"x": 0.0, "y": 0.0, "z": 0.0}
                await self._publish(topic, "geometry_msgs/msg/Twist", {"linear": zero, "angular": zero})
                self.hub.set_robot(robot_id, goal=None, mission="Stopped")
            else:
                return {"accepted": False, "message": f"unknown command type {kind!r}"}
        except ConnectionError as e:
            return {"accepted": False, "message": str(e)}
        return {"accepted": True, "message": f"{kind} sent on {topic}"}
