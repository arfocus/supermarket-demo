# SPDX-License-Identifier: Apache-2.0
"""Go2 walking: an RL velocity policy driving the leg joints. Runs inside Isaac Sim.

The policy (policy/go2_flat_terrain, see SOURCE.txt there) maps a body-frame
(vx, vy, wz) command to 12 leg joint position targets. Everything it was
trained with is read from its env.yaml: physics step and decimation (200 Hz
physics, policy at 50 Hz), action scale (0.3), default joint positions, and
the leg PD gains (kp 25, kd 0.5, effort 23.5 N m). Its joints are ordered
breadth-first, all hips, then all thighs, then all calves; they are matched
to the articulation by name, so payload joints in the same articulation
(the D1-T arm) are left alone.

While a command is active the legs run on the policy's gains. A command that
stays at zero for STAND_AFTER_S puts the legs back on the robot's stiff
standing drives at the default pose, so an idle robot does not creep.
Commands below the gait's deadband are raised to its floor (min_linear,
min_turn), because the policy ignores them.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any

import numpy as np
import yaml

# Seconds of zero command before the legs go back to the stiff standing drives.
STAND_AFTER_S = 0.25
# Leg joints in the policy's order: all hips, all thighs, all calves.
POLICY_JOINTS = [f"{leg}_{part}_joint" for part in ("hip", "thigh", "calf") for leg in ("FL", "FR", "RL", "RR")]


class _EnvLoader(yaml.SafeLoader):
    """SafeLoader that reads Isaac Lab's python-tagged values as plain lists or None."""


def _python_tag(loader, suffix, node):
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    return None


_EnvLoader.add_multi_constructor("tag:yaml.org,2002:python/", _python_tag)


def load_env(path: str) -> dict[str, Any]:
    """The values the runner needs from a policy's env.yaml."""
    with open(path, encoding="utf-8") as f:
        env = yaml.load(f, Loader=_EnvLoader)
    robot = env["scene"]["robot"]
    legs = robot["actuators"]["base_legs"]
    defaults = {}
    for name in POLICY_JOINTS:
        for pattern, value in robot["init_state"]["joint_pos"].items():
            if re.fullmatch(pattern.replace("[L,R]", "[LR]"), name):
                defaults[name] = float(value)
                break
        else:
            defaults[name] = 0.0
    return {
        "physics_dt": float(env["sim"]["dt"]),
        "decimation": int(env["decimation"]),
        "action_scale": float(env["actions"]["joint_pos"]["scale"]),
        "kp": float(legs["stiffness"]), "kd": float(legs["damping"]), "effort": float(legs["effort_limit"]),
        "default_pos": np.array([defaults[n] for n in POLICY_JOINTS]),
    }


def _rot_t(q_wxyz) -> np.ndarray:
    """Transpose of the rotation matrix of a w, x, y, z quaternion (world to body)."""
    w, x, y, z = q_wxyz
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    return r.T


class Go2Walker:
    """One Go2's policy runner. step() is called on every physics step."""

    def __init__(self, robot: dict[str, Any], model: dict[str, Any], art, project_dir: str) -> None:
        import torch

        loco = model["locomotion"]
        self.robot = robot
        self.art = art
        self.cfg = loco
        self.env = load_env(os.path.join(project_dir, loco["env"]))
        self.policy = torch.jit.load(os.path.join(project_dir, loco["policy"]), map_location="cpu").eval()
        self.torch = torch
        names = list(art.dof_names)
        missing = [n for n in POLICY_JOINTS if n not in names]
        if missing:
            raise ValueError(f"{robot['namespace']}: articulation lacks {missing}")
        self.leg_idx = np.array([names.index(n) for n in POLICY_JOINTS])
        view = art._articulation_view
        kps, kds = view.get_gains(joint_indices=self.leg_idx)
        self.stand_kps = np.asarray(kps).reshape(-1)
        self.stand_kds = np.asarray(kds).reshape(-1)
        self.walk_kps = np.full(12, self.env["kp"])
        self.walk_kds = np.full(12, self.env["kd"])
        self.command = np.zeros(3)
        self.command_time = -1e9
        self.action = np.zeros(12)
        self.counter = 0
        self.zero_time = 0.0
        self.walking = False

    def set_command(self, vx: float, vy: float, wz: float, now: float) -> None:
        """Body-frame velocity command, m/s and rad/s; held until cmd_timeout passes without another."""
        self.command = np.array([vx, vy, wz], dtype=float)
        self.command_time = now

    def _effective_command(self, now: float) -> np.ndarray:
        c = self.cfg
        if now - self.command_time > c["cmd_timeout"]:
            return np.zeros(3)
        vx, vy, wz = (float(v) for v in self.command)
        vx = float(np.clip(vx, -c["max_linear"], c["max_linear"]))
        vy = float(np.clip(vy, -c["max_linear"], c["max_linear"]))
        wz = float(np.clip(wz, -c["max_turn"], c["max_turn"]))
        moving = math.hypot(vx, vy)
        if 1e-3 < moving < c["min_linear"]:
            vx, vy = vx * c["min_linear"] / moving, vy * c["min_linear"] / moving
        if moving <= 1e-3 and 1e-3 < abs(wz) < c["min_turn"]:
            wz = math.copysign(c["min_turn"], wz)
        return np.array([vx, vy, wz])

    def _set_gains(self, walking: bool) -> None:
        view = self.art._articulation_view
        if walking:
            view.set_gains(kps=self.walk_kps[None], kds=self.walk_kds[None], joint_indices=self.leg_idx)
            view.set_max_efforts(np.full((1, 12), self.env["effort"]), joint_indices=self.leg_idx)
            self.action = np.zeros(12)
            self.counter = 0
        else:
            view.set_gains(kps=self.stand_kps[None], kds=self.stand_kds[None], joint_indices=self.leg_idx)
        self.walking = walking

    def _observation(self, command: np.ndarray) -> np.ndarray:
        _, q = self.art.get_world_pose()
        rt = _rot_t(q)
        q_all = self.art.get_joint_positions()
        dq_all = self.art.get_joint_velocities()
        obs = np.zeros(48, dtype=np.float32)
        obs[0:3] = rt @ np.asarray(self.art.get_linear_velocity())
        obs[3:6] = rt @ np.asarray(self.art.get_angular_velocity())
        obs[6:9] = rt @ np.array([0.0, 0.0, -1.0])
        obs[9:12] = command
        obs[12:24] = q_all[self.leg_idx] - self.env["default_pos"]
        obs[24:36] = dq_all[self.leg_idx]
        obs[36:48] = self.action
        return obs

    def step(self, now: float, dt: float) -> None:
        from isaacsim.core.utils.types import ArticulationAction

        command = self._effective_command(now)
        if np.linalg.norm(command) < 1e-3:
            self.zero_time += dt
            if self.walking and self.zero_time >= STAND_AFTER_S:
                self._set_gains(False)
                self.standing_sent = False
            if not self.walking:
                # The drives hold a target once set, so the stand pose is sent once.
                if not getattr(self, "standing_sent", False):
                    self.art.apply_action(ArticulationAction(joint_positions=self.env["default_pos"],
                                                             joint_velocities=np.zeros(12), joint_indices=self.leg_idx))
                    self.standing_sent = True
                return
        else:
            self.zero_time = 0.0
            if not self.walking:
                self._set_gains(True)
        # A new target only on policy steps (every decimation-th physics step);
        # the drives hold it in between, as in training.
        if self.counter % self.env["decimation"] == 0:
            with self.torch.no_grad():
                out = self.policy(self.torch.from_numpy(self._observation(command))[None])
            self.action = out[0].numpy().astype(float)
            target = self.env["default_pos"] + self.env["action_scale"] * self.action
            self.art.apply_action(ArticulationAction(joint_positions=target, joint_indices=self.leg_idx))
        self.counter += 1


def _yaw(q_wxyz) -> float:
    w, x, y, z = q_wxyz
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def _tilt_deg(q_wxyz) -> float:
    w, x, y, z = q_wxyz
    return math.degrees(math.acos(max(-1.0, min(1.0, 1 - 2 * (x * x + y * y)))))


def walk_test(walkers: dict[str, Go2Walker], world, clock: dict[str, float], distance: float = 5.0,
              speed: float = 0.5, yaw_rate: float = 0.6, yaw_seconds: float = 8.0) -> dict[str, Any]:
    """Each walker goes `distance` straight ahead at `speed`, then turns in place at `yaw_rate`.

    Speeds are measured from the simulation's ground truth: linear over the part
    of the walk between 1 m and distance - 0.5 m (past the start-up transient),
    yaw over all but the first second of the turn. Every walker runs at once.
    Returns, per namespace, the achieved/commanded ratios and how upright it stayed.
    """
    dt = world.get_physics_dt()
    names = list(walkers)
    start = {}
    for ns in names:
        p, q = walkers[ns].art.get_world_pose()
        start[ns] = (np.asarray(p, dtype=float), _yaw(q))
    worst = {ns: {"max_tilt_deg": 0.0, "min_base_z": 9.9} for ns in names}
    marks = {ns: {} for ns in names}

    def watch(ns):
        p, q = walkers[ns].art.get_world_pose()
        worst[ns]["max_tilt_deg"] = max(worst[ns]["max_tilt_deg"], _tilt_deg(q))
        worst[ns]["min_base_z"] = min(worst[ns]["min_base_z"], float(p[2]))
        heading = np.array([math.cos(start[ns][1]), math.sin(start[ns][1])])
        return float(np.dot(np.asarray(p[:2]) - start[ns][0][:2], heading)), np.asarray(p, dtype=float), _yaw(q)

    # Straight walk.
    active = set(names)
    t0 = clock["t"]
    while active and clock["t"] - t0 < 4 * distance / speed:
        for ns in names:
            walkers[ns].set_command(speed if ns in active else 0.0, 0.0, 0.0, clock["t"])
        world.step(render=False)
        for ns in list(active):
            along, p, _ = watch(ns)
            m = marks[ns]
            if along >= 1.0 and "t1" not in m:
                m["t1"], m["d1"] = clock["t"], along
            if along >= distance - 0.5 and "t2" not in m:
                m["t2"], m["d2"] = clock["t"], along
            if along >= distance:
                m["t_done"], m["end"] = clock["t"] - t0, p
                active.discard(ns)
    settle_until = clock["t"] + 1.0
    while clock["t"] < settle_until:
        for ns in names:
            walkers[ns].set_command(0.0, 0.0, 0.0, clock["t"])
        world.step(render=False)
        for ns in names:
            watch(ns)
    # Turn in place.
    yaw_log = {ns: [] for ns in names}
    t0 = clock["t"]
    while clock["t"] - t0 < yaw_seconds:
        for ns in names:
            walkers[ns].set_command(0.0, 0.0, yaw_rate, clock["t"])
        world.step(render=False)
        for ns in names:
            _, _, yaw = watch(ns)
            if clock["t"] - t0 >= 1.0:
                yaw_log[ns].append((clock["t"], yaw))
    settle_until = clock["t"] + 1.5
    while clock["t"] < settle_until:
        for ns in names:
            walkers[ns].set_command(0.0, 0.0, 0.0, clock["t"])
        world.step(render=False)
        for ns in names:
            watch(ns)

    out = {"commanded_linear_mps": speed, "commanded_yaw_radps": yaw_rate, "robots": {}}
    for ns in names:
        m = marks[ns]
        lin = (m["d2"] - m["d1"]) / (m["t2"] - m["t1"]) if "t2" in m and "t1" in m else None
        log = yaw_log[ns]
        turned = sum(((b[1] - a[1] + math.pi) % (2 * math.pi)) - math.pi for a, b in zip(log, log[1:]))
        yaw = turned / (log[-1][0] - log[0][0]) if len(log) > 1 else None
        end = m.get("end")
        lateral = None
        if end is not None:
            h = start[ns][1]
            lateral = float(-(end[0] - start[ns][0][0]) * math.sin(h) + (end[1] - start[ns][0][1]) * math.cos(h))
        out["robots"][ns] = {
            "reached_m": distance if "t_done" in m else None, "time_s": round(m["t_done"], 2) if "t_done" in m else None,
            "linear_mps": round(lin, 3) if lin else None, "linear_ratio": round(lin / speed, 3) if lin else None,
            "yaw_radps": round(yaw, 3) if yaw is not None else None,
            "yaw_ratio": round(yaw / yaw_rate, 3) if yaw is not None else None,
            "lateral_drift_m": round(lateral, 3) if lateral is not None else None,
            "max_tilt_deg": round(worst[ns]["max_tilt_deg"], 1), "min_base_z_m": round(worst[ns]["min_base_z"], 3),
            "upright": worst[ns]["max_tilt_deg"] < 30.0 and worst[ns]["min_base_z"] > 0.18,
        }
    out["ok"] = all(r["upright"] and r["reached_m"] for r in out["robots"].values())
    return out
