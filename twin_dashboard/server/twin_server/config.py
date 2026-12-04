"""Server configuration, read from one YAML file.

The file is chosen with the TWIN_CONFIG environment variable or the --config
command-line flag. Relative paths inside it (scene.dir, web.dist) resolve
against the directory of the YAML file, so a config works from any cwd.
A few keys can be overridden by environment variables (see apply_env).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class RobotConfig:
    id: str
    name: str = ""
    model: str = "unitree_go2"  # a key of robots.MODELS; picks the 3D model, joint names and mock gait
    kind: str = ""  # quadruped | humanoid | mobile_manipulator | mobile; empty = the model's kind
    namespace: str = ""
    spawn: str | None = None  # spawn_points[].id from the manifest
    software_version: str = "0.0.0"
    color: str = "#38bdf8"
    # Start pose [x, y, yaw] in the map frame. Takes precedence over spawn when set.
    pose: list[float] | None = None
    payload: str = "none"  # scout_360 | d1_arm | tote | none; what is mounted on the robot's back
    role: str = ""  # empty = the payload's role, or "humanoid" for a humanoid
    sensors: list[dict[str, Any]] = field(default_factory=list)  # the manifest's sensors[], passed to the UI
    # Per-robot topic names; empty = the ros2.pose_topic / ros2.joint_states_topic templates.
    odom_topic: str = ""
    joint_states_topic: str = ""

    def __post_init__(self) -> None:
        from .robots import canonical_payload, model_info, payload_info

        self.payload = canonical_payload(self.payload)
        info = model_info(self.model)
        self.kind = self.kind or (info.kind if info else "mobile")
        self.role = self.role or payload_info(self.payload).role or ("humanoid" if self.kind == "humanoid" else "")
        self.name = self.name or self.id
        self.namespace = self.namespace or self.id


@dataclass
class Config:
    host: str = "0.0.0.0"
    port: int = 8090
    scene_dir: Path = ROOT / "fixtures" / "sample_supermarket"
    source: str = "mock"  # mock | bridge (foxglove_bridge WebSocket) | ros2 (DDS)
    web_dist: Path = ROOT / "web" / "dist"
    # Camera stream: frames are re-encoded to at most this width and JPEG quality.
    camera_max_width: int = 960
    camera_jpeg_quality: int = 72
    camera_max_fps: float = 15.0
    mock: dict[str, Any] = field(default_factory=dict)
    ros2: dict[str, Any] = field(default_factory=dict)
    bridge: dict[str, Any] = field(default_factory=dict)
    robots: list[RobotConfig] = field(default_factory=list)
    path: Path | None = None


def load_config(path: str | os.PathLike | None) -> Config:
    """Read the YAML file at path, or return defaults when path is None."""
    cfg = Config()
    if path is None:
        return apply_env(cfg)
    p = Path(path).resolve()
    data = yaml.safe_load(p.read_text()) or {}
    base = p.parent
    cfg.path = p
    srv = data.get("server", {})
    cfg.host = srv.get("host", cfg.host)
    cfg.port = int(srv.get("port", cfg.port))
    if "dir" in data.get("scene", {}):
        cfg.scene_dir = (base / data["scene"]["dir"]).resolve()
    if "dist" in data.get("web", {}):
        cfg.web_dist = (base / data["web"]["dist"]).resolve()
    cfg.source = data.get("source", cfg.source)
    cams = data.get("cameras", {})
    cfg.camera_max_width = int(cams.get("max_width", cfg.camera_max_width))
    cfg.camera_jpeg_quality = int(cams.get("jpeg_quality", cfg.camera_jpeg_quality))
    cfg.camera_max_fps = float(cams.get("max_fps", cfg.camera_max_fps))
    cfg.mock = data.get("mock", {}) or {}
    cfg.ros2 = data.get("ros2", {}) or {}
    cfg.bridge = data.get("bridge", {}) or {}
    cfg.robots = [RobotConfig(**r) for r in data.get("robots", [])]
    return apply_env(cfg)


def apply_manifest_robots(cfg: Config, manifest: dict[str, Any]) -> None:
    """Merge the manifest's optional robots[] into cfg.robots, matched by id.

    Manifest entries set what the scene defines: model, kind, payload, sensors,
    namespace, spawn point, start pose and topic names.
    Display fields the manifest leaves out (name, colour, software version) keep
    their config values. Robots only in the manifest are added; robots only in the
    config are kept.
    """
    by_id = {r.id: r for r in cfg.robots}
    palette = ["#f59e0b", "#a78bfa", "#22d3ee", "#34d399", "#f472b6"]
    for entry in manifest.get("robots") or []:
        rid = entry.get("id")
        if not rid:
            continue
        pose = None
        if "position" in entry:
            pose = [entry["position"][0], entry["position"][1], entry.get("yaw", 0.0)]
        elif "pose" in entry and "position" in entry["pose"]:
            pose = [entry["pose"]["position"][0], entry["pose"]["position"][1], entry["pose"].get("yaw", 0.0)]
        keys = ("name", "model", "kind", "namespace", "spawn", "software_version", "color", "odom_topic",
                "joint_states_topic", "payload", "role", "sensors")
        fields = {k: entry[k] for k in keys if k in entry}
        if "spawn_point" in entry:  # the scene contract's name for spawn
            fields["spawn"] = entry["spawn_point"]
        if pose:
            fields["pose"] = pose
        if rid in by_id:
            old = by_id[rid]
            merged = {**old.__dict__, **fields}
            if "model" in fields and "kind" not in entry:
                merged["kind"] = ""  # re-derive the kind from the new model
            if "payload" in fields and "role" not in entry:
                merged["role"] = ""  # re-derive the role from the new payload
            by_id[rid] = RobotConfig(**merged)
        else:
            by_id[rid] = RobotConfig(id=rid, color=palette[len(by_id) % len(palette)], **fields)
    cfg.robots = list(by_id.values())


def apply_env(cfg: Config) -> Config:
    """Let TWIN_SOURCE, TWIN_SCENE_DIR and TWIN_PORT override the YAML values.

    TWIN_BRIDGE_URL, the bridge source's WebSocket URL, is read by that source.
    """
    if os.environ.get("TWIN_SOURCE"):
        cfg.source = os.environ["TWIN_SOURCE"]
    if os.environ.get("TWIN_SCENE_DIR"):
        cfg.scene_dir = Path(os.environ["TWIN_SCENE_DIR"]).resolve()
    if os.environ.get("TWIN_PORT"):
        cfg.port = int(os.environ["TWIN_PORT"])
    return cfg
