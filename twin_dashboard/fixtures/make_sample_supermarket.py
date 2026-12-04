#!/usr/bin/env python3
"""Write a sample supermarket scene manifest and inventory ground truth.

The output follows the scene-manifest schema shared with the Isaac Sim scene
(map frame, metres, z up). It stands in for the real scene outputs so the
server and dashboard can run without the simulator.

Layout: a 26 x 18 m store with 5 shelf rows running along x. The rows form
4 aisles. The two outer rows are single-sided; the three inner rows are
back-to-back gondolas, written as two shelves that face opposite aisles.
Each row has 4 shelf units of 2.5 m.

Conventions follow the scene contract: shelf yaw is the direction the shelf
front faces, and inventory level and slot numbers start at 1.
Camera poses use the "world" convention: the camera body looks along its
+x axis with +z up, so a positive pitch tilts the view down.

Usage: python3 make_sample_supermarket.py [out_dir]
"""

import json
import math
import random
import sys
from pathlib import Path

STORE_X, STORE_Y, WALL_H = 26.0, 18.0, 4.0
ROW_Y = [2.5, 6.0, 9.5, 13.0, 16.5]
SHELF_X0, UNIT_LEN, UNITS_PER_ROW = 8.0, 2.5, 4
SHELF_DEPTH, SHELF_H, LEVELS, SLOTS = 0.5, 1.8, 4, 6
CAM_W, CAM_H, CAM_Z = 1280, 720, 3.6

AISLES = [
    ("A1", "Produce & Bakery"),
    ("A2", "Beverages & Snacks"),
    ("A3", "Pantry & Canned"),
    ("A4", "Household & Care"),
]

PRODUCTS = {
    "Produce & Bakery": ["Sourdough Loaf", "Baguette", "Croissant 4pk", "Bananas 1kg",
                         "Red Apples", "Avocados 3pk", "Tomatoes Vine", "Baby Spinach"],
    "Beverages & Snacks": ["Sparkling Water 1.5L", "Cola 2L", "Orange Juice 1L", "Cold Brew",
                           "Potato Chips", "Tortilla Chips", "Trail Mix", "Dark Chocolate"],
    "Pantry & Canned": ["Spaghetti 500g", "Basmati Rice 1kg", "Olive Oil 750ml", "Tomato Passata",
                        "Black Beans Can", "Tuna in Oil", "Oat Flakes", "Peanut Butter"],
    "Household & Care": ["Dish Soap", "Laundry Pods", "Paper Towels 6pk", "Toilet Paper 12pk",
                         "Shampoo", "Toothpaste", "Hand Soap", "Sponges 3pk"],
}


def quat_from_yaw_pitch(yaw: float, pitch: float) -> list[float]:
    """Quaternion [x, y, z, w] for Rz(yaw) * Ry(pitch), angles in radians."""
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    return [round(v, 6) for v in (-sy * sp, cy * sp, sy * cp, cy * cp)]


def build_shelves() -> list[dict]:
    """Shelf units for every row. Inner rows yield one shelf per facing aisle."""
    shelves = []
    for row, y in enumerate(ROW_Y):
        # A shelf face at row r faces aisle r (on its +y side) and aisle r-1 (on its -y side).
        faces = []
        if row < len(AISLES):
            faces.append((AISLES[row][0], +1))
        if row > 0:
            faces.append((AISLES[row - 1][0], -1))
        double = len(faces) == 2
        for aisle_id, side in faces:
            cy = y + side * SHELF_DEPTH / 2 if double else y
            for u in range(UNITS_PER_ROW):
                cx = SHELF_X0 + UNIT_LEN * (u + 0.5)
                shelves.append({
                    "id": f"{aisle_id}-{'N' if side > 0 else 'S'}{u + 1}",
                    "aisle_id": aisle_id,
                    # yaw is the direction the shelf front faces: into its aisle.
                    "pose": {"position": [cx, round(cy, 3), 0.0],
                             "yaw": round(math.pi / 2 if side > 0 else -math.pi / 2, 6)},
                    "size": [UNIT_LEN - 0.05, SHELF_DEPTH, SHELF_H],
                    "levels": LEVELS,
                    "slots_per_level": SLOTS,
                })
    return shelves


def build_aisles() -> list[dict]:
    aisles = []
    for i, (aid, cat) in enumerate(AISLES):
        y0 = ROW_Y[i] + SHELF_DEPTH / 2 + (SHELF_DEPTH / 2 if i > 0 else 0)
        y1 = ROW_Y[i + 1] - SHELF_DEPTH / 2 - (SHELF_DEPTH / 2 if i + 1 < len(ROW_Y) - 1 else 0)
        x0, x1 = SHELF_X0, SHELF_X0 + UNIT_LEN * UNITS_PER_ROW
        aisles.append({"id": aid, "category": cat,
                       "polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]})
    return aisles


def build_cameras() -> list[dict]:
    specs = [
        ("cam_entrance", "Entrance", (1.0, 1.0), (6.0, 5.0)),
        ("cam_checkout", "Checkout", (1.0, 17.0), (6.0, 12.0)),
        ("cam_a1", "Aisle 1", (6.5, 4.25), (16.0, 4.25)),
        ("cam_a2", "Aisle 2", (19.5, 7.75), (10.0, 7.75)),
        ("cam_a3", "Aisle 3", (6.5, 11.25), (16.0, 11.25)),
        ("cam_a4", "Aisle 4", (19.5, 14.75), (10.0, 14.75)),
        ("cam_backroom", "Back Wall", (25.0, 1.0), (20.0, 9.0)),
        ("cam_overview", "Store Overview", (25.0, 17.0), (14.0, 8.0)),
    ]
    cams = []
    for cid, name, (x, y), (tx, ty) in specs:
        dist = math.hypot(tx - x, ty - y)
        yaw = math.atan2(ty - y, tx - x)
        pitch = math.atan2(CAM_Z - 0.6, dist)
        cams.append({
            "id": cid, "name": name,
            "pose": {"position": [x, y, CAM_Z], "quat_xyzw": quat_from_yaw_pitch(yaw, pitch)},
            "hfov_deg": 90.0 if "aisle" not in name.lower() else 70.0,
            "width": CAM_W, "height": CAM_H,
            "image_topic": f"/store/cctv/{cid}/image_raw",
            "camera_info_topic": f"/store/cctv/{cid}/camera_info",
        })
    return cams


def build_walls() -> list[dict]:
    # The front wall (x = 0) leaves a 3 m entrance gap between y = 1.5 and y = 4.5.
    pts = [
        ("wall_south", [0, 0], [STORE_X, 0]),
        ("wall_east", [STORE_X, 0], [STORE_X, STORE_Y]),
        ("wall_north", [STORE_X, STORE_Y], [0, STORE_Y]),
        ("wall_west_a", [0, STORE_Y], [0, 4.5]),
        ("wall_west_b", [0, 1.5], [0, 0]),
    ]
    return [{"id": i, "start": s, "end": e, "height": WALL_H} for i, s, e in pts]


def build_inventory(shelves: list[dict], aisles: list[dict], rng: random.Random) -> list[dict]:
    cat_of = {a["id"]: a["category"] for a in aisles}
    items = []
    for sh in shelves:
        cat = cat_of[sh["aisle_id"]]
        names = PRODUCTS[cat]
        (cx, cy, _), yaw = sh["pose"]["position"], sh["pose"]["yaw"]
        length, _, height = sh["size"]
        front = 1.0 if math.sin(yaw) > 0 else -1.0
        # A handful of shelves are badly depleted so the stock view has contrast.
        empty_p = 0.45 if rng.random() < 0.15 else 0.06
        for level in range(sh["levels"]):
            for slot in range(sh["slots_per_level"]):
                name = names[(slot + level * 3 + len(items)) % len(names)]
                x = cx - length / 2 + length * (slot + 0.5) / sh["slots_per_level"]
                z = 0.15 + (height - 0.2) * level / sh["levels"]
                items.append({
                    "sku": "",
                    "name": name, "category": cat,
                    "aisle_id": sh["aisle_id"], "shelf_id": sh["id"],
                    "level": level + 1, "slot": slot + 1,
                    "position": [round(x, 3), round(cy + front * SHELF_DEPTH * 0.3, 3), round(z, 3)],
                    "empty": rng.random() < empty_p,
                })
    return items


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "sample_supermarket"
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    shelves, aisles = build_shelves(), build_aisles()
    manifest = {
        "scene_id": "supermarket_sample",
        "units": "m",
        "frame_id": "map",
        "bounds": {"min": [0.0, 0.0, 0.0], "max": [STORE_X, STORE_Y, WALL_H]},
        "walls": build_walls(),
        "aisles": aisles,
        "shelves": shelves,
        "cameras": build_cameras(),
        "spawn_points": [
            {"id": "dock_1", "position": [3.0, 8.0, 0.0], "yaw": 0.0},
            {"id": "dock_2", "position": [3.0, 10.0, 0.0], "yaw": 0.0},
            {"id": "dock_3", "position": [22.0, 9.0, 0.0], "yaw": math.pi},
        ],
    }
    # SKUs are numbered per product in first-seen order, so they are stable between runs.
    inv = build_inventory(shelves, aisles, rng)
    skus = {}
    for it in inv:
        it["sku"] = skus.setdefault((it["category"], it["name"]), f"SKU-{10001 + len(skus)}")
    (out / "scene_manifest.json").write_text(json.dumps(manifest, indent=2))
    (out / "inventory_ground_truth.json").write_text(json.dumps(inv, indent=1))
    print(f"wrote {out}: {len(shelves)} shelves, {len(manifest['cameras'])} cameras, {len(inv)} slots")


if __name__ == "__main__":
    main()
