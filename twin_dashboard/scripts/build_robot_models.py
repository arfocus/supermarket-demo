#!/usr/bin/env python3
"""Build the web robot models from their URDF description packages.

Sources: github.com/unitreerobotics/unitree_ros (Go2 and G1, BSD-3-Clause) and
github.com/lakminagamage/unitree_D1-T_arm_gazebo_simulation (D1-T arm,
package.xml declares "BSD"; the repository has no licence file). Writes, per
model, web/public/robots/<model>/:
  robot.urdf      the URDF without collision, Gazebo and ros2_control elements,
                  with mesh paths pointing at meshes/<name>.glb
  meshes/*.glb    each visual mesh, decimated and with its colour baked in
  LICENSE / NOTICE  the source's licence text, or a note on where it came from

Colours come from the COLLADA materials (Go2) or the URDF <material> rgba
(G1, D1). Sharp edges keep hard normals after decimation (30 degree split).

Needs: trimesh, pycollada, fast-simplification, numpy, scipy.
Usage: python3 scripts/build_robot_models.py <unitree_ros checkout> <D1 repo checkout> [--ratio 0.1]
"""

from __future__ import annotations

import argparse
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import fast_simplification
import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]

# model id -> (source repo key, URDF path in the repo, directory that mesh filenames are relative to)
ROBOTS = {
    "unitree_go2": ("unitree", "robots/go2_description/urdf/go2_description.urdf", "robots/go2_description"),
    # The 29-DoF G1 with Dex3 hands, as named in the scene contract.
    "unitree_g1": ("unitree", "robots/g1_description/g1_29dof_with_hand_rev_1_0.urdf", "robots/g1_description"),
    "unitree_d1": ("d1", "src/d1_550_description/urdf/d1_550_description.urdf", "src/d1_550_description"),
}
D1_COMMIT = "9b7dbbed23f9d01605e2ccb61e8deab4ff417ec6"
D1_NOTICE = f"""Unitree D1-T arm model (URDF and meshes, decimated and converted to GLB).

Source: https://github.com/lakminagamage/unitree_D1-T_arm_gazebo_simulation
Commit: {D1_COMMIT}, directory src/d1_550_description
Licence: the package.xml declares <license>BSD</license>. The repository has no
licence file and names no copyright holder.
"""
MIN_FACES = 400  # small parts are never decimated below this many triangles


def mesh_path(filename: str, base: Path) -> Path:
    """Resolve a URDF mesh filename ("package://pkg/dir/f.dae" or "meshes/f.STL") to a file."""
    if filename.startswith("package://"):
        return base / filename.split("/", 3)[3]
    return base / filename


def decimate(mesh: trimesh.Trimesh, ratio: float) -> trimesh.Trimesh:
    target = max(MIN_FACES, int(len(mesh.faces) * ratio))
    if len(mesh.faces) > target:
        v, f = fast_simplification.simplify(mesh.vertices, mesh.faces, 1.0 - target / len(mesh.faces))
        mesh = trimesh.Trimesh(v, f, process=True)
    return trimesh.graph.smooth_shade(mesh, angle=np.radians(30))


def color_of(geom: trimesh.Trimesh) -> list[float]:
    """Base colour of a loaded mesh as RGBA floats, grey when the file carries none."""
    mat = getattr(geom.visual, "material", None)
    for attr in ("baseColorFactor", "diffuse"):
        c = getattr(mat, attr, None)
        if c is not None:
            c = np.asarray(c, dtype=float)
            return list(c / 255.0 if c.max() > 1 else c)
    return [0.7, 0.7, 0.7, 1.0]


def convert_mesh(src: Path, dst: Path, ratio: float, rgba: list[float] | None) -> tuple[int, int]:
    """Write src as a decimated GLB. rgba overrides the file's own colours. Returns (faces in, faces out)."""
    scene = trimesh.load(src, force="scene")
    out = trimesh.Scene()
    n_in = n_out = 0
    for name, geom in scene.geometry.items():
        # Bake each node's transform (COLLADA unit scale and node placement) into its vertices.
        for node in scene.graph.geometry_nodes.get(name, [name]):
            g = geom.copy()
            g.apply_transform(scene.graph.get(node)[0])
            n_in += len(g.faces)
            col = rgba or color_of(geom)
            d = decimate(g, ratio)
            d.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
                baseColorFactor=[int(255 * c) for c in col], metallicFactor=0.2, roughnessFactor=0.55))
            n_out += len(d.faces)
            out.add_geometry(d, node_name=f"{name}_{node}")
    dst.write_bytes(out.export(file_type="glb", include_normals=True))
    return n_in, n_out


def build(model: str, repos: dict[str, Path], ratio: float) -> None:
    key, urdf_rel, base_rel = ROBOTS[model]
    repo = repos[key]
    base = repo / base_rel
    tree = ET.parse(repo / urdf_rel)
    root = tree.getroot()
    materials = {m.get("name"): m for m in root.findall("material")}
    for tag in ("gazebo", "ros2_control", "transmission"):
        for el in root.findall(tag):
            root.remove(el)
    out_dir = ROOT / "web" / "public" / "robots" / model
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "meshes").mkdir(parents=True)
    done: dict[str, str] = {}
    total_in = total_out = 0
    for link in root.findall("link"):
        for col in link.findall("collision"):
            link.remove(col)
        for vis in link.findall("visual"):
            mesh = vis.find("geometry/mesh")
            if mesh is None:
                continue
            src = mesh_path(mesh.get("filename"), base)
            rgba = None
            mat = vis.find("material")
            if mat is not None:
                c = mat.find("color") if mat.find("color") is not None else materials.get(mat.get("name"), mat).find("color")
                # The Go2 URDF colours are placeholders; its COLLADA files carry the real ones.
                if c is not None and model != "unitree_go2":
                    rgba = [float(x) for x in c.get("rgba").split()]
            key = f"{src.stem}_{'%.3f_%.3f_%.3f' % tuple(rgba[:3])}" if rgba else src.stem
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".glb"
            if name not in done.values():
                n_in, n_out = convert_mesh(src, out_dir / "meshes" / name, ratio, rgba)
                total_in, total_out = total_in + n_in, total_out + n_out
            done[str(src)] = name
            mesh.set("filename", f"meshes/{name}")
    ET.indent(tree)
    tree.write(out_dir / "robot.urdf", encoding="unicode")
    if key == "unitree":
        shutil.copy(repo / "LICENSE", out_dir / "LICENSE")
    else:
        (out_dir / "NOTICE").write_text(D1_NOTICE)
    size = sum(f.stat().st_size for f in out_dir.rglob("*.glb"))
    print(f"{model}: {total_in} -> {total_out} triangles, {size / 1e6:.2f} MB of GLB in {out_dir}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("unitree", type=Path, help="unitree_ros checkout")
    ap.add_argument("d1", type=Path, help=f"unitree_D1-T_arm_gazebo_simulation checkout at {D1_COMMIT[:12]}")
    ap.add_argument("--ratio", type=float, default=0.1, help="fraction of triangles to keep")
    args = ap.parse_args()
    for model in ROBOTS:
        build(model, {"unitree": args.unitree, "d1": args.d1}, args.ratio)


if __name__ == "__main__":
    main()
