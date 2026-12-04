"""ROS 2 stand-in for the simulator: publishes the mock world on the simulator's topics.

Use it to exercise the ros2 source without Isaac Sim. It publishes, per
manifest camera, sensor_msgs/Image (rgb8) on image_topic and CameraInfo on
camera_info_topic, and with --transport compressed or both, JPEG
sensor_msgs/CompressedImage on <image_topic>/compressed (as the sim host's relay
does); /clock; /tf (map -> <ns>/base_link); and per robot nav_msgs/Odometry on
/<ns>/odom and sensor_msgs/JointState on /<ns>/joint_states (the mock gait).
It listens for the server's placeholder commands: PoseStamped on
/<ns>/goal_pose, std_msgs/String JSON on /<ns>/mission, Twist on /<ns>/cmd_vel
(any Twist stops the robot).

Run with a sourced ROS 2 environment:
  python -m twin_server.mock_ros_publisher --config ../config/mock.yaml
Keep it off a shared network with a private domain, for example
ROS_DOMAIN_ID=87 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import time

import rclpy
from geometry_msgs.msg import PoseStamped, TransformStamped, Twist
from nav_msgs.msg import Odometry
from rclpy.qos import qos_profile_sensor_data
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import CameraInfo, CompressedImage, Image, JointState
from std_msgs.msg import String
from tf2_msgs.msg import TFMessage

from .config import apply_manifest_robots, load_config
from .scene import Scene
from .sources.mock_render import CctvRenderer
from .sources.mock_world import MockWorld


def main() -> None:
    ap = argparse.ArgumentParser(description="Publish the mock world on ROS 2 topics.")
    ap.add_argument("--config", default=os.environ.get("TWIN_CONFIG"))
    ap.add_argument("--fps", type=float, default=None, help="camera rate per camera (default: mock.camera_fps)")
    ap.add_argument("--transport", choices=("raw", "compressed", "both"), default="both",
                    help="publish raw Image, JPEG CompressedImage on <image_topic>/compressed, or both")
    args = ap.parse_args()
    cfg = load_config(args.config)
    scene = Scene(cfg.scene_dir)
    opts = cfg.mock
    apply_manifest_robots(cfg, scene.manifest)
    world = MockWorld(scene, cfg.robots, opts)
    for rid, mission in (opts.get("default_missions") or {}).items():
        if mission != "idle":
            world.command(rid, {"type": mission})
    w, h = int(opts.get("frame_width", 640)), int(opts.get("frame_height", 360))
    renderer = CctvRenderer(scene.manifest, scene.inventory, w, h)
    fps = args.fps or float(opts.get("camera_fps", 5))
    frame_id = scene.manifest.get("frame_id", "map")

    rclpy.init()
    node = rclpy.create_node("twin_mock_sim")
    raw = args.transport in ("raw", "both")
    comp = args.transport in ("compressed", "both")
    img_pubs = {c["id"]: node.create_publisher(Image, c["image_topic"], qos_profile_sensor_data)
                for c in scene.cameras if c.get("image_topic") and raw}
    jpg_pubs = {c["id"]: node.create_publisher(CompressedImage, c["image_topic"] + "/compressed", qos_profile_sensor_data)
                for c in scene.cameras if c.get("image_topic") and comp}
    tf_pub = node.create_publisher(TFMessage, "/tf", 10)
    info_pubs = {c["id"]: node.create_publisher(CameraInfo, c["camera_info_topic"], 10)
                 for c in scene.cameras if c.get("camera_info_topic")}
    clock_pub = node.create_publisher(Clock, "/clock", 10)
    odom_pubs = {}
    joint_pubs = {}
    for rc in cfg.robots:
        ns = rc.namespace or rc.id
        odom_pubs[rc.id] = node.create_publisher(Odometry, f"/{ns}/odom", 10)
        joint_pubs[rc.id] = node.create_publisher(JointState, f"/{ns}/joint_states", 10)
        node.create_subscription(PoseStamped, f"/{ns}/goal_pose",
                                 lambda m, i=rc.id: world.command(i, {"type": "go_to", "x": m.pose.position.x, "y": m.pose.position.y}), 10)
        node.create_subscription(String, f"/{ns}/mission", lambda m, i=rc.id: world.command(i, json.loads(m.data)), 10)
        node.create_subscription(Twist, f"/{ns}/cmd_vel", lambda m, i=rc.id: world.command(i, {"type": "stop"}), 10)

    t0 = time.time()

    def stamp_now():
        t = time.time() - t0
        return int(t), int((t % 1) * 1e9)

    def sim_step() -> None:
        world.step(0.05)
        sec, nsec = stamp_now()
        clock_pub.publish(Clock(clock=_time(sec, nsec)))
        tfs = []
        for rid, r in world.robots.items():
            ns = next((rc.namespace or rc.id for rc in cfg.robots if rc.id == rid), rid)
            t = TransformStamped()
            t.header.stamp, t.header.frame_id, t.child_frame_id = _time(sec, nsec), frame_id, f"{ns}/base_link"
            t.transform.translation.x, t.transform.translation.y = r.x, r.y
            t.transform.rotation.z, t.transform.rotation.w = math.sin(r.yaw / 2), math.cos(r.yaw / 2)
            tfs.append(t)
            m = Odometry()
            m.header.stamp, m.header.frame_id, m.child_frame_id = _time(sec, nsec), frame_id, f"{rid}/base_link"
            m.pose.pose.position.x, m.pose.pose.position.y = r.x, r.y
            m.pose.pose.orientation.z, m.pose.pose.orientation.w = math.sin(r.yaw / 2), math.cos(r.yaw / 2)
            odom_pubs[rid].publish(m)
            joints = r.joints()
            if joints:
                js = JointState(name=list(joints), position=[float(v) for v in joints.values()])
                js.header.stamp = _time(sec, nsec)
                joint_pubs[rid].publish(js)
        tf_pub.publish(TFMessage(transforms=tfs))

    def cameras() -> None:
        sec, nsec = stamp_now()
        robots = [{**r.state(), "color": r.cfg.color, "kind": r.cfg.kind, "payload": r.cfg.payload} for r in world.robots.values()]
        for cam in scene.cameras:
            if cam["id"] not in img_pubs and cam["id"] not in jpg_pubs:
                continue
            img = renderer.render_image(cam, robots)
            msg = Image(height=img.height, width=img.width, encoding="rgb8", step=img.width * 3, data=img.tobytes())
            msg.header.stamp, msg.header.frame_id = _time(sec, nsec), f"{cam['id']}_optical"
            if cam["id"] in img_pubs:
                img_pubs[cam["id"]].publish(msg)
            if cam["id"] in jpg_pubs:
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=80)
                jm = CompressedImage(format="rgb8; jpeg compressed bgr8", data=buf.getvalue())
                jm.header = msg.header
                jpg_pubs[cam["id"]].publish(jm)
            if cam["id"] in info_pubs:
                info_pubs[cam["id"]].publish(_camera_info(cam, img.width, img.height, msg.header))

    node.create_timer(0.05, sim_step)
    node.create_timer(1.0 / fps, cameras)
    node.get_logger().info(f"publishing {max(len(img_pubs), len(jpg_pubs))} cameras ({args.transport}) at {fps} fps "
                           f"and {len(odom_pubs)} robots")
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def _time(sec: int, nsec: int):
    from builtin_interfaces.msg import Time

    return Time(sec=sec, nanosec=nsec)


def _camera_info(cam: dict, w: int, h: int, header) -> CameraInfo:
    """Pinhole intrinsics from the manifest HFOV, scaled to the published image size."""
    f = (w / 2) / math.tan(math.radians(cam.get("hfov_deg", 90.0)) / 2)
    info = CameraInfo(width=w, height=h, distortion_model="plumb_bob", d=[0.0] * 5)
    info.header = header
    info.k = [f, 0.0, w / 2, 0.0, f, h / 2, 0.0, 0.0, 1.0]
    info.p = [f, 0.0, w / 2, 0.0, 0.0, f, h / 2, 0.0, 0.0, 0.0, 1.0, 0.0]
    info.r = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    return info


if __name__ == "__main__":
    main()
