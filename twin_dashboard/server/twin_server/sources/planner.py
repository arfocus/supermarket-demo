"""2D grid path planner over the scene manifest, used by the mock robots.

The occupancy grid marks every shelf footprint and wall segment, inflated by
the robot radius. Paths come from 8-connected A* and are then shortened by
dropping waypoints that have a clear straight line between them.
"""

from __future__ import annotations

import heapq
import math
from typing import Any

import numpy as np

from ..scene import shelf_box_yaw


class GridPlanner:
    def __init__(self, manifest: dict[str, Any], resolution: float = 0.2, inflation: float = 0.45):
        lo, hi = manifest["bounds"]["min"], manifest["bounds"]["max"]
        self.res = resolution
        self.ox, self.oy = lo[0], lo[1]
        self.w = int(math.ceil((hi[0] - lo[0]) / resolution))
        self.h = int(math.ceil((hi[1] - lo[1]) / resolution))
        self.occ = np.zeros((self.h, self.w), dtype=bool)
        xs = self.ox + (np.arange(self.w) + 0.5) * resolution
        ys = self.oy + (np.arange(self.h) + 0.5) * resolution
        gx, gy = np.meshgrid(xs, ys)
        for sh in manifest.get("shelves", []):
            px, py, _ = sh["pose"]["position"]
            yaw = shelf_box_yaw(sh)
            hl, hw = sh["size"][0] / 2 + inflation, sh["size"][1] / 2 + inflation
            c, s = math.cos(yaw), math.sin(yaw)
            lx = (gx - px) * c + (gy - py) * s
            ly = -(gx - px) * s + (gy - py) * c
            self.occ |= (np.abs(lx) <= hl) & (np.abs(ly) <= hw)
        for wall in manifest.get("walls", []):
            (x0, y0), (x1, y1) = wall["start"][:2], wall["end"][:2]
            self.occ |= _segment_dist(gx, gy, x0, y0, x1, y1) <= inflation
        # The outer ring of cells is always blocked so paths stay inside the bounds.
        self.occ[0, :] = self.occ[-1, :] = True
        self.occ[:, 0] = self.occ[:, -1] = True

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return (min(max(int((y - self.oy) / self.res), 0), self.h - 1),
                min(max(int((x - self.ox) / self.res), 0), self.w - 1))

    def center(self, r: int, c: int) -> tuple[float, float]:
        return self.ox + (c + 0.5) * self.res, self.oy + (r + 0.5) * self.res

    def free(self, x: float, y: float) -> bool:
        return not self.occ[self.cell(x, y)]

    def nearest_free(self, x: float, y: float) -> tuple[float, float]:
        """Closest free cell centre to (x, y), searched in growing square rings."""
        r0, c0 = self.cell(x, y)
        if not self.occ[r0, c0]:
            return x, y
        for rad in range(1, max(self.w, self.h)):
            best = None
            for r in range(r0 - rad, r0 + rad + 1):
                for c in (c0 - rad, c0 + rad) if abs(r - r0) != rad else range(c0 - rad, c0 + rad + 1):
                    if 0 <= r < self.h and 0 <= c < self.w and not self.occ[r, c]:
                        d = (r - r0) ** 2 + (c - c0) ** 2
                        if best is None or d < best[0]:
                            best = (d, r, c)
            if best:
                return self.center(best[1], best[2])
        return x, y

    def plan(self, start: tuple[float, float], goal: tuple[float, float]) -> list[tuple[float, float]]:
        """Waypoints from start to goal (both included). Empty if the goal is unreachable."""
        goal = self.nearest_free(*goal)
        sx, sy = self.nearest_free(*start)
        s, g = self.cell(sx, sy), self.cell(*goal)
        openq = [(0.0, s)]
        came: dict[tuple[int, int], tuple[int, int]] = {}
        cost = {s: 0.0}
        steps = [(dr, dc, math.hypot(dr, dc)) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if dr or dc]
        while openq:
            _, cur = heapq.heappop(openq)
            if cur == g:
                break
            for dr, dc, step in steps:
                nr, nc = cur[0] + dr, cur[1] + dc
                if not (0 <= nr < self.h and 0 <= nc < self.w) or self.occ[nr, nc]:
                    continue
                nxt, nc_cost = (nr, nc), cost[cur] + step
                if nc_cost < cost.get(nxt, math.inf):
                    cost[nxt] = nc_cost
                    came[nxt] = cur
                    heapq.heappush(openq, (nc_cost + math.hypot(g[0] - nr, g[1] - nc), nxt))
        if g not in cost:
            return []
        cells = [g]
        while cells[-1] != s:
            cells.append(came[cells[-1]])
        pts = [self.center(*c) for c in reversed(cells)]
        pts[0], pts[-1] = (sx, sy), goal
        return [start] + self._shortcut(pts)

    def _line_free(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (self.res * 0.5)))
        return all(self.free(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n + 1))

    def _shortcut(self, pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out, i = [pts[0]], 0
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not self._line_free(pts[i], pts[j]):
                j -= 1
            out.append(pts[j])
            i = j
        return out


def _segment_dist(px, py, x0, y0, x1, y1):
    """Distance from each grid point (px, py) to the segment (x0, y0)-(x1, y1)."""
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy or 1e-9
    t = np.clip(((px - x0) * dx + (py - y0) * dy) / L2, 0, 1)
    return np.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def patrol_route(manifest: dict[str, Any]) -> list[tuple[float, float]]:
    """A serpentine loop through every aisle, built from the aisle polygons.

    Each aisle contributes its two end points along its long axis, at the
    polygon's centreline. Alternate aisles are walked in opposite directions.
    """
    route = []
    aisles = sorted(manifest.get("aisles", []), key=lambda a: _sort_key(a["polygon"]))
    for i, a in enumerate(aisles):
        xs = [p[0] for p in a["polygon"]]
        ys = [p[1] for p in a["polygon"]]
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        if max(xs) - min(xs) >= max(ys) - min(ys):
            ends = [(min(xs) - 0.6, cy), (max(xs) + 0.6, cy)]
        else:
            ends = [(cx, min(ys) - 0.6), (cx, max(ys) + 0.6)]
        route.extend(ends if i % 2 == 0 else ends[::-1])
    return route


def _sort_key(poly: list[list[float]]) -> tuple[float, float]:
    """Polygon centroid as (y, x), so aisles are ordered by y and then x."""
    return (sum(p[1] for p in poly) / len(poly), sum(p[0] for p in poly) / len(poly))
