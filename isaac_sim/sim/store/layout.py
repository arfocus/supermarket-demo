# SPDX-License-Identifier: Apache-2.0
"""Where everything in the store goes, derived from the config.

Pure Python, no Isaac Sim and no numpy, so scripts/check_layout.py can rebuild
the whole store on any Python 3 with PyYAML. The USD builder (scene.py) and the
exporters (exports.py) both read the Layout this module returns, so the stage,
the inventory and the map cannot disagree.

Frame: +x from the entrance wall to the back wall, +y to the left when facing
+x, +z up, origin on the floor at the inner face of the entrance wall, halfway
across the store. All randomness comes from one random.Random(seed), consumed
in a fixed order, so a seed gives the same store on every machine.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from . import frames

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]

# Depth of the price channel that sticks out in front of each shelf board.
CHANNEL_DEPTH = 0.015
# Height of the price channel; its top sits just above the board top.
CHANNEL_HEIGHT = 0.05
# Space left between units standing one behind the other.
DEPTH_GAP = 0.004
# Shelf-edge label size: along the shelf, out of the channel, height.
TAG_SIZE = (0.075, 0.003, 0.034)


@dataclass
class Box:
    """A static axis-aligned box. path is relative to /World/Store."""

    path: str
    center: Vec3
    size: Vec3
    material: str
    collide: bool = True
    visible: bool = True


@dataclass
class Unit:
    """One product item standing on a shelf. position is its base centre."""

    depth_index: int
    position: Vec3
    yaw_deg: float


@dataclass
class Slot:
    """One facing: a column of units of a single planned SKU, front to back."""

    slot_id: str
    zone: str          # aisle "A1".."An" or end-cap "E<run>"
    side: str          # L / R when walking +x along an aisle, F for an end-cap
    bay: int
    level: int         # 1 = base deck
    index: int         # P number: from the entrance end (+x) along an aisle, from +y to -y on an end-cap
    sku: str           # planned SKU, kept even when the facing is empty
    capacity: int
    position: Vec3     # nominal base centre of the front unit, no jitter
    yaw_deg: float     # direction the product fronts face
    units: list[Unit] = field(default_factory=list)

    @property
    def shelf_id(self) -> str:
        return f"{self.zone}-{self.side}-B{self.bay:02d}"

    @property
    def quantity(self) -> int:
        return len(self.units)

    @property
    def prim_name(self) -> str:
        return f"{self.slot_id.replace('-', '_')}__{self.sku.replace('-', '_')}"


@dataclass
class Tag:
    """Shelf-edge price label under a block of facings of one SKU."""

    name: str
    sku: str
    position: Vec3     # centre of the label
    yaw_deg: float


@dataclass
class Shelf:
    """One bay of one shelf face: the unit the manifest calls a shelf."""

    shelf_id: str
    zone: str
    position: Vec3     # floor centre of the bay's shelf footprint
    yaw_deg: float     # direction the shelf faces
    size: Vec3         # along the shelf, depth, height
    level_heights: list[float]
    slots_per_level: list[int]


@dataclass
class Light:
    name: str
    center: Vec3
    length: float
    width: float
    along_x: bool


@dataclass
class Sign:
    name: str
    lines: list[str]
    center: Vec3
    yaw_deg: float     # direction the printed face looks
    size: Vec3         # width, thickness, height
    color: tuple[int, int, int]


@dataclass
class Camera:
    cam_id: str
    name: str
    position: Vec3
    look_at: Vec3
    hfov_deg: float
    width: int
    height: int


@dataclass
class Layout:
    cfg: dict[str, Any]
    boxes: list[Box] = field(default_factory=list)
    slots: list[Slot] = field(default_factory=list)
    tags: list[Tag] = field(default_factory=list)
    shelves: list[Shelf] = field(default_factory=list)
    lights: list[Light] = field(default_factory=list)
    signs: list[Sign] = field(default_factory=list)
    cameras: list[Camera] = field(default_factory=list)
    spawns: list[dict[str, Any]] = field(default_factory=list)
    robots: list[dict[str, Any]] = field(default_factory=list)
    views: list[dict[str, Any]] = field(default_factory=list)
    aisles: list[dict[str, Any]] = field(default_factory=list)
    endcaps: list[dict[str, Any]] = field(default_factory=list)
    walls: list[dict[str, Any]] = field(default_factory=list)
    footprints: list[tuple[str, float, float, float, float]] = field(default_factory=list)
    bounds: tuple[Vec3, Vec3] = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    skus: dict[str, dict[str, Any]] = field(default_factory=dict)


def _box(path: str, lo: Vec3, hi: Vec3, material: str, **kw) -> Box:
    center = tuple((a + b) / 2.0 for a, b in zip(lo, hi))
    size = tuple(abs(b - a) for a, b in zip(lo, hi))
    return Box(path, center, size, material, **kw)


def sku_footprint(sku: dict[str, Any]) -> Vec3:
    """(width along the shelf, depth into it, height) of one unit as it stands."""
    if sku["source"] == "ycb":
        ax, ay, az = sku["size"]
        turned = round(sku.get("front_yaw_deg", -90.0) / 90.0) % 2 == 1
        return (ax, az, ay) if turned else (az, ax, ay)
    w, d, h = sku["size"]
    return (w, d, h)


@dataclass
class _Face:
    """A shelf face in its own frame: s along the shelf, t into it from the front edge."""

    zone: str
    side: str
    category: str
    origin: Vec2       # the front edge at s = 0
    along: Vec2
    normal: Vec2       # outward, towards the shopper
    length: float
    bays: list[tuple[float, float]]   # usable s range of each bay
    path: str

    def point(self, s: float, t: float) -> Vec2:
        return (self.origin[0] + s * self.along[0] - t * self.normal[0],
                self.origin[1] + s * self.along[1] - t * self.normal[1])

    @property
    def yaw_deg(self) -> float:
        return math.degrees(math.atan2(self.normal[1], self.normal[0]))

    def aabb(self, s0: float, s1: float, t0: float, t1: float, z0: float, z1: float):
        a, b = self.point(s0, t0), self.point(s1, t1)
        return ((min(a[0], b[0]), min(a[1], b[1]), z0), (max(a[0], b[0]), max(a[1], b[1]), z1))


class _Builder:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.rng = random.Random(cfg["seed"])
        self.out = Layout(cfg=cfg)
        self.out.skus = {s["sku"]: s for s in cfg["catalog"]["skus"]}
        g = cfg["gondola"]
        self.sd, self.bp, self.bt = g["shelf_depth"], g["back_panel"], g["board_thickness"]
        self.gh, self.levels, self.ep = g["height"], list(g["levels"]), g["end_panel"]
        a = cfg["aisles"]
        self.x0 = a["first_bay_x"]
        self.x1 = self.x0 + a["bays"] * a["bay_width"]
        self.runs: list[tuple[float, float, str]] = []
        self.aisle_y: list[tuple[float, float]] = []

    # --- structure -----------------------------------------------------------

    def shell(self) -> None:
        s = self.cfg["store"]
        L, W, H, T = s["length"], s["width"], s["wall_height"], s["wall_thickness"]
        e_lo, e_hi = s["entrance_y"] - s["entrance_width"] / 2, s["entrance_y"] + s["entrance_width"] / 2
        if e_lo < -W / 2 + 0.3 or e_hi > W / 2 - 0.3:
            raise ValueError("the entrance does not fit in the front wall")
        o = self.out
        o.bounds = ((-T, -W / 2 - T, 0.0), (L + T, W / 2 + T, H))
        o.boxes.append(_box("FloorCollider", (-T, -W / 2 - T, -0.1), (L + T, W / 2 + T, 0.0),
                            "floor", visible=False))
        walls = [
            ("Front_Right", (-T, -W / 2 - T, 0), (0, e_lo, H)),
            ("Front_Left", (-T, e_hi, 0), (0, W / 2 + T, H)),
            ("Front_Lintel", (-T, e_lo, s["entrance_height"]), (0, e_hi, H)),
            ("Back", (L, -W / 2 - T, 0), (L + T, W / 2 + T, H)),
            ("Right", (0, -W / 2 - T, 0), (L, -W / 2, H)),
            ("Left", (0, W / 2, 0), (L, W / 2 + T, H)),
        ]
        for name, lo, hi in walls:
            o.boxes.append(_box(f"Walls/{name}", lo, hi, "wall"))
            if name != "Front_Lintel":
                o.footprints.append((f"wall {name}", lo[0], lo[1], hi[0], hi[1]))
        # Painted band along the side and back walls, just in front of the wall face.
        band = (2.55, 2.85)
        o.boxes.append(_box("Walls/Band_Back", (L - 0.01, -W / 2, band[0]), (L, W / 2, band[1]), "band", collide=False))
        o.boxes.append(_box("Walls/Band_Right", (0, -W / 2, band[0]), (L, -W / 2 + 0.01, band[1]), "band", collide=False))
        o.boxes.append(_box("Walls/Band_Left", (0, W / 2 - 0.01, band[0]), (L, W / 2, band[1]), "band", collide=False))
        if s["ceiling"]:
            o.boxes.append(_box("Ceiling", (-T, -W / 2 - T, H), (L + T, W / 2 + T, H + 0.1), "ceiling"))
        mid = -T / 2
        o.walls = [
            {"id": "front_right", "start": [mid, -W / 2 - T / 2], "end": [mid, e_lo], "height": H},
            {"id": "front_left", "start": [mid, e_hi], "end": [mid, W / 2 + T / 2], "height": H},
            {"id": "back", "start": [L + T / 2, -W / 2 - T / 2], "end": [L + T / 2, W / 2 + T / 2], "height": H},
            {"id": "right", "start": [-T / 2, -W / 2 - T / 2], "end": [L + T / 2, -W / 2 - T / 2], "height": H},
            {"id": "left", "start": [-T / 2, W / 2 + T / 2], "end": [L + T / 2, W / 2 + T / 2], "height": H},
        ]
        o.signs.append(Sign("StoreName", [s["name"]], (L - 0.03, 0.0, 3.35), 180.0, (6.0, 0.04, 0.8),
                            (25, 60, 120)))

    def run_positions(self) -> None:
        a = self.cfg["aisles"]
        n = a["count"]
        single, double = self.bp + self.sd, self.bp + 2 * self.sd
        kinds = ["pos"] + ["double"] * (n - 1) + ["neg"]
        total = sum(single if k != "double" else double for k in kinds) + n * a["width"]
        y = a["center_y"] - total / 2
        for i, kind in enumerate(kinds):
            depth = double if kind == "double" else single
            self.runs.append((y, y + depth, kind))
            y += depth
            if i < n:
                self.aisle_y.append((y, y + a["width"]))
                y += a["width"]
        W = self.cfg["store"]["width"]
        if self.runs[0][0] < -W / 2 + 0.5 or self.runs[-1][1] > W / 2 - 0.5:
            raise ValueError("the gondola runs do not fit across the store width")

    def gondolas(self) -> None:
        a = self.cfg["aisles"]
        cats = a["categories"]
        o = self.out
        for r, (y_lo, y_hi, kind) in enumerate(self.runs):
            base = f"Gondolas/Run{r}"
            if kind == "pos":
                bp = (y_lo, y_lo + self.bp)
            elif kind == "neg":
                bp = (y_hi - self.bp, y_hi)
            else:
                bp = (y_lo + self.sd, y_lo + self.sd + self.bp)
            o.boxes.append(_box(f"{base}/BackPanel", (self.x0, bp[0], 0), (self.x1, bp[1], self.gh), "back_panel"))
            o.boxes.append(_box(f"{base}/EndPanel_Front", (self.x0 - self.ep, y_lo, 0), (self.x0, y_hi, self.gh), "end_panel"))
            o.boxes.append(_box(f"{base}/EndPanel_Back", (self.x1, y_lo, 0), (self.x1 + self.ep, y_hi, self.gh), "end_panel"))
            o.footprints.append((f"run {r}", self.x0 - self.ep, y_lo - CHANNEL_DEPTH,
                                 self.x1 + self.ep, y_hi + CHANNEL_DEPTH))
            bw, nb, uw = a["bay_width"], a["bays"], self.cfg["gondola"]["upright"]
            bays = [(b * bw + (uw / 2 if b > 0 else 0.0), (b + 1) * bw - (uw / 2 if b < nb - 1 else 0.0))
                    for b in range(nb)]
            length = nb * bw
            if kind in ("double", "neg"):     # face towards -y: aisle r, its left side
                self._face(_Face(f"A{r}", "L", cats[r - 1], (self.x0, y_lo), (1.0, 0.0), (0.0, -1.0),
                                 length, bays, f"{base}/Face_L"), a["bay_width"])
            if kind in ("double", "pos"):     # face towards +y: aisle r+1, its right side
                self._face(_Face(f"A{r + 1}", "R", cats[r], (self.x0, y_hi), (1.0, 0.0), (0.0, 1.0),
                                 length, bays, f"{base}/Face_R"), a["bay_width"])
        for i, (ya, yb) in enumerate(self.aisle_y):
            o.aisles.append({"id": f"A{i + 1}", "category": cats[i],
                             "polygon": [[self.x0, ya], [self.x1, ya], [self.x1, yb], [self.x0, yb]],
                             "center_y": (ya + yb) / 2})

    def endcaps(self) -> None:
        o = self.out
        ecd = self.sd + self.bp
        xf, xb = self.x0 - self.ep - ecd, self.x0 - self.ep
        for e in self.cfg["endcaps"]:
            r = e["run"]
            if not 0 <= r < len(self.runs):
                raise ValueError(f"end-cap run {r} does not exist")
            y_lo, y_hi, _ = self.runs[r]
            base = f"Endcaps/E{r}"
            o.boxes.append(_box(f"{base}/BackPanel", (xb - self.bp, y_lo, 0), (xb, y_hi, self.gh), "back_panel"))
            o.boxes.append(_box(f"{base}/Side_Right", (xf, y_lo, 0), (xb - self.bp, y_lo + self.ep, self.gh), "end_panel"))
            o.boxes.append(_box(f"{base}/Side_Left", (xf, y_hi - self.ep, 0), (xb - self.bp, y_hi, self.gh), "end_panel"))
            o.footprints.append((f"endcap {r}", xf - CHANNEL_DEPTH, y_lo, xb, y_hi))
            width = (y_hi - y_lo) - 2 * self.ep
            face = _Face(f"E{r}", "F", e["category"], (xf, y_hi - self.ep), (0.0, -1.0), (-1.0, 0.0),
                         width, [(0.0, width)], f"{base}/Face")
            self._face(face, width, endcap=True)
            cat = self.cfg["catalog"]["categories"][e["category"]]
            o.signs.append(Sign(f"Endcap_E{r}", [cat["label"].upper()], (xf + ecd / 2, (y_lo + y_hi) / 2, self.gh + 0.17),
                                180.0, (y_hi - y_lo, 0.03, 0.3), tuple(cat["color"])))
            o.endcaps.append({"id": f"E{r}", "category": e["category"], "run": r,
                              "polygon": [[xf, y_lo], [xb, y_lo], [xb, y_hi], [xf, y_hi]]})

    def _face(self, f: _Face, bay_pitch: float, endcap: bool = False) -> None:
        o, st = self.out, self.cfg["stocking"]
        z_plinth = self.levels[0] - self.bt
        o.boxes.append(_box(f"{f.path}/Plinth", *f.aabb(0, f.length, 0, self.sd, 0, z_plinth), "plinth"))
        # Invisible wall in the plane of the price channels, up to just under the
        # second board: a robot cannot step onto the base deck or push its body
        # into the open space above it.
        barrier = min(self.cfg["gondola"]["nav_barrier_height"], self.levels[1] - self.bt)
        if barrier > 0:
            o.boxes.append(_box(f"{f.path}/NavBarrier", *f.aabb(0, f.length, -CHANNEL_DEPTH, 0, 0, barrier),
                                "plinth", visible=False))
        if not endcap:
            uw = self.cfg["gondola"]["upright"]
            for b in range(1, len(f.bays)):
                sb = b * bay_pitch
                o.boxes.append(_box(f"{f.path}/Upright_{b:02d}",
                                    *f.aabb(sb - uw / 2, sb + uw / 2, self.sd - 0.04, self.sd, 0, self.gh), "upright"))
        block = st["endcap_facing_block"] if endcap else st["facing_block"]
        skus = [s for s in self.cfg["catalog"]["skus"] if s["category"] == f.category]
        for b, (s0, s1) in enumerate(f.bays, start=1):
            counts = []
            for k, z in enumerate(self.levels):
                lvl = k + 1
                o.boxes.append(_box(f"{f.path}/Board_B{b:02d}_S{lvl}", *f.aabb(s0, s1, 0, self.sd, z - self.bt, z), "shelf"))
                o.boxes.append(_box(f"{f.path}/Channel_B{b:02d}_S{lvl}",
                                    *f.aabb(s0, s1, -CHANNEL_DEPTH, 0, z + 0.004 - CHANNEL_HEIGHT, z + 0.004), "channel"))
                top = self.levels[k + 1] - self.bt if k + 1 < len(self.levels) else z + self.cfg["gondola"]["top_clearance"]
                counts.append(self._stock(f, b, lvl, s0, s1, z, top - z, skus, block))
            mid = (s0 + s1) / 2
            p = f.point(mid, self.sd / 2)
            o.shelves.append(Shelf(f"{f.zone}-{f.side}-B{b:02d}", f.zone, (p[0], p[1], 0.0), f.yaw_deg,
                                   (s1 - s0, self.sd, self.gh), list(self.levels), counts))

    def _stock(self, f: _Face, bay: int, level: int, s0: float, s1: float, z: float, clearance: float,
               skus: list[dict[str, Any]], block: list[int]) -> int:
        """Fill one shelf segment with blocks of facings and return how many facings it got."""
        st, rng = self.cfg["stocking"], self.rng
        gap, setback = st["gap"], st["front_setback"]
        fits = [s for s in skus
                if sku_footprint(s)[2] + st["height_margin"] <= clearance
                and sku_footprint(s)[1] + setback <= self.sd]
        length = s1 - s0
        plan: list[tuple[dict[str, Any], int]] = []
        used, previous = 0.0, None
        while True:
            room = length - used
            options = [s for s in fits if sku_footprint(s)[0] <= room]
            if not options:
                break
            if previous is not None and len(options) > 1:
                options = [s for s in options if s["sku"] != previous] or options
            sku = rng.choice(options)
            w = sku_footprint(sku)[0]
            n = min(rng.randint(block[0], block[1]), int((room + gap) // (w + gap)))
            plan.append((sku, n))
            used += n * (w + gap)
            previous = sku["sku"]
        facings = sum(n for _, n in plan)
        if facings == 0:
            return 0
        used -= gap
        extra = (length - used) / (facings + 1)       # leftover spread evenly between facings
        cursor = s0 + extra
        index = 0
        forced = set(st["forced_empty"])
        for sku, n in plan:
            w, d, _ = sku_footprint(sku)
            block_start = cursor
            first_index = index + 1
            for _ in range(n):
                index += 1
                center = cursor + w / 2
                cursor += w + gap + extra
                self._slot(f, bay, level, index, sku, center, z, w, d, forced)
            block_mid = (block_start + cursor - gap - extra) / 2
            tp = f.point(block_mid, -(CHANNEL_DEPTH + TAG_SIZE[1] / 2))
            self.out.tags.append(Tag(f"{f.zone}_{f.side}_B{bay:02d}_S{level}_P{first_index:02d}", sku["sku"],
                                     (tp[0], tp[1], z + 0.004 - CHANNEL_HEIGHT / 2), f.yaw_deg))
        return facings

    def _slot(self, f: _Face, bay: int, level: int, index: int, sku: dict[str, Any], s: float, z: float,
              w: float, d: float, forced: set[str]) -> None:
        st, rng = self.cfg["stocking"], self.rng
        setback = st["front_setback"]
        capacity = max(1, min(st["depth_units"], int((self.sd - setback + DEPTH_GAP) // (d + DEPTH_GAP))))
        slot_id = f"{f.zone}-{f.side}-B{bay:02d}-S{level}-P{index:02d}"
        front = f.point(s, setback + d / 2)
        slot = Slot(slot_id, f.zone, f.side, bay, level, index, sku["sku"], capacity,
                    (front[0], front[1], z), f.yaw_deg)
        roll = rng.random()
        if slot_id in forced or roll < st["out_of_stock_rate"]:
            quantity = 0
        elif capacity > 1 and roll < st["out_of_stock_rate"] + st["low_stock_rate"]:
            quantity = rng.randint(1, capacity - 1)
        else:
            quantity = capacity
        j, jy = st["jitter_xy"], st["jitter_yaw_deg"]
        for i in range(capacity - quantity, capacity):      # shoppers take from the front
            ds, dt = rng.uniform(-j, j), rng.uniform(-j, j)
            p = f.point(s + ds, setback + d / 2 + i * (d + DEPTH_GAP) + dt)
            slot.units.append(Unit(i, (p[0], p[1], z), f.yaw_deg + rng.uniform(-jy, jy)))
        self.out.slots.append(slot)

    # --- furniture, lights, cameras -------------------------------------------

    def checkout(self) -> None:
        c, o = self.cfg["checkout"], self.out
        length, width, height = c["counter"]
        for i in range(c["lanes"]):
            y = c["first_lane_y"] + i * c["lane_pitch"]
            xa, xb = c["x"] - length / 2, c["x"] + length / 2
            base = f"Checkout/Lane{i + 1}"
            o.boxes.append(_box(f"{base}/Counter", (xa, y - width / 2, 0), (xb, y + width / 2, height - 0.03), "counter"))
            o.boxes.append(_box(f"{base}/Belt", (xa + 0.4, y - width / 2 + 0.05, height - 0.03),
                                (xb, y + width / 2 - 0.05, height), "belt"))
            o.boxes.append(_box(f"{base}/Register", (xa + 0.05, y - 0.15, height - 0.03), (xa + 0.35, y + 0.15, height + 0.28),
                                "register"))
            o.boxes.append(_box(f"{base}/LanePost", (xa + 0.1, y - width / 2 - 0.04, 0), (xa + 0.16, y - width / 2 + 0.02, 1.9),
                                "upright"))
            o.footprints.append((f"checkout {i + 1}", xa, y - width / 2 - 0.04, xb, y + width / 2))
        if c["lanes"]:
            y_mid = c["first_lane_y"] + (c["lanes"] - 1) * c["lane_pitch"] / 2
            o.signs.append(Sign("Checkout", ["CHECKOUT"], (c["x"], y_mid, 2.7), 180.0,
                                (max(2.0, c["lanes"] * c["lane_pitch"] * 0.7), 0.03, 0.4), (25, 60, 120)))

    def signs(self) -> None:
        cats = self.cfg["catalog"]["categories"]
        for i, aisle in enumerate(self.out.aisles):
            cat = cats[aisle["category"]]
            self.out.signs.append(Sign(f"Aisle{i + 1}", [str(i + 1), cat["label"].upper()],
                                       (self.x0 + 0.5, aisle["center_y"], 2.75), 180.0, (1.6, 0.03, 0.42),
                                       tuple(cat["color"])))

    def lights(self) -> None:
        s, lt, o = self.cfg["store"], self.cfg["lighting"], self.out
        z, w = lt["fixture_z"], lt["strip_width"]
        for aisle in o.aisles:
            o.lights.append(Light(f"Aisle_{aisle['id']}", (self.x0 + (self.x1 - self.x0) / 2, aisle["center_y"], z),
                                  self.x1 - self.x0, w, True))
        span = s["width"] * 0.85
        front_end = self.x0 - self.ep - (self.sd + self.bp) - 0.5
        x = 1.6
        while x <= front_end:
            o.lights.append(Light(f"Front_{len(o.lights)}", (x, 0.0, z), span, w, False))
            x += 2.6
        back_mid = (self.x1 + s["length"]) / 2
        o.lights.append(Light("Back", (back_mid, 0.0, z), span, w, False))
        for name, (ya, yb) in (("Side_R", (-s["width"] / 2, self.runs[0][0])), ("Side_L", (self.runs[-1][1], s["width"] / 2))):
            if yb - ya > 1.2:
                o.lights.append(Light(name, (self.x0 + (self.x1 - self.x0) / 2, (ya + yb) / 2, z), self.x1 - self.x0, w, True))

    def cameras(self) -> None:
        cc, o = self.cfg["cctv"], self.out
        for c in cc["cameras"]:
            pos, look = list(c["position"]), list(c["look_at"])
            if "aisle" in c:
                y = o.aisles[c["aisle"] - 1]["center_y"]
                pos[1] = look[1] = y
            o.cameras.append(Camera(c["id"], c.get("name", c["id"]), tuple(pos), tuple(look), float(c["hfov_deg"]),
                                    int(c.get("width", cc["width"])), int(c.get("height", cc["height"]))))
        for sp in self.cfg["spawn_points"]:
            y = o.aisles[sp["aisle"] - 1]["center_y"] if "aisle" in sp else sp["y"]
            o.spawns.append({"id": sp["id"], "position": (sp["x"], y, 0.0), "yaw_deg": sp.get("yaw_deg", 0.0)})
        spawns = {sp["id"]: sp for sp in o.spawns}
        for r in self.cfg["robots"]:
            model = self.cfg["models"][r["model"]]
            sp = spawns[r["spawn_point"]]
            o.robots.append({**r, "payload": r.get("payload"), "kind": model["kind"],
                             "prim_path": f"/World/Robots/{r['namespace']}",
                             "position": sp["position"], "yaw_deg": sp["yaw_deg"],
                             "sensors": robot_sensors(self.cfg, r)})
        render = self.cfg["render"]
        o.views = [{"name": "Overhead", **render["overhead"]}] + [dict(v) for v in render["extra_views"]]
        if render["closeup_offset"]:
            for r in o.robots:
                x, y, _ = r["position"]
                dx, dy, dz = frames.yaw_rotate(render["closeup_offset"], r["yaw_deg"])
                o.views.append({"name": f"closeup_{r['namespace']}", "position": [x + dx, y + dy, dz],
                                "look_at": [x, y, 0.3 if r["kind"] == "quadruped" else 0.8],
                                "hfov_deg": 55, "width": 1920, "height": 1080})


def robot_sensors(cfg: dict[str, Any], robot: dict[str, Any]) -> list[dict[str, Any]]:
    """Every sensor of a robot, with its topics, frame names and pose in the base link frame.

    A sensor on an arm link moves with the arm: it gets "dynamic": true and no
    fixed pose; its transform from base_link is published live on /tf.
    """
    ns = robot["namespace"]
    model = cfg["models"][robot["model"]]
    out = []
    if model.get("imu"):
        imu = model["imu"]
        out.append({"id": "imu", "type": "imu", "topic": f"/{ns}/imu", "frame_id": f"{ns}/{imu['frame']}",
                    "parent_frame": f"{ns}/base_link", "position": list(imu["position"]),
                    "quat_xyzw": [0.0, 0.0, 0.0, 1.0], "hz": imu["hz"], "dynamic": False, "parent": "base"})
    payload = cfg["payload_table"].get(robot.get("payload") or "", {})
    mount = (payload.get("link") or {}).get("mount", [0.0, 0.0, 0.0])
    root = f"/World/Robots/{ns}"
    for s in payload.get("sensors", []):
        if s["parent"] == "payload":
            pos = [mount[i] + s["position"][i] for i in range(3)]
            parent_prim = f"{root}/{payload['link']['name']}"
        elif s["parent"] == "base":
            pos = list(s["position"])
            parent_prim = f"{root}/{model['base_link']}"
        else:
            pos = None
            parent_prim = f"{root}/arm/{s['parent']}"
        # The sensor's link frame (+x along the optical axis) is an Xform. A lidar
        # is its child "sensor"; a USD camera sits under a fixed rotation,
        # "sensor_mount/sensor", because USD cameras look down their own -z.
        if s["type"] == "camera":
            frame_prim = f"{parent_prim}/{s['frame']}_link"
            sensor_prim = f"{frame_prim}/sensor_mount/sensor"
        else:
            frame_prim = f"{parent_prim}/{s['frame']}"
            sensor_prim = f"{frame_prim}/sensor"
        entry = {"id": s["id"], "type": s["type"], "hz": s["hz"], "parent": s["parent"],
                 "parent_prim": parent_prim, "frame_prim": frame_prim, "prim_path": sensor_prim,
                 "parent_frame": f"{ns}/base_link", "dynamic": pos is None, "position": pos,
                 "local_position": list(s["position"]), "forward": list(s["forward"])}
        if s["type"] == "camera":
            entry.update({"topic": f"/{ns}/{s['topic']}/image_raw", "camera_info_topic": f"/{ns}/{s['topic']}/camera_info",
                          "link_frame": f"{ns}/{s['frame']}_link", "frame_id": f"{ns}/{s['frame']}_optical",
                          "quat_xyzw": list(frames.link_quat(s["forward"])) if pos else None,
                          "width": s["width"], "height": s["height"], "hfov_deg": s["hfov_deg"]})
        elif s["type"] == "lidar":
            entry.update({"topic": f"/{ns}/{s['topic']}", "frame_id": f"{ns}/{s['frame']}",
                          "quat_xyzw": list(frames.link_quat(s["forward"])) if pos else None,
                          "model": s["model"], "keep_every": s.get("keep_every", 1)})
        out.append(entry)
    return out


def build(cfg: dict[str, Any]) -> Layout:
    """The whole store for this config and seed."""
    b = _Builder(cfg)
    b.shell()
    b.run_positions()
    b.gondolas()
    b.endcaps()
    b.checkout()
    b.signs()
    b.lights()
    b.cameras()
    return b.out
