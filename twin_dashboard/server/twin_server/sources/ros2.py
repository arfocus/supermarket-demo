"""ROS 2 source: consumes the simulator's topics over DDS.

Needs a sourced ROS 2 environment (rclpy importable). The simulator and this
server must share a DDS domain and discover each other, which on one LAN works
with the default multicast discovery. The domain is ROS_DOMAIN_ID if set, else
the manifest's ros.domain_id, else 0.

Per manifest camera it subscribes to image_topic (sensor_msgs/Image), or to
image_topic + "/compressed" (sensor_msgs/CompressedImage) when
ros2.image_transport is "compressed". Frames are re-encoded to JPEG, at most
cameras.max_fps per camera. With ros2.camera_subscribe "on_demand" (default),
a camera is subscribed only while a browser shows it, because raw feeds from
every camera can exceed the LAN bandwidth. It also reads /clock and, per
robot, a pose topic (nav_msgs/Odometry by default).

Commands are published as placeholders a robot stack can pick up:
go_to -> geometry_msgs/PoseStamped on goal_topic; patrol and dock ->
std_msgs/String (JSON) on mission_topic; stop -> zero Twist on cmd_vel_topic.
Per robot, sensor_msgs/JointState on joint_states_topic animates its 3D model.
Topic templates take {ns}, the robot's namespace.
"""

from __future__ import annotations

import asyncio
import io
import json
import math
import os
import threading
import time
from typing import Any

from PIL import Image as PILImage

from .base import Source

DEFAULTS = {
    "pose_topic": "/{ns}/odom",
    "pose_type": "odometry",  # odometry | pose_stamped
    "joint_states_topic": "/{ns}/joint_states",  # sensor_msgs/JointState with URDF joint names
    "goal_topic": "/{ns}/goal_pose",
    "mission_topic": "/{ns}/mission",
    "cmd_vel_topic": "/{ns}/cmd_vel",
    "clock_topic": "/clock",
    "stale_after": 3.0,  # seconds without a pose before a robot shows as offline
    "image_transport": "raw",  # raw | compressed
    "camera_subscribe": "on_demand",  # on_demand | all
}


class Ros2Source(Source):
    name = "ros2"

    async def start(self) -> None:
        import rclpy
        from rclpy.executors import SingleThreadedExecutor

        self.opts = {**DEFAULTS, **self.cfg.ros2}
        self.robot_meta()
        self.hub.source_name = "ros2"
        rclpy.init(domain_id=self._domain_id())
        self.node = rclpy.create_node(self.opts.get("node_name", "twin_dashboard_server"))
        self._last_encode: dict[str, float] = {}
        self._last_pose: dict[str, float] = {}
        self._pubs: dict[tuple[str, str], Any] = {}
        self._setup_cameras()
        self._setup_robots()
        self._setup_clock()
        # A single spin thread runs every callback, images and poses alike.
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)
        self.thread = threading.Thread(target=self.executor.spin, daemon=True, name="ros2-spin")
        self.thread.start()
        self.watch = asyncio.create_task(self._watchdog())
        self.hub.add_event("info", f"ROS 2 source started · domain {self._domain_id()} · "
                                   f"{len(self.scene.cameras)} camera topics", source="system")

    def _domain_id(self) -> int:
        env = os.environ.get("ROS_DOMAIN_ID")
        if env:
            return int(env)
        return int(self.scene.manifest.get("ros", {}).get("domain_id", 0))

    async def stop(self) -> None:
        import rclpy

        self.watch.cancel()
        self.executor.shutdown()
        self.node.destroy_node()
        rclpy.try_shutdown()

    # ---- cameras -----------------------------------------------------------
    def _setup_cameras(self) -> None:
        self._cam_subs: dict[str, Any] = {}
        if self.opts["camera_subscribe"] == "all":
            self._sync_cameras({c["id"] for c in self.scene.cameras})

    def _sync_cameras(self, wanted: set[str]) -> None:
        """Create subscriptions for wanted cameras and drop the rest."""
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import CompressedImage, Image

        for cid in list(self._cam_subs):
            if cid not in wanted:
                self.node.destroy_subscription(self._cam_subs.pop(cid))
        for cam in self.scene.cameras:
            cid, topic = cam["id"], cam.get("image_topic")
            if cid not in wanted or cid in self._cam_subs or not topic:
                continue
            if self.opts["image_transport"] == "compressed" and not topic.endswith("/compressed"):
                topic += "/compressed"
            if topic.endswith("/compressed"):
                self._cam_subs[cid] = self.node.create_subscription(
                    CompressedImage, topic, lambda m, c=cid: self._on_compressed(c, m), qos_profile_sensor_data)
            else:
                self._cam_subs[cid] = self.node.create_subscription(
                    Image, topic, lambda m, c=cid: self._on_image(c, m), qos_profile_sensor_data)

    def _due(self, cam_id: str) -> bool:
        """True when cam_id's last encoded frame is older than 1 / max_fps."""
        now = time.time()
        if now - self._last_encode.get(cam_id, 0.0) < 1.0 / self.cfg.camera_max_fps:
            return False
        self._last_encode[cam_id] = now
        return True

    def _on_image(self, cam_id: str, msg) -> None:
        if not self._due(cam_id):
            return
        mode = {"rgb8": "RGB", "bgr8": "BGR", "rgba8": "RGBA", "bgra8": "BGRA", "mono8": "L"}.get(msg.encoding)
        if mode is None:
            return
        # PIL decodes BGR(A) as a raw mode of an RGB(A) image.
        pil_mode = {"BGR": "RGB", "BGRA": "RGBA"}.get(mode, mode)
        img = PILImage.frombuffer(pil_mode, (msg.width, msg.height), bytes(msg.data), "raw", mode, msg.step, 1)
        self._publish(cam_id, img.convert("RGB"), _stamp(msg.header.stamp))

    def _on_compressed(self, cam_id: str, msg) -> None:
        if not self._due(cam_id):
            return
        data = bytes(msg.data)
        if "jpeg" in msg.format.lower() or "jpg" in msg.format.lower():
            self.hub.publish_frame(cam_id, data, _stamp(msg.header.stamp))
        else:
            self._publish(cam_id, PILImage.open(io.BytesIO(data)).convert("RGB"), _stamp(msg.header.stamp))

    def _publish(self, cam_id: str, img: PILImage.Image, stamp: float) -> None:
        if img.width > self.cfg.camera_max_width:
            img = img.resize((self.cfg.camera_max_width, round(img.height * self.cfg.camera_max_width / img.width)))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.cfg.camera_jpeg_quality)
        self.hub.publish_frame(cam_id, buf.getvalue(), stamp)
        self.hub.source_connected = True

    # ---- robots ------------------------------------------------------------
    def _setup_robots(self) -> None:
        from geometry_msgs.msg import PoseStamped
        from nav_msgs.msg import Odometry
        from sensor_msgs.msg import JointState

        self._last_joints: dict[str, float] = {}
        for r in self.cfg.robots:
            js = r.joint_states_topic or self.opts["joint_states_topic"].format(ns=r.namespace or r.id)
            self.node.create_subscription(JointState, js, lambda m, i=r.id: self._on_joints(i, m), 10)
            topic = r.odom_topic or self.opts["pose_topic"].format(ns=r.namespace or r.id)
            if self.opts["pose_type"] == "pose_stamped":
                self.node.create_subscription(PoseStamped, topic, lambda m, i=r.id: self._on_pose(i, m.pose), 10)
            else:
                self.node.create_subscription(Odometry, topic, lambda m, i=r.id: self._on_pose(i, m.pose.pose), 10)

    def _on_joints(self, robot_id: str, msg) -> None:
        """Merge named joint positions into the robot state, at most 20 times a second."""
        now = time.time()
        if now - self._last_joints.get(robot_id, 0.0) < 0.05:
            return
        self._last_joints[robot_id] = now
        joints = dict(self.hub.robots.get(robot_id, {}).get("joints") or {})
        joints.update({n: round(p, 4) for n, p in zip(msg.name, msg.position)})
        self.hub.set_robot(robot_id, joints=joints)

    def _on_pose(self, robot_id: str, pose) -> None:
        q = pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        first = robot_id not in self._last_pose
        self._last_pose[robot_id] = time.time()
        fields: dict[str, Any] = {"pose": {"x": pose.position.x, "y": pose.position.y, "yaw": yaw}}
        if first or self.hub.robots.get(robot_id, {}).get("status") == "offline":
            fields["status"] = "online"
        self.hub.set_robot(robot_id, **fields)

    async def _watchdog(self) -> None:
        """Mark robots offline when their pose topic goes quiet."""
        while True:
            await asyncio.sleep(1.0)
            if self.opts["camera_subscribe"] != "all":
                self._sync_cameras(self.hub.camera_demand())
            now = time.time()
            for rid, t in self._last_pose.items():
                if now - t > self.opts["stale_after"] and self.hub.robots.get(rid, {}).get("status") != "offline":
                    self.hub.set_robot(rid, status="offline")
                    self.hub.add_event("warning", f"{self.hub.robots[rid].get('name', rid)} pose lost",
                                       source=rid, robot_id=rid)
            fresh = [f for f in self.hub.frames.values() if now - f.wall < 5.0]
            self.hub.source_connected = bool(fresh) or any(now - t < 5.0 for t in self._last_pose.values())

    def _setup_clock(self) -> None:
        from rosgraph_msgs.msg import Clock

        self.node.create_subscription(Clock, self.opts["clock_topic"],
                                      lambda m: self.hub.set_clock(_stamp(m.clock)), 10)

    # ---- commands ----------------------------------------------------------
    def _pub(self, msg_type, topic: str):
        key = (msg_type.__name__, topic)
        if key not in self._pubs:
            self._pubs[key] = self.node.create_publisher(msg_type, topic, 10)
        return self._pubs[key]

    async def command(self, robot_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        from geometry_msgs.msg import PoseStamped, Twist
        from std_msgs.msg import String

        rc = next((r for r in self.cfg.robots if r.id == robot_id), None)
        if rc is None:
            return {"accepted": False, "message": f"unknown robot {robot_id}"}
        ns = rc.namespace or rc.id
        kind = cmd.get("type")
        if kind == "go_to":
            msg = PoseStamped()
            msg.header.frame_id = self.scene.manifest.get("frame_id", "map")
            msg.header.stamp = self.node.get_clock().now().to_msg()
            msg.pose.position.x, msg.pose.position.y = float(cmd["x"]), float(cmd["y"])
            yaw = float(cmd.get("yaw") or 0.0)
            msg.pose.orientation.z, msg.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
            topic = self.opts["goal_topic"].format(ns=ns)
            self._pub(PoseStamped, topic).publish(msg)
            self.hub.set_robot(robot_id, goal=[cmd["x"], cmd["y"]], mission=f"Go to ({cmd['x']:.1f}, {cmd['y']:.1f})")
        elif kind in ("patrol", "dock"):
            topic = self.opts["mission_topic"].format(ns=ns)
            self._pub(String, topic).publish(String(data=json.dumps(cmd)))
            self.hub.set_robot(robot_id, mission="Patrol" if kind == "patrol" else "Return to dock")
        elif kind == "stop":
            topic = self.opts["cmd_vel_topic"].format(ns=ns)
            self._pub(Twist, topic).publish(Twist())
            self.hub.set_robot(robot_id, goal=None, mission="Stopped")
        else:
            return {"accepted": False, "message": f"unknown command type {kind!r}"}
        return {"accepted": True, "message": f"{kind} sent on {topic}"}


def _stamp(t) -> float:
    return t.sec + t.nanosec * 1e-9

