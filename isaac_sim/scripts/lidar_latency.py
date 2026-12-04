"""Estimate the lag between a lidar cloud's stamp and the pose it was taken from.

Usage: scripts/lidar_latency.py <run.mcap> <ns>   (in the supermarket/tools image)
For each trial offset dt, every cloud taken while the robot turns is placed in the
odom frame with the odometry pose at (stamp + dt). The offset whose clouds pile up
on the fewest 5 cm cells (the sharpest map) is the lag.
"""
import math, struct, sys
import numpy as np
from mcap.reader import make_reader

path, ns = sys.argv[1], sys.argv[2]


class Cdr:
    def __init__(self, d): self.b, self.o = d[4:], 0
    def u(self, f, n):
        self.o += (-self.o) % n
        v = struct.unpack_from("<" + f, self.b, self.o)[0]; self.o += n; return v
    def s(self):
        n = self.u("I", 4); v = self.b[self.o:self.o + n - 1].decode(); self.o += n; return v


def quat_yaw(qx, qy, qz, qw):
    return math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))


odom_t, odom_p, clouds, static = [], [], [], {}
for _, ch, m in make_reader(open(path, "rb")).iter_messages(topics=[f"/{ns}/odom", f"/{ns}/lidar/points", "/tf_static"]):
    c = Cdr(m.data)
    if ch.topic == "/tf_static":
        for _ in range(c.u("I", 4)):
            c.u("i", 4); c.u("I", 4); parent = c.s(); child = c.s()
            v = [c.u("d", 8) for _ in range(7)]
            static[child] = (parent, v)
        continue
    sec, nsec = c.u("i", 4), c.u("I", 4); frame = c.s(); t = sec + nsec * 1e-9
    if ch.topic.endswith("/odom"):
        c.s(); p = [c.u("d", 8) for _ in range(7)]
        odom_t.append(t); odom_p.append((p[0], p[1], quat_yaw(*p[3:7])))
        continue
    h, w = c.u("I", 4), c.u("I", 4)
    fields = {}
    for _ in range(c.u("I", 4)):
        name = c.s(); off = c.u("I", 4); c.u("B", 1); c.u("I", 4); fields[name] = off
    c.u("B", 1); step = c.u("I", 4); c.u("I", 4)
    n = c.u("I", 4); data = bytes(c.b[c.o:c.o + n])
    a = np.frombuffer(data, np.uint8).reshape(-1, step)
    xyz = np.stack([a[:, fields[k]:fields[k] + 4].copy().view(np.float32)[:, 0] for k in "xyz"], 1)
    clouds.append((t, frame, xyz))
odom_t = np.array(odom_t); odom_p = np.array(odom_p)
odom_p[:, 2] = np.unwrap(odom_p[:, 2])
frame = clouds[0][1]
# Chain of static transforms from the lidar frame up to base_link (planar part only).
chain, f = [], frame
while f in static and not f.endswith("base_link"):
    parent, v = static[f]; chain.append(v); f = parent
print("lidar frame", frame, "->", f, "via", len(chain), "static transforms")


def to_base(xyz):
    out = xyz.astype(np.float64)
    for v in chain:
        x, y, z, qx, qy, qz, qw = v
        R = np.array([[1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                      [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                      [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])
        out = out @ R.T + np.array([x, y, z])
    return out


def pose_at(t):
    return [np.interp(t, odom_t, odom_p[:, k]) for k in range(3)]


# Clouds taken while turning faster than 0.4 rad/s.
turning = []
for t, _, xyz in clouds:
    wz = (pose_at(t + 0.05)[2] - pose_at(t - 0.05)[2]) / 0.1
    if abs(wz) > 0.4:
        b = to_base(xyz)
        keep = (b[:, 2] > 0.3) & (b[:, 2] < 1.5) & (np.hypot(b[:, 0], b[:, 1]) < 8)
        turning.append((t, b[keep, :2]))
print(len(clouds), "clouds,", len(turning), "while turning")
for dt in np.arange(-0.30, 0.31, 0.02):
    cells = set()
    total = 0
    for t, pts in turning[:400]:
        x, y, yaw = pose_at(t + dt)
        c, s = math.cos(yaw), math.sin(yaw)
        wx = x + c * pts[:, 0] - s * pts[:, 1]; wy = y + s * pts[:, 0] + c * pts[:, 1]
        cells.update(zip((wx / 0.05).astype(int).tolist(), (wy / 0.05).astype(int).tolist()))
        total += len(pts)
    print(f"dt {dt:+.2f} s: {len(cells)} occupied cells for {total} points")
