"""G1 checks over ROS 2: 60 s free stand, 5 m walk, turns both ways, on /<ns>/cmd_vel and /<ns>/odom.

Usage: g1_check.py <ns> <out.json>
Prints and writes one JSON report. A pelvis below 0.5 m counts as a fall.
"""
import json, math, sys, time
import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

ns, out = sys.argv[1], sys.argv[2]
rclpy.init()
node = rclpy.create_node("g1_check")
pub = node.create_publisher(Twist, f"/{ns}/cmd_vel", 10)
log = []


def on_odom(m):
    p, q = m.pose.pose.position, m.pose.pose.orientation
    yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
    # Tilt: angle between the pelvis z axis and the world z axis.
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, 1 - 2 * (q.x * q.x + q.y * q.y)))))
    log.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9, p.x, p.y, p.z, yaw, tilt))


node.create_subscription(Odometry, f"/{ns}/odom", on_odom, 50)


def run(seconds, vx=0.0, wz=0.0, stop_after_m=None):
    """Publish a command at 20 Hz for sim `seconds` (or until stop_after_m walked); return the odom samples."""
    while not log:
        rclpy.spin_once(node, timeout_sec=0.1)
    i0, t0 = len(log), log[-1][0]
    x0, y0 = log[-1][1], log[-1][2]
    next_pub = 0.0
    while log[-1][0] - t0 < seconds:
        now = time.monotonic()
        if now >= next_pub:
            msg = Twist(); msg.linear.x = vx; msg.angular.z = wz
            pub.publish(msg); next_pub = now + 0.05
        rclpy.spin_once(node, timeout_sec=0.01)
        if stop_after_m and math.hypot(log[-1][1] - x0, log[-1][2] - y0) >= stop_after_m:
            break
    return log[i0 - 1:]


def unwrap(yaws):
    out, off = [yaws[0]], 0.0
    for a, b in zip(yaws, yaws[1:]):
        d = b - a
        off += -2 * math.pi if d > math.pi else (2 * math.pi if d < -math.pi else 0.0)
        out.append(b + off)
    return out


report = {}
s = run(60.0)
report["stand_60s"] = {
    "net_drift_m": round(math.hypot(s[-1][1] - s[0][1], s[-1][2] - s[0][2]), 3),
    "yaw_change_deg": round(math.degrees(unwrap([r[4] for r in s])[-1] - s[0][4]), 2),
    "pelvis_z_min_m": round(min(r[3] for r in s), 3), "pelvis_z_max_m": round(max(r[3] for r in s), 3),
    "tilt_max_deg": round(max(r[5] for r in s), 2), "fell": min(r[3] for r in s) < 0.5}
w = run(30.0, vx=0.4, stop_after_m=5.0)
h0 = w[0][4]
dur = w[-1][0] - w[0][0]
steady = [r for r in w if r[0] - w[0][0] >= 1.5]
dist_steady = sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(steady, steady[1:]))
dx, dy = w[-1][1] - w[0][1], w[-1][2] - w[0][2]
report["walk_5m_0.4"] = {
    "seconds": round(dur, 2), "distance_m": round(math.hypot(dx, dy), 3),
    "speed_after_1.5s_mps": round(dist_steady / (steady[-1][0] - steady[0][0]), 3),
    "lateral_m": round(abs(-math.sin(h0) * dx + math.cos(h0) * dy), 3),
    "heading_change_deg": round(math.degrees(unwrap([r[4] for r in w])[-1] - h0), 2),
    "tilt_max_deg": round(max(r[5] for r in w), 2), "fell": min(r[3] for r in w) < 0.5}
run(2.0)
for name, wz in (("turn_+0.6", 0.6), ("turn_-0.6", -0.6)):
    t = run(8.0, wz=wz)
    yaws = unwrap([r[4] for r in t])
    k = next(i for i, r in enumerate(t) if r[0] - t[0][0] >= 1.0)
    report[name] = {"rate_after_1s_radps": round((yaws[-1] - yaws[k]) / (t[-1][0] - t[k][0]), 3),
                    "drift_m": round(math.hypot(t[-1][1] - t[0][1], t[-1][2] - t[0][2]), 3),
                    "tilt_max_deg": round(max(r[5] for r in t), 2), "fell": min(r[3] for r in t) < 0.5}
    run(2.0)
report["final_pose"] = [round(v, 3) for v in log[-1][1:5]]
json.dump(report, open(out, "w"), indent=1)
print(json.dumps(report, indent=1))
