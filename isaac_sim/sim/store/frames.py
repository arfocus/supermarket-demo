# SPDX-License-Identifier: Apache-2.0
"""Small rotation helpers shared by the layout, the manifest and the stage. Pure Python.

Quaternions are (x, y, z, w). A sensor "link" frame follows ROS REP 103:
+x along the optical axis, +z up. Its "optical" frame is +z forward, +x right,
+y down. A USD camera looks down its own -z with +y up.
"""

from __future__ import annotations

import math

# Rotation from a link frame (x forward, z up) to its optical frame (z forward, x right, y down).
LINK_TO_OPTICAL = (-0.5, 0.5, -0.5, 0.5)


def _norm(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / n for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def quat_from_matrix(cols):
    """Quaternion of the rotation whose columns are the frame's x, y, z axes."""
    (m00, m10, m20), (m01, m11, m21), (m02, m12, m22) = cols
    tr = m00 + m11 + m22
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        return ((m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s, 0.25 * s)
    if m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        return (0.25 * s, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s)
    if m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        return ((m01 + m10) / s, 0.25 * s, (m12 + m21) / s, (m02 - m20) / s)
    s = math.sqrt(1.0 + m22 - m00 - m11) * 2
    return ((m02 + m20) / s, (m12 + m21) / s, 0.25 * s, (m10 - m01) / s)


def link_axes(forward):
    """x, y, z axes of a link frame whose +x is forward and whose +z stays as close to up as it can."""
    x = _norm(forward)
    up = (0.0, 0.0, 1.0) if abs(x[2]) < 0.99 else (1.0, 0.0, 0.0)
    y = _norm(_cross(up, x))
    z = _cross(x, y)
    return x, y, z


def link_quat(forward):
    return quat_from_matrix(link_axes(forward))


def optical_quat(forward):
    return quat_mul(link_quat(forward), LINK_TO_OPTICAL)


def yaw_rotate(v, yaw_deg):
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    return (c * v[0] - s * v[1], s * v[0] + c * v[1], v[2])
