"""Simulated robots and stock changes, independent of asyncio and ROS.

MockWorld is stepped with a time delta and returns the events that happened.
Both the in-process mock source and the ROS 2 mock publisher drive it.

Robots follow planner paths with a simple unicycle model: turn toward the
next waypoint, then drive. Battery drains while moving; below the low-battery
threshold a robot drops its mission and docks at its spawn point to charge.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from ..config import RobotConfig
from ..scene import Scene
from ..robots import model_info, payload_info
from .planner import GridPlanner, patrol_route

LOW_BATTERY = 15.0  # percent; below this a robot goes to charge
CHARGED = 95.0  # percent; charging stops here


@dataclass
class MockRobot:
    cfg: RobotConfig
    x: float
    y: float
    yaw: float
    home: tuple[float, float, float]
    speed: float  # m/s
    battery: float = 100.0
    status: str = "idle"  # idle | navigating | patrolling | docking | charging
    mission: str = "Idle"
    path: list[tuple[float, float]] = field(default_factory=list)
    goal: tuple[float, float] | None = None
    patrol: list[tuple[float, float]] = field(default_factory=list)
    patrol_i: int = 0
    odometer: float = 0.0  # metres driven since start
    gait_phase: float = 0.0  # radians, advanced while the robot moves
    gait_amount: float = 0.0  # 0 standing still .. 1 at cruise speed, eased to avoid snapping
    clock: float = 0.0  # seconds since the world started; drives idle motion

    def joints(self) -> dict[str, float]:
        """Joint angles of the body (gait) and of an articulated payload; {} when neither moves."""
        info, pl = model_info(self.cfg.model), payload_info(self.cfg.payload)
        out: dict[str, float] = {}
        if info is not None and info.gait is not None:
            out.update(info.gait(self.gait_phase, self.gait_amount, self.clock))
        if pl.motion is not None:
            out.update(pl.motion(self.clock, self.gait_amount > 0.05))
        return {k: round(v, 4) for k, v in out.items()}

    def state(self) -> dict[str, Any]:
        return {"status": self.status, "battery": round(self.battery, 1), "mission": self.mission,
                "pose": {"x": round(self.x, 3), "y": round(self.y, 3), "yaw": round(self.yaw, 3)},
                "path": [[round(px, 2), round(py, 2)] for px, py in self.path],
                "goal": list(self.goal) if self.goal else None,
                "odometer": round(self.odometer, 1), "joints": self.joints()}


class MockWorld:
    def __init__(self, scene: Scene, robots: list[RobotConfig], options: dict[str, Any]):
        self.scene = scene
        self.opts = options
        self.planner = GridPlanner(scene.manifest)
        self.route = patrol_route(scene.manifest)
        self.rng = random.Random(options.get("seed", 11))
        self.robots: dict[str, MockRobot] = {}
        taken: list[tuple[float, float]] = []
        for rc in robots:
            x, y, yaw = scene.start_pose(rc)
            # Robots that share a spawn point are lined up 1 m apart behind it.
            k = sum(1 for p in taken if math.dist(p, (x, y)) < 0.01)
            taken.append((x, y))
            if k:
                x, y = self.planner.nearest_free(x - k * math.cos(yaw), y - k * math.sin(yaw))
            info = model_info(rc.model)
            speed = info.speed if info else 0.7
            self.robots[rc.id] = MockRobot(rc, x, y, yaw, (x, y, yaw), speed,
                                           battery=float(options.get("start_battery", {}).get(rc.id, 88.0)))
        self._stock_timer = float(options.get("stock_event_period", 25.0))
        self._motion_timer = float(options.get("motion_event_period", 45.0))
        self.t = 0.0

    # ---- commands ----------------------------------------------------------
    def command(self, robot_id: str, cmd: dict[str, Any]) -> tuple[bool, str]:
        r = self.robots.get(robot_id)
        if r is None:
            return False, f"unknown robot {robot_id}"
        kind = cmd.get("type")
        if r.status == "charging" and kind != "stop":
            return False, f"{r.cfg.name} is charging ({r.battery:.0f}%)"
        if kind == "go_to":
            return self._go(r, (float(cmd["x"]), float(cmd["y"])), "navigating",
                            f"Go to ({float(cmd['x']):.1f}, {float(cmd['y']):.1f})")
        if kind == "patrol":
            pts = cmd.get("waypoints") or self.route
            r.patrol = [tuple(p[:2]) for p in pts]
            if not r.patrol:
                return False, "no patrol route (the manifest has no aisles)"
            r.patrol_i = min(range(len(r.patrol)), key=lambda i: math.dist(r.patrol[i], (r.x, r.y)))
            return self._go(r, r.patrol[r.patrol_i], "patrolling", "Patrol · all aisles")
        if kind == "dock":
            return self._go(r, r.home[:2], "docking", "Return to dock")
        if kind == "stop":
            r.path, r.goal, r.patrol = [], None, []
            r.status, r.mission = "idle", "Idle"
            return True, "stopped"
        return False, f"unknown command type {kind!r}"

    def _go(self, r: MockRobot, goal: tuple[float, float], status: str, mission: str) -> tuple[bool, str]:
        path = self.planner.plan((r.x, r.y), goal)
        if not path:
            return False, f"no path to ({goal[0]:.1f}, {goal[1]:.1f})"
        if status != "patrolling":
            r.patrol = []
        r.path, r.goal, r.status, r.mission = path[1:], path[-1], status, mission
        return True, mission

    # ---- simulation -------------------------------------------------------
    def step(self, dt: float) -> list[dict[str, Any]]:
        """Advance dt seconds. Returns events as {level, message, ...} dicts."""
        self.t += dt
        events: list[dict[str, Any]] = []
        for r in self.robots.values():
            events.extend(self._step_robot(r, dt))
        if self.opts.get("stock_events", True):
            self._stock_timer -= dt
            if self._stock_timer <= 0:
                self._stock_timer = float(self.opts.get("stock_event_period", 25.0)) * self.rng.uniform(0.6, 1.4)
                ev = self._stock_change()
                if ev:
                    events.append(ev)
        if self.opts.get("motion_events", True) and self.scene.cameras:
            self._motion_timer -= dt
            if self._motion_timer <= 0:
                self._motion_timer = float(self.opts.get("motion_event_period", 45.0)) * self.rng.uniform(0.6, 1.4)
                cam = self.rng.choice(self.scene.cameras)
                events.append({"level": "warning", "source": "cctv", "camera_id": cam["id"],
                               "message": f"Motion detected · {cam.get('name', cam['id'])}"})
        return events

    def _step_robot(self, r: MockRobot, dt: float) -> list[dict[str, Any]]:
        x0, y0 = r.x, r.y
        events = self._move_robot(r, dt)
        moved = math.hypot(r.x - x0, r.y - y0) / dt if dt > 0 else 0.0
        info = model_info(r.cfg.model)
        target = min(1.0, moved / r.speed) if r.path or moved > 0.01 else 0.0
        # Turning in place still steps the legs, at a reduced amount.
        if r.path and target < 0.3:
            target = 0.3
        r.gait_amount += (target - r.gait_amount) * min(1.0, dt * 4.0)
        r.gait_phase = (r.gait_phase + 2 * math.pi * (info.step_hz if info else 1.0) * max(r.gait_amount, 0.0) * dt) % (2 * math.pi)
        r.clock = self.t
        return events

    def _move_robot(self, r: MockRobot, dt: float) -> list[dict[str, Any]]:
        events = []
        if r.status == "charging":
            r.battery = min(100.0, r.battery + 1.5 * dt)
            if r.battery >= CHARGED:
                r.status, r.mission = "idle", "Idle"
                events.append({"level": "info", "source": r.cfg.id, "robot_id": r.cfg.id,
                               "message": f"{r.cfg.name} charged to {r.battery:.0f}%"})
            return events
        moving = bool(r.path)
        r.battery = max(0.0, r.battery - (0.03 if moving else 0.004) * dt)
        if r.battery < LOW_BATTERY and r.status not in ("docking", "charging"):
            ok, _ = self._go(r, r.home[:2], "docking", "Low battery · docking")
            events.append({"level": "warning", "source": r.cfg.id, "robot_id": r.cfg.id,
                           "message": f"{r.cfg.name} battery {r.battery:.0f}% · returning to dock"})
            if not ok:
                r.status = "charging"
        if not r.path:
            return events
        tx, ty = r.path[0]
        dist = math.hypot(tx - r.x, ty - r.y)
        heading = math.atan2(ty - r.y, tx - r.x)
        err = (heading - r.yaw + math.pi) % (2 * math.pi) - math.pi
        r.yaw += max(-2.5 * dt, min(2.5 * dt, err))
        r.yaw = (r.yaw + math.pi) % (2 * math.pi) - math.pi
        if abs(err) < 0.6:
            step = min(dist, r.speed * dt * (1 - abs(err) / 0.6 * 0.7))
            r.x += step * math.cos(r.yaw)
            r.y += step * math.sin(r.yaw)
            r.odometer += step
        if dist < 0.08:
            r.path.pop(0)
            if not r.path:
                events.extend(self._arrived(r))
        return events

    def _arrived(self, r: MockRobot) -> list[dict[str, Any]]:
        if r.status == "patrolling" and r.patrol:
            r.patrol_i = (r.patrol_i + 1) % len(r.patrol)
            self._go(r, r.patrol[r.patrol_i], "patrolling", r.mission)
            return []
        if r.status == "docking":
            r.status, r.mission, r.goal = "charging", "Charging", None
            r.x, r.y = r.home[0], r.home[1]
            return [{"level": "info", "source": r.cfg.id, "robot_id": r.cfg.id,
                     "message": f"{r.cfg.name} docked · charging"}]
        r.status, r.mission, r.goal = "idle", "Idle", None
        return [{"level": "info", "source": r.cfg.id, "robot_id": r.cfg.id,
                 "message": f"{r.cfg.name} reached goal ({r.x:.1f}, {r.y:.1f})"}]

    def _stock_change(self) -> dict[str, Any] | None:
        """Empty a random stocked slot, or now and then refill an empty one."""
        inv = self.scene.inventory
        if not inv:
            return None
        restock = self.rng.random() < 0.3
        pool = [i for i in inv if i["empty"] == restock]
        if not pool:
            return None
        it = self.rng.choice(pool)
        self.scene.set_slot_empty(it["shelf_id"], it["level"], it["slot"], not restock)
        where = f"{it['shelf_id']} L{it['level']}·S{it['slot']}"
        if restock:
            return {"level": "info", "source": "inventory", "item": it, "shelf_id": it["shelf_id"],
                    "message": f"Restocked {it['name']} · {where}"}
        return {"level": "critical" if self._shelf_fill(it["shelf_id"]) < 0.6 else "warning",
                "source": "inventory", "item": it, "shelf_id": it["shelf_id"],
                "message": f"Out of stock: {it['name']} · {where}"}

    def _shelf_fill(self, shelf_id: str) -> float:
        return self.scene.summary()["shelves"].get(shelf_id, {}).get("fill", 1.0)
