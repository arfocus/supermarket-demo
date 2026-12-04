# SPDX-License-Identifier: Apache-2.0
"""Payloads on a robot's back, and the sensors they carry. Runs inside Isaac Sim.

add_payload() authors a payload from config/payloads.yaml onto a robot that
build_robot_stage() has just referenced:

  payload link  a rigid body with its own mass, built from boxes and cylinders
                (the perception kit), or a tote of five boxes
  arm           the imported D1-T USD, referenced under <robot>/arm
  sensors       an Xform per sensor link (+x along the optical axis, +z up), with
                the USD camera as its child "sensor"

Each piece is bolted to the base link with a fixed joint, so it joins the
robot's articulation. The articulation has self-collisions off, so a payload
never collides with the robot's own legs or body; it still collides with
everything else, which is what lets the tote hold products.

create_lidars() adds the RTX lidars after the stage is open in Kit, because
Isaac Sim creates those through a command, not through plain USD.
"""

from __future__ import annotations

import math
import os
from typing import Any

from pxr import Gf, PhysxSchema, Sdf, Usd, UsdGeom, UsdPhysics

from . import exports, frames
from .layout import Layout

# A USD camera looks down its -z with +y up. In a sensor link frame (+x
# forward, +y left, +z up) its axes are: x = -y_link, y = +z_link, z = -x_link.
_CAMERA_IN_LINK = Gf.Matrix4d(0, -1, 0, 0,
                              0, 0, 1, 0,
                              -1, 0, 0, 0,
                              0, 0, 0, 1)


def _local_from_base(stage: Usd.Stage, robot: Usd.Prim, base: Usd.Prim, offset) -> Gf.Matrix4d:
    """Transform, relative to the robot prim, of a frame at `offset` in the base link frame."""
    cache = UsdGeom.XformCache()
    base_local = cache.GetLocalToWorldTransform(base) * cache.GetLocalToWorldTransform(robot).GetInverse()
    return Gf.Matrix4d().SetTranslate(Gf.Vec3d(*offset)) * base_local


def _xform(stage: Usd.Stage, path: str, matrix: Gf.Matrix4d) -> Usd.Prim:
    prim = UsdGeom.Xform.Define(stage, path)
    prim.AddTransformOp().Set(matrix)
    return prim.GetPrim()


def _fix(stage: Usd.Stage, path: str, base: Usd.Prim, child: Usd.Prim, offset) -> None:
    """Fixed joint holding child at `offset` in the base link frame."""
    joint = UsdPhysics.FixedJoint.Define(stage, path)
    joint.CreateBody0Rel().SetTargets([base.GetPath()])
    joint.CreateBody1Rel().SetTargets([child.GetPath()])
    joint.CreateLocalPos0Attr(Gf.Vec3f(*offset))
    joint.CreateLocalRot0Attr(Gf.Quatf(1.0))
    joint.CreateLocalPos1Attr(Gf.Vec3f(0.0))
    joint.CreateLocalRot1Attr(Gf.Quatf(1.0))


def _shape(stage: Usd.Stage, path: str, spec: dict[str, Any]) -> None:
    if spec["shape"] == "box":
        geom = UsdGeom.Cube.Define(stage, path)
        geom.CreateSizeAttr(1.0)
        xf = UsdGeom.Xformable(geom)
        xf.AddTranslateOp().Set(Gf.Vec3d(*spec["position"]))
        xf.AddScaleOp().Set(Gf.Vec3f(*spec["size"]))
    else:
        geom = UsdGeom.Cylinder.Define(stage, path)
        geom.CreateRadiusAttr(spec["radius"])
        geom.CreateHeightAttr(spec["height"])
        geom.CreateAxisAttr(UsdGeom.Tokens.z)
        UsdGeom.Xformable(geom).AddTranslateOp().Set(Gf.Vec3d(*spec["position"]))
    geom.CreateDisplayColorAttr([Gf.Vec3f(*(c / 255.0 for c in spec["color"]))])
    if spec.get("collide"):
        UsdPhysics.CollisionAPI.Apply(geom.GetPrim())


def _body(prim: Usd.Prim, mass: float, center_of_mass=None) -> None:
    UsdPhysics.RigidBodyAPI.Apply(prim)
    m = UsdPhysics.MassAPI.Apply(prim)
    m.CreateMassAttr(float(mass))
    if center_of_mass is not None:
        m.CreateCenterOfMassAttr(Gf.Vec3f(*center_of_mass))


def _tote_shapes(t: dict[str, Any]) -> list[dict[str, Any]]:
    """Floor and four walls; the link origin is the middle of the floor's underside."""
    ix, iy, ih = t["inner"]
    w = t["wall"]
    h = ih + w
    ox, oy = ix + 2 * w, iy + 2 * w
    c = t["color"]
    return [
        {"name": "floor", "shape": "box", "size": [ox, oy, w], "position": [0, 0, w / 2], "color": c, "collide": True},
        {"name": "wall_front", "shape": "box", "size": [w, oy, h], "position": [(ix + w) / 2, 0, h / 2], "color": c, "collide": True},
        {"name": "wall_back", "shape": "box", "size": [w, oy, h], "position": [-(ix + w) / 2, 0, h / 2], "color": c, "collide": True},
        {"name": "wall_left", "shape": "box", "size": [ix, w, h], "position": [0, (iy + w) / 2, h / 2], "color": c, "collide": True},
        {"name": "wall_right", "shape": "box", "size": [ix, w, h], "position": [0, -(iy + w) / 2, h / 2], "color": c, "collide": True},
    ]


def _arm(stage: Usd.Stage, robot: Usd.Prim, base: Usd.Prim, arm: dict[str, Any], out_usd: str, project_dir: str) -> None:
    path = f"{robot.GetPath()}/arm"
    prim = _xform(stage, path, _local_from_base(stage, robot, base, arm["mount"]))
    asset = os.path.join(project_dir, arm["asset"])
    if not os.path.exists(asset):
        raise FileNotFoundError(f"{asset} is missing; run scripts/import_d1.py first")
    prim.GetReferences().AddReference("./" + os.path.relpath(asset, os.path.dirname(out_usd)))
    arm_base = stage.GetPrimAtPath(f"{path}/{arm['base_link']}")
    # The arm joins the robot's articulation through the mount joint, so it must
    # not be an articulation of its own.
    for p in Usd.PrimRange(prim):
        for api in (UsdPhysics.ArticulationRootAPI, PhysxSchema.PhysxArticulationAPI):
            if p.HasAPI(api):
                p.RemoveAPI(api)
    _fix(stage, f"{robot.GetPath()}/arm_mount_joint", base, arm_base, arm["mount"])
    pose = arm["stowed_pose"]
    for j in Usd.PrimRange(prim):
        if j.IsA(UsdPhysics.RevoluteJoint):
            kind, gains, scale = "angular", arm["revolute_drive"], math.pi / 180.0   # USD angular drives are per degree
            target = math.degrees(pose.get(j.GetName(), 0.0))
        elif j.IsA(UsdPhysics.PrismaticJoint):
            kind, gains, scale = "linear", arm["prismatic_drive"], 1.0
            target = pose.get(j.GetName(), 0.0)
        else:
            continue
        drive = UsdPhysics.DriveAPI.Apply(j, kind)
        drive.CreateTypeAttr("force")
        drive.CreateStiffnessAttr(gains["stiffness"] * scale)
        drive.CreateDampingAttr(gains["damping"] * scale)
        drive.CreateTargetPositionAttr(target)
        state = PhysxSchema.JointStateAPI.Apply(j, kind)
        state.CreatePositionAttr(target)
        state.CreateVelocityAttr(0.0)


def _sensor_prims(stage: Usd.Stage, robot: dict[str, Any]) -> None:
    """The link-frame Xform of each camera and lidar, and the USD camera under each camera link."""
    for s in robot["sensors"]:
        if s["type"] not in ("camera", "lidar"):
            continue
        x, y, z = frames.link_axes(s["forward"])
        p = s["local_position"]
        link = Gf.Matrix4d(*x, 0, *y, 0, *z, 0, *p, 1)
        _xform(stage, s["frame_prim"], link)
        if s["type"] != "camera":
            continue
        _xform(stage, s["prim_path"].rsplit("/", 1)[0], _CAMERA_IN_LINK)
        cam = UsdGeom.Camera.Define(stage, s["prim_path"])
        cam.CreateFocalLengthAttr(exports.focal_length_mm(s["hfov_deg"]))
        cam.CreateHorizontalApertureAttr(exports.HORIZONTAL_APERTURE_MM)
        cam.CreateVerticalApertureAttr(exports.HORIZONTAL_APERTURE_MM * s["height"] / s["width"])
        cam.CreateClippingRangeAttr(Gf.Vec2f(0.01, 100.0))


def add_payload(stage: Usd.Stage, layout: Layout, robot: dict[str, Any], prim: Usd.Prim, base: Usd.Prim,
                out_usd: str) -> None:
    name = robot.get("payload")
    if not name:
        _sensor_prims(stage, robot)
        return
    payload = layout.cfg["payload_table"][name]
    if "link" in payload or "tote" in payload:
        spec = payload.get("link") or {"name": "tote", "mount": payload["tote"]["mount"],
                                       "mass": payload["tote"]["mass"], "center_of_mass": None}
        shapes = payload.get("shapes") or _tote_shapes(payload["tote"])
        link = _xform(stage, f"{prim.GetPath()}/{spec['name']}", _local_from_base(stage, prim, base, spec["mount"]))
        _body(link, spec["mass"], spec.get("center_of_mass"))
        for sh in shapes:
            _shape(stage, f"{link.GetPath()}/{sh['name']}", sh)
        _fix(stage, f"{prim.GetPath()}/{spec['name']}_mount_joint", base, link, spec["mount"])
    if "arm" in payload:
        _arm(stage, prim, base, payload["arm"], out_usd, layout.cfg["project_dir"])
    _sensor_prims(stage, robot)


def create_lidars(layout: Layout) -> list[str]:
    """RTX lidars for every lidar sensor, in the stage open in Kit. Returns their prim paths.

    The profile starts from the Isaac Sim lidar model named in the payload, then
    keeps every keep_every-th emitter. HESAI_XT32_SD10 with keep_every 2 gives
    16 channels from +15 to -15 deg in 2 deg steps, rotating at 10 Hz.
    """
    import omni.kit.commands
    import omni.usd

    stage = omni.usd.get_context().get_stage()
    made = []
    for r in layout.robots:
        for s in r["sensors"]:
            if s["type"] != "lidar":
                continue
            _, prim = omni.kit.commands.execute("IsaacSensorCreateRtxLidar", path=s["prim_path"], parent=None,
                                                config=s["model"])
            prim = stage.GetPrimAtPath(s["prim_path"]) if not hasattr(prim, "GetPath") else prim
            # A model name creates an Xform at the given path that references the
            # sensor asset; the OmniLidar prim is inside it, and that is the prim
            # a render product has to target.
            if prim.GetTypeName() != "OmniLidar":
                prim = next((p for p in Usd.PrimRange(prim) if p.GetTypeName() == "OmniLidar"), prim)
            s["prim_path"] = str(prim.GetPath())
            keep = int(s["keep_every"])
            emitters = None
            for attr in prim.GetAttributes():
                n = attr.GetName()
                if n.startswith("omni:sensor:Core:emitterState:s001:"):
                    v = attr.Get()
                    if v is not None and hasattr(v, "__len__") and len(v) > 1:
                        attr.Set(type(v)(list(v)[0::keep]))
                        emitters = len(list(v)[0::keep])
            if emitters:
                prim.GetAttribute("omni:sensor:Core:numberOfEmitters").Set(emitters)
                if prim.HasAttribute("omni:sensor:Core:numberOfChannels"):
                    prim.GetAttribute("omni:sensor:Core:numberOfChannels").Set(emitters)
                # Channel ids must run 1..N for the N channels kept.
                ids = prim.GetAttribute("omni:sensor:Core:emitterState:s001:channelId")
                if ids and ids.Get() is not None:
                    ids.Set(type(ids.Get())(list(range(1, emitters + 1))))
            # The sensor asset carries the vendor's housing mesh; the payload has its own.
            holder = stage.GetPrimAtPath(s["frame_prim"])
            for p in Usd.PrimRange(holder):
                if p.IsA(UsdGeom.Mesh):
                    UsdGeom.Imageable(p).MakeInvisible()
            s["channels"] = emitters
            made.append(s["prim_path"])
    return made
