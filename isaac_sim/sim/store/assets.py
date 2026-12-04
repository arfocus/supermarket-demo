# SPDX-License-Identifier: Apache-2.0
"""Writes one small USD file per product, price tag and sign. Pure Python.

The files are plain .usda text, so this runs without Isaac Sim. Each product
file has its origin at the centre of the base, its front facing +x, and a
"physics" variant set: "none" (visual only) or "collider" (an invisible box
with PhysicsCollisionAPI). The store stage references these files as
instanceable prims, so thousands of units share a handful of prototypes.

YCB products are wrappers: they reference the vendored YCB asset, stand it
upright (its up is its own -y axis) and turn its printed front to +x.
"""

from __future__ import annotations

import os
from typing import Any

from . import artwork, shapes
from .layout import TAG_SIZE, Layout, sku_footprint

YCB_DIR = "vendor/ycb/Axis_Aligned"     # under usd/, filled by scripts/fetch_ycb.sh


def _f(v: float) -> str:
    return f"{v:.6g}"


def _vec(v) -> str:
    return "(" + ", ".join(_f(x) for x in v) + ")"


def _arr(items) -> str:
    return "[" + ", ".join(_vec(i) for i in items) + "]"


def safe_name(text: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in text)


def _header(root: str) -> str:
    return f'#usda 1.0\n(\n    defaultPrim = "{root}"\n    metersPerUnit = 1\n    upAxis = "Z"\n)\n\n'


def _mesh(name: str, m: dict, material: str, indent: str = "    ") -> str:
    xs = [p[0] for p in m["points"]]
    ys = [p[1] for p in m["points"]]
    zs = [p[2] for p in m["points"]]
    i = indent
    return (
        f'{i}def Mesh "{name}" (\n{i}    prepend apiSchemas = ["MaterialBindingAPI"]\n{i})\n{i}{{\n'
        f"{i}    float3[] extent = [{_vec((min(xs), min(ys), min(zs)))}, {_vec((max(xs), max(ys), max(zs)))}]\n"
        f"{i}    int[] faceVertexCounts = [{', '.join(map(str, m['counts']))}]\n"
        f"{i}    int[] faceVertexIndices = [{', '.join(map(str, m['indices']))}]\n"
        f"{i}    normal3f[] normals = {_arr(m['normals'])} (\n{i}        interpolation = \"vertex\"\n{i}    )\n"
        f"{i}    point3f[] points = {_arr(m['points'])}\n"
        f"{i}    texCoord2f[] primvars:st = {_arr(m['st'])} (\n{i}        interpolation = \"vertex\"\n{i}    )\n"
        f'{i}    uniform token subdivisionScheme = "none"\n'
        f"{i}    rel material:binding = <{material}>\n{i}}}\n"
    )


def _material(path: str, name: str, texture: str | None, color=(0.8, 0.8, 0.8), roughness: float = 0.5,
              metallic: float = 0.0, indent: str = "        ") -> str:
    i = indent
    mp = f"{path}/{name}"
    diffuse = (f"color3f inputs:diffuseColor.connect = <{mp}/Tex.outputs:rgb>" if texture
               else f"color3f inputs:diffuseColor = {_vec(color)}")
    out = (
        f'{i}def Material "{name}"\n{i}{{\n'
        f"{i}    token outputs:surface.connect = <{mp}/Surface.outputs:surface>\n"
        f'{i}    def Shader "Surface"\n{i}    {{\n'
        f'{i}        uniform token info:id = "UsdPreviewSurface"\n'
        f"{i}        {diffuse}\n"
        f"{i}        float inputs:roughness = {_f(roughness)}\n"
        f"{i}        float inputs:metallic = {_f(metallic)}\n"
        f"{i}        token outputs:surface\n{i}    }}\n"
    )
    if texture:
        out += (
            f'{i}    def Shader "Tex"\n{i}    {{\n'
            f'{i}        uniform token info:id = "UsdUVTexture"\n'
            f"{i}        asset inputs:file = @{texture}@\n"
            f'{i}        token inputs:sourceColorSpace = "sRGB"\n'
            f"{i}        float2 inputs:st.connect = <{mp}/UV.outputs:result>\n"
            f'{i}        token inputs:wrapS = "repeat"\n'
            f'{i}        token inputs:wrapT = "clamp"\n'
            f"{i}        float3 outputs:rgb\n{i}    }}\n"
            f'{i}    def Shader "UV"\n{i}    {{\n'
            f'{i}        uniform token info:id = "UsdPrimvarReader_float2"\n'
            f'{i}        token inputs:varname = "st"\n'
            f"{i}        float2 outputs:result\n{i}    }}\n"
        )
    return out + f"{i}}}\n"


def _physics_variants(size, z_center: float) -> str:
    """The "physics" variant set: no collision, or one invisible collision box."""
    return (
        '    variantSet "physics" = {\n'
        '        "collider" {\n'
        '            def Cube "collision" (\n'
        '                prepend apiSchemas = ["PhysicsCollisionAPI"]\n'
        "            )\n            {\n"
        "                double size = 1\n"
        '                token visibility = "invisible"\n'
        f"                double3 xformOp:translate = {_vec((0, 0, z_center))}\n"
        f"                float3 xformOp:scale = {_vec(size)}\n"
        '                uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]\n'
        "            }\n        }\n"
        '        "none" {\n        }\n'
        "    }\n"
    )


def _product_root(sku: str, body: str, size, z_center: float) -> str:
    return (
        _header("Product")
        + 'def Xform "Product" (\n    kind = "component"\n    prepend variantSets = "physics"\n'
        + '    variants = {\n        string physics = "none"\n    }\n)\n{\n'
        + f'    custom string store:sku = "{sku}"\n'
        + body
        + _physics_variants(size, z_center)
        + "}\n"
    )


def write_product(sku: dict[str, Any], usd_dir: str) -> str:
    """Write usd/products/<SKU>.usda (and its texture) and return its path."""
    name = sku["sku"]
    path = os.path.join(usd_dir, "products", f"{name}.usda")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    w, d, h = sku_footprint(sku)
    looks = "/Product/Looks"
    if sku["source"] == "ycb":
        ax, ay, az = sku["size"]
        body = (
            '    def Xform "visual"\n    {\n'
            f"        double3 xformOp:translate = {_vec((0, 0, ay / 2))}\n"
            f"        float3 xformOp:rotateXYZ = {_vec((-90, 0, sku.get('front_yaw_deg', -90.0)))}\n"
            '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateXYZ"]\n'
            f'        def Xform "ycb" (\n            prepend references = @../{YCB_DIR}/{sku["asset"]}.usd@\n'
            "        )\n        {\n        }\n    }\n"
        )
        with open(path, "w", encoding="utf-8") as f:
            f.write(_product_root(name, body, (d, w, h), h / 2))
        return path

    shape = sku["shape"]
    tex_rel = f"../textures/products/{name}.png"
    tex_abs = os.path.join(usd_dir, "textures", "products", f"{name}.png")
    meshes = ""
    mats = '    def Scope "Looks"\n    {\n'
    if shape in ("box", "jug"):
        body_h = h * (shapes.JUG_BODY if shape == "jug" else 1.0)
        size = (d, w, body_h)
        artwork.box_texture(sku, size, tex_abs)
        rects = {f: shapes.atlas_rect(f) for f in shapes.ATLAS_CELLS}
        meshes += _mesh("body", shapes.box(size, 0.0, rects), f"{looks}/Label")
        mats += _material(looks, "Label", tex_rel, roughness=0.55)
        if shape == "jug":
            cap_r = 0.16 * min(w, d) * 2
            cap = shapes.lathe(shapes.PROFILES["roll"], cap_r / 2, h - body_h, segments=24, z0=body_h)
            for p_i, p in enumerate(cap["points"]):
                cap["points"][p_i] = (p[0], p[1] + w * 0.22, p[2])
            meshes += _mesh("cap", cap, f"{looks}/Cap")
            mats += _material(looks, "Cap", None, tuple(c / 255 for c in sku["colors"][1]), roughness=0.4)
    else:
        artwork.round_texture(sku, shape, tex_abs)
        meshes += _mesh("body", shapes.lathe(shapes.PROFILES[shape], w / 2, h), f"{looks}/Label")
        metal = 0.35 if shape == "can" else 0.0
        mats += _material(looks, "Label", tex_rel, roughness=0.3 if shape != "roll" else 0.8, metallic=metal)
    mats += "    }\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(_product_root(name, mats + meshes, (d, w, h), h / 2))
    return path


def _flat_asset(root: str, mesh: dict, texture_rel: str, roughness: float) -> str:
    looks = f"/{root}/Looks"
    return (
        _header(root) + f'def Xform "{root}" (\n    kind = "component"\n)\n{{\n'
        + '    def Scope "Looks"\n    {\n' + _material(looks, "Face", texture_rel, roughness=roughness) + "    }\n"
        + _mesh("face", mesh, f"{looks}/Face") + "}\n"
    )


def write_tag(sku: dict[str, Any], usd_dir: str) -> str:
    """Write usd/tags/<SKU>.usda: a price label centred on its origin, front +x."""
    name = sku["sku"]
    tex_abs = os.path.join(usd_dir, "textures", "tags", f"{name}.png")
    artwork.tag_texture(sku, tex_abs)
    along, thick, height = TAG_SIZE
    mesh = shapes.box((thick, along, height), -height / 2, {"front": (0, 0, 1, 1), "other": (0.01, 0.99)})
    path = os.path.join(usd_dir, "tags", f"{name}.usda")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_flat_asset("Tag", mesh, f"../textures/tags/{name}.png", 0.6))
    return path


def write_sign(sign, usd_dir: str) -> str:
    """Write usd/signs/<name>.usda: two-sided board centred on its origin, front +x."""
    width, thick, height = sign.size
    tex_abs = os.path.join(usd_dir, "textures", "signs", f"{sign.name}.png")
    artwork.sign_texture(sign.lines, sign.color, tex_abs)
    rects = {"front": (0, 0.5, 1, 1), "back": (0, 0, 1, 0.5), "other": (0.002, 0.998)}
    mesh = shapes.box((thick, width, height), -height / 2, rects)
    path = os.path.join(usd_dir, "signs", f"{sign.name}.usda")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_flat_asset("Sign", mesh, f"../textures/signs/{sign.name}.png", 0.5))
    return path


def floor_asset(layout: Layout, usd_dir: str) -> str:
    """Floor texture; the floor mesh itself is built in the stage. Returns the texture path relative to usd/."""
    artwork.floor_texture(os.path.join(usd_dir, "textures", "floor.png"))
    return "textures/floor.png"


def write_all(layout: Layout, usd_dir: str) -> dict[str, str]:
    """Every product, tag and sign file the stage references. Returns {sku or sign: path}."""
    written = {}
    used = sorted({s.sku for s in layout.slots} | {t.sku for t in layout.tags})
    for sku in used:
        written[sku] = write_product(layout.skus[sku], usd_dir)
        write_tag(layout.skus[sku], usd_dir)
    for sign in layout.signs:
        written[f"sign:{sign.name}"] = write_sign(sign, usd_dir)
    floor_asset(layout, usd_dir)
    return written
