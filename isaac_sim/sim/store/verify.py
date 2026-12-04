# SPDX-License-Identifier: Apache-2.0
"""Verification of a built store: renders, semantic labels, and collision. Runs inside Kit.

render_views()     RTX frames from the CCTV cameras and the overhead camera, saved
                   as PNGs, plus a labelled grid of the CCTV frames.
semantic_check()   semantic segmentation of one CCTV view; lists the classes it sees.
physics_check()    raycasts across and along every aisle, then robot-sized boxes
                   driven into the shelves and an end-cap, to show nothing passes
                   through.

Each returns a dict that the launcher writes to out/verification.json.
"""

from __future__ import annotations

import math
import os
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw

from .layout import Layout


def _hide(stage, path: str, hidden: bool) -> None:
    from pxr import UsdGeom

    prim = stage.GetPrimAtPath(path)
    if prim:
        UsdGeom.Imageable(prim).GetVisibilityAttr().Set(UsdGeom.Tokens.invisible if hidden else UsdGeom.Tokens.inherited)


def _grab(update: Callable[[], None], cam_path: str, size, frames: int, annotator: str = "rgb", **kw):
    import omni.replicator.core as rep

    rp = rep.create.render_product(cam_path, tuple(size))
    annot = rep.AnnotatorRegistry.get_annotator(annotator, init_params=kw or None)
    annot.attach([rp])
    for _ in range(frames):
        update()
    data = annot.get_data()
    annot.detach()
    rp.destroy()
    return data


def render_views(layout: Layout, stage, update: Callable[[], None], out_dir: str) -> dict[str, Any]:
    """Overhead (ceiling hidden) and every CCTV camera, saved to out_dir."""
    os.makedirs(out_dir, exist_ok=True)
    warm = layout.cfg["render"]["warmup_frames"]
    r = layout.cfg["render"]
    saved = {}
    views = [(v["name"].lower() if v["name"] == "Overhead" else v["name"], f"/World/RenderCameras/{v['name']}/Camera",
              (v["width"], v["height"])) for v in layout.views]
    for i, (name, cam, size) in enumerate(views):
        # The overhead camera looks through the roof, so the ceiling and light housings go.
        _hide(stage, "/World/Store/Ceiling", name == "overhead")
        _hide(stage, "/World/Store/Fixtures", name == "overhead")
        data = _grab(update, cam, size, warm * (3 if i == 0 else 1))
        path = os.path.join(out_dir, f"{name}.png")
        Image.fromarray(np.asarray(data)[:, :, :3]).save(path)
        saved[name] = path
    _hide(stage, "/World/Store/Ceiling", False)
    _hide(stage, "/World/Store/Fixtures", False)
    tiles = []
    for c in layout.cameras:
        data = _grab(update, f"/World/CCTV/{c.cam_id}/Camera", (c.width, c.height), warm)
        img = Image.fromarray(np.asarray(data)[:, :, :3])
        path = os.path.join(out_dir, f"cctv_{c.cam_id}.png")
        img.save(path)
        saved[f"cctv_{c.cam_id}"] = path
        tiles.append((c, img))
    if tiles:
        saved["cctv_grid"] = _grid(tiles, os.path.join(out_dir, "cctv_grid.png"))
    return saved


def _grid(tiles, path: str, cols: int = 4, tile_w: int = 640) -> str:
    """Contact sheet of CCTV frames, each captioned like a surveillance monitor."""
    tile_h = int(tile_w * tiles[0][1].height / tiles[0][1].width)
    rows = math.ceil(len(tiles) / cols)
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (0, 0, 0))
    for i, (cam, img) in enumerate(tiles):
        t = img.resize((tile_w, tile_h), Image.LANCZOS)
        d = ImageDraw.Draw(t)
        caption = f"{cam.cam_id.upper()}  {cam.name.upper()}"
        d.rectangle((0, 0, 12 + 8 * len(caption), 24), fill=(0, 0, 0))
        d.text((6, 5), caption, fill=(255, 255, 255))
        sheet.paste(t, ((i % cols) * tile_w, (i // cols) * tile_h))
    sheet.save(path)
    return path


def semantic_check(layout: Layout, update: Callable[[], None], out_dir: str, cam_id: str) -> dict[str, Any]:
    """Semantic segmentation of one CCTV camera: the classes visible and their pixel shares."""
    cam = next(c for c in layout.cameras if c.cam_id == cam_id)
    data = _grab(update, f"/World/CCTV/{cam_id}/Camera", (cam.width, cam.height), 20,
                 "semantic_segmentation", colorize=True)
    img = np.asarray(data["data"])
    Image.fromarray(img[:, :, :3]).save(os.path.join(out_dir, f"semantic_{cam_id}.png"))
    labels = data["info"]["idToLabels"]
    colors = img.reshape(-1, 4)
    uniq, counts = np.unique(colors, axis=0, return_counts=True)
    share = {}
    for color, n in zip(uniq, counts):
        key = str(tuple(int(v) for v in color))
        label = labels.get(key, {}).get("class", "unlabelled")
        share[label] = share.get(label, 0.0) + n / colors.shape[0]
    # Replicator reports labels in lower case.
    by_lower = {k.lower(): k for k in layout.skus}
    skus = sorted(by_lower[k] for k in share if k in by_lower)
    return {"camera": cam_id, "classes": {k: round(v, 4) for k, v in sorted(share.items(), key=lambda kv: -kv[1])},
            "skus_visible": skus, "image": os.path.join(out_dir, f"semantic_{cam_id}.png")}


def physics_check(layout: Layout, world) -> dict[str, Any]:
    """Raycasts and moving probes against the shelving. Leaves the stage as it found it."""
    from isaacsim.core.api.objects import DynamicCuboid
    from omni.physx import get_physx_scene_query_interface

    query = get_physx_scene_query_interface()
    results: dict[str, Any] = {"raycasts": [], "probes": []}
    failures = []
    x0 = layout.cfg["aisles"]["first_bay_x"]
    x1 = x0 + layout.cfg["aisles"]["bays"] * layout.cfg["aisles"]["bay_width"]
    for a in layout.aisles:
        ya, yb, yc = a["polygon"][0][1], a["polygon"][2][1], a["center_y"]
        for x in np.linspace(x0 + 0.3, x1 - 0.3, 6):
            for z in (0.05, 0.25, 0.45):
                for direction, edge in (((0, 1, 0), yb), ((0, -1, 0), ya)):
                    hit = query.raycast_closest((float(x), yc, z), direction, 5.0)
                    if hit["hit"] and "/World/Robots/" in hit["collision"]:
                        results["rays_blocked_by_robots"] = results.get("rays_blocked_by_robots", 0) + 1
                        continue            # a robot standing in the aisle; says nothing about the shelf
                    ok = (hit["hit"] and hit["distance"] <= abs(edge - yc) + 0.005
                          and "/Gondolas/" in hit["collision"])
                    if not ok:
                        failures.append(f"{a['id']} ray at x={x:.2f} z={z} dir={direction}: {hit.get('collision')} "
                                        f"{hit.get('distance')}")
                    results["raycasts"].append(ok)
        hit = query.raycast_closest((x0 - 0.2, yc, 0.3), (1, 0, 0), 60.0)
        if hit["hit"] and "/World/Robots/" in hit["collision"]:
            results["rays_blocked_by_robots"] = results.get("rays_blocked_by_robots", 0) + 1
            continue
        clear = hit["hit"] and "/Walls/Back" in hit["collision"]
        if not clear:
            failures.append(f"{a['id']} is blocked along its length by {hit.get('collision')}")
        results["raycasts"].append(clear)

    # Robot-sized boxes: a quadruped body and a low wheeled base. Each is launched
    # at 2 m/s towards a shelf face or an end-cap; it must stop at the surface.
    probes = []
    aisle = layout.aisles[0]
    probes.append(("quadruped_into_left_shelf", (x0 + 3.0, aisle["center_y"], 0.25), (0.70, 0.31, 0.40),
                   (0.0, 2.0, 0.0), ("y", aisle["polygon"][2][1])))
    probes.append(("low_base_into_right_shelf", (x0 + 6.0, aisle["center_y"], 0.07), (0.50, 0.50, 0.12),
                   (0.0, -2.0, 0.0), ("y", aisle["polygon"][0][1])))
    if layout.endcaps:
        e = layout.endcaps[0]
        front = e["polygon"][0][0]
        probes.append(("quadruped_into_endcap", (front - 1.2, (e["polygon"][0][1] + e["polygon"][2][1]) / 2, 0.25),
                       (0.70, 0.31, 0.40), (2.0, 0.0, 0.0), ("x", front)))
    objs = []
    for name, pos, size, vel, _ in probes:
        objs.append(world.scene.add(DynamicCuboid(prim_path=f"/World/Probes/{name}", name=name,
                                                  position=np.array(pos), scale=np.array(size), size=1.0, mass=15.0,
                                                  color=np.array([1.0, 0.0, 1.0]))))
    world.reset()
    # Driven like a robot: the commanded velocity is re-applied every step for
    # 1.5 s, more than enough to cross the half aisle, so friction cannot stop it short.
    for _ in range(90):
        for obj, (_, _, _, vel, _) in zip(objs, probes):
            v = obj.get_linear_velocity()
            obj.set_linear_velocity(np.array([vel[0] or v[0], vel[1] or v[1], v[2]]))
        world.step(render=False)
    for _ in range(30):
        world.step(render=False)
    for obj, (name, pos, size, vel, (axis, surface)) in zip(objs, probes):
        p, _ = obj.get_world_pose()
        k = 0 if axis == "x" else 1
        sign = 1 if vel[k] > 0 else -1
        leading = float(p[k]) + sign * size[k] / 2           # the probe's face towards the shelf
        penetration = (leading - surface) * sign
        moved = abs(float(p[k]) - pos[k])
        ok = penetration < 0.03 and penetration > -0.08 and moved > 0.2   # stopped at the surface, not short of it
        results["probes"].append({"name": name, "start": [round(v, 3) for v in pos], "end": [round(float(v), 3) for v in p],
                                  "surface": round(surface, 3), "penetration_m": round(penetration, 4), "ok": ok})
        if not ok:
            failures.append(f"probe {name}: penetration {penetration:.3f} m, moved {moved:.2f} m")
    for name, *_ in probes:
        world.scene.remove_object(name)
    world.stage.RemovePrim("/World/Probes")
    world.reset()
    results["raycasts_passed"] = f"{sum(results['raycasts'])}/{len(results['raycasts'])}"
    results["raycasts"] = None
    results["failures"] = failures
    results["ok"] = not failures
    return results
