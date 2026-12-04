# SPDX-License-Identifier: Apache-2.0
"""Loads config/store.yaml and config/catalog.yaml into plain dicts.

No Isaac Sim imports: the offline checker and the in-Kit builder read the same
config through this module. Every key in store.yaml must exist in DEFAULTS, so
a misspelt key raises instead of being silently ignored. Lists replace the
default list whole.
"""

from __future__ import annotations

import copy
import os
from typing import Any

import yaml

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CONFIG = os.path.join(PROJECT_DIR, "config", "store.yaml")

DEFAULTS: dict[str, Any] = {
    "scene_id": "supermarket",
    "seed": 0,
    "store": {
        "name": "MARKET", "length": 26.0, "width": 18.0, "wall_height": 4.0,
        "wall_thickness": 0.2, "entrance_width": 3.2, "entrance_height": 2.6,
        "entrance_y": 0.0, "ceiling": True, "floor_tile": 0.6,
    },
    "aisles": {
        "count": 4, "width": 2.0, "min_width": 1.5, "first_bay_x": 7.0, "bays": 8,
        "bay_width": 1.25, "center_y": 0.0, "categories": [],
    },
    "gondola": {
        "height": 1.85, "shelf_depth": 0.45, "back_panel": 0.04, "board_thickness": 0.025,
        "levels": [0.12, 0.47, 0.82, 1.17, 1.52], "top_clearance": 0.33, "upright": 0.03,
        "end_panel": 0.025, "nav_barrier_height": 0.44,
    },
    "endcaps": [],
    "stocking": {
        "depth_units": 3, "facing_block": [2, 4], "endcap_facing_block": [3, 6], "gap": 0.008,
        "front_setback": 0.015, "height_margin": 0.012, "out_of_stock_rate": 0.03,
        "low_stock_rate": 0.05, "forced_empty": [], "jitter_xy": 0.003, "jitter_yaw_deg": 2.0,
    },
    "products": {"catalog": "catalog.yaml", "use_ycb": False, "physics": "none"},
    "checkout": {
        "lanes": 0, "x": 2.6, "first_lane_y": -7.0, "lane_pitch": 1.7, "counter": [2.0, 0.6, 0.9],
    },
    "lighting": {
        "fixture_z": 3.7, "strip_width": 0.25, "strip_intensity": 9000.0,
        "color_temperature": 4800.0, "dome_intensity": 120.0,
    },
    "cctv": {"housing": True, "width": 1280, "height": 720, "cameras": []},
    "physics": {"hz": 200.0},
    "ros": {"publish_hz": 5.0, "robot_state_hz": 50.0, "render_hz": 10.0, "ground_truth_tf": True,
            "odom_tf": True, "odom_origin": "store", "domain_id": 78, "topic_prefix": "/store/cctv"},
    "spawn_points": [],
    "robot_models": "robot_models.yaml",
    "payloads": "payloads.yaml",
    "robots": [],
    "render": {
        "overhead": {"position": [13.0, 0.0, 42.0], "look_at": [13.0, 0.0, 0.0],
                     "hfov_deg": 40.0, "width": 1600, "height": 1200},
        "extra_views": [],
        "closeup_offset": [],
        "warmup_frames": 90,
    },
    "output": {"usd": "usd/supermarket.usd", "out_dir": "out", "map_resolution": 0.05},
}

PHYSICS_MODES = ("none", "collider", "rigid")


class ConfigError(ValueError):
    """The config file is malformed or describes an impossible store."""


def _merge(defaults: Any, given: Any, where: str) -> Any:
    if isinstance(defaults, dict) and defaults and isinstance(given, dict):
        out = copy.deepcopy(defaults)
        for key, value in given.items():
            if key not in defaults:
                raise ConfigError(f"unknown config key {where}{key}")
            out[key] = _merge(defaults[key], value, f"{where}{key}.")
        return out
    return copy.deepcopy(given)


def load(path: str | None = None, seed: int | None = None) -> dict[str, Any]:
    """Store config merged over DEFAULTS, with the catalog attached as cfg["catalog"].

    ``seed`` overrides the file's seed. The returned dict also carries
    ``config_path`` and ``project_dir`` so outputs can be placed relative to them.
    """
    path = os.path.abspath(path or DEFAULT_CONFIG)
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    cfg = _merge(DEFAULTS, raw, "")
    if seed is not None:
        cfg["seed"] = int(seed)
    if cfg["products"]["physics"] not in PHYSICS_MODES:
        raise ConfigError(f"products.physics must be one of {PHYSICS_MODES}")
    if len(cfg["aisles"]["categories"]) != cfg["aisles"]["count"]:
        raise ConfigError("aisles.categories needs exactly one entry per aisle")

    catalog_path = os.path.join(os.path.dirname(path), cfg["products"]["catalog"])
    with open(catalog_path, encoding="utf-8") as f:
        catalog = yaml.safe_load(f)
    skus = [s for s in catalog["skus"] if cfg["products"]["use_ycb"] or s["source"] != "ycb"]
    seen = set()
    for s in skus:
        if s["sku"] in seen:
            raise ConfigError(f"duplicate SKU {s['sku']}")
        seen.add(s["sku"])
        if s["category"] not in catalog["categories"]:
            raise ConfigError(f"{s['sku']}: unknown category {s['category']}")
    for cat in cfg["aisles"]["categories"] + [e["category"] for e in cfg["endcaps"]]:
        if cat not in catalog["categories"]:
            raise ConfigError(f"category {cat} is not in {catalog_path}")
        if not any(s["category"] == cat for s in skus):
            raise ConfigError(f"category {cat} has no SKUs (products.use_ycb is {cfg['products']['use_ycb']})")

    cfg["catalog"] = {"categories": catalog["categories"], "skus": skus}
    cfg["models"] = _robot_models(cfg, os.path.dirname(path))
    cfg["payload_table"] = _payloads(cfg, os.path.dirname(path))
    cfg["config_path"] = path
    cfg["project_dir"] = PROJECT_DIR
    return cfg


def _robot_models(cfg: dict[str, Any], config_dir: str) -> dict[str, Any]:
    """The robot model table, checked against the robots and spawn points that use it."""
    with open(os.path.join(config_dir, cfg["robot_models"]), encoding="utf-8") as f:
        models = yaml.safe_load(f)["models"]
    spawns = {s["id"] for s in cfg["spawn_points"]}
    seen = set()
    for r in cfg["robots"]:
        if r["model"] not in models:
            raise ConfigError(f"robot {r['id']}: unknown model {r['model']}")
        if r["spawn_point"] not in spawns:
            raise ConfigError(f"robot {r['id']}: unknown spawn point {r['spawn_point']}")
        if r["namespace"] in seen or not r["namespace"].replace("_", "").isalnum():
            raise ConfigError(f"robot {r['id']}: namespace {r['namespace']} is repeated or not a valid name")
        seen.add(r["namespace"])
    used = [r["spawn_point"] for r in cfg["robots"]]
    if len(used) != len(set(used)):
        raise ConfigError("two robots share a spawn point")
    return models


def _payloads(cfg: dict[str, Any], config_dir: str) -> dict[str, Any]:
    """The payload table, checked against the robots that carry payloads and the render rate."""
    with open(os.path.join(config_dir, cfg["payloads"]), encoding="utf-8") as f:
        payloads = yaml.safe_load(f)["payloads"]
    render_hz = float(cfg["ros"]["render_hz"])
    for r in cfg["robots"]:
        name = r.get("payload")
        if name is None:
            continue
        if name not in payloads:
            raise ConfigError(f"robot {r['id']}: unknown payload {name}")
        if not cfg["models"][r["model"]].get("payload_mount"):
            raise ConfigError(f"robot {r['id']}: model {r['model']} takes no payload")
    rates = [cfg["ros"]["publish_hz"]] + [s["hz"] for p in payloads.values() for s in p.get("sensors", [])]
    for hz in rates:
        ratio = render_hz / float(hz)
        if abs(ratio - round(ratio)) > 1e-6 or ratio < 1:
            raise ConfigError(f"sensor rate {hz} Hz does not divide ros.render_hz {render_hz}")
    return payloads


def project_path(cfg: dict[str, Any], relative: str) -> str:
    """A path from the config, resolved against the project directory."""
    return relative if os.path.isabs(relative) else os.path.join(cfg["project_dir"], relative)
