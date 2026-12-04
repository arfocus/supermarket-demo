# SPDX-License-Identifier: Apache-2.0
"""Mesh geometry for drawn products, price tags and signs. Pure Python.

Every mesh comes back as a dict of flat lists (points, face counts, indices,
normals, st) ready to be written as a UsdGeom.Mesh. Texture coordinates
follow USD's convention: v = 0 at the bottom of the image.

Product frame: +x is the front (the side facing the shopper), +y runs along
the shelf, +z is up, and the origin is the centre of the base.
"""

from __future__ import annotations

import math

# Lathe profiles as (radius fraction, height fraction) from the bottom centre
# to the top centre. LABEL_BANDS gives the height fractions the label covers.
PROFILES = {
    "can": [(0.0, 0.0), (0.92, 0.0), (1.0, 0.03), (1.0, 0.95), (0.94, 0.985), (0.94, 1.0), (0.0, 1.0)],
    "bottle": [(0.0, 0.0), (0.9, 0.0), (1.0, 0.03), (1.0, 0.60), (0.85, 0.70), (0.55, 0.78), (0.32, 0.84),
               (0.30, 0.90), (0.36, 0.905), (0.36, 1.0), (0.0, 1.0)],
    "roll": [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
}
LABEL_BANDS = {"can": (0.05, 0.93), "bottle": (0.16, 0.57), "roll": (0.0, 1.0)}
# Height fraction where a bottle's cap starts.
BOTTLE_CAP_FROM = 0.90
# A jug is a box body this fraction of the height, plus a cap on top.
JUG_BODY = 0.86

# Box faces: outward normal, the image's right-hand direction, its up direction.
_BOX_FACES = {
    "front": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "back": ((-1, 0, 0), (0, -1, 0), (0, 0, 1)),
    "left": ((0, 1, 0), (-1, 0, 0), (0, 0, 1)),
    "right": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    "top": ((0, 0, 1), (0, 1, 0), (-1, 0, 0)),
    "bottom": ((0, 0, -1), (0, 1, 0), (1, 0, 0)),
}
# Atlas cell (column, row from the top) of each box face in a 3 x 2 grid.
ATLAS_CELLS = {"front": (0, 0), "back": (1, 0), "left": (2, 0), "right": (0, 1), "top": (1, 1), "bottom": (2, 1)}
_INSET = 0.004


def atlas_rect(face: str) -> tuple[float, float, float, float]:
    """(u0, v0, u1, v1) of a box face in the 3 x 2 product atlas."""
    col, row = ATLAS_CELLS[face]
    return ((col + _INSET) / 3, 1 - (row + 1 - _INSET) / 2, (col + 1 - _INSET) / 3, 1 - (row + _INSET) / 2)


def box_face_extent(face: str, size) -> tuple[float, float]:
    """(width, height) of a box face as seen from outside, in metres."""
    _, u, v = _BOX_FACES[face]
    return (sum(abs(u[i]) * size[i] for i in range(3)), sum(abs(v[i]) * size[i] for i in range(3)))


def box(size, z0: float, rects: dict[str, tuple[float, float, float, float]]) -> dict:
    """Box of size (dx, dy, dz) centred in x and y, from z0 up.

    rects maps a face name to its (u0, v0, u1, v1) in the texture. A face
    missing from rects samples one point, rects["other"].
    """
    half = [s / 2 for s in size]
    center = (0.0, 0.0, z0 + half[2])
    m = {"points": [], "counts": [], "indices": [], "normals": [], "st": []}
    for face, (n, u, v) in _BOX_FACES.items():
        hn = sum(abs(n[i]) * half[i] for i in range(3))
        hu = sum(abs(u[i]) * half[i] for i in range(3))
        hv = sum(abs(v[i]) * half[i] for i in range(3))
        corner = [center[i] + n[i] * hn - u[i] * hu - v[i] * hv for i in range(3)]
        if face in rects:
            u0, v0, u1, v1 = rects[face]
        else:
            u0, v0 = rects["other"][:2]
            u1, v1 = u0, v0
        base = len(m["points"])
        for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
            m["points"].append(tuple(corner[i] + a * 2 * hu * u[i] + b * 2 * hv * v[i] for i in range(3)))
            m["normals"].append(tuple(float(c) for c in n))
            m["st"].append((u0 + a * (u1 - u0), v0 + b * (v1 - v0)))
        m["counts"].append(4)
        m["indices"].extend(range(base, base + 4))
    return m


def lathe(profile, radius: float, height: float, segments: int = 40, z0: float = 0.0,
          smooth_deg: float = 35.0) -> dict:
    """Surface of revolution of a (radius fraction, height fraction) profile.

    u wraps once around, with u = 0.5 on the +x side, so the middle of the
    label faces front. v is the height fraction. Each profile segment gets
    its own rings of vertices, so a sharp corner (a can rim) stays sharp;
    corners gentler than smooth_deg are smoothed.
    """
    pts = [(r * radius, z * height) for r, z in profile]
    seg_normals = []
    for (r0, z0_), (r1, z1_) in zip(pts, pts[1:]):
        dr, dz = r1 - r0, z1_ - z0_
        length = math.hypot(dr, dz) or 1.0
        seg_normals.append((dz / length, -dr / length))     # outward in the (r, z) plane
    m = {"points": [], "counts": [], "indices": [], "normals": [], "st": []}
    cos_limit = math.cos(math.radians(smooth_deg))

    def end_normal(i: int, j: int) -> tuple[float, float]:
        n = seg_normals[i]
        if 0 <= j < len(seg_normals):
            o = seg_normals[j]
            if n[0] * o[0] + n[1] * o[1] >= cos_limit:
                a, b = n[0] + o[0], n[1] + o[1]
                length = math.hypot(a, b) or 1.0
                return (a / length, b / length)
        return n

    for i in range(len(pts) - 1):
        ends = [(pts[i], end_normal(i, i - 1), profile[i][1]), (pts[i + 1], end_normal(i, i + 1), profile[i + 1][1])]
        base = len(m["points"])
        for (r, z), (nr, nz), vfrac in ends:
            for k in range(segments + 1):
                u = k / segments
                theta = math.pi + 2 * math.pi * u
                c, s = math.cos(theta), math.sin(theta)
                m["points"].append((r * c, r * s, z0 + z))
                m["normals"].append((nr * c, nr * s, nz))
                m["st"].append((u, vfrac))
        for k in range(segments):
            a, b = base + k, base + k + 1
            m["counts"].append(4)
            m["indices"].extend((a, b, b + segments + 1, a + segments + 1))
    return m
