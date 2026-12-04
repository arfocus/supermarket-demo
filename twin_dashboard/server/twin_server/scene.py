"""Scene manifest and inventory loading, plus stock summaries.

The manifest describes the static environment (walls, aisles, shelves,
cameras, spawn points) in the map frame, in metres, z up. The inventory is a
flat list of shelf slots. Nothing here knows what kind of store it is: every
name, category and count comes from the two JSON files.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

MANIFEST_FILE = "scene_manifest.json"
INVENTORY_FILE = "inventory_ground_truth.json"


class Scene:
    def __init__(self, scene_dir: Path):
        self.dir = scene_dir
        self.manifest: dict[str, Any] = json.loads((scene_dir / MANIFEST_FILE).read_text())
        inv_path = scene_dir / INVENTORY_FILE
        self.inventory: list[dict[str, Any]] = json.loads(inv_path.read_text()) if inv_path.exists() else []
        for key in ("walls", "aisles", "shelves", "cameras", "spawn_points"):
            self.manifest.setdefault(key, [])
        # Key of a slot: (shelf_id, level, slot). Used to apply stock changes in place.
        self._slot_index = {(i["shelf_id"], i["level"], i["slot"]): n for n, i in enumerate(self.inventory)}
        self.inventory_version = 0

    @property
    def cameras(self) -> list[dict[str, Any]]:
        return self.manifest["cameras"]

    def camera(self, cam_id: str) -> dict[str, Any] | None:
        return next((c for c in self.cameras if c["id"] == cam_id), None)

    def start_pose(self, robot) -> tuple[float, float, float]:
        """A robot's start pose: its configured pose, else its spawn point."""
        if robot.pose:
            return robot.pose[0], robot.pose[1], robot.pose[2] if len(robot.pose) > 2 else 0.0
        return self.spawn(robot.spawn)

    def spawn(self, spawn_id: str | None) -> tuple[float, float, float]:
        """Position and yaw of a spawn point. Falls back to the first one, then the bounds centre."""
        pts = self.manifest["spawn_points"]
        sp = next((p for p in pts if p["id"] == spawn_id), pts[0] if pts else None)
        if sp:
            return sp["position"][0], sp["position"][1], sp.get("yaw", 0.0)
        lo, hi = self.manifest["bounds"]["min"], self.manifest["bounds"]["max"]
        return (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, 0.0

    def set_slot_empty(self, shelf_id: str, level: int, slot: int, empty: bool) -> dict[str, Any] | None:
        """Change one slot's stock flag. Returns the updated item, or None if the slot is unknown."""
        n = self._slot_index.get((shelf_id, level, slot))
        if n is None:
            return None
        self.inventory[n]["empty"] = empty
        self.inventory_version += 1
        return self.inventory[n]

    def summary(self) -> dict[str, Any]:
        """Stock counts per aisle and per shelf: {aisles: [...], shelves: {...}, totals: {...}}."""
        shelf_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "empty": 0})
        aisle_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "empty": 0})
        for it in self.inventory:
            for stats in (shelf_stats[it["shelf_id"]], aisle_stats[it["aisle_id"]]):
                stats["total"] += 1
                stats["empty"] += int(bool(it["empty"]))
        # Groups: manifest aisles, then end-caps, then any other aisle_id found only in the inventory.
        groups = [(a["id"], a.get("category", "")) for a in self.manifest["aisles"] + self.manifest.get("endcaps", [])]
        known = {g for g, _ in groups}
        groups += [(g, "") for g in sorted(aisle_stats) if g not in known]
        aisles = []
        for gid, cat in groups:
            s = aisle_stats.get(gid, {"total": 0, "empty": 0})
            aisles.append({"id": gid, "category": cat, **s, "fill": _fill(s)})
        shelves = {sid: {**s, "fill": _fill(s)} for sid, s in shelf_stats.items()}
        total = sum(s["total"] for s in shelf_stats.values())
        empty = sum(s["empty"] for s in shelf_stats.values())
        return {"aisles": aisles, "shelves": shelves,
                "totals": {"total": total, "empty": empty, "fill": _fill({"total": total, "empty": empty})},
                "version": self.inventory_version}


def _fill(s: dict[str, int]) -> float:
    return 1.0 if s["total"] == 0 else round(1.0 - s["empty"] / s["total"], 4)


# ---- shelf geometry, as defined by the scene contract ------------------------------
# A shelf's pose.yaw is the direction its front faces. size is [length along the
# shelf, depth, height]. Inventory level and slot numbers start at 1 (level 1 = base deck).


def shelf_box_yaw(shelf: dict[str, Any]) -> float:
    """Rotation of the shelf box whose local +x runs along the shelf and local +y points out of the front."""
    return shelf["pose"].get("yaw", 0.0) - math.pi / 2


def slots_on_level(shelf: dict[str, Any], level: int) -> int:
    """Facings on a 1-based level. slots_per_level may be one number or a list per level."""
    spl = shelf.get("slots_per_level", 1)
    if isinstance(spl, list):
        return max(1, spl[min(max(level - 1, 0), len(spl) - 1)]) if spl else 1
    return max(1, int(spl))


def level_bottom(shelf: dict[str, Any], level: int) -> float:
    """Height of a 1-based level's board above the shelf base, in metres."""
    heights = shelf.get("level_heights")
    if heights:
        return heights[min(max(level - 1, 0), len(heights) - 1)]
    levels = max(1, shelf.get("levels", 1))
    return 0.08 + (shelf["size"][2] - 0.1) * (level - 1) / levels


def level_height(shelf: dict[str, Any], level: int) -> float:
    """Clear height of a 1-based level, up to the next board or the shelf top."""
    levels = max(1, shelf.get("levels", 1))
    top = level_bottom(shelf, level + 1) if level < levels else shelf["size"][2]
    return max(0.05, top - level_bottom(shelf, level))
