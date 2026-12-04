# SPDX-License-Identifier: Apache-2.0
"""Writes the store stage (usd/supermarket.usd) from a Layout. Needs Isaac Sim's pxr.

The stage is self-contained: open it in Isaac Sim and press Play, or reference
/World into another stage and add robots beside it. It holds

  /World/Store         floor, walls, ceiling, gondolas, end-caps, checkout, signs, tags
  /World/Products      one Xform per facing, named <slot id>__<SKU>, with units as
                       instanceable references to usd/products/<SKU>.usda
  /World/Lights        strip lights over the aisles and promenades, a dim dome
  /World/CCTV          security cameras with housings
  /World/SpawnPoints   robot spawn poses (Xforms, no geometry)
  /World/RenderCameras cameras used only by the verification renders
  /World/PhysicsScene

Semantic labels (UsdSemantics "class") are on every facing (its SKU) and on
the store structure (floor, wall, shelf, price_tag, ...).
"""

from __future__ import annotations

import math
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade

from . import exports
from .layout import Layout

try:
    from pxr import UsdSemantics
except ImportError:          # pragma: no cover - Isaac Sim 5.x always has it
    UsdSemantics = None

# name -> (diffuse colour, roughness, metallic, emissive colour or None)
MATERIALS = {
    "wall": ((0.93, 0.92, 0.88), 0.85, 0.0, None),
    "band": ((0.10, 0.24, 0.47), 0.6, 0.0, None),
    "ceiling": ((0.86, 0.86, 0.85), 0.9, 0.0, None),
    "back_panel": ((0.90, 0.90, 0.88), 0.6, 0.0, None),
    "end_panel": ((0.12, 0.27, 0.50), 0.5, 0.1, None),
    "shelf": ((0.82, 0.82, 0.82), 0.4, 0.3, None),
    "channel": ((0.22, 0.22, 0.24), 0.5, 0.2, None),
    "plinth": ((0.28, 0.28, 0.30), 0.6, 0.1, None),
    "upright": ((0.62, 0.62, 0.64), 0.4, 0.5, None),
    "counter": ((0.92, 0.92, 0.90), 0.5, 0.0, None),
    "belt": ((0.06, 0.06, 0.06), 0.8, 0.0, None),
    "register": ((0.14, 0.14, 0.16), 0.4, 0.2, None),
    "floor": ((0.80, 0.78, 0.74), 0.5, 0.0, None),
    "housing": ((0.92, 0.92, 0.92), 0.4, 0.1, None),
    "lens": ((0.02, 0.02, 0.02), 0.1, 0.5, None),
    "fixture": ((1.0, 1.0, 1.0), 0.5, 0.0, (1.0, 0.98, 0.93)),
}

# Semantic class given to each kind of store box, by the first path element.
_BOX_CLASSES = {"Walls": "wall", "Ceiling": "ceiling", "FloorCollider": "floor", "Gondolas": "shelf",
                "Endcaps": "shelf", "Checkout": "checkout"}


def _label(prim: Usd.Prim, name: str) -> None:
    if UsdSemantics is not None:
        UsdSemantics.LabelsAPI.Apply(prim, "class").CreateLabelsAttr().Set([name])


def _set_pose(prim: Usd.Prim, position, yaw_deg: float = 0.0, scale=None) -> None:
    xf = UsdGeom.Xformable(prim)
    xf.AddTranslateOp(UsdGeom.XformOp.PrecisionDouble).Set(Gf.Vec3d(*position))
    if yaw_deg:
        xf.AddRotateZOp().Set(float(yaw_deg))
    if scale is not None:
        xf.AddScaleOp().Set(Gf.Vec3f(*scale))


def _materials(stage: Usd.Stage, floor_texture: str) -> dict[str, UsdShade.Material]:
    out = {}
    for name, (color, rough, metal, emissive) in MATERIALS.items():
        mat = UsdShade.Material.Define(stage, f"/World/Looks/{name}")
        sh = UsdShade.Shader.Define(stage, f"/World/Looks/{name}/Surface")
        sh.CreateIdAttr("UsdPreviewSurface")
        sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(rough)
        sh.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(metal)
        if emissive:
            sh.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*emissive))
        if name == "floor":
            uv = UsdShade.Shader.Define(stage, f"/World/Looks/{name}/UV")
            uv.CreateIdAttr("UsdPrimvarReader_float2")
            uv.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
            tex = UsdShade.Shader.Define(stage, f"/World/Looks/{name}/Tex")
            tex.CreateIdAttr("UsdUVTexture")
            tex.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(floor_texture))
            tex.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("sRGB")
            tex.CreateInput("wrapS", Sdf.ValueTypeNames.Token).Set("repeat")
            tex.CreateInput("wrapT", Sdf.ValueTypeNames.Token).Set("repeat")
            tex.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(uv.ConnectableAPI(), "result")
            rgb = tex.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
            sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(rgb)
        else:
            sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
        mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
        out[name] = mat
    return out


def _bind(prim: Usd.Prim, mat: UsdShade.Material) -> None:
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat)


def _cube(stage, path: str, center, size, mat, collide: bool, visible: bool = True) -> Usd.Prim:
    cube = UsdGeom.Cube.Define(stage, path)
    cube.CreateSizeAttr(1.0)
    _set_pose(cube.GetPrim(), center, scale=size)
    if mat is not None:
        _bind(cube.GetPrim(), mat)
    if collide:
        UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
    if not visible:
        cube.CreateVisibilityAttr(UsdGeom.Tokens.invisible)
    return cube.GetPrim()


def _floor(stage, layout: Layout, mat) -> None:
    (x0, y0, _), (x1, y1, _) = layout.bounds
    tile = 2 * layout.cfg["store"]["floor_tile"]          # the texture holds 2 x 2 tiles
    mesh = UsdGeom.Mesh.Define(stage, "/World/Store/Floor")
    mesh.CreatePointsAttr([Gf.Vec3f(x0, y0, 0), Gf.Vec3f(x1, y0, 0), Gf.Vec3f(x1, y1, 0), Gf.Vec3f(x0, y1, 0)])
    mesh.CreateFaceVertexCountsAttr([4])
    mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
    mesh.CreateNormalsAttr([Gf.Vec3f(0, 0, 1)] * 4)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    mesh.CreateExtentAttr([Gf.Vec3f(x0, y0, 0), Gf.Vec3f(x1, y1, 0)])
    st = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex)
    st.Set([Gf.Vec2f(x / tile, y / tile) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
    _bind(mesh.GetPrim(), mat)
    _label(mesh.GetPrim(), "floor")


def _lights(stage, layout: Layout, mats) -> None:
    lt = layout.cfg["lighting"]
    UsdGeom.Scope.Define(stage, "/World/Lights")
    dome = UsdLux.DomeLight.Define(stage, "/World/Lights/Dome")
    dome.CreateIntensityAttr(float(lt["dome_intensity"]))
    dome.CreateColorAttr(Gf.Vec3f(0.9, 0.93, 1.0))
    for light in layout.lights:
        path = f"/World/Lights/{light.name}"
        rect = UsdLux.RectLight.Define(stage, path)
        rect.CreateWidthAttr(float(light.length))
        rect.CreateHeightAttr(float(light.width))
        rect.CreateIntensityAttr(float(lt["strip_intensity"]))
        rect.CreateEnableColorTemperatureAttr(True)
        rect.CreateColorTemperatureAttr(float(lt["color_temperature"]))
        _set_pose(rect.GetPrim(), light.center, 0.0 if light.along_x else 90.0)
        # The visible housing of the strip, just above the emitting rectangle.
        fx, fy = (light.length, light.width) if light.along_x else (light.width, light.length)
        cx, cy, cz = light.center
        _cube(stage, f"/World/Store/Fixtures/{light.name}", (cx, cy, cz + 0.03), (fx + 0.04, fy + 0.04, 0.05),
              mats["fixture"], collide=False)


def _cctv(stage, layout: Layout, mats) -> None:
    cfg = layout.cfg
    UsdGeom.Scope.Define(stage, "/World/CCTV")
    ceiling = cfg["store"]["wall_height"]
    for c in layout.cameras:
        root = UsdGeom.Xform.Define(stage, f"/World/CCTV/{c.cam_id}")
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*c.position), Gf.Vec3d(*c.look_at), Gf.Vec3d(0, 0, 1))
        root.AddTransformOp().Set(view.GetInverse())
        root.GetPrim().CreateAttribute("store:camera_name", Sdf.ValueTypeNames.String).Set(c.name)
        cam = UsdGeom.Camera.Define(stage, f"/World/CCTV/{c.cam_id}/Camera")
        cam.CreateFocalLengthAttr(exports.focal_length_mm(c.hfov_deg))
        cam.CreateHorizontalApertureAttr(exports.HORIZONTAL_APERTURE_MM)
        cam.CreateVerticalApertureAttr(exports.HORIZONTAL_APERTURE_MM * c.height / c.width)
        cam.CreateClippingRangeAttr(Gf.Vec2f(0.05, 200.0))
        if not cfg["cctv"]["housing"]:
            continue
        # The camera looks down its local -z; the housing sits behind the lens (+z).
        base = f"/World/CCTV/{c.cam_id}"
        _cube(stage, f"{base}/Housing", (0, 0, 0.14), (0.10, 0.10, 0.25), mats["housing"], collide=False)
        _cube(stage, f"{base}/Hood", (0, 0.065, 0.11), (0.13, 0.015, 0.31), mats["housing"], collide=False)
        _cube(stage, f"{base}/Lens", (0, 0, 0.012), (0.07, 0.07, 0.008), mats["lens"], collide=False)
        x, y, z = c.position
        _cube(stage, f"/World/Store/CameraMounts/{c.cam_id}", (x, y, (z + ceiling) / 2 + 0.05),
              (0.04, 0.04, ceiling - z), mats["housing"], collide=False)
    _label(stage.GetPrimAtPath("/World/CCTV"), "cctv_camera")


def _render_cameras(stage, layout: Layout) -> None:
    """Cameras for the verification renders: overhead, extra views and robot close-ups."""
    UsdGeom.Scope.Define(stage, "/World/RenderCameras")
    for v in layout.views:
        xf = UsdGeom.Xform.Define(stage, f"/World/RenderCameras/{v['name']}")
        # A camera looking straight down gets +y as image up, so +x runs left to right.
        straight_down = v["position"][2] - v["look_at"][2] > 0.99 * math.dist(v["position"], v["look_at"])
        up = Gf.Vec3d(0, 1, 0) if straight_down else Gf.Vec3d(0, 0, 1)
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*v["position"]), Gf.Vec3d(*v["look_at"]), up)
        xf.AddTransformOp().Set(view.GetInverse())
        cam = UsdGeom.Camera.Define(stage, f"/World/RenderCameras/{v['name']}/Camera")
        cam.CreateFocalLengthAttr(exports.focal_length_mm(v["hfov_deg"]))
        cam.CreateHorizontalApertureAttr(exports.HORIZONTAL_APERTURE_MM)
        cam.CreateVerticalApertureAttr(exports.HORIZONTAL_APERTURE_MM * v["height"] / v["width"])
        cam.CreateClippingRangeAttr(Gf.Vec2f(0.02, 300.0))


def _products(stage, layout: Layout) -> None:
    physics = layout.cfg["products"]["physics"]
    UsdGeom.Scope.Define(stage, exports.PRODUCTS_ROOT)
    for zone in sorted({s.zone for s in layout.slots}):
        UsdGeom.Scope.Define(stage, f"{exports.PRODUCTS_ROOT}/{zone}")
    for s in layout.slots:
        slot = UsdGeom.Xform.Define(stage, exports.slot_prim_path(s)).GetPrim()
        for key, typ, value in (("sku", Sdf.ValueTypeNames.String, s.sku),
                                ("slot_id", Sdf.ValueTypeNames.String, s.slot_id),
                                ("quantity", Sdf.ValueTypeNames.Int, s.quantity),
                                ("capacity", Sdf.ValueTypeNames.Int, s.capacity)):
            slot.CreateAttribute(f"store:{key}", typ).Set(value)
        if s.units:
            _label(slot, s.sku)
        for u in s.units:
            unit = stage.DefinePrim(f"{slot.GetPath()}/u{u.depth_index}", "Xform")
            unit.GetReferences().AddReference(f"./products/{s.sku}.usda")
            _set_pose(unit, u.position, u.yaw_deg)
            if physics != "none":
                unit.GetVariantSets().GetVariantSet("physics").SetVariantSelection("collider")
            if physics == "rigid":
                UsdPhysics.RigidBodyAPI.Apply(unit)
                UsdPhysics.MassAPI.Apply(unit).CreateMassAttr(0.4)
            unit.SetInstanceable(True)


def _tags_and_signs(stage, layout: Layout) -> None:
    UsdGeom.Scope.Define(stage, "/World/Store/Tags")
    for t in layout.tags:
        prim = stage.DefinePrim(f"/World/Store/Tags/{t.name}", "Xform")
        prim.GetReferences().AddReference(f"./tags/{t.sku}.usda")
        _set_pose(prim, t.position, t.yaw_deg)
        prim.CreateAttribute("store:sku", Sdf.ValueTypeNames.String).Set(t.sku)
        prim.SetInstanceable(True)
    _label(stage.GetPrimAtPath("/World/Store/Tags"), "price_tag")
    UsdGeom.Scope.Define(stage, "/World/Store/Signs")
    for sign in layout.signs:
        prim = stage.DefinePrim(f"/World/Store/Signs/{sign.name}", "Xform")
        prim.GetReferences().AddReference(f"./signs/{sign.name}.usda")
        _set_pose(prim, sign.center, sign.yaw_deg)
    _label(stage.GetPrimAtPath("/World/Store/Signs"), "sign")


def build_stage(layout: Layout, usd_path: str) -> str:
    """Write the stage to usd_path (replacing it) and return the path.

    The product, tag and sign files must already exist next to it (assets.write_all).
    """
    if os.path.exists(usd_path):
        os.remove(usd_path)
    stage = Usd.Stage.CreateNew(usd_path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())
    cfg = layout.cfg
    stage.GetRootLayer().customLayerData = {"store:scene_id": cfg["scene_id"], "store:seed": int(cfg["seed"])}
    mats = _materials(stage, "./textures/floor.png")
    UsdGeom.Xform.Define(stage, "/World/Store")
    _floor(stage, layout, mats["floor"])
    groups = {"/World/Store/" + "/".join(b.path.split("/")[:i])
              for b in layout.boxes for i in range(1, b.path.count("/") + 1)}
    groups |= {"/World/Store/Fixtures", "/World/Store/CameraMounts"}
    for g in sorted(groups):
        UsdGeom.Xform.Define(stage, g)
    for b in layout.boxes:
        prim = _cube(stage, f"/World/Store/{b.path}", b.center, b.size, mats[b.material], b.collide, b.visible)
        if b.path.split("/")[0] in _BOX_CLASSES and b.path.count("/") <= 1:
            _label(prim, _BOX_CLASSES[b.path.split("/")[0]])
    for group, cls in _BOX_CLASSES.items():
        prim = stage.GetPrimAtPath(f"/World/Store/{group}")
        if prim and prim.GetTypeName() == "Xform":
            _label(prim, cls)
    _lights(stage, layout, mats)
    _tags_and_signs(stage, layout)
    _products(stage, layout)
    _cctv(stage, layout, mats)
    _label(stage.GetPrimAtPath("/World/Store/Fixtures"), "light_fixture")
    _label(stage.GetPrimAtPath("/World/Store/CameraMounts"), "cctv_camera")
    _render_cameras(stage, layout)
    UsdGeom.Scope.Define(stage, "/World/SpawnPoints")
    for sp in layout.spawns:
        prim = UsdGeom.Xform.Define(stage, f"/World/SpawnPoints/{sp['id']}").GetPrim()
        _set_pose(prim, sp["position"], sp["yaw_deg"])
    scene = UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    scene.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
    scene.CreateGravityMagnitudeAttr(9.81)
    stage.GetRootLayer().Save()
    return usd_path
