"""Interface every data source implements.

A source feeds the Hub (camera frames, robot state, events, clock) and accepts
robot commands. Command dicts share one shape across sources:

    {"type": "go_to", "x": float, "y": float, "yaw": float | None}
    {"type": "patrol", "waypoints": [[x, y], ...] | None}   None = route through every aisle
    {"type": "stop"}
    {"type": "dock"}                                         return to the robot's spawn point

Coordinates are in the manifest's map frame, metres and radians.
"""

from __future__ import annotations

from typing import Any

from ..config import Config
from ..hub import Hub
from ..robots import model_info, payload_info
from ..scene import Scene

COMMAND_TYPES = ("go_to", "patrol", "stop", "dock")


class Source:
    name = "base"

    def __init__(self, cfg: Config, scene: Scene, hub: Hub):
        self.cfg, self.scene, self.hub = cfg, scene, hub

    async def start(self) -> None:
        raise NotImplementedError

    async def stop(self) -> None:
        pass

    async def command(self, robot_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        """Run a robot command. Returns {"accepted": bool, "message": str}."""
        raise NotImplementedError

    def robot_meta(self) -> None:
        """Seed the Hub with the static fields of every configured robot."""
        for r in self.cfg.robots:
            info, pl = model_info(r.model), payload_info(r.payload)
            self.hub.set_robot(r.id, name=r.name, model=r.model, model_label=info.label if info else r.model,
                               kind=r.kind, role=r.role, payload=pl.id, payload_label=pl.label,
                               sensors=r.sensors, namespace=r.namespace, software_version=r.software_version,
                               color=r.color, status="offline", battery=None, mission="—", pose=None,
                               path=[], goal=None, joints={**(info.stand if info else {}), **pl.stand})
