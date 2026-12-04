# SPDX-License-Identifier: Apache-2.0
"""Robots in the store: the stage that adds them, their ROS 2 ground truth, a standing check.

Runs inside Isaac Sim. build_robot_stage() writes usd/supermarket_robots.usd,
which takes the store stage as a sublayer and adds each configured robot as
/World/Robots/<namespace>, a reference to its Isaac Sim asset placed at its
spawn point. Each joint's drive target and initial state are authored at the
model's standing pose, so the robot stands when the stage is opened and
played anywhere, without a controller. A model with fixed_base gets its base
link bolted to the world (see _anchor).

Payloads and their sensors come from payloads.add_payload().

GroundTruthPublisher sends, from the simulation's own state and through
rclpy: /<ns>/odom, /<ns>/joint_states, /<ns>/imu, /clock, /tf (map ->
<ns>/odom -> <ns>/base_link, and base_link -> any sensor on a moving arm
link) and /tf_static (base_link -> every sensor fixed to the body or a
payload, and base_link -> every link of the robot's description). Each
robot's transforms are repeated on /<ns>/tf and /<ns>/tf_static. It
publishes /<ns>/robot_description (URDF, transient local) and takes
/<ns>/cmd_vel for every walking robot.
"""

from __future__ import annotations

import math
import os
from typing import Any

import numpy as np
from pxr import Gf, PhysxSchema, Sdf, Usd, UsdGeom, UsdPhysics

from . import frames, payloads
from .layout import Layout

try:
    from pxr import UsdSemantics
except ImportError:          # pragma: no cover - Isaac Sim 5.x always has it
    UsdSemantics = None


def _joints(root: Usd.Prim):
    return [p for p in Usd.PrimRange(root) if p.IsA(UsdPhysics.RevoluteJoint) or p.IsA(UsdPhysics.PrismaticJoint)]


def _anchor(stage: Usd.Stage, robot: Usd.Prim, base: Usd.Prim) -> None:
    """Bolt base to the world where it stands, keeping it inside one articulation.

    The asset puts ArticulationRootAPI on the base link, which makes a
    floating-base articulation; a world joint added to that would be a separate
    constraint fighting the solver. So the root API moves up to the robot's
    Xform and the fixed joint goes under it: PhysX then builds a fixed-base
    articulation whose root link is base.
    """
    for api in (UsdPhysics.ArticulationRootAPI, PhysxSchema.PhysxArticulationAPI):
        if base.HasAPI(api):
            base.RemoveAPI(api)
    UsdPhysics.ArticulationRootAPI.Apply(robot)
    PhysxSchema.PhysxArticulationAPI.Apply(robot).CreateEnabledSelfCollisionsAttr(False)
    world = UsdGeom.XformCache().GetLocalToWorldTransform(base)
    pos = world.ExtractTranslation()
    rot = world.ExtractRotationQuat()
    joint = UsdPhysics.FixedJoint.Define(stage, robot.GetPath().AppendChild("AnchorJoint"))
    # body0 left empty is the world, so localPos0/localRot0 are a world pose.
    joint.CreateBody1Rel().SetTargets([base.GetPath()])
    joint.CreateLocalPos0Attr(Gf.Vec3f(*pos))
    joint.CreateLocalRot0Attr(Gf.Quatf(rot.GetReal(), *rot.GetImaginary()))
    joint.CreateLocalPos1Attr(Gf.Vec3f(0.0))
    joint.CreateLocalRot1Attr(Gf.Quatf(1.0))


def build_robot_stage(layout: Layout, store_usd: str, out_usd: str, asset_root: str) -> str:
    """Write the store-plus-robots stage and return its path."""
    cfg = layout.cfg
    if os.path.exists(out_usd):
        os.remove(out_usd)
    stage = Usd.Stage.CreateNew(out_usd)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    stage.GetRootLayer().subLayerPaths.append("./" + os.path.relpath(store_usd, os.path.dirname(out_usd)))
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.Scope.Define(stage, "/World/Robots")
    for r in layout.robots:
        model = cfg["models"][r["model"]]
        robot = UsdGeom.Xform.Define(stage, r["prim_path"]).GetPrim()
        robot.GetReferences().AddReference(asset_root.rstrip("/") + model["asset"])
        x, y, _ = r["position"]
        # The asset authors its own root transform ops; the spawn pose replaces them.
        xf = UsdGeom.Xformable(robot)
        xf.ClearXformOpOrder()
        xf.AddTranslateOp(UsdGeom.XformOp.PrecisionDouble, "spawn").Set(Gf.Vec3d(x, y, model["spawn_height"]))
        xf.AddRotateZOp(UsdGeom.XformOp.PrecisionDouble, "spawn").Set(float(r["yaw_deg"]))
        for key, value in (("namespace", r["namespace"]), ("model", r["model"]), ("spawn_point", r["spawn_point"])):
            robot.CreateAttribute(f"store:{key}", Sdf.ValueTypeNames.String).Set(value)
        if UsdSemantics is not None:
            UsdSemantics.LabelsAPI.Apply(robot, "class").CreateLabelsAttr().Set([r["model"]])
        pose = model.get("standing_pose") or {}
        unknown = set(pose) - {j.GetName() for j in _joints(robot)}
        if unknown:
            raise ValueError(f"{r['model']}: standing_pose names joints the asset does not have: {sorted(unknown)}")
        for j in _joints(robot):
            target = math.degrees(pose.get(j.GetName(), 0.0))   # USD angular drives and states are in degrees
            UsdPhysics.DriveAPI.Apply(j, "angular").CreateTargetPositionAttr(target)
            state = PhysxSchema.JointStateAPI.Apply(j, "angular")
            state.CreatePositionAttr(target)
            state.CreateVelocityAttr(0.0)
        base = stage.GetPrimAtPath(f"{r['prim_path']}/{model['base_link']}")
        if model["fixed_base"]:
            _anchor(stage, robot, base)
        else:
            # Payload links join this articulation; none may collide with the robot itself.
            PhysxSchema.PhysxArticulationAPI.Apply(base).CreateEnabledSelfCollisionsAttr(False)
        payloads.add_payload(stage, layout, r, robot, base, out_usd)
    stage.GetRootLayer().Save()
    return out_usd


def _rotate_inv(q_wxyz, v):
    """v expressed in the frame of rotation q (i.e. R(q)^T v)."""
    w, x, y, z = q_wxyz
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    return r.T @ np.asarray(v, dtype=float)


def _targets(layout: Layout, robot: dict[str, Any]) -> dict[str, float]:
    """Joint name -> commanded position: the model's standing pose plus any arm's stowed pose."""
    cfg = layout.cfg
    out = dict(cfg["models"][robot["model"]].get("standing_pose") or {})
    payload = cfg["payload_table"].get(robot.get("payload") or "", {})
    out.update((payload.get("arm") or {}).get("stowed_pose", {}))
    return out


def tilt_deg(q_wxyz) -> float:
    """Angle between the body's +z axis and the world's +z axis."""
    w, x, y, z = q_wxyz
    return math.degrees(math.acos(max(-1.0, min(1.0, 1 - 2 * (x * x + y * y)))))


class Robots:
    """Articulation handles for every robot. Create after world.reset()."""

    def __init__(self, layout: Layout, world) -> None:
        from isaacsim.core.prims import SingleArticulation

        self.layout = layout
        self.items = []
        stage = world.stage
        self.stage = stage
        for r in layout.robots:
            robot = stage.GetPrimAtPath(r["prim_path"])
            root = next(p for p in Usd.PrimRange(robot) if p.HasAPI(UsdPhysics.ArticulationRootAPI))
            art = SingleArticulation(prim_path=str(root.GetPath()), name=f"robot_{r['namespace']}")
            art.initialize()
            self.items.append((r, layout.cfg["models"][r["model"]], art))
        self.targets = {r["namespace"]: _targets(layout, r) for r, _, _ in self.items}
        from .g1_loco.walker import G1Walker
        from .locomotion import Go2Walker

        # A locomotion block without a type runs the Go2 walker. An anchored robot
        # (fixed_base) never runs a policy, and its cmd_vel stays unsubscribed.
        walker_types = {"groot_g1": G1Walker}
        self.walkers = {}
        for r, m, a in self.items:
            if not m.get("locomotion") or m["fixed_base"]:
                continue
            cls = walker_types.get(m["locomotion"].get("type"), Go2Walker)
            self.walkers[r["namespace"]] = cls(r, m, a, layout.cfg["project_dir"])
        # Total mass from the composed stage: robot links plus payload links.
        self.mass = {r["namespace"]: sum(float(UsdPhysics.MassAPI(p).GetMassAttr().Get() or 0.0)
                                         for p in Usd.PrimRange(stage.GetPrimAtPath(r["prim_path"]))
                                         if p.HasAPI(UsdPhysics.MassAPI) and p.HasAPI(UsdPhysics.RigidBodyAPI))
                     for r, _, _ in self.items}

    def state(self, r, model, art) -> dict[str, Any]:
        pos, quat = art.get_world_pose()             # root link: the base link for both kinds of base
        feet = []
        from omni.physx import get_physx_interface

        for foot in model.get("feet", []):
            t = get_physx_interface().get_rigidbody_transformation(f"{r['prim_path']}/{foot}")
            if t.get("ret_val"):
                feet.append(float(t["position"][2]))
        return {"position": [float(v) for v in pos], "quat_wxyz": [float(v) for v in quat],
                "linear": [float(v) for v in art.get_linear_velocity()],
                "angular": [float(v) for v in art.get_angular_velocity()],
                "names": list(art.dof_names), "q": [float(v) for v in art.get_joint_positions()],
                "dq": [float(v) for v in art.get_joint_velocities()], "feet_z": feet}


def standing_check(robots: Robots, world, seconds: float = 10.0) -> dict[str, Any]:
    """Step the world and report, per robot, whether it is still upright and on the floor."""
    steps = int(round(seconds / world.get_physics_dt()))
    start = {r["namespace"]: robots.state(r, m, a) for r, m, a in robots.items}
    for _ in range(steps):
        world.step(render=False)
    out = {"seconds": seconds, "robots": [], "ok": True}
    for r, m, a in robots.items:
        s0, s1 = start[r["namespace"]], robots.state(r, m, a)
        drift = math.dist(s0["position"][:2], s1["position"][:2])
        tilt = tilt_deg(s1["quat_wxyz"])
        min_foot = min(s1["feet_z"]) if s1["feet_z"] else None
        ok = tilt < 10.0 and s1["position"][2] > 0.6 * m["spawn_height"] and drift < 0.05
        if min_foot is not None:
            ok = ok and min_foot > -0.005
        targets = robots.targets[r["namespace"]]
        errors = {n: abs(q - targets.get(n, 0.0)) for n, q in zip(s1["names"], s1["q"])}
        worst = max(errors, key=errors.get) if errors else None
        out["robots"].append({"namespace": r["namespace"], "base_z_start": round(s0["position"][2], 4),
                              "base_z_end": round(s1["position"][2], 4), "tilt_deg": round(tilt, 2),
                              "xy_drift_m": round(drift, 4), "min_foot_z": None if min_foot is None else round(min_foot, 4),
                              "joints": len(s1["names"]), "payload": r.get("payload"),
                              "mass_kg": round(robots.mass[r["namespace"]], 3),
                              "worst_joint": worst, "worst_joint_error_deg": round(math.degrees(errors[worst]), 2) if worst else None,
                              "ok": ok})
        out["ok"] = out["ok"] and ok
    return out


class GroundTruthPublisher:
    """ROS 2 odometry, joint states, IMU, TF and clock from the simulation's own state."""

    def __init__(self, robots: Robots, physics_dt: float) -> None:
        import rclpy
        from nav_msgs.msg import Odometry
        from rclpy.qos import DurabilityPolicy, QoSProfile
        from rosgraph_msgs.msg import Clock
        from sensor_msgs.msg import Imu, JointState
        from tf2_msgs.msg import TFMessage

        self.rclpy = rclpy
        self.msgs = {"Odometry": Odometry, "Clock": Clock, "JointState": JointState, "TFMessage": TFMessage, "Imu": Imu}
        rclpy.init()
        self.node = rclpy.create_node("store_ground_truth")
        self.robots = robots
        self.dt = physics_dt
        cfg = robots.layout.cfg
        self.gt_tf = bool(cfg["ros"]["ground_truth_tf"])
        self.odom_tf = bool(cfg["ros"]["odom_tf"])
        self.odom_at_spawn = cfg["ros"]["odom_origin"] == "spawn"
        self.now = 0.0
        self.clock = self.node.create_publisher(Clock, "/clock", 10)
        self.tf = self.node.create_publisher(TFMessage, "/tf", 100)
        self.tf_static = self.node.create_publisher(
            TFMessage, "/tf_static", QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.pubs = {}
        self.prev_velocity = {}
        static_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        # Each robot's own transforms are also published in its namespace, where a
        # namespaced Nav2 stack looks for them (it remaps /tf to <ns>/tf).
        self.ns_tf = {r["namespace"]: self.node.create_publisher(TFMessage, f"/{r['namespace']}/tf", 100)
                      for r, _, _ in robots.items}
        self.ns_tf_static = {r["namespace"]: self.node.create_publisher(TFMessage, f"/{r['namespace']}/tf_static", static_qos)
                             for r, _, _ in robots.items}
        from std_msgs.msg import String

        from . import description

        # Each robot's URDF, and the links whose live poses go on TF so a viewer
        # can draw the model: frame name, prim path.
        self.link_frames = {}
        self.descriptions = {}
        for r, _, _ in robots.items:
            prim = robots.stage.GetPrimAtPath(r["prim_path"])
            bodies = {c.GetName() for c in prim.GetChildren() if c.HasAPI(UsdPhysics.RigidBodyAPI)}
            text = description.urdf(cfg, r, bodies)
            if text is None:
                continue
            pub = self.node.create_publisher(String, f"/{r['namespace']}/robot_description", static_qos)
            pub.publish(String(data=text))
            self.descriptions[r["namespace"]] = pub
            self.link_frames[r["namespace"]] = description.frames(cfg, r, bodies)
        from geometry_msgs.msg import Twist

        for ns, walker in robots.walkers.items():
            self.node.create_subscription(
                Twist, f"/{ns}/cmd_vel",
                lambda m, w=walker: w.set_command(m.linear.x, m.linear.y, m.angular.z, self.now), 10)
        for r, _, _ in robots.items:
            ns = r["namespace"]
            imu = next((s for s in r["sensors"] if s["type"] == "imu"), None)
            self.pubs[ns] = {
                "odom": self.node.create_publisher(Odometry, f"/{ns}/odom", 10),
                "joints": self.node.create_publisher(JointState, f"/{ns}/joint_states", 10),
                "imu": self.node.create_publisher(Imu, imu["topic"], 50) if imu else None,
            }
        self._publish_static()

    @staticmethod
    def _stamp(sim_time: float):
        from builtin_interfaces.msg import Time

        return Time(sec=int(sim_time), nanosec=int((sim_time % 1.0) * 1e9))

    def _transform(self, stamp, parent: str, child: str, position, quat_xyzw):
        from geometry_msgs.msg import TransformStamped

        t = TransformStamped()
        t.header.stamp = stamp
        t.header.frame_id = parent
        t.child_frame_id = child
        t.transform.translation.x, t.transform.translation.y, t.transform.translation.z = (float(v) for v in position)
        (t.transform.rotation.x, t.transform.rotation.y,
         t.transform.rotation.z, t.transform.rotation.w) = (float(v) for v in quat_xyzw)
        return t

    def _publish_static(self) -> None:
        """base_link -> each body-fixed sensor link, and each camera link -> its optical frame."""
        stamp = self._stamp(0.0)
        msg = self.msgs["TFMessage"]()
        for r, _, _ in self.robots.items:
            base = f"{r['namespace']}/base_link"
            own = self.msgs["TFMessage"]()
            for s in r["sensors"]:
                link = s.get("link_frame") or s["frame_id"]
                if not s["dynamic"]:
                    own.transforms.append(self._transform(stamp, base, link, s["position"], s["quat_xyzw"]))
                if s["type"] == "camera":
                    own.transforms.append(self._transform(stamp, link, s["frame_id"], (0, 0, 0), frames.LINK_TO_OPTICAL))
            msg.transforms.extend(own.transforms)
            self.ns_tf_static[r["namespace"]].publish(own)
        self.tf_static.publish(msg)

    def spin(self, sim_time: float) -> None:
        """Handle incoming commands without blocking the physics step."""
        self.now = sim_time
        self.rclpy.spin_once(self.node, timeout_sec=0.0)

    def _dynamic_sensors(self, stamp, r, model) -> list:
        """base_link -> sensor link for sensors on moving arm links, from the live link poses."""
        from omni.physx import get_physx_interface

        out = []
        physx = get_physx_interface()
        base = physx.get_rigidbody_transformation(f"{r['prim_path']}/{model['base_link']}")
        for sensor in r["sensors"]:
            if not sensor["dynamic"]:
                continue
            link = physx.get_rigidbody_transformation(sensor["parent_prim"])
            if not (base.get("ret_val") and link.get("ret_val")):
                continue
            T = lambda t: Gf.Matrix4d().SetRotate(Gf.Quatd(t["rotation"][3], *t["rotation"][:3])) * \
                Gf.Matrix4d().SetTranslate(Gf.Vec3d(*t["position"]))  # noqa: E731
            x, y, z = frames.link_axes(sensor["forward"])
            local = Gf.Matrix4d(*x, 0, *y, 0, *z, 0, *sensor["local_position"], 1)
            rel = local * T(link) * T(base).GetInverse()
            q = rel.ExtractRotationQuat()
            out.append(self._transform(stamp, f"{r['namespace']}/base_link", sensor["link_frame"],
                                       rel.ExtractTranslation(), (*q.GetImaginary(), q.GetReal())))
        return out

    def _links(self, stamp, r, model, art) -> list:
        """base_link -> every link the robot's description draws, from the live link poses.

        One tensor read of every link of the articulation; a link the
        articulation does not hold is skipped.
        """
        frames_ = self.link_frames.get(r["namespace"])
        if not frames_:
            return []
        view = art._articulation_view
        names = list(view.body_names)
        poses = view._physics_view.get_link_transforms()           # (1, links, 7): x y z qx qy qz qw
        poses = np.asarray(poses.numpy() if hasattr(poses, "numpy") else poses).reshape(len(names), 7)
        index = {n: i for i, n in enumerate(names)}
        base = model["base_link"]
        if base not in index:
            return []

        def mat(p):
            return (Gf.Matrix4d().SetRotate(Gf.Quatd(float(p[6]), float(p[3]), float(p[4]), float(p[5])))
                    * Gf.Matrix4d().SetTranslate(Gf.Vec3d(float(p[0]), float(p[1]), float(p[2]))))

        base_inv = mat(poses[index[base]]).GetInverse()
        out = []
        for frame, prim in frames_:
            i = index.get(prim.rsplit("/", 1)[1])
            if i is None:
                continue
            rel = mat(poses[i]) * base_inv
            q = rel.ExtractRotationQuat()
            out.append(self._transform(stamp, f"{r['namespace']}/base_link", frame, rel.ExtractTranslation(),
                                       (*q.GetImaginary(), q.GetReal())))
        return out

    def publish_imu(self, sim_time: float) -> None:
        """Body IMU: orientation, body-frame angular velocity and specific force (no noise)."""
        stamp = self._stamp(sim_time)
        for r, model, art in self.robots.items:
            pub = self.pubs[r["namespace"]]["imu"]
            if pub is None:
                continue
            q = [float(v) for v in art.get_world_pose()[1]]
            v = np.asarray(art.get_linear_velocity(), dtype=float)
            prev_t, prev = self.prev_velocity.get(r["namespace"], (sim_time - self.dt, v))
            self.prev_velocity[r["namespace"]] = (sim_time, v)
            dt = max(sim_time - prev_t, self.dt)
            accel = (v - prev) / dt + np.array([0.0, 0.0, 9.81])   # what an accelerometer reads
            msg = self.msgs["Imu"]()
            msg.header.stamp = stamp
            msg.header.frame_id = next(s["frame_id"] for s in r["sensors"] if s["type"] == "imu")
            w, x, y, z = q
            msg.orientation.x, msg.orientation.y, msg.orientation.z, msg.orientation.w = x, y, z, w
            gyro = _rotate_inv(q, art.get_angular_velocity())
            acc = _rotate_inv(q, accel)
            msg.angular_velocity.x, msg.angular_velocity.y, msg.angular_velocity.z = (float(c) for c in gyro)
            msg.linear_acceleration.x, msg.linear_acceleration.y, msg.linear_acceleration.z = (float(c) for c in acc)
            pub.publish(msg)

    def publish(self, sim_time: float) -> None:
        stamp = self._stamp(sim_time)
        self.clock.publish(self.msgs["Clock"](clock=stamp))
        tf = self.msgs["TFMessage"]()
        for r, model, art in self.robots.items:
            s = self.robots.state(r, model, art)
            ns = r["namespace"]
            w, x, y, z = s["quat_wxyz"]
            odom = self.msgs["Odometry"]()
            odom.header.stamp = stamp
            odom.header.frame_id = "map"
            odom.child_frame_id = f"{ns}/base_link"
            p = odom.pose.pose
            p.position.x, p.position.y, p.position.z = s["position"]
            p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w = x, y, z, w
            # Twist is in the child frame, as nav_msgs/Odometry specifies.
            v = _rotate_inv(s["quat_wxyz"], s["linear"])
            wv = _rotate_inv(s["quat_wxyz"], s["angular"])
            odom.twist.twist.linear.x, odom.twist.twist.linear.y, odom.twist.twist.linear.z = (float(c) for c in v)
            odom.twist.twist.angular.x, odom.twist.twist.angular.y, odom.twist.twist.angular.z = (float(c) for c in wv)
            js = self.msgs["JointState"]()
            js.header.stamp = stamp
            js.name = s["names"]
            js.position = s["q"]
            js.velocity = s["dq"]
            self.pubs[ns]["odom"].publish(odom)
            self.pubs[ns]["joints"].publish(js)
            own = self.msgs["TFMessage"]()
            # odom is fixed at the store origin (ros.odom_origin: store), or at the
            # robot's spawn pose (spawn). map -> odom is constant ground truth;
            # odom -> base_link is the robot's motion in that frame. A SLAM stack
            # starts its map at the first odom pose, so with the store origin its
            # map lands on the store's own map frame.
            if self.odom_at_spawn:
                ox, oy, _ = r["position"]
                oyaw = math.radians(r["yaw_deg"])
            else:
                ox = oy = oyaw = 0.0
            if self.gt_tf:
                own.transforms.append(self._transform(stamp, "map", f"{ns}/odom", (ox, oy, 0.0),
                                                      (0.0, 0.0, math.sin(oyaw / 2), math.cos(oyaw / 2))))
            if self.odom_tf:
                c, sn = math.cos(-oyaw), math.sin(-oyaw)
                dx, dy = s["position"][0] - ox, s["position"][1] - oy
                rel_q = frames.quat_mul((0.0, 0.0, math.sin(-oyaw / 2), math.cos(-oyaw / 2)), (x, y, z, w))
                own.transforms.append(self._transform(stamp, f"{ns}/odom", f"{ns}/base_link",
                                                      (c * dx - sn * dy, sn * dx + c * dy, s["position"][2]), rel_q))
            own.transforms.extend(self._dynamic_sensors(stamp, r, model))
            own.transforms.extend(self._links(stamp, r, model, art))
            if own.transforms:
                self.ns_tf[ns].publish(own)
            tf.transforms.extend(own.transforms)
        if tf.transforms:
            self.tf.publish(tf)

    def close(self) -> None:
        self.node.destroy_node()
        self.rclpy.shutdown()
