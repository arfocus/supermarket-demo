# Twin Dashboard

A digital-twin server and web operator console for simulated robot demos. The server reads a
**scene manifest** (walls, aisles, shelves, cameras, spawn points) and an **inventory** file, takes
live data from a **source** (a built-in mock, or ROS 2 topics from Isaac Sim), and serves a
dark, screen-recording-friendly console:

- **Digital twin** (three.js): floor, walls, aisle labels, shelves coloured by stock, one marker per
  inventory slot (empty slots glow red), CCTV cameras with frustums, and the robots as their real
  3D models (Unitree Go2 and G1) with live pose, joint motion, path and goal. 3D orbit and top-down
  views; "Follow" in the fleet panel keeps the camera on one robot. Click the floor to send the
  selected robot to that point.
- **CCTV wall**: live feeds styled as a security monitor (channel, name, clock, REC dot).
  Click a tile to select its camera in the twin; double-click (or "Enlarge") for the full view.
  Clicking a camera in the twin selects its tile.
- **Inventory**: per-aisle stock cards, a filterable slot table, and the twin coloured by fill.
- **Fleet** (status, battery, mission, software version) and an **alerts/event feed**.
  The OTA / CI fields are placeholders.

Nothing about the store is hard-coded: every name, category, count and pose comes from the manifest,
so another environment only needs a new `scene_manifest.json` and `inventory_ground_truth.json`.

![console](docs/console.png)

## Quick start (mock, no ROS or simulator needed)

```bash
scripts/run.sh               # sample store from fixtures/sample_supermarket
scripts/run.sh store         # the real supermarket scene outputs in fixtures/supermarket
# open http://localhost:8090
```

The first run creates `server/.venv` (Python 3.12, via `uv` when available) and builds the web UI.
`--build` forces a UI rebuild, `--dev` also starts the Vite dev server with hot reload on
http://localhost:5180, and `--background` detaches (stop it with `scripts/stop.sh`).

Requirements: Python 3.10+, Node 18+, and for the live source a ROS 2 install (tested with Jazzy).

## Architecture

```
 Isaac Sim + relay (sim host)               this machine                              browser
 ────────────────────────────               ────────────                              ───────
 foxglove_bridge ws://…:8790 ──WebSocket─▶ sources/foxglove_ws.py ─┐   (live, default)
 /store/cctv/<cam>/…/compressed, /tf,                               │
 /<ns>/odom, /<ns>/joint_states, /clock                             ├─▶ Hub ─▶ FastAPI ─ REST /api/* ──▶ React + three.js
 same topics over DDS ────────────────────▶ sources/ros2.py ───────┤   (frames,     WS /ws/state ──▶ (web/dist, served
                                                                    │    robots,     WS /ws/cameras ─▶  by the server)
 (no simulator)                            sources/mock.py ────────┘    events)  POST /api/robots/<id>/commands
                                           MockWorld + CCTV renderer
```

- `server/twin_server/main.py`: FastAPI app. REST endpoints, the two WebSockets, the built UI.
- `server/twin_server/hub.py`: latest JPEG per camera, robot state, events; fans out to browsers.
- `server/twin_server/scene.py`: manifest and inventory loading, stock summaries, shelf geometry helpers.
- `server/twin_server/robots.py`: robot models (Go2, G1) and payloads (scout kit, D1-T arm, tote):
  standing poses and the mock gaits and arm motion.
- `server/twin_server/sources/foxglove_ws.py`: the live source. A Foxglove WebSocket client of the
  sim host's foxglove_bridge; `cdr.py` decodes the CDR messages. No ROS needed on this machine.
- `server/twin_server/sources/ros2.py`: the same over DDS (rclpy).
- `server/twin_server/sources/mock.py`: the offline source. `mock_world.py` simulates robots
  (grid A* over the manifest, patrol through every aisle, battery, docking, joint motion) and random
  stock-outs and motion alerts. `mock_render.py` draws each manifest camera's view in software.
- `server/twin_server/mock_ros_publisher.py`: publishes the mock world on the simulator's topics, to
  test the live sources without Isaac Sim (see `tools/local_bridge/`).
- `web/`: Vite + React + TypeScript + Tailwind + three.js (`@react-three/fiber`, `@react-three/drei`,
  `urdf-loader`).

### Camera streaming

Browsers open one WebSocket, `/ws/cameras`, and send `{"subscribe": {"<camera_id>": fps, ...}}`.
The server answers with binary messages: a 4-byte little-endian header length, a JSON header
`{id, seq, stamp}`, then the JPEG. Each tile asks for its own rate (console tiles 3 fps, spotlight
10, wall 6, enlarged 12), capped by `cameras.max_fps`. Frames are encoded once per camera and
shared by all viewers. For OBS or a plain `<img>`, `/api/cameras/<id>/mjpeg?fps=5` serves MJPEG and
`/api/cameras/<id>/snapshot.jpg` the latest frame.

### REST API

| Method | Path | |
| --- | --- | --- |
| GET | `/api/config` | source, scene id, cameras, robots |
| GET | `/api/scene` | the manifest as loaded |
| GET | `/api/inventory`, `/api/inventory/summary` | slots; fill per aisle / end-cap / shelf |
| GET | `/api/robots`, `/api/events` | live robot state; recent events |
| POST | `/api/robots/<id>/commands` | `{"type":"go_to","x":..,"y":..}`, `{"type":"patrol"}`, `{"type":"dock"}`, `{"type":"stop"}` |

`/ws/state` sends a `hello` snapshot, then `tick` (20 Hz: robots that changed, source clock),
`event` and `inventory` messages.

## Running against the simulator

1. Copy the scene outputs from the sim host (read-only over SSH):

   ```bash
   SIM_HOST=<user>@<sim-host-address> SIM_SCENE_DIR=<scene project dir on the sim host> scripts/fetch_scene.sh
   ```

   This writes `fixtures/supermarket/{scene_manifest.json, inventory_ground_truth.json, CONTRACT.md}`.
   `CONTRACT.md` there is the authoritative interface description.

2. Start the server with the live bridge source (default):

   ```bash
   TWIN_BRIDGE_URL=ws://<sim-host-address>:8790 scripts/run.sh sim     # config/sim.yaml
   ```

   The server connects to the sim host's foxglove_bridge (subprotocol `foxglove.sdk.v1`) and retries
   every 2 s while it is down. It subscribes to `<image_topic>/compressed` only for cameras a browser
   shows and passes the JPEG frames on unchanged; it also reads `/tf`, `/clock`, and each robot's
   `odom` and `joint_states`. In live mode every tile shows **LIVE**; a feed that stops shows
   **NO SIGNAL** (there is no fallback to mock frames). Offline modes show **MOCK**.

   DDS instead of the bridge: `scripts/run.sh sim-dds` (`config/sim_dds.yaml`, needs a local ROS 2).
   The DDS domain is `ROS_DOMAIN_ID` if set, else the manifest's `ros.domain_id` (78), and both hosts
   need multicast (or `ROS_STATIC_PEERS`) and the domain's UDP ports open.

**Bandwidth.** Raw `rgb8` 1280x720 at 5 Hz is about 14 MB/s per camera, so both live configs use the
relay's `/compressed` JPEG topics (`image_transport: compressed`); `raw` is still supported and
re-encoded here.

**Robots.** Per robot the server reads `nav_msgs/Odometry` (`/<ns>/odom`) and the `/tf` transform
`map` -> `<ns>/base_link` as a map-frame pose, and `sensor_msgs/JointState` (`/<ns>/joint_states`),
which drives the joints of the robot's 3D model and of an articulated payload (D1-T arm) by URDF
joint name. Without joint states the model holds its rest pose. The manifest's `robots[]` (see
`CONTRACT.md`) overrides config entries with the same `id`: `model`, `kind`, `payload`, `sensors`,
`namespace`, `spawn_point`, `odom_topic`, `joint_states_topic`; robots only in the manifest are added.
Commands are placeholders for a robot stack: `go_to` publishes `geometry_msgs/PoseStamped` on
`/<ns>/goal_pose`, `patrol` and `dock` a JSON `std_msgs/String` on `/<ns>/mission`, `stop` a zero
`Twist` on `/<ns>/cmd_vel` (over the bridge as JSON client publications).

### Testing the live sources locally

```bash
tools/local_bridge/run_local_bridge.sh                      # Docker: foxglove_bridge + mock publisher
TWIN_BRIDGE_URL=ws://127.0.0.1:8790 TWIN_PORT=8091 scripts/run.sh sim
```

The container runs the bridge and the ROS mock publisher on DDS domain 87 with localhost-only
discovery, bridge on 127.0.0.1:8790. For the DDS source, run the mock publisher on the host with a
sourced ROS 2 and `ROS_DOMAIN_ID=87 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, then `scripts/run.sh sim-dds`
with the same variables.

## Configuration

One YAML file per setup in `config/`; relative paths resolve against the YAML file.

| File | Scene | Source |
| --- | --- | --- |
| `mock.yaml` | `fixtures/sample_supermarket` | mock |
| `supermarket_mock.yaml` | `fixtures/supermarket` (real scene outputs) | mock |
| `sim.yaml` | `fixtures/supermarket` | bridge (foxglove_bridge WebSocket) |
| `sim_dds.yaml` | `fixtures/supermarket` | ros2 (DDS) |

Keys: `server.host/port`, `scene.dir`, `source` (`mock` | `bridge` | `ros2`),
`cameras.max_fps/max_width/jpeg_quality`, `mock.*` (render size and rate, default missions, event
periods, start battery), `bridge.*` (`url`, topic templates with `{ns}`, image transport, subscription
mode), `ros2.*` (the same for DDS), and `robots[]` (`id`, `name`, `model` = `unitree_go2` |
`unitree_g1`, `payload` = `scout_360` | `d1_arm` | `tote` | `none`, `namespace`, `spawn` = a manifest
spawn point id, `software_version`, `color`; optional `kind`, `role`, `pose: [x, y, yaw]`, `odom_topic`,
`joint_states_topic`). The default fleet: `go2_01` scout (360° perception kit), `go2_02` manipulator
(D1-T arm), `go2_03` carrier (tote), `g1_01` humanoid. Any Go2 can carry any payload; another robot is
one more entry. Environment overrides: `TWIN_CONFIG`, `TWIN_SOURCE`, `TWIN_SCENE_DIR`, `TWIN_PORT`,
`TWIN_BRIDGE_URL`; for the dev UI `TWIN_WEB_PORT` and `TWIN_BACKEND`.

### Ports

| Port | What |
| --- | --- |
| 8090 | twin server: API, WebSockets and the built UI |
| 5180 | Vite dev server (`--dev` only), proxies to 8090 |
| 8790 | foxglove_bridge on the sim host (client connection only; `tools/local_bridge` uses 127.0.0.1:8790) |

## Scene files

The schema is the scene contract (`fixtures/supermarket/CONTRACT.md`): map frame, metres, z up;
shelf `pose.yaw` is the direction the shelf front faces; `size` is length along the shelf, depth,
height; `slots_per_level` is a number or a per-level list; `level_heights` is optional; inventory
`level` and `slot` start at 1; camera `quat_xyzw` is the camera body frame (+x along the optical
axis, +z up). Optional `endcaps` polygons are drawn and summarised like aisles.
`fixtures/make_sample_supermarket.py` writes the small sample store that follows the same rules.

## Robot models

`web/public/robots/<model>/` holds `robot.urdf` and one GLB per visual mesh, built from Unitree's
official description packages in [unitree_ros](https://github.com/unitreerobotics/unitree_ros)
(`robots/go2_description/urdf/go2_description.urdf` and
`robots/g1_description/g1_29dof_with_hand_rev_1_0.urdf`, the 29-DoF G1 with Dex3 hands that the
scene contract names). **Licence: BSD 3-Clause, Copyright (c) 2016-2022 HangZhou YuShu TECHNOLOGY
CO.,LTD. ("Unitree Robotics")**; the full text is copied next to each model as `LICENSE`.

The D1-T arm (`web/public/robots/unitree_d1/`) comes from
[unitree_D1-T_arm_gazebo_simulation](https://github.com/lakminagamage/unitree_D1-T_arm_gazebo_simulation)
at commit `9b7dbbed23f9d01605e2ccb61e8deab4ff417ec6`, `src/d1_550_description`. **Its `package.xml`
declares `<license>BSD</license>`, but the repository has no licence file and names no copyright
holder**; `NOTICE` next to the model records this. Check with the author (or use Unitree's own D1
description) before redistributing it.

Payloads mount on the Go2 `base` link: the D1-T `base_link` at (-0.02, 0, 0.057); the tote (inner
0.30 x 0.22 x 0.11 m) with its floor at (-0.02, 0, 0.059); the scout kit (cross plate 225 x 225 mm,
four cameras, compute box, 16-channel lidar on a mast) from three.js primitives in `web/src/lib/payloads.ts`.

The build drops collision geometry, decimates each mesh to about 10% of its triangles (Go2 197k to
21k unique triangles, G1 629k to 74k, D1-T 56k to 8.5k; 1.1, 2.8 and 0.4 MB of GLB) and bakes in the colours from the
COLLADA materials (Go2) or the URDF materials (G1). To rebuild:

```bash
git clone --depth 1 https://github.com/unitreerobotics/unitree_ros /tmp/unitree_ros
pip install trimesh pycollada fast-simplification numpy scipy
git clone https://github.com/lakminagamage/unitree_D1-T_arm_gazebo_simulation /tmp/d1 \
  && git -C /tmp/d1 checkout 9b7dbbed23f9d01605e2ccb61e8deab4ff417ec6
python3 scripts/build_robot_models.py /tmp/unitree_ros /tmp/d1 [--ratio 0.1]
```

The browser loads the URDF with [urdf-loader](https://github.com/gkjohnson/urdf-loaders)
(Apache-2.0) and the meshes with three.js's GLTFLoader, re-skins them with a satin material that keeps
each part's colour, and eases joints toward the latest joint state every frame. The mock source
publishes a trot for the Go2 and a walk or idle sway for the G1; `mock_ros_publisher` publishes the
same on `/<ns>/joint_states`.

## Screenshots

```bash
npm install --prefix /tmp/pw playwright-core
NODE_PATH=/tmp/pw/node_modules node scripts/screenshot.cjs http://127.0.0.1:8090 ./screenshots
```

Uses the local Chrome (`CHROME_PATH` to override) at 1920x1080 and writes the console, a selected
state, the CCTV wall, an enlarged camera and the inventory view. `scripts/screenshot_robots.cjs`
(same arguments) writes the console plus a follow-camera close-up of each robot and prints the
frame rate. `scripts/screenshot_live.cjs` writes the CCTV wall, an enlarged feed and the console, and
prints the frames per second each tile receives with every camera on the wall.

## Next steps

- Robot camera feeds, map overlay from the sim's occupancy grid.
- Real OTA / CI status in the fleet panel; mission editor for patrol routes.
