"""Evidence from an exploration MCAP: SLAM map snapshots, map vs reference, CCTV grid frames.

Usage: mcap_report.py <run.mcap> <reference map yaml> <scene_manifest.json> <out dir> [ns]

Writes into <out dir>:
  slam_map_start.png, slam_map_middle.png, slam_map_end.png   /<ns>/map at the start, middle and end
  slam_vs_reference.png    the final SLAM map beside the reference map, and overlaid
  coverage.json            coverage of the reference free space, per aisle, how far the
                           SLAM map's obstacles lie from the reference obstacles, and how far
                           RTAB-Map's map -> <ns>/odom moves the robot from its odometry pose
  cctv_frames/             3 x 2 grid frames of six CCTV cameras, every 0.4 s, for a clip
"""
import io
import json
import math
import os
import struct
import sys

import numpy as np
import yaml
from mcap.reader import make_reader
from PIL import Image, ImageDraw

MCAP_PATH, REF_YAML, MANIFEST, OUT = sys.argv[1:5]
NS = sys.argv[5] if len(sys.argv) > 5 else "go2_01"
CCTV = ["cam03", "cam04", "cam05", "cam06", "cam07", "cam08"]
os.makedirs(os.path.join(OUT, "cctv_frames"), exist_ok=True)


class Cdr:
    def __init__(self, data):
        self.b, self.o = data[4:], 0

    def align(self, n):
        self.o += (-self.o) % n

    def u(self, fmt, size):
        self.align(size)
        v = struct.unpack_from("<" + fmt, self.b, self.o)[0]
        self.o += size
        return v

    def string(self):
        n = self.u("I", 4)
        s = self.b[self.o:self.o + n - 1].decode()
        self.o += n
        return s

    def header(self):
        sec, nsec = self.u("i", 4), self.u("I", 4)
        return sec + nsec * 1e-9, self.string()


def occupancy(data):
    c = Cdr(data)
    stamp, frame = c.header()
    c.u("i", 4); c.u("I", 4)
    res, w, h = c.u("f", 4), c.u("I", 4), c.u("I", 4)
    ox, oy = c.u("d", 8), c.u("d", 8)
    for _ in range(5):
        c.u("d", 8)
    n = c.u("I", 4)
    grid = np.frombuffer(bytes(c.b[c.o:c.o + n]), dtype=np.int8).reshape(h, w)
    return {"stamp": stamp, "res": res, "ox": ox, "oy": oy, "grid": grid}


def compressed_jpeg(data):
    c = Cdr(data)
    c.header()
    c.string()
    n = c.u("I", 4)
    return bytes(c.b[c.o:c.o + n])


def tf_map_odom(data):
    """The map -> <NS>/odom transform in a TFMessage as (x, y, yaw), or None if absent."""
    c = Cdr(data)
    for _ in range(c.u("I", 4)):
        _, parent = c.header()
        child = c.string()
        x, y, _z, qx, qy, qz, qw = (c.u("d", 8) for _ in range(7))
        if parent == "map" and child == f"{NS}/odom":
            return x, y, math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    return None


def odom_xy(data):
    c = Cdr(data)
    c.header()
    c.string()
    return c.u("d", 8), c.u("d", 8)


def map_image(m, scale=2):
    g = m["grid"]
    img = np.full(g.shape + (3,), 205, np.uint8)
    img[(g >= 0) & (g < 50)] = 255
    img[g >= 50] = 30
    return Image.fromarray(img[::-1]).resize((g.shape[1] * scale, g.shape[0] * scale), Image.NEAREST)


# --- where the run starts ----------------------------------------------------------
# A recording may begin while an earlier SLAM session still publishes its map. The
# run starts at the last map whose known area is under half of the map before it:
# the first map of a freshly started RTAB-Map. Everything earlier is skipped.
run_start, prev_known, first_log_time = 0.0, 0, None
with open(MCAP_PATH, "rb") as f:
    for _, _, message in make_reader(f).iter_messages(topics=[f"/{NS}/map"]):
        first_log_time = first_log_time or message.log_time * 1e-9
        known_cells = int((occupancy(message.data)["grid"] >= 0).sum())
        if known_cells < prev_known / 2:
            run_start = message.log_time * 1e-9
        prev_known = known_cells

# --- one pass over the file -----------------------------------------------------
maps, frames, latest = [], [], {}
# Per map -> odom message: how far it moves the robot from its odometry pose (m), and its yaw (rad).
shift, yaws, robot_xy = [], [], None
next_frame_t = None
with open(MCAP_PATH, "rb") as f:
    reader = make_reader(f)
    for schema, channel, message in reader.iter_messages():
        t = message.log_time * 1e-9
        if t < run_start:
            continue
        topic = channel.topic
        if topic == f"/{NS}/map":
            maps.append((t, message.data))
        elif topic == f"/{NS}/odom":
            robot_xy = odom_xy(message.data)
        elif topic == "/tf" and robot_xy is not None:
            mo = tf_map_odom(message.data)
            if mo:
                (px, py), (cy, sy) = robot_xy, (math.cos(mo[2]), math.sin(mo[2]))
                shift.append(math.hypot(mo[0] + cy * px - sy * py - px, mo[1] + sy * px + cy * py - py))
                yaws.append(abs(mo[2]))
        elif topic.startswith("/store/cctv/") and topic.endswith("/compressed"):
            cam = topic.split("/")[3]
            if cam in CCTV:
                latest[cam] = message.data
        if next_frame_t is None:
            next_frame_t = t
        if t >= next_frame_t and len(latest) == len(CCTV):
            frames.append(dict(latest))
            next_frame_t += 0.4
            if len(frames) % 1 == 0:
                tiles = []
                for cam in CCTV:
                    im = Image.open(io.BytesIO(compressed_jpeg(latest[cam]))).convert("RGB").resize((640, 360))
                    d = ImageDraw.Draw(im)
                    d.rectangle((0, 0, 150, 18), fill=(0, 0, 0))
                    d.text((5, 3), cam.upper(), fill=(255, 255, 255))
                    tiles.append(im)
                sheet = Image.new("RGB", (1920, 720))
                for i, im in enumerate(tiles):
                    sheet.paste(im, ((i % 3) * 640, (i // 3) * 360))
                sheet.save(os.path.join(OUT, "cctv_frames", f"frame_{len(frames):05d}.jpg"), quality=88)
                frames[-1] = None
print(f"{len(maps)} maps, {len(frames)} CCTV grid frames")

# --- map snapshots ------------------------------------------------------------------
first, middle, last = (occupancy(maps[i][1]) for i in (0, len(maps) // 2, -1))
t0 = maps[0][0]
for name, idx, m in (("start", 0, first), ("middle", len(maps) // 2, middle), ("end", -1, last)):
    img = map_image(m)
    d = ImageDraw.Draw(img)
    d.text((6, 6), f"/{NS}/map at {maps[idx][0] - t0:.0f} s of the run", fill=(200, 0, 0))
    img.save(os.path.join(OUT, f"slam_map_{name}.png"))

# --- reference map ------------------------------------------------------------------
ref_cfg = yaml.safe_load(open(REF_YAML))
pgm = Image.open(os.path.join(os.path.dirname(REF_YAML), ref_cfg["image"]))
ref_px = np.array(pgm)[::-1]                       # row 0 = lowest y, like an OccupancyGrid
res = float(ref_cfg["resolution"])
rox, roy = ref_cfg["origin"][:2]
ref_occ = ref_px < 128
ref_free = ~ref_occ


def slam_on_ref(m):
    """The SLAM grid resampled onto the reference grid's cells (-1 where it has no data)."""
    out = np.full(ref_px.shape, -1, np.int16)
    h, w = ref_px.shape
    ys, xs = np.mgrid[0:h, 0:w]
    wx, wy = rox + (xs + 0.5) * res, roy + (ys + 0.5) * res
    i = np.floor((wx - m["ox"]) / m["res"]).astype(int)
    j = np.floor((wy - m["oy"]) / m["res"]).astype(int)
    ok = (i >= 0) & (j >= 0) & (i < m["grid"].shape[1]) & (j < m["grid"].shape[0])
    out[ok] = m["grid"][j[ok], i[ok]]
    return out


def distance_cells(mask, limit=40):
    """Chessboard-free 4-neighbour distance (in cells) to the nearest True cell, up to limit."""
    dist = np.full(mask.shape, limit, np.int32)
    frontier = mask.copy()
    dist[mask] = 0
    reached = mask.copy()
    for d in range(1, limit):
        grow = np.zeros_like(frontier)
        grow[1:] |= frontier[:-1]; grow[:-1] |= frontier[1:]
        grow[:, 1:] |= frontier[:, :-1]; grow[:, :-1] |= frontier[:, 1:]
        new = grow & ~reached
        if not new.any():
            break
        dist[new] = d
        reached |= new
        frontier = new
    return dist


s = slam_on_ref(last)
known = s >= 0
slam_occ = s >= 50
slam_free = (s >= 0) & (s < 50)
manifest = json.load(open(MANIFEST))
(bx0, by0, _), (bx1, by1, _) = manifest["bounds"]["min"], manifest["bounds"]["max"]
h, w = ref_px.shape
ys, xs = np.mgrid[0:h, 0:w]
wx, wy = rox + (xs + 0.5) * res, roy + (ys + 0.5) * res
inside = (wx > 0.0) & (wx < bx1 - 0.2) & (wy > by0 + 0.2) & (wy < by1 - 0.2)
ref_free_in = ref_free & inside


def in_poly(poly):
    xs_, ys_ = [p[0] for p in poly], [p[1] for p in poly]
    return (wx >= min(xs_)) & (wx <= max(xs_)) & (wy >= min(ys_)) & (wy <= max(ys_))


aisles = {}
for a in manifest["aisles"]:
    mask = in_poly(a["polygon"]) & ref_free
    aisles[a["id"]] = {"category": a["category"], "known_fraction": round(float((known & mask).sum() / mask.sum()), 3),
                       "free_fraction": round(float((slam_free & mask).sum() / mask.sum()), 3)}
d_ref = distance_cells(ref_occ)
d_slam = distance_cells(slam_occ)
occ_d = d_ref[slam_occ] * res
# Reference obstacle boundary cells (occupied next to free) that the SLAM map should have seen.
boundary = ref_occ & (distance_cells(ref_free, 2) == 1) & inside
seen_boundary = boundary & known
best = None
for dx in range(-6, 7):
    for dy in range(-6, 7):
        shifted = np.roll(np.roll(slam_occ, dy, axis=0), dx, axis=1)
        score = float(np.mean(d_ref[shifted])) if shifted.any() else 1e9
        if best is None or score < best[0]:
            best = (score, dx * res, dy * res)
report = {
    "maps_in_run": len(maps), "run_seconds": round(maps[-1][0] - t0, 1),
    "skipped_seconds_before_run": round(run_start - first_log_time, 1) if run_start else 0.0,
    "reference_free_area_m2": round(float(ref_free_in.sum()) * res * res, 1),
    "known_fraction_of_reference_free": round(float((known & ref_free_in).sum() / ref_free_in.sum()), 3),
    "free_fraction_of_reference_free": round(float((slam_free & ref_free_in).sum() / ref_free_in.sum()), 3),
    "aisles": aisles,
    "slam_obstacle_cells": int(slam_occ.sum()),
    "slam_obstacle_distance_to_reference_m": {
        "median": round(float(np.median(occ_d)), 3), "p95": round(float(np.percentile(occ_d, 95)), 3),
        "within_0.10_m": round(float(np.mean(occ_d <= 0.10)), 3)},
    "slam_free_cells_inside_reference_obstacles": round(float((slam_free & ref_occ & inside).sum() / max(1, slam_free.sum())), 4),
    "reference_boundary_seen_fraction": round(float(seen_boundary.sum() / max(1, boundary.sum())), 3),
    "best_shift_m": {"dx": best[1], "dy": best[2], "mean_distance_m": round(best[0] * res, 3)},
    # The sim's odometry is the true pose, so this is RTAB-Map's localization error at the robot.
    "map_to_odom_correction_at_robot": {
        "samples": len(shift),
        "position_m": {"median": round(float(np.median(shift)), 3), "p95": round(float(np.percentile(shift, 95)), 3),
                       "max": round(float(np.max(shift)), 3)},
        "abs_yaw_deg": {"median": round(math.degrees(float(np.median(yaws))), 2),
                        "p95": round(math.degrees(float(np.percentile(yaws, 95))), 2),
                        "max": round(math.degrees(float(np.max(yaws))), 2)}} if shift else None,
}
json.dump(report, open(os.path.join(OUT, "coverage.json"), "w"), indent=1)
print(json.dumps(report, indent=1))

# --- side by side and overlay ------------------------------------------------------------
ref_img = np.full(ref_px.shape + (3,), 255, np.uint8)
ref_img[ref_occ] = (30, 30, 30)
slam_img = np.full(ref_px.shape + (3,), 205, np.uint8)
slam_img[slam_free] = 255
slam_img[slam_occ] = (30, 30, 30)
overlay = np.full(ref_px.shape + (3,), 255, np.uint8)
overlay[ref_occ] = (190, 190, 190)
overlay[~known & inside] = (235, 235, 205)
overlay[slam_occ] = (220, 30, 30)
panels = [Image.fromarray(a[::-1]).resize((w * 2, h * 2), Image.NEAREST) for a in (ref_img, slam_img, overlay)]
sheet = Image.new("RGB", (w * 2 * 3 + 40, h * 2 + 30), (255, 255, 255))
d = ImageDraw.Draw(sheet)
for k, (p, title) in enumerate(zip(panels, ("reference map (out/map/store_map.pgm)", f"SLAM map /{NS}/map at the end",
                                            "overlay: reference grey, SLAM obstacles red, unknown yellow"))):
    sheet.paste(p, (k * (w * 2 + 20), 30))
    d.text((k * (w * 2 + 20) + 4, 8), title, fill=(0, 0, 0))
sheet.save(os.path.join(OUT, "slam_vs_reference.png"))
