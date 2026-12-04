# SPDX-License-Identifier: Apache-2.0
"""Files written from a Layout: inventory, scene manifest and occupancy map.

Pure Python. The formats of scene_manifest.json and inventory_ground_truth.json
are the contract in CONTRACT.md; change both together.
"""

from __future__ import annotations

import csv
import json
import math
import os
from typing import Any

from .layout import Layout

# Horizontal aperture of every camera prim, in millimetres. The focal length
# is derived from it and the configured horizontal field of view.
HORIZONTAL_APERTURE_MM = 20.955

# Rotation from a camera body frame (x forward, z up) to its optical frame
# (z forward, x right, y down), as a quaternion x, y, z, w.
BODY_TO_OPTICAL = (-0.5, 0.5, -0.5, 0.5)

PRODUCTS_ROOT = "/World/Products"


def _r(v: float) -> float:
    return round(float(v), 4)


def _quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def yaw_quat(yaw_rad: float):
    return (0.0, 0.0, math.sin(yaw_rad / 2), math.cos(yaw_rad / 2))


def camera_body_quat(position, look_at):
    """x, y, z, w of a body frame at position whose +x points at look_at, z kept up."""
    dx, dy, dz = (look_at[i] - position[i] for i in range(3))
    yaw = math.atan2(dy, dx)
    pitch = math.atan2(-dz, math.hypot(dx, dy))     # positive looks down
    qy = (0.0, math.sin(pitch / 2), 0.0, math.cos(pitch / 2))
    return _quat_mul(yaw_quat(yaw), qy)


def focal_length_mm(hfov_deg: float) -> float:
    return HORIZONTAL_APERTURE_MM / (2.0 * math.tan(math.radians(hfov_deg) / 2.0))


def slot_prim_path(slot) -> str:
    return f"{PRODUCTS_ROOT}/{slot.zone}/{slot.prim_name}"


def robots_usd_path(cfg: dict[str, Any]) -> str:
    """The stage with the robots: the store stage's path with _robots before the extension."""
    base, ext = os.path.splitext(cfg["output"]["usd"])
    return f"{base}_robots{ext}"


def inventory_rows(layout: Layout) -> list[dict[str, Any]]:
    """One row per facing, with the pose of its front-most unit present."""
    rows = []
    for s in layout.slots:
        sku = layout.skus[s.sku]
        pick = s.units[0] if s.units else None
        rows.append({
            "slot_id": s.slot_id, "prim_path": slot_prim_path(s), "sku": s.sku, "name": sku["name"],
            "category": sku["category"], "aisle_id": s.zone, "side": s.side, "shelf_id": s.shelf_id,
            "bay": s.bay, "level": s.level, "slot": s.index,
            "quantity": s.quantity, "capacity": s.capacity,
            "status": "out_of_stock" if s.quantity == 0 else ("low_stock" if s.quantity < s.capacity else "in_stock"),
            "x": _r(s.position[0]), "y": _r(s.position[1]), "z": _r(s.position[2]), "yaw_deg": _r(s.yaw_deg),
            "pick_x": _r(pick.position[0]) if pick else None, "pick_y": _r(pick.position[1]) if pick else None,
            "pick_z": _r(pick.position[2]) if pick else None, "pick_yaw_deg": _r(pick.yaw_deg) if pick else None,
            "price": sku.get("price"), "source": sku["source"],
        })
    return rows


def ground_truth(layout: Layout) -> list[dict[str, Any]]:
    """inventory_ground_truth.json entries, as specified in CONTRACT.md."""
    out = []
    for s in layout.slots:
        sku = layout.skus[s.sku]
        out.append({
            "sku": s.sku, "name": sku["name"], "category": sku["category"], "aisle_id": s.zone,
            "shelf_id": s.shelf_id, "level": s.level, "slot": s.index,
            "position": [_r(v) for v in s.position], "empty": s.quantity == 0,
            "slot_id": s.slot_id, "quantity": s.quantity, "capacity": s.capacity,
            "prim_path": slot_prim_path(s),
        })
    return out


def _sensor_entry(s: dict[str, Any]) -> dict[str, Any]:
    """A sensor as scene_manifest.json lists it (CONTRACT.md)."""
    keys = ("id", "type", "topic", "camera_info_topic", "frame_id", "link_frame", "parent_frame", "hz",
            "width", "height", "hfov_deg", "model", "dynamic")
    out = {k: s[k] for k in keys if k in s}
    if s.get("position") is not None:
        out["pose"] = {"position": [_r(v) for v in s["position"]], "quat_xyzw": [_r(v) for v in s["quat_xyzw"]]}
    if s["type"] == "lidar":
        out["channels"] = 32 // s["keep_every"] if s["model"] == "HESAI_XT32_SD10" else None
    return out


def manifest(layout: Layout) -> dict[str, Any]:
    cfg = layout.cfg
    ros = cfg["ros"]
    lo, hi = layout.bounds
    cams = []
    for c in layout.cameras:
        body = camera_body_quat(c.position, c.look_at)
        base = f"{ros['topic_prefix']}/{c.cam_id}"
        cams.append({
            "id": c.cam_id, "name": c.name,
            "pose": {"position": [_r(v) for v in c.position], "quat_xyzw": [_r(v) for v in body]},
            "quat_xyzw_optical": [_r(v) for v in _quat_mul(body, BODY_TO_OPTICAL)],
            "frame_id": f"{c.cam_id}_optical",
            "look_at": [_r(v) for v in c.look_at],
            "hfov_deg": c.hfov_deg, "width": c.width, "height": c.height,
            "image_topic": f"{base}/image_raw", "camera_info_topic": f"{base}/camera_info",
            "prim_path": f"/World/CCTV/{c.cam_id}/Camera",
        })
    return {
        "scene_id": cfg["scene_id"], "seed": cfg["seed"], "units": "m", "frame_id": "map",
        "bounds": {"min": [_r(v) for v in lo], "max": [_r(v) for v in hi]},
        "walls": [{**w, "start": [_r(v) for v in w["start"]], "end": [_r(v) for v in w["end"]]} for w in layout.walls],
        "aisles": [{"id": a["id"], "category": a["category"], "polygon": [[_r(x), _r(y)] for x, y in a["polygon"]]}
                   for a in layout.aisles],
        "endcaps": [{"id": e["id"], "category": e["category"],
                     "polygon": [[_r(x), _r(y)] for x, y in e["polygon"]]} for e in layout.endcaps],
        "shelves": [{"id": s.shelf_id, "aisle_id": s.zone,
                     "pose": {"position": [_r(v) for v in s.position], "yaw": _r(math.radians(s.yaw_deg))},
                     "size": [_r(v) for v in s.size], "levels": len(s.level_heights),
                     "level_heights": [_r(v) for v in s.level_heights],
                     "slots_per_level": s.slots_per_level} for s in layout.shelves],
        "cameras": cams,
        "spawn_points": [{"id": sp["id"], "position": [_r(v) for v in sp["position"]],
                          "yaw": _r(math.radians(sp["yaw_deg"]))} for sp in layout.spawns],
        "robots": [{"id": r["id"], "namespace": r["namespace"], "model": r["model"], "kind": r["kind"],
                    "payload": r["payload"], "spawn_point": r["spawn_point"], "prim_path": r["prim_path"],
                    "sensors": [_sensor_entry(s) for s in r["sensors"]],
                    "base_frame": f"{r['namespace']}/base_link",
                    "odom_topic": f"/{r['namespace']}/odom", "joint_states_topic": f"/{r['namespace']}/joint_states"}
                   for r in layout.robots],
        "ros": {"distro": "jazzy", "domain_id": ros["domain_id"], "rmw_implementation": "rmw_fastrtps_cpp",
                "clock_topic": "/clock", "publish_hz": ros["publish_hz"],
                "robot_state_hz": ros["robot_state_hz"], "render_hz": ros["render_hz"],
                "ground_truth_tf": ros["ground_truth_tf"], "odom_tf": ros["odom_tf"]},
        "files": {"usd": cfg["output"]["usd"], "usd_with_robots": robots_usd_path(cfg), "inventory": "inventory_ground_truth.json",
                  "map_yaml": "map/store_map.yaml"},
    }


def occupancy_map(layout: Layout, out_dir: str) -> str:
    """Nav2 map_server files (PGM + YAML) of everything standing on the floor."""
    res = layout.cfg["output"]["map_resolution"]
    (x0, y0, _), (x1, y1, _) = layout.bounds
    w, h = int(math.ceil((x1 - x0) / res)), int(math.ceil((y1 - y0) / res))
    grid = bytearray([254]) * (w * h)
    for _, ax, ay, bx, by in layout.footprints:
        i0, i1 = max(0, int((ax - x0) / res)), min(w, int(math.ceil((bx - x0) / res)))
        j0, j1 = max(0, int((ay - y0) / res)), min(h, int(math.ceil((by - y0) / res)))
        for j in range(j0, j1):
            row = (h - 1 - j) * w          # image row 0 is the top, i.e. the highest y
            grid[row + i0:row + i1] = bytes(i1 - i0)
    os.makedirs(out_dir, exist_ok=True)
    pgm = os.path.join(out_dir, "store_map.pgm")
    with open(pgm, "wb") as f:
        f.write(f"P5\n{w} {h}\n255\n".encode())
        f.write(bytes(grid))
    yml = os.path.join(out_dir, "store_map.yaml")
    with open(yml, "w", encoding="utf-8") as f:
        f.write(f"image: store_map.pgm\nmode: trinary\nresolution: {res}\n"
                f"origin: [{_r(x0)}, {_r(y0)}, 0.0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n")
    return yml


def write_all(layout: Layout, out_dir: str) -> dict[str, str]:
    """Write every output file into out_dir and return their paths by name."""
    os.makedirs(out_dir, exist_ok=True)
    paths = {
        "manifest": os.path.join(out_dir, "scene_manifest.json"),
        "ground_truth": os.path.join(out_dir, "inventory_ground_truth.json"),
        "inventory_csv": os.path.join(out_dir, "inventory.csv"),
    }
    with open(paths["manifest"], "w", encoding="utf-8") as f:
        json.dump(manifest(layout), f, indent=1)
    with open(paths["ground_truth"], "w", encoding="utf-8") as f:
        json.dump(ground_truth(layout), f, indent=1)
    rows = inventory_rows(layout)
    with open(paths["inventory_csv"], "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    paths["map"] = occupancy_map(layout, os.path.join(out_dir, "map"))
    return paths
