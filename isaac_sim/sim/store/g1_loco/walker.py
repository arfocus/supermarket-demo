# SPDX-License-Identifier: Apache-2.0
"""G1 walking on velocity commands: GR00T lower-body policies plus a held upper body.

Runs inside Isaac Sim. G1Walker drives one free-base G1 articulation (the
29-DoF Isaac Sim asset with Dex3 hands, 43 joints), matched to the policy by
joint name:

- legs and waist (15 joints) follow NVIDIA's GR00T Balance or Walk policy
  (policy/groot_g1, see SOURCE.txt there) at 50 Hz;
- arms and hands hold the configured upper_body_pose on PD drives, so a
  manipulation controller can take them over later through set_upper_targets().

Everything the policy was trained with comes from its g1_gear_wbc.yaml: PD
gains, default leg pose, observation and action scales, and the control period
(simulation_dt x control_decimation = 20 ms). The physics step only has to
divide that period: at 500 Hz the policy runs every 10th step, at 200 Hz every 4th.

Commands: a /cmd_vel-style (vx, vy, wz) in the pelvis frame. See
effective_command() for the deadband floors and _policy_tick() for when the
Walk and Balance policies hand over. After reset() the Walk policy, at zero
command, holds the robot for start_walk_s while it lands from its spawn pose.
"""

from __future__ import annotations

import collections
import math
import os
from typing import Any

import numpy as np
import yaml

from .groot_policy import ACTIONS, FRAME, HISTORY, GrootNet

LEGS = [f"{s}_{j}_joint" for s in ("left", "right")
        for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")]
WAIST = ["waist_yaw_joint", "waist_roll_joint", "waist_pitch_joint"]
ARMS = [f"{s}_{j}_joint" for s in ("left", "right")
        for j in ("shoulder_pitch", "shoulder_roll", "shoulder_yaw", "elbow", "wrist_roll", "wrist_pitch", "wrist_yaw")]
HANDS = [f"{s}_hand_{j}_joint" for s in ("left", "right")
         for j in ("thumb_0", "thumb_1", "thumb_2", "middle_0", "middle_1", "index_0", "index_1")]
LOWER = LEGS + WAIST            # the policy's 15 actions, in this order
BODY = LOWER + ARMS             # the 29 joints the policy observes, in this order
# Dex3-1 fingers in position mode: (kp N m/rad, kd N m s/rad). The thumb base is stiffer.
HAND_GAINS = {"thumb_0": (8.0, 0.2), "default": (2.0, 0.05)}
# The Walk policy runs while the (ramped) command norm is at least this; GR00T's own switch point.
WALK_THRESHOLD = 0.05

DEFAULTS: dict[str, Any] = {
    "cmd_timeout": 0.5,        # s without a new command before the command is zero
    "min_linear": 0.15,        # m/s; slower nonzero commands are raised to this
    "min_turn": 0.3,           # rad/s; slower nonzero turn-in-place commands are raised to this
    "max_linear": 0.6,         # m/s, forward and backward
    "max_lateral": 0.3,        # m/s
    "max_turn": 0.8,           # rad/s
    "linear_accel": 1.0,       # m/s^2, ramp of the command the policy sees
    "turn_accel": 2.0,         # rad/s^2
    "stand_after": 0.3,        # s of zero command before Walk hands over to Balance
    "start_walk_s": 2.0,       # s after reset() that the Walk policy holds the robot before Balance
    "turn_gain": 1.6,          # wz sent to the policy = turn_gain x commanded wz
    "heading_hold_gain": 1.0,  # 1/s; yaw correction while walking with wz = 0 (0 turns it off)
    "heading_hold_max": 0.3,   # rad/s, the largest yaw correction
    "base_height": 0.74,       # m, the policy's base-height command
    "history_init": "repeat",  # repeat: the first frame fills the history; zero: zeros fill it
    "armature": 0.01,          # kg m^2 on every body joint, as in the policy's MuJoCo model
    "upper_body_pose": {},     # arm and hand joint -> rad; joints not listed hold 0
}


def gravity_in_body(q_wxyz) -> np.ndarray:
    """World gravity direction (0, 0, -1) in the body frame of rotation q."""
    w, x, y, z = q_wxyz
    return np.array([2 * (-z * x + w * y), -2 * (z * y + w * x), 1 - 2 * (w * w + z * z)])


def rotate_inv(q_wxyz, v) -> np.ndarray:
    """v expressed in the frame of rotation q (R(q)^T v)."""
    w, x, y, z = q_wxyz
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    return r.T @ np.asarray(v, dtype=float)


def load_policy_config(path: str) -> dict[str, Any]:
    """The values the walker needs from GR00T's g1_gear_wbc.yaml."""
    with open(path, encoding="utf-8") as f:
        c = yaml.safe_load(f)
    return {
        "control_dt": float(c["simulation_dt"]) * int(c["control_decimation"]),
        "kps": np.array(c["kps"], dtype=float), "kds": np.array(c["kds"], dtype=float),   # BODY order
        "default": np.array(c["default_angles"], dtype=float),                            # LOWER order
        "ang_vel_scale": float(c["ang_vel_scale"]), "dof_vel_scale": float(c["dof_vel_scale"]),
        "action_scale": float(c["action_scale"]), "cmd_scale": np.array(c["cmd_scale"], dtype=float),
        "history": int(c["obs_history_len"]), "actions": int(c["num_actions"]),
    }


class G1Walker:
    """One G1's locomotion controller. Call step() on every physics step."""

    def __init__(self, robot: dict[str, Any], model: dict[str, Any], art, project_dir: str) -> None:
        self.robot = robot
        self.art = art
        self.cfg = {**DEFAULTS, **(model.get("locomotion") or {})}
        pdir = os.path.join(project_dir, self.cfg["policy_dir"])
        self.pc = load_policy_config(os.path.join(pdir, "g1_gear_wbc.yaml"))
        if self.pc["history"] != HISTORY or self.pc["actions"] != ACTIONS:
            raise ValueError("g1_gear_wbc.yaml does not match the policy network's shape")
        self.nets = {"Balance": GrootNet(os.path.join(pdir, "balance.npz")),
                     "Walk": GrootNet(os.path.join(pdir, "walk.npz"))}
        names = list(art.dof_names)
        missing = [n for n in BODY + HANDS if n not in names]
        if missing:
            raise ValueError(f"{robot.get('namespace')}: articulation lacks {missing}")
        self.n_dof = len(names)
        self.body_idx = np.array([names.index(n) for n in BODY])
        self.lower_idx = self.body_idx[:len(LOWER)]
        self.upper_names = ARMS + HANDS
        self.upper_idx = np.array([names.index(n) for n in self.upper_names])
        pose = self.cfg["upper_body_pose"] or {}
        unknown = set(pose) - set(self.upper_names)
        if unknown:
            raise ValueError(f"upper_body_pose names joints outside the arms and hands: {sorted(unknown)}")
        self.upper_target = np.array([float(pose.get(n, 0.0)) for n in self.upper_names])
        self._set_drives(names)
        self.command = np.zeros(3)
        self.command_time = -1e9
        self.reset()

    def _set_drives(self, names: list[str]) -> None:
        """PD gains from the policy config, Dex3 gains on the fingers, armature on the body."""
        kps = np.zeros(self.n_dof)
        kds = np.zeros(self.n_dof)
        kps[self.body_idx] = self.pc["kps"]
        kds[self.body_idx] = self.pc["kds"]
        for n in HANDS:
            kp, kd = HAND_GAINS["thumb_0" if n.endswith("thumb_0_joint") else "default"]
            kps[names.index(n)], kds[names.index(n)] = kp, kd
        view = self.art._articulation_view
        view.set_gains(kps=kps[None], kds=kds[None])
        if hasattr(view, "set_armatures"):
            arm = np.zeros(self.n_dof)
            arm[self.body_idx] = self.cfg["armature"]
            view.set_armatures(arm[None])

    def reset(self) -> None:
        """Clear the policy state; the start-up Walk hold (start_walk_s) begins again."""
        self.history = collections.deque([np.zeros(FRAME, np.float32)] * HISTORY, maxlen=HISTORY)
        self.action = np.zeros(ACTIONS, np.float32)
        self.lower_target = self.pc["default"].copy()
        self.counter = 0
        self.zero_time = 1e9
        self.mode = "Balance"
        self.decimation = None
        self.fresh = True
        self.ticks = 0
        self.ramped = np.zeros(3)
        self.heading_ref = None

    def default_joint_positions(self) -> np.ndarray:
        """Every joint at the policy's default leg pose and the held upper-body pose, articulation order."""
        q = np.zeros(self.n_dof)
        q[self.lower_idx] = self.pc["default"]
        q[self.upper_idx] = self.upper_target
        return q

    def set_command(self, vx: float, vy: float, wz: float, now: float) -> None:
        """Pelvis-frame velocity command, m/s and rad/s; held until cmd_timeout passes without another."""
        self.command = np.array([vx, vy, wz], dtype=float)
        self.command_time = now

    def set_upper_targets(self, targets: dict[str, float]) -> None:
        """New position targets for any arm or hand joints, radians."""
        for n, v in targets.items():
            self.upper_target[self.upper_names.index(n)] = float(v)

    def effective_command(self, now: float) -> np.ndarray:
        """The command after the timeout, the limits and the deadband floors.

        The Walk policy steps in place instead of moving for very small
        commands, so a nonzero linear command is raised to min_linear and a
        turn-in-place below min_turn is raised to min_turn. Anything under
        1 mm/s or 1 mrad/s counts as zero.
        """
        c = self.cfg
        if now - self.command_time > c["cmd_timeout"]:
            return np.zeros(3)
        vx = float(np.clip(self.command[0], -c["max_linear"], c["max_linear"]))
        vy = float(np.clip(self.command[1], -c["max_lateral"], c["max_lateral"]))
        wz = float(np.clip(self.command[2], -c["max_turn"], c["max_turn"]))
        lin = math.hypot(vx, vy)
        if lin < 1e-3:
            vx = vy = 0.0
        elif lin < c["min_linear"]:
            vx, vy = vx * c["min_linear"] / lin, vy * c["min_linear"] / lin
        if abs(wz) < 1e-3:
            wz = 0.0
        elif lin < 1e-3 and abs(wz) < c["min_turn"]:
            wz = math.copysign(c["min_turn"], wz)
        return np.array([vx, vy, wz])

    def _frame(self, cmd: np.ndarray) -> np.ndarray:
        """The newest 86-value observation frame (layout in groot_policy.py)."""
        pc = self.pc
        _, q = self.art.get_world_pose()
        q_all = np.asarray(self.art.get_joint_positions(), dtype=float)
        dq_all = np.asarray(self.art.get_joint_velocities(), dtype=float)
        o = np.zeros(FRAME, np.float32)
        o[0:3] = cmd * pc["cmd_scale"]
        o[3] = self.cfg["base_height"]
        o[4:7] = 0.0
        o[7:10] = rotate_inv(q, self.art.get_angular_velocity()) * pc["ang_vel_scale"]
        o[10:13] = gravity_in_body(q)
        o[13:42] = q_all[self.body_idx] - np.pad(pc["default"], (0, len(ARMS)))
        o[42:71] = dq_all[self.body_idx] * pc["dof_vel_scale"]
        o[71:86] = self.action
        return o

    def _heading_correction(self, target: np.ndarray) -> float:
        """Yaw rate that keeps the heading the walk started with, while no turn is commanded.

        The Walk policy drifts in yaw on a straight command. The heading is
        latched when a straight walk starts and released by any turn command
        or a stop.
        """
        gain = self.cfg["heading_hold_gain"]
        if gain <= 0.0 or target[2] != 0.0 or math.hypot(target[0], target[1]) == 0.0:
            self.heading_ref = None
            return 0.0
        w, x, y, z = self.art.get_world_pose()[1]
        yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
        if self.heading_ref is None:
            self.heading_ref = yaw
        err = (self.heading_ref - yaw + math.pi) % (2 * math.pi) - math.pi
        lim = self.cfg["heading_hold_max"]
        return float(np.clip(gain * err, -lim, lim))

    def _policy_tick(self, now: float, dt_tick: float) -> None:
        """One 50 Hz control step: shape the command, pick Walk or Balance, run it, set leg targets."""
        target = self.effective_command(now)
        if np.linalg.norm(target) < 1e-6:
            self.zero_time += dt_tick
        else:
            self.zero_time = 0.0
        # The command the policy sees moves toward the target at bounded accelerations.
        lim = np.array([self.cfg["linear_accel"]] * 2 + [self.cfg["turn_accel"]]) * dt_tick
        self.ramped += np.clip(target - self.ramped, -lim, lim)
        cmd = self.ramped * np.array([1.0, 1.0, self.cfg["turn_gain"]])
        cmd[2] += self._heading_correction(target)
        # Walk while moving and for stand_after s after the command drops to zero, then Balance.
        walking = np.linalg.norm(self.ramped) >= WALK_THRESHOLD or self.zero_time < self.cfg["stand_after"]
        walking = walking or self.ticks * dt_tick < self.cfg["start_walk_s"]
        self.ticks += 1
        self.mode = "Walk" if walking else "Balance"
        policy_cmd = cmd if walking else np.zeros(3)
        frame = self._frame(policy_cmd)
        if self.fresh and self.cfg["history_init"] == "repeat":
            self.history.extend([frame] * HISTORY)
        self.fresh = False
        self.history.append(frame)
        obs = np.concatenate(self.history)[None].astype(np.float32)
        self.action = self.nets[self.mode](obs)[0].astype(np.float32)
        self.lower_target = self.pc["default"] + self.pc["action_scale"] * self.action

    def step(self, now: float, dt: float) -> None:
        """Run the policy when a control period starts, then send every joint its target."""
        from isaacsim.core.utils.types import ArticulationAction

        if self.decimation is None:
            ratio = self.pc["control_dt"] / dt
            self.decimation = int(round(ratio))
            if abs(ratio - self.decimation) > 1e-6:
                raise ValueError(f"physics step {dt} s does not divide the policy period {self.pc['control_dt']} s")
        if self.counter % self.decimation == 0:
            self._policy_tick(now, self.pc["control_dt"])
        self.counter += 1
        target = np.zeros(self.n_dof)
        target[self.lower_idx] = self.lower_target
        target[self.upper_idx] = self.upper_target
        self.art.apply_action(ArticulationAction(joint_positions=target))
