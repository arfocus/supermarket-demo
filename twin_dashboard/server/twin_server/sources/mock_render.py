"""Software renderer for synthetic CCTV frames.

Draws the scene manifest from a camera's pose with flat-shaded polygons:
floor grid, ceiling lights, walls, shelves with one coloured facing per
inventory slot (empty slots are left dark), and the robots. Then it adds a
surveillance look (noise, vignette, slight desaturation) and burns in the
camera name and a timestamp.

Camera poses use the "world" convention: body +x is the view direction,
+y left, +z up. Objects are depth-sorted as whole objects (painter's
algorithm), which is enough for box-shaped shelves on a floor.
"""

from __future__ import annotations

import io
import math
import time
import zlib
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from ..scene import level_bottom, level_height, shelf_box_yaw, slots_on_level

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
NEAR = 0.05

# Draw layers. Lower layers are always painted first.
L_FLOOR, L_CEIL, L_WALL, L_OBJ = 0, 1, 2, 3


def quat_to_matrix(q: list[float]) -> np.ndarray:
    """3x3 rotation matrix (body to world) from a quaternion [x, y, z, w]."""
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _font(size: int, bold: bool = True) -> ImageFont.ImageFont:
    name = "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"
    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        return ImageFont.load_default()


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def box_faces(center, size, yaw, z0=0.0, skip_bottom=True):
    """Quad faces of an oriented box standing on z0, as (verts[4x3], outward normal) pairs.

    size is (length along local x, width along local y, height). Face order:
    +x, -x, +y, -y, top, (bottom).
    """
    cx, cy = center
    l, w, h = size[0] / 2, size[1] / 2, size[2]
    c, s = math.cos(yaw), math.sin(yaw)

    def P(lx, ly, z):
        return (cx + lx * c - ly * s, cy + lx * s + ly * c, z0 + z)

    def N(nx, ny, nz):
        return (nx * c - ny * s, nx * s + ny * c, nz)

    faces = [
        ([P(l, -w, 0), P(l, w, 0), P(l, w, h), P(l, -w, h)], N(1, 0, 0)),
        ([P(-l, w, 0), P(-l, -w, 0), P(-l, -w, h), P(-l, w, h)], N(-1, 0, 0)),
        ([P(l, w, 0), P(-l, w, 0), P(-l, w, h), P(l, w, h)], N(0, 1, 0)),
        ([P(-l, -w, 0), P(l, -w, 0), P(l, -w, h), P(-l, -w, h)], N(0, -1, 0)),
        ([P(-l, -w, h), P(l, -w, h), P(l, w, h), P(-l, w, h)], N(0, 0, 1)),
    ]
    if not skip_bottom:
        faces.append(([P(-l, w, 0), P(l, w, 0), P(l, -w, 0), P(-l, -w, 0)], N(0, 0, -1)))
    return faces


class SceneGeometry:
    """All static faces of the scene, packed into numpy arrays for fast projection."""

    def __init__(self, manifest: dict[str, Any], inventory: list[dict[str, Any]]):
        self.verts: list = []
        self.normals: list = []
        self.colors: list = []
        self.layer: list = []
        self.obj: list = []
        self.order: list = []
        self.slot: list = []  # index into the inventory list, -1 for non-product faces
        self.obj_centers: list = []
        lo, hi = manifest["bounds"]["min"], manifest["bounds"]["max"]
        self.lo, self.hi = lo, hi
        ceil_z = hi[2] if len(hi) > 2 else 4.0

        self._new_obj((0, 0, 0))
        self._add([(lo[0], lo[1], 0), (hi[0], lo[1], 0), (hi[0], hi[1], 0), (lo[0], hi[1], 0)],
                  (0, 0, 1), (58, 62, 66), L_FLOOR)
        self._new_obj((0, 0, ceil_z))
        self._add([(lo[0], hi[1], ceil_z), (hi[0], hi[1], ceil_z), (hi[0], lo[1], ceil_z), (lo[0], lo[1], ceil_z)],
                  (0, 0, -1), (40, 42, 46), L_CEIL)
        for wall in manifest.get("walls", []):
            (x0, y0), (x1, y1) = wall["start"][:2], wall["end"][:2]
            length = math.hypot(x1 - x0, y1 - y0)
            self._new_obj(((x0 + x1) / 2, (y0 + y1) / 2, 0))
            for v, n in box_faces(((x0 + x1) / 2, (y0 + y1) / 2), (length, 0.15, wall.get("height", 3.0)),
                                  math.atan2(y1 - y0, x1 - x0)):
                self._add(v, n, (150, 148, 140), L_WALL)
        slots_by_shelf: dict[str, list[int]] = {}
        for i, it in enumerate(inventory):
            slots_by_shelf.setdefault(it["shelf_id"], []).append(i)
        for sh in manifest.get("shelves", []):
            self._add_shelf(sh, inventory, slots_by_shelf.get(sh["id"], []))
        self.verts = np.array(self.verts, dtype=np.float64)
        self.normals = np.array(self.normals, dtype=np.float64)
        self.colors = np.array(self.colors, dtype=np.float64)
        self.layer = np.array(self.layer)
        self.obj = np.array(self.obj)
        self.order = np.array(self.order)
        self.slot = np.array(self.slot)
        self.obj_centers = np.array(self.obj_centers, dtype=np.float64)
        self.grid_lines = self._floor_grid()

    def _new_obj(self, center) -> None:
        self.obj_centers.append(center)

    def _add(self, verts, normal, color, layer, order=0, slot=-1) -> None:
        self.verts.append(verts)
        self.normals.append(normal)
        self.colors.append(color)
        self.layer.append(layer)
        self.obj.append(len(self.obj_centers) - 1)
        self.order.append(order)
        self.slot.append(slot)

    def _add_shelf(self, sh: dict[str, Any], inventory: list[dict[str, Any]], slots: list[int]) -> None:
        px, py, pz = sh["pose"]["position"]
        yaw = shelf_box_yaw(sh)
        L, W, H = sh["size"]
        self._new_obj((px, py, H / 2))
        c, s = math.cos(yaw), math.sin(yaw)
        nrm = (-s, c, 0.0)  # outward normal of the shelf front
        for v, n in box_faces((px, py), (L, W, H), yaw, pz):
            # The front face is the dark interior; the rest is the gondola frame.
            front = abs(n[0] - nrm[0]) < 1e-6 and abs(n[1] - nrm[1]) < 1e-6
            self._add(v, n, (30, 32, 36) if front else (196, 200, 206), L_OBJ, order=0)

        def P(lx, ly, z):
            return (px + lx * c - ly * s, py + lx * s + ly * c, pz + z)

        for lv in range(1, max(1, sh.get("levels", 1)) + 1):
            z = level_bottom(sh, lv)
            self._add([P(-L / 2, W / 2 + 0.01, z - 0.04), P(L / 2, W / 2 + 0.01, z - 0.04),
                       P(L / 2, W / 2 + 0.01, z), P(-L / 2, W / 2 + 0.01, z)], nrm, (215, 218, 222), L_OBJ, order=1)
        for idx in slots:
            it = inventory[idx]
            sw = L / slots_on_level(sh, it["level"])
            # Along-shelf position of the facing, from the item position projected on the shelf axis.
            ix, iy = it["position"][0] - px, it["position"][1] - py
            mid = ix * c + iy * s
            z0 = level_bottom(sh, it["level"])
            z1 = z0 + level_height(sh, it["level"]) * 0.72
            x0, x1 = mid - sw * 0.42, mid + sw * 0.42
            col = _product_color(it.get("sku", "") + it.get("name", ""))
            self._add([P(x0, W / 2 + 0.02, z0), P(x1, W / 2 + 0.02, z0), P(x1, W / 2 + 0.02, z1), P(x0, W / 2 + 0.02, z1)],
                      nrm, col, L_OBJ, order=2, slot=idx)

    def _floor_grid(self) -> np.ndarray:
        lines = []
        for x in np.arange(math.ceil(self.lo[0]), self.hi[0] + 1e-6, 1.0):
            lines.append(((x, self.lo[1], 0.002), (x, self.hi[1], 0.002)))
        for y in np.arange(math.ceil(self.lo[1]), self.hi[1] + 1e-6, 1.0):
            lines.append(((self.lo[0], y, 0.002), (self.hi[0], y, 0.002)))
        return np.array(lines, dtype=np.float64)


def _product_color(key: str) -> tuple[int, int, int]:
    """A saturated, stable colour per product, from a hash of its SKU and name."""
    h = zlib.crc32(key.encode()) / 0xFFFFFFFF
    r, g, b = _hsv(h, 0.55, 0.8)
    return int(r * 255), int(g * 255), int(b * 255)


def _hsv(h, s, v):
    i = int(h * 6) % 6
    f = h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    return [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]


def _clip_near(poly: np.ndarray) -> np.ndarray:
    """Clip a polygon given in camera body coordinates to the plane x >= NEAR."""
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ina, inb = a[0] >= NEAR, b[0] >= NEAR
        if ina:
            out.append(a)
        if ina != inb:
            t = (NEAR - a[0]) / (b[0] - a[0])
            out.append(a + (b - a) * t)
    return np.array(out)


class CctvRenderer:
    def __init__(self, manifest: dict[str, Any], inventory: list[dict[str, Any]], width: int, height: int,
                 jpeg_quality: int = 72):
        self.geo = SceneGeometry(manifest, inventory)
        self.inventory = inventory
        self.W, self.H = width, height
        self.quality = jpeg_quality
        self.font_big = _font(max(12, height // 22))
        self.font_small = _font(max(10, height // 30), bold=False)
        yy, xx = np.mgrid[0:height, 0:width]
        r = np.hypot((xx - width / 2) / (width / 2), (yy - height / 2) / (height / 2))
        vig = (np.clip(1.08 - 0.38 * r ** 2, 0.45, 1.0) * 255).astype(np.uint8)
        self.vignette = Image.fromarray(vig).convert("RGB")
        # Sensor noise: grey images centred on 12, added with offset -12 so the mean brightness is unchanged.
        rng = np.random.default_rng(3)
        self.noise = [Image.fromarray(np.clip(rng.normal(12, 6, (height, width)), 0, 255).astype(np.uint8)).convert("RGB")
                      for _ in range(4)]
        self._frame = 0

    def render(self, cam: dict[str, Any], robots: list[dict[str, Any]], stamp: float | None = None,
               label: str | None = None) -> bytes:
        """JPEG bytes of one frame from camera cam, with the given robot states drawn in."""
        buf = io.BytesIO()
        self.render_image(cam, robots, stamp, label).save(buf, format="JPEG", quality=self.quality)
        return buf.getvalue()

    def render_image(self, cam: dict[str, Any], robots: list[dict[str, Any]], stamp: float | None = None,
                     label: str | None = None) -> Image.Image:
        """The same frame as render(), as an RGB PIL image."""
        W, H = self.W, self.H
        Rm = quat_to_matrix(cam["pose"]["quat_xyzw"])
        C = np.array(cam["pose"]["position"], dtype=np.float64)
        f = (W / 2) / math.tan(math.radians(cam.get("hfov_deg", 90.0)) / 2)
        img = Image.new("RGB", (W, H), (22, 24, 28))
        draw = ImageDraw.Draw(img)

        def project(body: np.ndarray) -> list[tuple[float, float]]:
            return [(W / 2 - f * p[1] / p[0], H / 2 - f * p[2] / p[0]) for p in body]

        g = self.geo
        rv, rn, rc, ro, rcent = self._robot_faces(robots)
        verts = np.concatenate([g.verts, rv]) if len(rv) else g.verts
        normals = np.concatenate([g.normals, rn]) if len(rn) else g.normals
        colors = np.concatenate([g.colors, rc]) if len(rc) else g.colors
        layer = np.concatenate([g.layer, np.full(len(rv), L_OBJ)]) if len(rv) else g.layer
        obj = np.concatenate([g.obj, ro + len(g.obj_centers)]) if len(rv) else g.obj
        order = np.concatenate([g.order, np.zeros(len(rv), int)]) if len(rv) else g.order
        slot = np.concatenate([g.slot, np.full(len(rv), -1)]) if len(rv) else g.slot
        centers = np.concatenate([g.obj_centers, rcent]) if len(rcent) else g.obj_centers

        body = (verts - C) @ Rm  # (N, 4, 3) in camera body coordinates
        to_face = verts.mean(axis=1) - C
        facing = np.einsum("ij,ij->i", normals, to_face) < 0
        depth = body[..., 0]
        all_front = (depth >= NEAR).all(axis=1)
        any_front = (depth > NEAR).any(axis=1)
        empty = np.zeros(len(slot), dtype=bool)
        prod = slot >= 0
        empty[prod] = [self.inventory[s]["empty"] for s in slot[prod]]
        # Project every vertex at once; faces that cross the near plane are re-projected after clipping.
        safe = np.maximum(depth, NEAR)
        u = W / 2 - f * body[..., 1] / safe
        v = H / 2 - f * body[..., 2] / safe
        onscreen = (u.max(1) >= 0) & (u.min(1) <= W) & (v.max(1) >= 0) & (v.min(1) <= H)
        keep = facing & any_front & ~empty & (onscreen | ~all_front)
        rgb = self._shade(colors, normals)
        objdist = np.linalg.norm(centers - C, axis=1)
        idx = np.nonzero(keep)[0]
        idx = idx[np.lexsort((order[idx], -objdist[obj[idx]], layer[idx]))]
        uv = np.stack([u, v], axis=-1)

        grid_drawn = False
        for i in idx:
            if not grid_drawn and layer[i] > L_FLOOR:
                self._draw_grid(draw, Rm, C, f)
                grid_drawn = True
            if all_front[i]:
                pts = uv[i].ravel().tolist()
            else:
                poly = _clip_near(body[i])
                if len(poly) < 3:
                    continue
                pts = project(poly)
            draw.polygon(pts, fill=rgb[i])
        if not grid_drawn:
            self._draw_grid(draw, Rm, C, f)
        return self._finish(img, cam, stamp, label)

    @staticmethod
    def _shade(colors: np.ndarray, normals: np.ndarray) -> list[tuple[int, int, int]]:
        """Flat shading per face: brighter when the face points up or along the x axis."""
        light = np.array([0.35, 0.25, 0.9]) / np.linalg.norm([0.35, 0.25, 0.9])
        k = 0.62 + 0.28 * np.maximum(0.0, normals @ light) + 0.1 * np.abs(normals[:, 0])
        out = np.minimum(255, colors * k[:, None])
        return [tuple(c) for c in out.astype(int).tolist()]

    def _draw_grid(self, draw: ImageDraw.ImageDraw, Rm, C, f) -> None:
        W, H = self.W, self.H
        for a, b in self.geo.grid_lines:
            pa, pb = (a - C) @ Rm, (b - C) @ Rm
            if pa[0] < NEAR and pb[0] < NEAR:
                continue
            if pa[0] < NEAR:
                pa = pa + (pb - pa) * (NEAR - pa[0]) / (pb[0] - pa[0])
            elif pb[0] < NEAR:
                pb = pb + (pa - pb) * (NEAR - pb[0]) / (pa[0] - pb[0])
            draw.line([(W / 2 - f * pa[1] / pa[0], H / 2 - f * pa[2] / pa[0]),
                       (W / 2 - f * pb[1] / pb[0], H / 2 - f * pb[2] / pb[0])], fill=(78, 83, 88), width=1)

    def _robot_faces(self, robots: list[dict[str, Any]]):
        """Faces for each robot: a simple box figure per kind (quadruped, humanoid or mobile manipulator) and payload."""
        V, N, Cl, O, cent = [], [], [], [], []
        for k, r in enumerate(robots):
            p = r.get("pose")
            if not p:
                continue
            x, y, yaw = p["x"], p["y"], p.get("yaw", 0.0)
            col = _hex(r.get("color", "#38bdf8"))
            kind = r.get("kind")
            c, s = math.cos(yaw), math.sin(yaw)

            def at(lx, ly):
                return (x + lx * c - ly * s, y + lx * s + ly * c)

            if kind == "humanoid":
                # Blocky figure: legs, pelvis, torso, arms and head, about 1.3 m tall.
                parts = [(at(0, 0.1), (0.12, 0.12, 0.62), 0.0, (200, 204, 210)),
                         (at(0, -0.1), (0.12, 0.12, 0.62), 0.0, (200, 204, 210)),
                         (at(0, 0), (0.2, 0.34, 0.16), 0.62, (40, 42, 46)),
                         (at(0, 0), (0.2, 0.36, 0.38), 0.78, col),
                         (at(0, 0.24), (0.09, 0.09, 0.45), 0.72, (200, 204, 210)),
                         (at(0, -0.24), (0.09, 0.09, 0.45), 0.72, (200, 204, 210)),
                         (at(0.02, 0), (0.16, 0.16, 0.16), 1.18, (30, 30, 34))]
            elif kind == "mobile_manipulator":
                parts = [((x, y), (0.75, 0.55, 0.45), 0.12, col), ((x, y), (0.12, 0.12, 0.7), 0.57, (210, 214, 220))]
            else:
                parts = [((x, y), (0.7, 0.3, 0.16), 0.28, col), (at(0.33, 0), (0.14, 0.2, 0.12), 0.34, (30, 30, 34))]
                parts += [(at(lx, ly), (0.05, 0.05, 0.28), 0.0, (40, 40, 44))
                          for lx, ly in ((0.26, 0.13), (0.26, -0.13), (-0.26, 0.13), (-0.26, -0.13))]
                # Payload on the back, as simple blocks: perception mast, folded arm, or tote.
                payload = r.get("payload")
                if payload == "scout_360":
                    parts += [((x, y), (0.22, 0.22, 0.03), 0.45, (60, 64, 70)), ((x, y), (0.1, 0.1, 0.08), 0.5, (25, 25, 28))]
                elif payload == "d1_arm":
                    parts += [(at(-0.02, 0), (0.08, 0.08, 0.3), 0.45, (205, 210, 225)), (at(0.1, 0), (0.22, 0.06, 0.06), 0.72, (205, 210, 225))]
                elif payload == "tote":
                    parts += [(at(-0.02, 0), (0.32, 0.24, 0.13), 0.44, (40, 90, 160))]
            for center, size, z0, color in parts:
                for v, n in box_faces(center, size, yaw, z0):
                    V.append(v)
                    N.append(n)
                    Cl.append(color)
                    O.append(k)
            cent.append((x, y, 0.3))
        return (np.array(V, dtype=np.float64).reshape(-1, 4, 3), np.array(N, dtype=np.float64).reshape(-1, 3),
                np.array(Cl, dtype=np.float64).reshape(-1, 3), np.array(O, dtype=int),
                np.array(cent, dtype=np.float64).reshape(-1, 3))

    def _finish(self, img: Image.Image, cam: dict[str, Any], stamp: float | None, label: str | None) -> Image.Image:
        """Apply the surveillance look and burn in the camera name and timestamp."""
        img = Image.blend(img, img.convert("L").convert("RGB"), 0.3)
        img = ImageChops.multiply(img, self.vignette)
        img = ImageChops.add(img, self.noise[self._frame % len(self.noise)], offset=-12)
        self._frame += 1
        d = ImageDraw.Draw(img)
        W, H = self.W, self.H
        ts = time.strftime("%Y-%m-%d  %H:%M:%S", time.localtime(stamp or time.time()))
        name = (label or cam.get("name") or cam["id"]).upper()
        pad = H // 40
        for text, xy, anchor, font in ((name, (pad, H - pad), "ls", self.font_big),
                                       (ts, (W - pad, H - pad), "rs", self.font_small),
                                       (cam["id"], (pad, H - pad - self.font_big.size - 4), "ls", self.font_small)):
            d.text((xy[0] + 1, xy[1] + 1), text, font=font, fill=(0, 0, 0), anchor=anchor)
            d.text(xy, text, font=font, fill=(236, 240, 236), anchor=anchor)
        return img


