#!/usr/bin/env python3
"""Build the episode MCAP: the real bridge recording plus scripted rehearsal topics.

The rehearsal topics stand in for robot software that does not exist yet:

  /map                          nav_msgs/OccupancyGrid  store map revealed by a simulated scan
  /global_costmap/costmap       nav_msgs/OccupancyGrid  revealed map, inflated like a Nav2 costmap
  /plan                         nav_msgs/Path           route from the rehearsal pose to the next goal
  /goal_pose                    geometry_msgs/PoseStamped
  /rehearsal/pose               geometry_msgs/PoseStamped  where the scripted robot is
  /rehearsal/trail              nav_msgs/Path           route driven so far
  /rehearsal/scan               sensor_msgs/LaserScan   simulated scan, frame rehearsal/base_link
  /go2_01/cameras/<cam>/detections  foxglove.ImageAnnotations (JSON)  ground-truth products
                                projected into each real camera frame

Real messages are copied unchanged; /tf_static gets the scout's sensor mounts from
the manifest. Rehearsal stamps use the recording's simulation clock, matching /tf.
Without a real recording the rehearsal runs alone on wall-clock stamps.
`route: []` leaves out the route topics; `camera: null` leaves out the boxes.

Usage: make_rehearsal.py storyboard/ep1.yaml [--scene work/scene]
"""
import argparse
import json
import math
import os
import re
import sys

import numpy as np
import yaml
from mcap.reader import make_reader
from mcap.writer import Writer
from mcap_ros2._dynamic import serialize_dynamic
from mcap_ros2.decoder import DecoderFactory
from scipy import ndimage

ROS_SHARE = os.environ.get("ROS_SHARE", "/opt/ros/jazzy/share")
NS = 1_000_000_000


# ---------------------------------------------------------------- ROS message definitions

def msg_definition(type_name):
    """Concatenated ros2msg text for type_name and every type it uses."""
    def path_of(t):
        pkg, name = t.split("/")[0], t.split("/")[-1]
        return os.path.join(ROS_SHARE, pkg, "msg", name + ".msg")

    def deps(t, pkg):
        out = []
        for line in open(path_of(t)):
            line = line.split("#")[0].strip()
            tokens = line.split()
            if len(tokens) < 2 or "=" in tokens[1]:   # blank line or a constant
                continue
            ftype = re.sub(r"\[.*\]", "", tokens[0])
            if ftype in ("bool", "byte", "char", "float32", "float64", "int8", "uint8", "int16",
                         "uint16", "int32", "uint32", "int64", "uint64", "string", "wstring"):
                continue
            if ftype.startswith("string<"):
                continue
            if ftype == "Header":
                ftype = "std_msgs/Header"
            if "/" not in ftype:
                ftype = f"{pkg}/{ftype}"
            out.append(ftype.replace("/msg/", "/"))
        return out

    root = type_name.replace("/msg/", "/")
    seen, order, stack = set(), [], [root]
    while stack:
        t = stack.pop(0)
        if t in seen:
            continue
        seen.add(t)
        order.append(t)
        stack.extend(deps(t, t.split("/")[0]))
    text = open(path_of(root)).read()
    for t in order[1:]:
        pkg, name = t.split("/")
        text += "\n" + "=" * 80 + f"\nMSG: {pkg}/{name}\n" + open(path_of(t)).read()
    return text


class Out:
    """MCAP writer that registers schemas and channels on first use."""

    def __init__(self, path):
        self.f = open(path, "wb")
        self.w = Writer(self.f)
        self.w.start(profile="", library="ep1-video-make_rehearsal")
        self.schemas, self.channels, self.encoders = {}, {}, {}
        self.real_defs = {}  # schema name -> ros2msg text seen in the real recording
        self.messages = []   # (log_time, channel_id, publish_time, bytes)

    def schema(self, name, encoding, data):
        key = (name, encoding, data)
        if key not in self.schemas:
            self.schemas[key] = self.w.register_schema(name=name, encoding=encoding, data=data)
        return self.schemas[key]

    def channel(self, topic, schema_id, encoding):
        key = (topic, schema_id)
        if key not in self.channels:
            self.channels[key] = self.w.register_channel(topic=topic, message_encoding=encoding,
                                                         schema_id=schema_id)
        return self.channels[key]

    def ros(self, topic, type_name, msg, log_time):
        """Queue a ROS 2 message given as a dict."""
        if type_name not in self.encoders:
            # Reuse the schema of a real topic of the same type, so /tf stays one channel.
            text = self.real_defs.get(type_name) or msg_definition(type_name)
            sid = self.schema(type_name, "ros2msg", text.encode())
            self.encoders[type_name] = (sid, serialize_dynamic(type_name, text)[type_name])
        sid, enc = self.encoders[type_name]
        ch = self.channel(topic, sid, "cdr")
        self.messages.append((log_time, ch, log_time, enc(msg)))

    def json(self, topic, schema_name, obj, log_time):
        sid = self.schema(schema_name, "jsonschema", b"")
        ch = self.channel(topic, sid, "json")
        self.messages.append((log_time, ch, log_time, json.dumps(obj).encode()))

    def raw(self, topic, schema, channel, data, log_time, publish_time):
        if schema.encoding == "ros2msg":
            self.real_defs.setdefault(schema.name, schema.data.decode())
        sid = self.schema(schema.name, schema.encoding, schema.data)
        ch = self.channel(topic, sid, channel.message_encoding)
        self.messages.append((log_time, ch, publish_time, data))

    def close(self):
        self.messages.sort(key=lambda m: m[0])
        for seq, (lt, ch, pt, data) in enumerate(self.messages):
            self.w.add_message(channel_id=ch, log_time=lt, publish_time=pt, data=data, sequence=seq)
        self.w.finish()
        self.f.close()


# ---------------------------------------------------------------- helpers

def stamp(t_ns):
    return {"sec": int(t_ns // NS), "nanosec": int(t_ns % NS)}


def header(t_ns, frame):
    return {"stamp": stamp(t_ns), "frame_id": frame}


def yaw_quat(yaw):
    return {"x": 0.0, "y": 0.0, "z": math.sin(yaw / 2), "w": math.cos(yaw / 2)}


def quat_to_mat(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def load_pgm(path):
    data = open(path, "rb").read()
    parts = data.split(maxsplit=4)
    w, h, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    img = np.frombuffer(parts[4][: w * h], dtype=np.uint8).reshape(h, w)
    return img, maxval


class Route:
    """Constant-speed walk along a polyline, densified every 5 cm."""

    def __init__(self, points, speed):
        pts = np.array(points, dtype=float)
        seg = np.diff(pts, axis=0)
        lens = np.linalg.norm(seg, axis=1)
        self.cum = np.concatenate([[0], np.cumsum(lens)])
        self.pts, self.speed, self.length = pts, speed, self.cum[-1]
        self.duration = self.length / speed

    def at(self, t):
        """Pose (x, y, yaw), distance along the route, and index of the current leg."""
        s = float(np.clip(t * self.speed, 0, self.length))
        i = int(np.clip(np.searchsorted(self.cum, s, side="right") - 1, 0, len(self.pts) - 2))
        a, b = self.pts[i], self.pts[i + 1]
        f = (s - self.cum[i]) / max(self.cum[i + 1] - self.cum[i], 1e-9)
        p = a + f * (b - a)
        yaw = math.atan2(b[1] - a[1], b[0] - a[0])
        return p[0], p[1], yaw, s, i

    def polyline(self, s0, s1, step=0.1):
        out = []
        for s in np.arange(s0, s1, step).tolist() + [s1]:
            x, y, yaw, _, _ = self.at(s / self.speed)
            out.append((x, y, yaw))
        return out


# ---------------------------------------------------------------- map reveal

class Mapper:
    """Reveals the store's occupancy grid with a simulated 360-degree scan."""

    def __init__(self, pgm, meta, scan_range, rays=720):
        img, _ = load_pgm(pgm)
        self.res = float(meta["resolution"])
        self.origin = meta["origin"]
        # PGM row 0 is the top (max y); OccupancyGrid row 0 is min y.
        img = img[::-1]
        self.occ = img < 100                       # black = occupied
        self.h, self.w = img.shape
        self.known = np.full(img.shape, -1, dtype=np.int8)
        self.angles = np.linspace(-math.pi, math.pi, rays, endpoint=False)
        self.steps = np.arange(0, scan_range, self.res * 0.7)
        self.scan_range = scan_range

    def cells(self, x, y):
        cx = ((x - self.origin[0]) / self.res).astype(int)
        cy = ((y - self.origin[1]) / self.res).astype(int)
        return cx, cy

    def scan(self, x, y, yaw):
        """Cast every ray, mark free and occupied cells, return ranges in the robot frame."""
        ang = self.angles + yaw
        xs = x + np.outer(np.cos(ang), self.steps)
        ys = y + np.outer(np.sin(ang), self.steps)
        cx, cy = self.cells(xs, ys)
        inside = (cx >= 0) & (cx < self.w) & (cy >= 0) & (cy < self.h)
        cxc, cyc = np.clip(cx, 0, self.w - 1), np.clip(cy, 0, self.h - 1)
        hit = self.occ[cyc, cxc] | ~inside
        first = np.where(hit.any(axis=1), hit.argmax(axis=1), len(self.steps))
        ranges = np.full(len(self.angles), np.inf)
        for r in range(len(self.angles)):
            n = first[r]
            self.known[cyc[r, :n], cxc[r, :n]] = 0
            if n < len(self.steps) and inside[r, n]:
                self.known[cyc[r, n], cxc[r, n]] = 100
                ranges[r] = self.steps[n]
        return ranges

    def grid(self, t_ns, data):
        return {
            "header": header(t_ns, "map"),
            "info": {"map_load_time": stamp(t_ns), "resolution": self.res, "width": self.w,
                     "height": self.h,
                     "origin": {"position": {"x": self.origin[0], "y": self.origin[1], "z": 0.0},
                                "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}}},
            "data": data.astype(np.int8).ravel().tolist(),
        }

    def costmap(self):
        """Nav2-style inflation of the revealed map: 100 on obstacles, decaying to 0 at 0.55 m."""
        occ = self.known == 100
        dist = ndimage.distance_transform_edt(~occ) * self.res
        cost = np.where(dist < 0.55, np.clip(99 * np.exp(-6.0 * (dist - 0.18)), 1, 99), 0)
        cost[dist <= 0.18] = 99
        cost[occ] = 100
        cost = cost.astype(np.int8)
        cost[self.known == -1] = 0     # unseen cells stay transparent in the costmap colour scheme
        return cost


# ---------------------------------------------------------------- product boxes

def load_products(scene_dir, catalog_path):
    inv = json.load(open(os.path.join(scene_dir, "inventory_ground_truth.json")))
    cat = yaml.safe_load(open(catalog_path))
    sizes = {s["sku"]: s["size"] for s in cat["skus"]}
    names = {s["sku"]: (s.get("brand", "") + " " + s.get("line", "")).strip() or s["name"]
             for s in cat["skus"]}
    manifest = json.load(open(os.path.join(scene_dir, "scene_manifest.json")))
    yaw_of = {s["id"]: s["pose"]["yaw"] for s in manifest["shelves"]}
    out = []
    for e in inv:
        size = sizes.get(e["sku"], [0.1, 0.1, 0.2])
        out.append({"pos": np.array(e["position"]), "yaw": yaw_of.get(e["shelf_id"], 0.0),
                    "size": size, "name": names.get(e["sku"], e["name"]), "empty": e["empty"],
                    "slot_id": e["slot_id"]})
    return out


def line_of_sight(mapper, a, b, skip_end=0.2):
    """True when the floor map has no obstacle between points a and b (x, y).

    The last skip_end metres are not checked, because a product stands inside
    its shelf's footprint.
    """
    d = np.linalg.norm(b - a)
    n = int(max(d - skip_end, 0) / 0.025)
    if n <= 0:
        return True
    f = np.linspace(0, (d - skip_end) / d, n)
    pts = a[None, :] + f[:, None] * (b - a)[None, :]
    cx, cy = mapper.cells(pts[:, 0], pts[:, 1])
    ok = (cx >= 0) & (cx < mapper.w) & (cy >= 0) & (cy < mapper.h)
    return not mapper.occ[cy[ok], cx[ok]].any()


def project_boxes(products, T_map_cam, K, wh, rng, mapper, max_boxes=70):
    """Ground-truth product fronts as 2D boxes in a camera image, nearest first.

    A product is kept when its front faces the camera, it is in range, the
    floor map shows a clear line to it, and its box is at least 16 px a side.
    """
    R, t = T_map_cam[:3, :3], T_map_cam[:3, 3]
    w, h = wh
    boxes = []
    for p in products:
        along = np.array([-math.sin(p["yaw"]), math.cos(p["yaw"]), 0.0])
        face = np.array([math.cos(p["yaw"]), math.sin(p["yaw"]), 0.0])
        half_w = p["size"][0] / 2
        height = p["size"][2] if not p["empty"] else 0.12
        base = p["pos"]
        corners = [base + sa * half_w * along + np.array([0, 0, z])
                   for sa in (-1, 1) for z in (0.0, height)]
        cam_pts = [(R.T @ (c - t)) for c in corners]      # camera body frame, +x forward
        if min(c[0] for c in cam_pts) < rng[0] or max(c[0] for c in cam_pts) > rng[1]:
            continue
        # the shelf front has to face the camera
        to_cam = t - base
        if np.dot(face, to_cam) <= 0:
            continue
        us = [K[0][0] * (-c[1]) / c[0] + K[0][2] for c in cam_pts]
        vs = [K[1][1] * (-c[2]) / c[0] + K[1][2] for c in cam_pts]
        x0, x1, y0, y1 = min(us), max(us), min(vs), max(vs)
        if x1 < 0 or y1 < 0 or x0 > w or y0 > h or (x1 - x0) < 16 or (y1 - y0) < 16:
            continue
        if not line_of_sight(mapper, t[:2], base[:2]):
            continue
        boxes.append({"box": [max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)],
                      "dist": float(np.linalg.norm(to_cam)), "name": p["name"], "empty": p["empty"]})
    boxes.sort(key=lambda b: b["dist"])
    return boxes[:max_boxes]


def annotations(boxes, t_ns, reveal):
    """foxglove.ImageAnnotations for the first `reveal` fraction of the boxes."""
    n = int(round(len(boxes) * reveal))
    ts = {"sec": int(t_ns // NS), "nsec": int(t_ns % NS)}
    pts, texts, placed = [], [], []
    for b in boxes[:n]:
        x0, y0, x1, y1 = b["box"]
        col = {"r": 0.96, "g": 0.26, "b": 0.21, "a": 1.0} if b["empty"] else \
              {"r": 0.22, "g": 0.74, "b": 0.97, "a": 1.0}
        pts.append({"timestamp": ts, "type": 2, "thickness": 3, "outline_color": col,
                    "outline_colors": [], "fill_color": {"r": 0, "g": 0, "b": 0, "a": 0},
                    "points": [{"x": x0, "y": y0}, {"x": x1, "y": y0},
                               {"x": x1, "y": y1}, {"x": x0, "y": y1}]})
        label = "EMPTY" if b["empty"] else b["name"]
        rect = (x0, y0 - 22, x0 + 9 * len(label) + 8, y0)     # approximate label extent, px
        if not any(rect[0] < r[2] and r[0] < rect[2] and rect[1] < r[3] and r[1] < rect[3]
                   for r in placed):
            placed.append(rect)
            texts.append({"timestamp": ts, "position": {"x": x0 + 2, "y": y0 - 4},
                          "text": label, "font_size": 15,
                          "text_color": {"r": 1, "g": 1, "b": 1, "a": 1},
                          "background_color": dict(col, a=0.85)})
    return {"circles": [], "points": pts, "texts": texts}


# ---------------------------------------------------------------- main

def tf_msg(t_ns, parent, child, xyz, q):
    return {"header": header(t_ns, parent), "child_frame_id": child,
            "transform": {"translation": {"x": xyz[0], "y": xyz[1], "z": xyz[2]},
                          "rotation": {"x": q[0], "y": q[1], "z": q[2], "w": q[3]}}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("storyboard")
    ap.add_argument("--scene", default="work/scene")
    args = ap.parse_args()
    sb = yaml.safe_load(open(args.storyboard))
    cfg = sb["rehearsal"]
    scene = args.scene
    manifest = json.load(open(os.path.join(scene, "scene_manifest.json")))
    scout = next(r for r in manifest["robots"] if r.get("payload") == "scout_360")
    ns = scout["namespace"]
    os.makedirs(os.path.dirname(cfg["out"]), exist_ok=True)
    out = Out(cfg["out"])

    # Real recording: copy everything, note the clock offset, the scout pose and camera frames.
    real = cfg.get("real_mcap")
    offset_ns = 0                      # sim stamp minus log_time
    t0 = t1 = None
    scout_pose = None
    cam_frames, cam_info = [], None
    cam_topic = f"/{ns}/cameras/{cfg['camera']}/image_raw/compressed"
    info_topic = f"/{ns}/cameras/{cfg['camera']}/camera_info"
    if real and os.path.exists(real):
        reader = make_reader(open(real, "rb"), decoder_factories=[DecoderFactory()])
        offsets = []
        for schema, ch, msg, dec in reader.iter_decoded_messages():
            out.raw(ch.topic, schema, ch, msg.data, msg.log_time, msg.publish_time)
            t0 = msg.log_time if t0 is None else min(t0, msg.log_time)
            t1 = msg.log_time if t1 is None else max(t1, msg.log_time)
            if ch.topic == f"/{ns}/odom":
                st = dec.header.stamp.sec * NS + dec.header.stamp.nanosec
                offsets.append(st - msg.log_time)
                p, q = dec.pose.pose.position, dec.pose.pose.orientation
                scout_pose = ([p.x, p.y, p.z], [q.x, q.y, q.z, q.w])
            elif ch.topic == cam_topic:
                cam_frames.append((msg.log_time, dec.header.stamp.sec * NS + dec.header.stamp.nanosec,
                                   dec.header.frame_id))
            elif ch.topic == info_topic and cam_info is None:
                cam_info = (list(dec.k), dec.width, dec.height)
        if offsets:
            offset_ns = int(np.median(offsets))
        print(f"real recording: {(t1 - t0) / NS:.1f} s, {len(cam_frames)} {cfg['camera']} frames")
    # An empty route turns off the scripted map, costmap, plan and pose topics.
    route = Route(cfg["route"], cfg["speed"]) if len(cfg.get("route") or []) >= 2 else None
    delay = float(cfg.get("start_delay", 0))
    if t0 is None:
        if route is None:
            sys.exit("no real recording and no route: nothing to write")
        import time as _t
        t0 = _t.time_ns()
        t1 = t0 + int((route.duration + delay + 3) * NS)
    span = (t1 - t0) / NS

    # Static sensor mounts of the scout, from the manifest.
    statics = [tf_msg(t0 + offset_ns, s["parent_frame"], s.get("link_frame", s["frame_id"]),
                      s["pose"]["position"], s["pose"]["quat_xyzw"])
               for s in scout["sensors"] if s["type"] in ("camera", "lidar")]
    out.ros("/tf_static", "tf2_msgs/msg/TFMessage", {"transforms": statics}, t0)

    # Scripted route, map reveal, costmap, plan, scan.
    meta = yaml.safe_load(open(os.path.join(scene, "map", "store_map.yaml")))
    mapper = Mapper(os.path.join(scene, "map", meta["image"]), meta, cfg["scan_range"])
    dt = 0.1
    next_map = 0.0
    trail = []
    for k in range(int(span / dt) if route else 0):
        t = k * dt
        lt = t0 + int(t * NS)
        st = lt + offset_ns
        x, y, yaw, s, leg = route.at(max(t - delay, 0))
        ranges = mapper.scan(x, y, yaw)
        trail.append((x, y, yaw))
        q = yaw_quat(yaw)
        pose = {"header": header(st, "map"),
                "pose": {"position": {"x": x, "y": y, "z": 0.0}, "orientation": q}}
        out.ros("/rehearsal/pose", "geometry_msgs/msg/PoseStamped", pose, lt)
        out.ros("/tf", "tf2_msgs/msg/TFMessage",
                {"transforms": [tf_msg(st, "map", "rehearsal/base_link", [x, y, 0.3],
                                       [0, 0, q["z"], q["w"]])]}, lt)
        if k % 2 == 0:
            rr = np.where(np.isinf(ranges), float("inf"), ranges)
            out.ros("/rehearsal/scan", "sensor_msgs/msg/LaserScan", {
                "header": header(st, "rehearsal/base_link"), "angle_min": float(-math.pi),
                "angle_max": float(math.pi - 2 * math.pi / len(ranges)),
                "angle_increment": float(2 * math.pi / len(ranges)), "time_increment": 0.0,
                "scan_time": 0.2, "range_min": 0.05, "range_max": float(cfg["scan_range"]),
                "ranges": rr.astype(np.float32).tolist(), "intensities": []}, lt)
        if t >= next_map:
            next_map += 1.0 / cfg["map_hz"]
            out.ros("/map", "nav_msgs/msg/OccupancyGrid", mapper.grid(st, mapper.known), lt)
            out.ros("/global_costmap/costmap", "nav_msgs/msg/OccupancyGrid",
                    mapper.grid(st, mapper.costmap()), lt)
            goal_s = route.cum[min(leg + 1, len(route.cum) - 1)]
            plan = route.polyline(s, goal_s)
            out.ros("/plan", "nav_msgs/msg/Path", {"header": header(st, "map"), "poses": [
                {"header": header(st, "map"),
                 "pose": {"position": {"x": px, "y": py, "z": 0.02}, "orientation": yaw_quat(pyaw)}}
                for px, py, pyaw in plan]}, lt)
            gx, gy, gyaw = plan[-1]
            out.ros("/goal_pose", "geometry_msgs/msg/PoseStamped", {
                "header": header(st, "map"),
                "pose": {"position": {"x": gx, "y": gy, "z": 0.0}, "orientation": yaw_quat(gyaw)}}, lt)
            out.ros("/rehearsal/trail", "nav_msgs/msg/Path", {"header": header(st, "map"), "poses": [
                {"header": header(st, "map"),
                 "pose": {"position": {"x": px, "y": py, "z": 0.02}, "orientation": yaw_quat(pyaw)}}
                for px, py, pyaw in trail[::3]]}, lt)

    # Product boxes on every real frame of the chosen camera.
    # camera: null turns off the projected product boxes.
    if cfg.get("camera") and cam_frames and scout_pose:
        sensor = next(s for s in scout["sensors"] if s["id"] == cfg["camera"])
        if cam_info and any(cam_info[0]):
            K = [cam_info[0][0:3], cam_info[0][3:6], cam_info[0][6:9]]
            wh = (cam_info[1], cam_info[2])
        else:
            wh = (sensor["width"], sensor["height"])
            f = wh[0] / 2 / math.tan(math.radians(sensor["hfov_deg"]) / 2)
            K = [[f, 0, wh[0] / 2], [0, f, wh[1] / 2], [0, 0, 1]]
        T_mb = np.eye(4)
        T_mb[:3, :3] = quat_to_mat(scout_pose[1])
        T_mb[:3, 3] = scout_pose[0]
        T_bc = np.eye(4)
        T_bc[:3, :3] = quat_to_mat(sensor["pose"]["quat_xyzw"])
        T_bc[:3, 3] = sensor["pose"]["position"]
        products = load_products(scene, os.path.join(scene, "catalog.yaml"))
        boxes = project_boxes(products, T_mb @ T_bc, K, wh, cfg["detect_range"], mapper)
        print(f"{len(boxes)} product boxes in the {cfg['camera']} camera, K fx={K[0][0]:.1f}")
        first = cam_frames[0][0]
        topic = f"/{ns}/cameras/{cfg['camera']}/detections"
        for lt, st, frame in cam_frames:
            reveal = min(1.0, (lt - first) / NS / 6.0)     # boxes appear over 6 s, nearest first
            out.json(topic, "foxglove.ImageAnnotations", annotations(boxes, st, reveal), lt)

    out.close()
    print(f"wrote {cfg['out']}, span {span:.0f} s"
          + (f", route {route.length:.0f} m in {route.duration:.0f} s" if route else ", no route"))


if __name__ == "__main__":
    main()
