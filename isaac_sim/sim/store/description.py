# SPDX-License-Identifier: Apache-2.0
"""Robot descriptions (URDF) for /<ns>/robot_description. Pure Python.

The Go2 description is Unitree's own URDF (ros/store_description, see
SOURCE.txt there), adapted to the store's TF tree:

  * the root link "base" becomes "base_link", and every link and joint name
    gets the "<ns>/" prefix, so they match the frames the simulator publishes;
  * links without a rigid body in the simulation (motor rotors, the real
    robot's sensor mounts) are dropped, so every link has a live transform;
  * mesh URIs point at package://store_description/meshes/..., which the
    Foxglove bridge serves to its clients;
  * a payload with a link of its own (the perception kit, the tote) is added
    as a link fixed to base_link, drawn from its configured shapes.

frames() lists the (URDF frame, simulation prim) pairs whose poses the
simulator publishes on TF, relative to base_link.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from typing import Any


def _payload_link(cfg: dict[str, Any], robot: dict[str, Any]):
    """(name, mount, shapes) of the robot's payload link, or None."""
    payload = cfg["payload_table"].get(robot.get("payload") or "", {})
    if "link" in payload:
        return payload["link"]["name"], payload["link"]["mount"], payload["shapes"]
    if "tote" in payload:
        from .payloads import _tote_shapes

        return "tote", payload["tote"]["mount"], _tote_shapes(payload["tote"])
    return None


def _kept_links(root: ET.Element, sim_bodies: set[str]) -> set[str]:
    return {link.get("name") for link in root.findall("link") if link.get("name") in sim_bodies}


def urdf(cfg: dict[str, Any], robot: dict[str, Any], sim_bodies: set[str]) -> str | None:
    """The URDF for one robot, or None when its model has no description.

    sim_bodies is the set of rigid-body prim names directly under the robot prim.
    """
    model = cfg["models"][robot["model"]]
    desc = model.get("description")
    if not desc:
        return None
    ns = robot["namespace"]
    root = ET.parse(os.path.join(cfg["project_dir"], desc["urdf"])).getroot()
    base = model["base_link"]
    keep = _kept_links(root, sim_bodies)

    def frame(name: str) -> str:
        return f"{ns}/base_link" if name == base else f"{ns}/{name}"

    for link in list(root.findall("link")):
        if link.get("name") not in keep:
            root.remove(link)
            continue
        link.set("name", frame(link.get("name")))
    for joint in list(root.findall("joint")):
        parent, child = joint.find("parent").get("link"), joint.find("child").get("link")
        if parent not in keep or child not in keep:
            root.remove(joint)
            continue
        joint.find("parent").set("link", frame(parent))
        joint.find("child").set("link", frame(child))
        joint.set("name", f"{ns}/{joint.get('name')}")
    for mesh in root.iter("mesh"):
        mesh.set("filename", f"package://{desc['mesh_package']}/{desc['mesh_dir']}/{os.path.basename(mesh.get('filename'))}")
    for tag in ("gazebo", "transmission", "ros2_control"):
        for el in root.findall(tag):
            root.remove(el)
    extra = _payload_link(cfg, robot)
    if extra:
        name, mount, shapes = extra
        link = ET.SubElement(root, "link", name=f"{ns}/{name}")
        for sh in shapes:
            visual = ET.SubElement(link, "visual", name=sh["name"])
            ET.SubElement(visual, "origin", xyz=" ".join(str(v) for v in sh["position"]), rpy="0 0 0")
            geometry = ET.SubElement(visual, "geometry")
            if sh["shape"] == "box":
                ET.SubElement(geometry, "box", size=" ".join(str(v) for v in sh["size"]))
            else:
                ET.SubElement(geometry, "cylinder", radius=str(sh["radius"]), length=str(sh["height"]))
            material = ET.SubElement(visual, "material", name=f"{name}_{sh['name']}")
            ET.SubElement(material, "color", rgba=" ".join(f"{c / 255:.3f}" for c in sh["color"]) + " 1")
        joint = ET.SubElement(root, "joint", name=f"{ns}/{name}_mount", type="fixed")
        ET.SubElement(joint, "parent", link=f"{ns}/base_link")
        ET.SubElement(joint, "child", link=f"{ns}/{name}")
        ET.SubElement(joint, "origin", xyz=" ".join(str(v) for v in mount), rpy="0 0 0")
    root.set("name", f"{ns}_{robot['model']}")
    return ET.tostring(root, encoding="unicode")


def frames(cfg: dict[str, Any], robot: dict[str, Any], sim_bodies: set[str]) -> list[tuple[str, str]]:
    """(TF frame, prim path) of every link the description draws, except base_link itself."""
    model = cfg["models"][robot["model"]]
    desc = model.get("description")
    if not desc:
        return []
    ns, prim = robot["namespace"], robot["prim_path"]
    root = ET.parse(os.path.join(cfg["project_dir"], desc["urdf"])).getroot()
    out = [(f"{ns}/{n}", f"{prim}/{n}") for n in sorted(_kept_links(root, sim_bodies)) if n != model["base_link"]]
    extra = _payload_link(cfg, robot)
    if extra:
        out.append((f"{ns}/{extra[0]}", f"{prim}/{extra[0]}"))
    return out
