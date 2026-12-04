# SPDX-License-Identifier: Apache-2.0
"""Import the Unitree D1-T arm URDF into usd/vendor/d1/d1_550.usd. Runs inside Isaac Sim.

Reads usd/vendor/d1_550_description (see SOURCE.txt there) and writes a
prepared URDF next to the output: the `world` link and its fixed joint are
removed so the arm has a free base_link that the store's robot stage bolts
onto a Go2, the ros2_control and gazebo blocks are dropped, and mesh paths
become relative file paths. Isaac Sim's URDF importer then writes the USD,
keeping every link and joint name from the URDF.

    isaac-python scripts/import_d1.py          # inside the supermarket/sim image
"""

import os
import xml.etree.ElementTree as ET

from isaacsim import SimulationApp

app = SimulationApp({"headless": True})

import omni.kit.commands  # noqa: E402
from isaacsim.core.utils.extensions import enable_extension  # noqa: E402

enable_extension("isaacsim.asset.importer.urdf")
app.update()

from isaacsim.asset.importer.urdf import _urdf  # noqa: E402
from pxr import Usd, UsdPhysics  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT, "usd", "vendor", "d1_550_description")
OUT_DIR = os.path.join(PROJECT, "usd", "vendor", "d1")
OUT_USD = os.path.join(OUT_DIR, "d1_550.usd")


def prepare_urdf() -> str:
    root = ET.parse(os.path.join(SRC, "urdf", "d1_550_description.urdf")).getroot()
    for tag in ("ros2_control", "gazebo"):
        for element in root.findall(tag):
            root.remove(element)
    for link in root.findall("link"):
        if link.get("name") == "world":
            root.remove(link)
    for joint in root.findall("joint"):
        if joint.find("parent").get("link") == "world":
            root.remove(joint)
    for mesh in root.iter("mesh"):
        mesh.set("filename", os.path.join(SRC, "meshes", os.path.basename(mesh.get("filename"))))
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "d1_550_prepared.urdf")
    ET.ElementTree(root).write(path, encoding="unicode")
    return path


def main() -> None:
    urdf = prepare_urdf()
    _, cfg = omni.kit.commands.execute("URDFCreateImportConfig")
    cfg.merge_fixed_joints = False
    cfg.fix_base = False
    cfg.make_default_prim = True
    cfg.self_collision = False
    cfg.create_physics_scene = False
    cfg.import_inertia_tensor = True
    cfg.distance_scale = 1.0
    cfg.collision_from_visuals = False
    cfg.convex_decomp = False
    cfg.default_drive_type = _urdf.UrdfJointTargetType.JOINT_DRIVE_POSITION
    omni.kit.commands.execute("URDFParseAndImportFile", urdf_path=urdf, import_config=cfg, dest_path=OUT_USD)
    stage = Usd.Stage.Open(OUT_USD)
    print(f"[D1] wrote {OUT_USD}, default prim {stage.GetDefaultPrim().GetPath()}")
    for p in stage.Traverse():
        kinds = [n for n, api in (("root", UsdPhysics.ArticulationRootAPI), ("body", UsdPhysics.RigidBodyAPI))
                 if p.HasAPI(api)]
        if kinds or p.IsA(UsdPhysics.Joint):
            print(f"[D1]   {p.GetPath()} {p.GetTypeName()} {kinds}")
    app.close()


if __name__ == "__main__":
    main()
