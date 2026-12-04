#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the store layout without booting Isaac Sim, and optionally write the outputs.

Rebuilds the layout from the config with the same code the simulator uses,
then checks the properties later episodes rely on:

* every aisle, and the promenades around the runs, are at least aisles.min_width
  wide, measured between the real outermost geometry (price channels included);
* every unit stands inside its shelf board and below the board above it;
* no two units on a shelf overlap, jitter included;
* slot ids are unique and at least one facing is empty;
* every spawn point has a clear disc of 0.6 m radius around it, and robots
  spawn at least 1.2 m apart.

    python3 scripts/check_layout.py [--config config/store.yaml] [--seed N] [--write]

--write puts scene_manifest.json, inventory_ground_truth.json, inventory.csv
and the occupancy map into the output directory. Exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sim"))

from store import config as store_config  # noqa: E402
from store import exports, layout as store_layout  # noqa: E402
from store.layout import CHANNEL_DEPTH, sku_footprint  # noqa: E402

SPAWN_CLEAR_RADIUS = 0.6
# Least distance between two robots' spawn points, centre to centre.
ROBOT_SPACING = 1.2


def check(lay) -> list[str]:
    cfg = lay.cfg
    errors: list[str] = []
    min_w = cfg["aisles"]["min_width"]

    for a in lay.aisles:
        ya, yb = a["polygon"][0][1], a["polygon"][2][1]
        clear = (yb - ya) - 2 * CHANNEL_DEPTH
        print(f"  aisle {a['id']} ({a['category']}): clear width {clear:.3f} m")
        if clear < min_w:
            errors.append(f"aisle {a['id']} is {clear:.3f} m wide, below {min_w}")

    runs = [f for f in lay.footprints if f[0].startswith(("run", "endcap"))]
    W, L = cfg["store"]["width"], cfg["store"]["length"]
    lo_y, hi_y = min(f[2] for f in runs), max(f[4] for f in runs)
    front_x, back_x = min(f[1] for f in runs), max(f[3] for f in runs)
    counters_x = max((f[3] for f in lay.footprints if f[0].startswith("checkout")), default=0.0)
    gaps = {"side promenade right": lo_y + W / 2, "side promenade left": W / 2 - hi_y,
            "back promenade": L - back_x, "front promenade (counters to end-caps)": front_x - counters_x}
    for name, width in gaps.items():
        print(f"  {name}: {width:.3f} m")
        if width < min_w:
            errors.append(f"{name} is {width:.3f} m, below {min_w}")

    levels = cfg["gondola"]["levels"]
    bt = cfg["gondola"]["board_thickness"]
    by_shelf = defaultdict(list)
    for s in lay.slots:
        w, d, h = sku_footprint(lay.skus[s.sku])
        k = s.level - 1
        ceiling = levels[k + 1] - bt if k + 1 < len(levels) else levels[k] + cfg["gondola"]["top_clearance"]
        if levels[k] + h > ceiling:
            errors.append(f"{s.slot_id}: {s.sku} is {h:.3f} m tall, shelf gives {ceiling - levels[k]:.3f}")
        for u in s.units:
            yaw = math.radians(s.yaw_deg)
            along = (-math.sin(yaw), math.cos(yaw))
            pos_along = u.position[0] * along[0] + u.position[1] * along[1]
            by_shelf[(s.shelf_id, s.level)].append((pos_along, w, u.depth_index, s.slot_id))
    for key, units in by_shelf.items():
        for depth in {u[2] for u in units}:
            row = sorted(u for u in units if u[2] == depth)
            for a, b in zip(row, row[1:]):
                overlap = (a[0] + a[1] / 2) - (b[0] - b[1] / 2)
                if overlap > 1e-6:
                    errors.append(f"{a[3]} and {b[3]} overlap by {overlap * 1000:.1f} mm")

    for s in lay.slots:
        face = "Face" if s.side == "F" else f"Face_{s.side}"
        group = "Endcaps/E" + s.zone[1:] if s.zone.startswith("E") else None
        for b in lay.boxes:
            if not b.path.endswith(f"Board_B{s.bay:02d}_S{s.level}"):
                continue
            if group and not b.path.startswith(group):
                continue
            if not group and f"/{face}/" not in b.path:
                continue
            lo = [b.center[i] - b.size[i] / 2 for i in range(3)]
            hi = [b.center[i] + b.size[i] / 2 for i in range(3)]
            if all(lo[0] - 1e-6 <= u.position[0] <= hi[0] + 1e-6 and lo[1] - 1e-6 <= u.position[1] <= hi[1] + 1e-6
                   and abs(u.position[2] - hi[2]) < 1e-6 for u in s.units):
                break
        else:
            if s.units:
                errors.append(f"{s.slot_id}: a unit is not standing on its board")

    dupes = [k for k, n in Counter(s.slot_id for s in lay.slots).items() if n > 1]
    if dupes:
        errors.append(f"duplicate slot ids: {dupes[:5]}")
    if not any(s.quantity == 0 for s in lay.slots):
        errors.append("no empty facings; out-of-stock detection has nothing to find")

    for i, a in enumerate(lay.robots):
        for b in lay.robots[i + 1:]:
            gap = math.dist(a["position"][:2], b["position"][:2])
            if gap < ROBOT_SPACING:
                errors.append(f"robots {a['id']} and {b['id']} spawn {gap:.2f} m apart, below {ROBOT_SPACING}")
    for sp in lay.spawns:
        x, y, _ = sp["position"]
        for name, ax, ay, bx, by in lay.footprints:
            cx, cy = min(max(x, ax), bx), min(max(y, ay), by)
            if math.hypot(cx - x, cy - y) < SPAWN_CLEAR_RADIUS:
                errors.append(f"spawn {sp['id']} is within {SPAWN_CLEAR_RADIUS} m of {name}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--write", action="store_true", help="also write the output files")
    args = parser.parse_args()

    cfg = store_config.load(args.config, seed=args.seed)
    lay = store_layout.build(cfg)
    units = sum(s.quantity for s in lay.slots)
    empty = sum(1 for s in lay.slots if s.quantity == 0)
    low = sum(1 for s in lay.slots if 0 < s.quantity < s.capacity)
    print(f"seed {cfg['seed']}: {len(lay.slots)} facings, {units} units, {empty} empty, {low} low, "
          f"{len(lay.tags)} price tags, {len(lay.shelves)} shelves, {len(lay.boxes)} boxes, "
          f"{len(set(s.sku for s in lay.slots))} SKUs on shelves")
    errors = check(lay)
    if args.write:
        out = store_config.project_path(cfg, cfg["output"]["out_dir"])
        for name, path in exports.write_all(lay, out).items():
            print(f"  wrote {name}: {path}")
    for e in errors[:40]:
        print(f"FAIL {e}")
    print("FAIL" if errors else "PASS", f"({len(errors)} problems)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
