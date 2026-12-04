"""Robot model and payload registry: what each supports, how it stands, and how the mock moves its joints.

Joint names match the URDFs served under /robots/<model>/robot.urdf (built from
Unitree's description packages by scripts/build_robot_models.py). Angles are in
radians. gait() returns a full joint map for a given gait phase, so the mock
source and the ROS 2 mock publisher animate the models the same way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class RobotModel:
    id: str
    label: str  # shown in the fleet panel
    kind: str  # quadruped | humanoid | mobile_manipulator | mobile; picks icon and fallback marker
    speed: float  # mock cruise speed, m/s
    step_hz: float  # mock gait cycles per second at cruise speed
    stand: dict[str, float] = field(default_factory=dict)
    gait: Callable[[float, float, float], dict[str, float]] | None = None


GO2_LEGS = ("FL", "FR", "RL", "RR")
GO2_STAND = {f"{leg}_{j}_joint": v for leg in GO2_LEGS for j, v in (("hip", 0.0), ("thigh", 0.8), ("calf", -1.5))}


def go2_gait(phase: float, amount: float, t: float) -> dict[str, float]:
    """Trot: diagonal leg pairs (FL+RR, FR+RL) swing half a cycle apart.

    amount is 0 when standing still and 1 at cruise speed. In swing the thigh
    sweeps forward and the calf folds to lift the foot. At rest the body
    breathes slightly so an idle robot still looks powered.
    """
    out = dict(GO2_STAND)
    for leg in GO2_LEGS:
        p = phase + (0.0 if leg in ("FL", "RR") else math.pi)
        swing = max(0.0, math.sin(p))
        out[f"{leg}_thigh_joint"] = 0.8 + amount * 0.28 * math.cos(p) + 0.02 * math.sin(t * 1.6)
        out[f"{leg}_calf_joint"] = -1.5 - amount * 0.45 * swing - 0.03 * math.sin(t * 1.6)
        out[f"{leg}_hip_joint"] = (0.06 if leg.endswith("L") else -0.06) * amount
    return out


G1_STAND = {
    "left_hip_pitch_joint": -0.12, "right_hip_pitch_joint": -0.12,
    "left_knee_joint": 0.3, "right_knee_joint": 0.3,
    "left_ankle_pitch_joint": -0.18, "right_ankle_pitch_joint": -0.18,
    "left_shoulder_pitch_joint": 0.2, "right_shoulder_pitch_joint": 0.2,
    "left_shoulder_roll_joint": 0.22, "right_shoulder_roll_joint": -0.22,
    "left_elbow_joint": 0.9, "right_elbow_joint": 0.9,
}


def g1_gait(phase: float, amount: float, t: float) -> dict[str, float]:
    """Walk: legs alternate, arms swing against the legs, and the waist counter-rotates.

    At rest (amount 0) only a slow idle sway of the waist and arms remains.
    """
    out = dict(G1_STAND)
    for side, off in (("left", 0.0), ("right", math.pi)):
        p = phase + off
        lift = max(0.0, math.sin(p))
        out[f"{side}_hip_pitch_joint"] = -0.12 - amount * 0.38 * math.cos(p)
        out[f"{side}_knee_joint"] = 0.3 + amount * 0.7 * lift
        out[f"{side}_ankle_pitch_joint"] = -0.18 + amount * (0.2 * math.cos(p) - 0.25 * lift)
        out[f"{side}_shoulder_pitch_joint"] = 0.2 + amount * 0.35 * math.cos(p) + 0.04 * math.sin(t * 0.9 + off)
    out["waist_yaw_joint"] = amount * 0.12 * math.sin(phase) + 0.05 * math.sin(t * 0.5)
    return out


MODELS = {
    "unitree_go2": RobotModel("unitree_go2", "Unitree Go2", "quadruped", 0.9, 2.2, GO2_STAND, go2_gait),
    "unitree_g1": RobotModel("unitree_g1", "Unitree G1", "humanoid", 0.6, 0.9, G1_STAND, g1_gait),
}


def model_info(model_id: str) -> RobotModel | None:
    return MODELS.get(model_id)


@dataclass(frozen=True)
class Payload:
    id: str
    label: str  # shown in the fleet panel
    role: str  # the job a robot carrying it does: scout | manipulator | carrier
    stand: dict[str, float] = field(default_factory=dict)  # joint angles of an articulated payload
    motion: Callable[[float, bool], dict[str, float]] | None = None  # (time s, robot moving) -> joints


D1_STOW = {"Joint1": 0.0, "Joint2": -1.2, "Joint3": 1.3, "Joint4": 0.0, "Joint5": 0.9, "Joint6": 0.0,
           "Joint_L": 0.012, "Joint_R": 0.012}


def d1_motion(t: float, moving: bool) -> dict[str, float]:
    """D1-T arm: stowed while the robot walks; at rest it raises and pans slowly, opening and closing the gripper."""
    if moving:
        return dict(D1_STOW)
    out = dict(D1_STOW)
    out["Joint1"] = 0.7 * math.sin(t * 0.35)
    out["Joint2"] = -0.5 + 0.15 * math.sin(t * 0.5)
    out["Joint3"] = 0.6 + 0.2 * math.sin(t * 0.5 + 1.0)
    out["Joint5"] = 0.5
    grip = 0.0165 + 0.0145 * math.sin(t * 0.8)
    out["Joint_L"] = out["Joint_R"] = round(grip, 4)
    return out


PAYLOADS = {
    "none": Payload("none", "No payload", ""),
    "scout_360": Payload("scout_360", "360° perception kit", "scout"),
    "d1_arm": Payload("d1_arm", "D1-T arm", "manipulator", D1_STOW, d1_motion),
    "tote": Payload("tote", "Tote", "carrier"),
}


# Payload names used by the scene manifest, mapped to the ids above.
PAYLOAD_ALIASES = {"manipulator_d1": "d1_arm", "carrier_tote": "tote", "scout": "scout_360", "": "none"}


def canonical_payload(payload_id: str | None) -> str:
    """The registry id for a payload name from config or manifest; unknown names become "none"."""
    p = PAYLOAD_ALIASES.get(payload_id or "", payload_id or "none")
    return p if p in PAYLOADS else "none"


def payload_info(payload_id: str | None) -> Payload:
    return PAYLOADS[canonical_payload(payload_id)]
