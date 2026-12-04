# SPDX-License-Identifier: Apache-2.0
"""GR00T-WholeBodyControl lower-body policy for the G1, in NumPy.

Each policy file (Balance, Walk) is two MLPs with ELU activations, stored as
the weights of the original ONNX graph (see policy/groot_g1/SOURCE.txt):

- the estimator reads the 6-frame observation history (6 x 86 = 516 values,
  oldest frame first) and returns a base-velocity estimate (3) and a latent
  (32), which is scaled to unit length;
- the actor reads the newest frame (86), the estimate and the latent (121)
  and returns 15 actions, one per leg and waist joint.

Observation frame (86 values):
  0:3 command vx, vy, wz times cmd_scale   3 base height command
  4:7 torso roll, pitch, yaw command        7:10 pelvis angular velocity times ang_vel_scale
  10:13 gravity direction in the pelvis frame
  13:42 the 29 body joint positions minus defaults (arms' defaults are 0)
  42:71 the 29 body joint velocities times dof_vel_scale   71:86 previous action
"""

from __future__ import annotations

import numpy as np

FRAME = 86
HISTORY = 6
ACTIONS = 15


def _elu(x: np.ndarray) -> np.ndarray:
    return np.where(x > 0.0, x, np.expm1(np.minimum(x, 0.0)))


class _Mlp:
    """Linear layers named <prefix>.<index>.weight / .bias, ELU between them."""

    def __init__(self, weights: dict[str, np.ndarray], prefix: str) -> None:
        idx = sorted({int(k.split(".")[1]) for k in weights if k.startswith(prefix + ".")})
        self.layers = [(weights[f"{prefix}.{i}.weight"].astype(np.float32),
                        weights[f"{prefix}.{i}.bias"].astype(np.float32)) for i in idx]

    def __call__(self, x: np.ndarray) -> np.ndarray:
        for n, (w, b) in enumerate(self.layers):
            x = x @ w.T + b
            if n < len(self.layers) - 1:
                x = _elu(x)
        return x


class GrootNet:
    """One GR00T policy (Balance or Walk) loaded from its .npz weights."""

    def __init__(self, npz_path: str) -> None:
        w = dict(np.load(npz_path))
        self.estimator = _Mlp(w, "estimator")
        self.actor = _Mlp(w, "actor")

    def __call__(self, history: np.ndarray) -> np.ndarray:
        """history: (N, 516) float32, oldest frame first. Returns (N, 15) actions."""
        e = self.estimator(history)
        vel, lat = e[:, :3], e[:, 3:]
        lat = lat / np.maximum(np.linalg.norm(lat, axis=-1, keepdims=True), 1e-12)
        return self.actor(np.concatenate([history[:, -FRAME:], vel, lat], axis=-1))
