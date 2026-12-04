# SPDX-License-Identifier: Apache-2.0
"""Isaac Sim app for the supermarket scene: build it, verify it, or serve it.

By default it builds the store from config/store.yaml (product and sign
assets, the stage usd/supermarket.usd, and the files in out/), adds the
configured robots in usd/supermarket_robots.usd, opens that, publishes the
CCTV cameras and each robot's ground truth over ROS 2, and keeps running,
streamed over WebRTC when headless.

Examples
--------
    # Build only: write the stage and out/ files, then exit
    isaac-python sim/launch_supermarket.py --headless --no-livestream --no-ui \\
        --no-ros --exit-when-finished

    # Build, render the verification views, run the collision probes, exit
    isaac-python sim/launch_supermarket.py --headless --no-livestream --no-ui \\
        --no-ros --render docs/media/renders --check-physics --exit-when-finished

    # Serve the store (what compose runs): WebRTC + ROS 2 camera topics
    isaac-python sim/launch_supermarket.py --headless
"""

import argparse
import json
import os
import sys
import time

from isaacsim import SimulationApp

parser = argparse.ArgumentParser(description="Supermarket scene builder and server.")
parser.add_argument("--config", default=None, help="Store config YAML (default config/store.yaml).")
parser.add_argument("--seed", type=int, default=None, help="Override the config's seed.")
parser.add_argument("--no-build", action="store_true",
                    help="Open the existing stage instead of rebuilding it. out/ files are still rewritten.")
parser.add_argument("--render", default=None, metavar="DIR",
                    help="Render the overhead, extra and CCTV views into DIR (relative to the project).")
parser.add_argument("--check-physics", action="store_true",
                    help="Check the robots stand for 10 s, raycast the aisles, and drive "
                         "robot-sized boxes into the shelves.")
parser.add_argument("--check-walk", action="store_true",
                    help="Walk every Go2 5 m ahead and turn it in place; report speed tracking.")
parser.add_argument("--exit-when-finished", action="store_true",
                    help="Exit after building and any --render / --check-physics, instead of serving.")
parser.add_argument("--no-ros", action="store_true", help="Do not publish the CCTV cameras and /clock.")
parser.add_argument("--headless", action="store_true", default=False,
                    help="Run without a local viewport. Enables the WebRTC livestream unless "
                         "--no-livestream is also passed.")
parser.add_argument("--no-livestream", action="store_true", default=False)
parser.add_argument("--no-remote-scripting", action="store_true", default=False,
                    help="Do not open the isaacsim.code_editor.vscode Python socket.")
parser.add_argument("--remote-scripting-host", type=str, default="127.0.0.1")
parser.add_argument("--remote-scripting-port", type=int, default=8226)
parser.add_argument("--ui", dest="ui", action="store_true", default=True,
                    help="Stream the full Isaac Sim interface (default).")
parser.add_argument("--no-ui", dest="ui", action="store_false", help="Stream only the viewport.")
parser.add_argument("--experience", type=str, default=None, help="Kit experience (.kit) to launch.")
args_cli, _ = parser.parse_known_args()

enable_livestream = args_cli.headless and not args_cli.no_livestream
serving = not args_cli.exit_when_finished


def _resolve_experience() -> str:
    """The Kit experience: the full editor when the UI is streamed, else SimulationApp's default."""
    apps_dir = os.environ.get("EXP_PATH") or "/isaac-sim/apps"
    if args_cli.experience:
        given = args_cli.experience
        return given if os.path.isabs(given) else os.path.join(apps_dir, given)
    if not args_cli.ui:
        return ""
    preferred = "isaacsim.exp.full.streaming.kit" if enable_livestream else "isaacsim.exp.full.kit"
    for candidate in (preferred, "isaacsim.exp.full.kit"):
        path = os.path.join(apps_dir, candidate)
        if os.path.isfile(path):
            return path
    return ""


_experience = _resolve_experience()
# hide_ui must be stated: headless implies --no-window, which hides the editor
# even when the full experience is loaded.
simulation_app = SimulationApp({"headless": args_cli.headless, "hide_ui": not args_cli.ui}, experience=_experience)


def _stage(message: str) -> None:
    print(f"[STAGE] {message}", flush=True)


from isaacsim.core.utils.extensions import enable_extension  # noqa: E402

# Both servers read their bind settings when they start, so the settings go first.
if serving and not args_cli.no_remote_scripting:
    simulation_app.set_setting("/exts/isaacsim.code_editor.vscode/host", args_cli.remote_scripting_host)
    simulation_app.set_setting("/exts/isaacsim.code_editor.vscode/port", args_cli.remote_scripting_port)
    enable_extension("isaacsim.code_editor.vscode")
    simulation_app.update()
    _stage(f"remote scripting socket on {args_cli.remote_scripting_host}:{args_cli.remote_scripting_port}")
if serving and enable_livestream:
    enable_extension("omni.kit.livestream.webrtc")
    simulation_app.update()
    _stage("WebRTC livestream enabled")
if args_cli.render:
    enable_extension("omni.replicator.core")
    simulation_app.update()
publish_ros = serving and not args_cli.no_ros
if publish_ros:
    enable_extension("isaacsim.ros2.bridge")
    simulation_app.update()
    _stage(f"ROS 2 bridge enabled (ROS_DISTRO={os.environ.get('ROS_DISTRO')}, "
           f"ROS_DOMAIN_ID={os.environ.get('ROS_DOMAIN_ID', '0')}, RMW={os.environ.get('RMW_IMPLEMENTATION')})")

import omni.timeline  # noqa: E402
import omni.usd  # noqa: E402
from isaacsim.core.api import World  # noqa: E402
from isaacsim.core.utils.stage import is_stage_loading  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from store import assets, exports, payloads, robots, scene, verify  # noqa: E402
from store import config as store_config  # noqa: E402
from store import layout as store_layout  # noqa: E402



def _open(usd_path: str) -> None:
    omni.usd.get_context().open_stage(usd_path)
    simulation_app.update()
    while is_stage_loading():
        simulation_app.update()


def main() -> None:
    cfg = store_config.load(args_cli.config, seed=args_cli.seed)
    lay = store_layout.build(cfg)
    usd_path = store_config.project_path(cfg, cfg["output"]["usd"])
    out_dir = store_config.project_path(cfg, cfg["output"]["out_dir"])
    units = sum(s.quantity for s in lay.slots)
    _stage(f"layout: seed {cfg['seed']}, {len(lay.slots)} facings, {units} units, "
           f"{sum(1 for s in lay.slots if s.quantity == 0)} empty, {len(lay.cameras)} CCTV cameras")

    if not args_cli.no_build or not os.path.exists(usd_path):
        t = time.time()
        assets.write_all(lay, os.path.dirname(usd_path))
        scene.build_stage(lay, usd_path)
        _stage(f"stage written: {usd_path} ({time.time() - t:.1f} s)")
    for name, path in exports.write_all(lay, out_dir).items():
        _stage(f"wrote {name}: {path}")
    if lay.robots:
        from isaacsim.storage.native import get_assets_root_path

        robots_usd = store_config.project_path(cfg, exports.robots_usd_path(cfg))
        robots.build_robot_stage(lay, usd_path, robots_usd, get_assets_root_path())
        _stage(f"robots: {', '.join(r['namespace'] + ' (' + r['model'] + ')' for r in lay.robots)} -> {robots_usd}")
        usd_path = robots_usd

    _open(usd_path)
    if lay.robots:
        lidars = payloads.create_lidars(lay)
        if lidars:
            # Saved so the stage file carries the lidars for anyone opening it later.
            omni.usd.get_context().save_stage()
            _stage(f"lidars: {', '.join(lidars)} "
                   f"({', '.join(str(s.get('channels')) for r in lay.robots for s in r['sensors'] if s['type'] == 'lidar')} channels)")
    publish_hz = float(cfg["ros"]["publish_hz"])
    physics_dt = 1.0 / float(cfg["physics"]["hz"])
    # Each app update renders once and runs 1 / render_hz of physics in
    # physics_dt substeps, so every camera and lidar sees a full frame of time.
    world = World(physics_dt=physics_dt, rendering_dt=1.0 / float(cfg["ros"]["render_hz"]),
                  stage_units_in_meters=1.0, physics_prim_path="/World/PhysicsScene")
    world.reset()
    stage = omni.usd.get_context().get_stage()
    fleet = robots.Robots(lay, world) if lay.robots else None
    _stage("stage open and physics reset")

    # One physics callback runs every physics step: incoming ROS commands, the
    # walking policies, then robot state and IMU at their own rates.
    ros_out = {"publisher": None}
    clock = {"step": 0, "t": float(world.current_time)}
    steps_per_state = max(1, round(1.0 / (float(cfg["ros"]["robot_state_hz"]) * physics_dt)))
    imu_hz = max([float(m["imu"]["hz"]) for m in cfg["models"].values() if m.get("imu")] or [1.0])
    steps_per_imu = max(1, round(1.0 / (imu_hz * physics_dt)))

    def on_physics_step(dt: float) -> None:
        clock["t"] += dt
        pub = ros_out["publisher"]
        if pub and clock["step"] % steps_per_imu == 0:
            pub.spin(clock["t"])
        for walker in fleet.walkers.values():
            walker.step(clock["t"], dt)
        if pub and clock["step"] % steps_per_imu == 0:
            pub.publish_imu(clock["t"])
        if pub and clock["step"] % steps_per_state == 0:
            pub.publish(clock["t"])
        clock["step"] += 1

    if fleet:
        world.add_physics_callback("robots", on_physics_step)
        if fleet.walkers:
            _stage(f"walking policy on {', '.join(fleet.walkers)}; physics at {cfg['physics']['hz']:.0f} Hz")

    report = {"scene_id": cfg["scene_id"], "seed": cfg["seed"], "facings": len(lay.slots), "units": units}
    if fleet and (args_cli.render or args_cli.check_physics):
        # Before the renders, so they show the robots after 10 s of simulation.
        report["standing"] = robots.standing_check(fleet, world, 10.0)
        _stage(f"standing check: {'PASS' if report['standing']['ok'] else 'FAIL'}")
        for r in report["standing"]["robots"]:
            _stage(f"  {r['namespace']} ({r['payload'] or 'no payload'}, {r['mass_kg']:.2f} kg): z {r['base_z_start']:.3f}->{r['base_z_end']:.3f} m, "
                   f"tilt {r['tilt_deg']:.1f} deg, drift {r['xy_drift_m'] * 1000:.0f} mm, lowest foot {r['min_foot_z']}, "
                   f"{r['joints']} joints, worst {r['worst_joint']} off by {r['worst_joint_error_deg']} deg")
    if args_cli.render:
        render_dir = store_config.project_path(cfg, args_cli.render)
        t = time.time()
        report["renders"] = verify.render_views(lay, stage, simulation_app.update, render_dir)
        report["semantics"] = verify.semantic_check(lay, simulation_app.update, render_dir, lay.cameras[3].cam_id
                                                    if len(lay.cameras) > 3 else lay.cameras[0].cam_id)
        _stage(f"rendered {len(report['renders'])} images into {render_dir} ({time.time() - t:.1f} s); "
               f"SKUs visible in the semantic check: {len(report['semantics']['skus_visible'])}")
    if args_cli.check_walk and fleet and fleet.walkers:
        from store import locomotion

        report["walk"] = locomotion.walk_test(fleet.walkers, world, clock)
        _stage(f"walk check: {'PASS' if report['walk']['ok'] else 'FAIL'} "
               f"(commanded {report['walk']['commanded_linear_mps']} m/s, {report['walk']['commanded_yaw_radps']} rad/s)")
        for ns, r in report["walk"]["robots"].items():
            _stage(f"  {ns}: 5 m in {r['time_s']} s, linear {r['linear_mps']} m/s (ratio {r['linear_ratio']}), "
                   f"yaw {r['yaw_radps']} rad/s (ratio {r['yaw_ratio']}), drift {r['lateral_drift_m']} m, "
                   f"max tilt {r['max_tilt_deg']} deg, min base z {r['min_base_z_m']} m")
    if args_cli.check_physics:
        if fleet:
            # The probes reset the world, which the robot handles do not survive.
            world.remove_physics_callback("robots")
        report["physics"] = verify.physics_check(lay, world)
        _stage(f"physics check: {'PASS' if report['physics']['ok'] else 'FAIL'}, "
               f"raycasts {report['physics']['raycasts_passed']}, "
               + ", ".join(f"{p['name']} penetration {p['penetration_m'] * 1000:.0f} mm"
                           for p in report["physics"]["probes"]))
        for f in report["physics"]["failures"][:20]:
            _stage(f"  FAIL {f}")
    if args_cli.render or args_cli.check_physics or args_cli.check_walk:
        with open(os.path.join(out_dir, "verification.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1)

    if not serving:
        _stage("finished")
        simulation_app.close()
        return

    publisher = None
    if publish_ros:
        from store import ros_graphs

        topics = ros_graphs.build_all(lay)
        _stage(f"publishing {len(topics)} rendered sensors (CCTV at {publish_hz} Hz, renders at "
               f"{cfg['ros']['render_hz']} Hz): " + ", ".join(t for t in topics if not t.startswith(cfg["ros"]["topic_prefix"])))
        if fleet:
            publisher = robots.GroundTruthPublisher(fleet, physics_dt)
            ros_out["publisher"] = publisher
            _stage(f"publishing odom, joint_states, /tf, /tf_static and /clock at {cfg['ros']['robot_state_hz']} Hz, "
                   f"imu at the model rate, for " + ", ".join(r["namespace"] for r in lay.robots))
        else:
            ros_graphs.clock_graph()
    timeline = omni.timeline.get_timeline_interface()
    timeline.set_end_time(1.0e6)
    world.play()
    _stage("READY — simulation running")
    start_wall, start_sim = time.monotonic(), world.current_time
    while simulation_app.is_running():
        world.step(render=True)
        ahead = (world.current_time - start_sim) - (time.monotonic() - start_wall)
        if ahead > 0:
            time.sleep(ahead)
    if publisher:
        publisher.close()
    simulation_app.close()


if __name__ == "__main__":
    main()
