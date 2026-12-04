# Supermarket

A reusable supermarket store for Isaac Sim 5.1: four aisles of double-sided
gondola shelving, three end-caps, a checkout area, an entrance, strip lighting,
eight CCTV cameras, about 12,000 individually addressable products on 4,200
shelf facings, and a robot fleet: three Unitree Go2s with different payloads
(a 360-degree perception kit, a D1-T arm, a tote) and a Unitree G1. The whole
store is generated from `config/store.yaml` and a seed, so the same config
always gives the same store, and a new seed gives a new arrangement of stock.

It is a scene, not a task. The robots stand still: there is no locomotion
controller yet. They come from the `robots` list in `config/store.yaml`, so
adding or moving a robot is a config change. The store alone is
`usd/supermarket.usd`; `usd/supermarket_robots.usd` is the store (as a
sublayer) plus the robots. Other scripts can open either, or reference the
store's `/World` into their own stage and add their own robots.

![The fleet in the store](docs/media/renders/fleet_cinematic.png)

![CCTV grid](docs/media/renders/cctv_grid.png)

## Status

Measured on an RTX 5070 Ti host, Isaac Sim 5.1, seed 7:

| | |
| --- | --- |
| Store | 26 x 18 m, 4 aisles 1.97 m clear (price channels included), 3 end-caps, 3 checkout lanes, promenades 2.9-6.5 m |
| Stock | 4,169 facings, 11,746 units of 17 SKUs, 136 empty facings, 243 low; 1,584 shelf tags (invented brands only; `products.use_ycb: true` adds 10 YCB SKUs) |
| Robots | after 10 s of simulation every robot is standing (table under Robots) |
| Walking | the three Go2s walk 5 m on a 0.5 m/s command at 97-105 % of it and turn on the spot at 70-72 % (table under Robots); simulation at 1.05x real time with 200 Hz physics |
| Navigation | Nav2 on `go2_01`: 7 goals sent through the bridge, all succeeded, 0.07-0.22 m from the goal, no recoveries |
| Build | stage written in 10 s (28 s with fresh textures); whole build + render + checks about 40 s warm |
| Stage | 19,780 prims, 14,156 of them instances; opens standalone and composes when referenced into another stage |
| Layout check (`scripts/check_layout.py`) | PASS for seeds 1, 2, 3, 7, 42: aisle and promenade widths, every unit on its board and under the next, no overlaps, spawn points clear |
| Collision check (`--check-physics`) | PASS: 148/148 raycasts across and along the aisles; a 0.70 x 0.31 x 0.40 m 15 kg box driven at 2 m/s into a shelf and into an end-cap, and a 0.50 x 0.50 x 0.12 m one into the base of a shelf, all stop 15 mm in front of the shelf edge |
| Semantics | all 17 SKUs present as classes in the semantic segmentation of one aisle camera; structure classes too |
| ROS 2 | 8 cameras at 1280 x 720, 5.00 Hz on the sim host; `odom`, `joint_states`, `/tf`, `/clock` at 30 Hz on the sim host, 29.5 Hz through the WebSocket bridge from another host; 3.8 GB GPU memory while serving the cameras |
| Reproducible | `out/` written inside Isaac Sim and by the offline checker are byte-identical |

Renders in `docs/media/renders/`: `overhead.png`, `robot_eye_aisle2.png`
(0.4 m), `human_eye_cinematic.png` (1.65 m), `fleet_cinematic.png`,
`closeup_<namespace>.png` for each robot, `cctv_cam01.png` ..
`cctv_cam08.png`, `cctv_grid.png`, `semantic_cam04.png`.

Not yet done or not verified: the WebRTC stream and the e2e suite (the
plumbing is unchanged from the template, the scene is new); `products.physics:
collider` and `rigid` (written, never run); a wired-network ROS 2 test.

## Build it

Everything runs in this subproject's container image (Isaac Sim 5.1).

```bash
docker compose build isaac-sim          # once; image supermarket/sim:latest
scripts/fetch_ycb.sh                    # only for products.use_ycb: true; YCB into usd/vendor/ycb
python3 scripts/check_layout.py --write # optional: check the layout and write out/ without Isaac Sim
```

The D1-T arm (for the `manipulator_d1` payload) is imported once from the URDF
in `usd/vendor/d1_550_description` into `usd/vendor/d1/d1_550.usd`:

```bash
docker run --rm --gpus all -v "$PWD":/workspaces/supermarket -w /workspaces/supermarket \
  -e ACCEPT_EULA=Y -e PRIVACY_CONSENT=Y -e OMNI_KIT_ACCEPT_EULA=YES \
  --entrypoint /bin/bash supermarket/sim:latest -lc 'umask 002; /isaac-sim/python.sh scripts/import_d1.py'
```

Build the stage, render the verification views and run the collision check,
then exit (about 3 minutes warm; the first run compiles shaders for longer):

```bash
docker run --rm --gpus all --network host --shm-size=2gb \
  -v "$PWD":/workspaces/supermarket -w /workspaces/supermarket \
  -v supermarket-check-cache-kit:/isaac-sim/kit/cache \
  -v supermarket-check-cache-ov:/isaac-sim/.cache/ov \
  -v supermarket-check-cache-compute:/isaac-sim/.nv/ComputeCache \
  -v supermarket-check-cache-gl:/isaac-sim/.cache/nvidia/GLCache \
  -e ACCEPT_EULA=Y -e PRIVACY_CONSENT=Y -e OMNI_KIT_ACCEPT_EULA=YES \
  --entrypoint /bin/bash supermarket/sim:latest -lc \
  'umask 002; scripts/run_sim.sh --headless --no-livestream --no-ui --no-ros \
     --render docs/media/renders --check-physics --exit-when-finished'
```

Drop `--render ... --check-physics` to only build. `--seed N` overrides the
config's seed; `--config path.yaml` uses another store config; `--no-build`
opens the existing stage instead of regenerating it.

## Run it

```bash
docker compose build isaac-sim && docker compose --profile relay --profile nav build   # once
docker compose up -d isaac-sim                              # builds the stage, then serves it
docker compose --profile relay --profile nav up -d cctv-relay slam nav2   # bridge, RTAB-Map, Nav2 for go2_01
docker compose --profile explore up -d explore              # optional: explore the store on its own
docker compose --profile relay --profile nav --profile explore down   # stops everything
```

Nav2 waits for `/clock` to advance before it starts, and relaunches itself if
its lifecycle bring-up stalls (it did once under load); `docker logs
supermarket-nav2-1 | grep "\[nav\]"` shows when it is active.

That starts Isaac Sim headless with

- the WebRTC stream of the rendered viewport (port 49100 signalling, 47998
  media) for the shared frontend in `../webrtc`;
- every camera, the lidar, IMU, odometry, joint states, robot descriptions,
  TF and `/clock` on ROS 2, and `/<ns>/cmd_vel` in for every Go2 (topics,
  frames, domain and DDS setup in [CONTRACT.md](CONTRACT.md));
- the Python socket on 127.0.0.1:8226 (`python3 sim/remote_client.py -c ...`).

`docker compose up` with no service name also starts the `webrtc` frontend
container, which publishes port 5556; that fails if another project's
frontend already holds the port, and the simulator does not need it.

The stream defaults to the bare viewport (`ISAAC_SIM_UI=0`). With the full
editor (`ISAAC_SIM_UI=1`) Isaac Sim 5.1 crashed on this host during start-up,
in an OmniGraph image plugin, before any scene code ran.

`docker compose --profile relay up cctv-relay` adds, on the same host, JPEG
republishers (`.../image_raw/compressed`) and a foxglove_bridge WebSocket on
port 8790: the way to get the cameras to another machine, especially over
Wi-Fi. Measured rates are in CONTRACT.md.

### Sending a goal

From Foxglove (desktop or web app): open a connection to
`ws://<sim host>:8790` (Foxglove WebSocket). In a 3D panel set the display
frame to `map`, add `/go2_01/map`, `/go2_01/global_costmap/costmap`,
`/go2_01/local_costmap/costmap`, `/go2_01/plan`, `/go2_01/received_global_plan`,
`/go2_01/lidar/points` and `/go2_01/robot_description` (the Go2 model, drawn
on the live TF). Then use the panel's "Publish pose" tool with its topic set to
`/go2_01/goal_pose`, and click-drag on the floor: the robot walks there. A
Teleop panel on `/go2_01/cmd_vel` drives any Go2 directly.

From a script: publish `geometry_msgs/msg/PoseStamped` (frame `map`) on
`/go2_01/goal_pose`, through the bridge as a client publication or on DDS
(domain 78). The dashboard sends its go-to commands exactly that way.

To look at the scene without the launcher, open `usd/supermarket.usd` in any
Isaac Sim 5.1 and press Play: physics, lights and cameras are all in the file.

## Origin and spawn points

Frame `map`: +x from the entrance wall to the back wall, +y to the left when
facing +x, +z up. **The origin is on the floor at the inner face of the
entrance wall, halfway across the store's width.** The entrance doorway is
centred at y = +4.5; the checkouts are at y < 0 beside it.

Spawn points are Xforms under `/World/SpawnPoints` and are listed in
`out/scene_manifest.json`:

| id | position (m) | yaw | where |
| --- | --- | --- | --- |
| `start` | (5.0, -1.47, 0) | 0 (facing +x) | front promenade, looking down aisle 2 |
| `dock` | (21.5, -7.0, 0) | 90 deg (facing +y) | back promenade, right-hand corner |
| `aisle1_front` | (5.0, -4.41, 0) | 0 (facing +x) | front promenade, looking down aisle 1 |
| `endcap2_front` | (5.0, 0.0, 0) | 0 (facing +x) | front promenade, facing the aisle 2/3 end-cap |
| `aisle3_front` | (5.0, 1.47, 0) | 0 (facing +x) | front promenade, looking down aisle 3 |

Each has at least 0.6 m of clear floor around it (`scripts/check_layout.py`).

## Robots

```yaml
robots:          # config/store.yaml
  - {id: go2_01, namespace: go2_01, model: unitree_go2, payload: scout_360, spawn_point: start}
  - {id: go2_02, namespace: go2_02, model: unitree_go2, payload: manipulator_d1, spawn_point: aisle4_front}
  - {id: go2_03, namespace: go2_03, model: unitree_go2, payload: carrier_tote, spawn_point: aisle3_front}
  - {id: g1_01, namespace: g1_01, model: unitree_g1, spawn_point: aisle1_front}
```

Another robot is one more line with its own namespace and a free spawn point
(spawn points must be 1.2 m apart). Models are in `config/robot_models.yaml`
(asset, kind, base link, spawn height, standing pose, fixed base, IMU);
payloads in `config/payloads.yaml`. Any Go2 can take any payload.

| Model | Asset (Isaac Sim 5.1 asset root) | How it stays up |
| --- | --- | --- |
| `unitree_go2` | `Isaac/Robots/Unitree/Go2/go2.usd`, 12 joints | Walks with a learned velocity policy (below). Idle, every joint is held at the standing pose (hips ±0.1, thighs 0.8 front / 1.0 rear, calves -1.5 rad) by the asset's own stiff position drives, torque-limited to the real motors' 23.7 / 45.4 N·m. It is spawned 3 cm high and settles onto its feet. |
| `unitree_g1` | `Isaac/Robots/Unitree/G1/g1.usd`, 29 DoF + Dex3 three-finger hands, 43 joints | Stands and walks free with NVIDIA's GR00T whole-body-control Balance and Walk policies (below). It spawns with its pelvis at 0.80 m and the policy's default legs; the Walk policy holds the landing for the first 2 s. With `fixed_base: true` the pelvis is fixed to the world instead (articulation root moved to the robot prim, plus a fixed joint) and the policy is off. |

| Payload | What it is | Sensors |
| --- | --- | --- |
| `scout_360` | 1.6 kg kit on a link fixed at (0, 0, 0.057) in the Go2 base frame: compute box, cross-shaped 225 x 225 mm top plate, a camera housing at each end, and a 16-channel spinning lidar on a 90 mm mast | 4 cameras (front, left, right, rear), 115 deg HFOV, 1280 x 720, 10 Hz; lidar 16 channels ±15 deg, 360 deg, 10 Hz, at 0.229 m above the base origin |
| `manipulator_d1` | Unitree D1-T arm and two-finger gripper (0.88 kg), its `base_link` fixed at (-0.02, 0, 0.057) in the Go2 base frame, held in a stowed pose (upper arm laid back, forearm folded forward) by position drives within the URDF torque limits | wrist camera on `Empty_Link6`, D405-like: 87 deg HFOV, 640 x 480, 10 Hz, 10 deg down toward the fingers |
| `carrier_tote` | 0.65 kg plastic tote, inner 0.30 x 0.22 x 0.11 m, 8 mm walls, floor underside at (-0.02, 0, 0.059) in the Go2 base frame; all five panels collide, so it can hold products | none |

Every payload is a separate rigid link with its own mass, bolted to the base
by a fixed joint inside the robot's articulation. The articulation has
self-collisions off, so a payload never touches the robot's own legs; it still
collides with the store and with products.

Standing check, after 10 s of simulation (`--check-physics`):

| Robot | Payload | Total mass | Base height (spawn -> 10 s) | Tilt | Drift | Worst joint error |
| --- | --- | --- | --- | --- | --- | --- |
| `go2_01` | scout_360 | 16.62 kg | 0.347 -> 0.319 m | 1.2 deg | 14 mm | 0.49 deg (FR_calf) |
| `go2_02` | manipulator_d1 | 15.90 kg | 0.347 -> 0.319 m | 1.2 deg | 14 mm | 0.48 deg (FR_calf); every arm joint within that |
| `go2_03` | carrier_tote | 15.67 kg | 0.347 -> 0.319 m | 1.2 deg | 14 mm | 0.49 deg (FR_calf) |
| `g1_01` | none | 34.02 kg | 0.80 m spawn; stands on the Balance policy, measured over 60 s under "Walking" | - | - | - |

The three Go2s stand identically: the asset's leg drives are stiff servos
(1e7 per degree, torque-limited), which hold the pose whatever the extra
0.65-1.6 kg.

### Walking

Each Go2 walks from `/<ns>/cmd_vel` with a learned flat-terrain velocity
policy (`policy/go2_flat_terrain`, run by `sim/store/locomotion.py`).
Everything it was trained with comes from its `env.yaml`: physics at 200 Hz,
the policy every 4th step (50 Hz), action scale 0.3, the default pose, and
the leg drives' gains while walking (kp 25, kd 0.5, effort 23.5 N·m).
Commands below the gait's deadband are raised to 0.15 m/s or 0.4 rad/s; a
command older than 0.5 s counts as zero, and 0.25 s of zero command puts the
legs back on the stiff standing drives.

Walk check (`--check-walk`): all three Go2s at once, 0.5 m/s for 5 m down
their aisles, then 0.6 rad/s on the spot; speeds from the simulation's ground
truth.

| Robot | Payload, mass | 5 m in | Linear speed (ratio) | Yaw rate (ratio) | Drift over 5 m | Max tilt |
| --- | --- | --- | --- | --- | --- | --- |
| `go2_01` | scout_360, 16.62 kg | 10.1 s | 0.513 m/s (1.03) | 0.422 rad/s (0.70) | 0.78 m left | 8.2 deg |
| `go2_02` | manipulator_d1, 15.90 kg | 10.6 s | 0.485 m/s (0.97) | 0.430 rad/s (0.72) | 0.78 m left | 7.2 deg |
| `go2_03` | carrier_tote, 15.67 kg | 9.7 s | 0.524 m/s (1.05) | 0.424 rad/s (0.71) | 0.76 m left | 7.6 deg |

The payloads barely change the gait: 0.65-1.6 kg sits inside the base-mass
range the policy was trained with (-1 to +3 kg). The heaviest-armed robot
(go2_02, whose stowed arm moves the centre of mass back) is the slowest, by 5 %.
Open loop each robot veers left about 15 % of the distance walked; Nav2's
closed loop takes care of it. Turning on the spot reaches about 70 % of the
commanded rate.

The G1 walks from `/g1_01/cmd_vel` with NVIDIA's GR00T whole-body-control
Balance and Walk policies (`policy/groot_g1`, run by `sim/store/g1_loco/`):
the policy every 4th physics step (50 Hz), legs and waist driven with the
gains from `g1_gear_wbc.yaml`, arms and hands held at
`locomotion.upper_body_pose`. Limits and deadband are in CONTRACT.md. Measured
in the serving store at `aisle1_front`, commands only from a separate ROS 2
container on `/g1_01/cmd_vel`, pose from `/g1_01/odom`:

| Check | Result |
| --- | --- |
| 60 s standing, no command | 0.000 m drift, 0.0 deg yaw, pelvis 0.754 m, tilt at most 3.2 deg |
| 5 m at 0.4 m/s | 14.3 s, 0.391 m/s after the first 1.5 s (0.98), 0.15 m lateral, heading -2.8 deg, tilt at most 7.5 deg |
| turn on the spot, +0.6 rad/s for 8 s | 0.566 rad/s (0.94), 0.13 m drift |
| turn on the spot, -0.6 rad/s for 8 s | -0.627 rad/s (1.05), 0.09 m drift |

No falls. A free-standing G1 costs PhysX about as much as the rest of the
store: the simulation runs at 0.52 x real time with it, against 1.07 x with
the G1 anchored (`fixed_base: true`). The policy itself takes 0.27 ms per
physics step.

### Navigation

`go2_01` (the scout) maps the store with RTAB-Map and navigates on that map
with Nav2; explore_lite can drive it through every unexplored part of the
store on its own. All three run in the `nav2` image (`docker/nav2`), every
node in `/go2_01`, on the global `/tf`:

| Service | Launch, parameters | What it does |
| --- | --- | --- |
| `slam` | `nav2/launch/go2_slam.launch.py`, `nav2/params/go2_rtabmap.yaml` | RTAB-Map from an empty map: the lidar cloud plus the leg odometry; publishes `/go2_01/map` and `map -> go2_01/odom` |
| `nav2` | `nav2/launch/go2_nav.launch.py`, `nav2/params/go2_nav2.yaml` | Nav2 on RTAB-Map's live map; regulated pure pursuit that turns on the spot before driving and keeps speeds above the gait's deadband; goals on `/go2_01/goal_pose` |
| `explore` | `nav2/launch/go2_explore.launch.py`, `nav2/params/go2_explore.yaml` | frontier exploration: sends Nav2 the most promising boundary of the known map until none is left, then returns to the start |

Odometry is the simulator's leg odometry (ground truth, no drift). Lidar ICP
odometry is weak here: the aisles are long and alike, and a 16-beam ±15° lidar
sees little close to the robot. RTAB-Map keeps the odometry links as they are
(1 cm, 0.2° variance) and adds a node every 0.2 m walked, none for turning on
the spot. It closes loops by proximity with ICP seeded by the odometry, and
drops a loop closure that corrects the odometry by more than 0.1 m or 0.02 rad,
matches under 30 % of the points, or bends the graph (`RGBD/OptimizeMaxError`).

The lidar cloud carries only x, y, z: no ring, intensity or per-point time, so
scans are not deskewed. Each cloud is one revolution, stamped one render frame
(0.1 s) before the pose its points are in; `scripts/lidar_latency.py` measures
this from a recording (clouds taken while turning line up best at stamp
+ 0.10 s). `nav2/tools/cloud_restamp.py`, started with RTAB-Map, republishes
the cloud on `/go2_01/lidar/points_restamped` with the corrected stamp, and
RTAB-Map maps from that topic. With the raw stamps, scans taken while turning
were rotated by up to 5°, and loop closures between them moved
`map -> go2_01/odom` by up to 0.8 m and 8° at the robot.

Each robot's `odom` frame sits at the store origin
(`ros.odom_origin: store`), so the SLAM map lands on the store's own `map`
frame and goals keep their meaning. With `ros.ground_truth_tf: true` and
`MAP_SOURCE=static` the stack runs on the store map with ground-truth
localization instead, without the `slam` service.

Goals sent from another machine through the bridge, as the dashboard sends
them (`go2_01`, results from the goal status topic and Nav2's own log), on the
store map with ground-truth localization:

| Goal | Result | Time | Distance to goal | Recoveries |
| --- | --- | --- | --- | --- |
| front promenade (5.0, -1.47) -> far end of aisle 2 (18.8, -1.47) | succeeded | 29.0 s | 0.16 m | none |
| -> middle of aisle 3 (12.0, 1.47), facing the front | succeeded | 34.1 s | 0.17 m | none |
| front promenade -> aisle 4 (15.0, 4.41) | succeeded | 69.2 s | 0.22 m | none |
| aisle 4 -> front promenade (5.0, -1.47) | succeeded | 56.3 s | 0.18 m | none |

The goal tolerance is 0.25 m: the robot cannot creep below 0.15 m/s, and with
0.20 m it orbited the last goal for 153 s before landing inside the circle.
The longer times are mostly turning on the spot.

On RTAB-Map's live map, after a frontier exploration from an empty map with
no driving (476 s until no frontier was left, then back to the start;
recorded from the bridge and measured with `scripts/mcap_report.py` against
`out/map/store_map.pgm`):

| Measure | Value |
| --- | --- |
| reference free space known / mapped free | 99.9 % / 97.3 % of 408 m² |
| aisles A1-A4 known | 100 % each (mapped free 98.5 / 97.1 / 96.1 / 99.4 %) |
| SLAM obstacle cells within 0.10 m of a reference obstacle | 97.2 % (median 0.00 m, p95 0.05 m) |
| best rigid shift between the maps | (-0.05, 0.00) m |
| `map -> go2_01/odom` correction at the robot | 0.000 m, 0.00° (no loop closure was needed) |

The extra obstacles in the SLAM map are the parked robots and the checkout
counters, which the reference map leaves out. Goals then sent through the
bridge on that map:

| Goal | Result | Time | Distance to goal |
| --- | --- | --- | --- |
| far end of aisle 2 -> aisle 1 (15.0, -4.41) | succeeded | 30.3 s | 0.16 m |
| -> front promenade (5.0, -1.47) | succeeded | 40.5 s | 0.13 m |
| front promenade -> far end of aisle 2 (18.5, -1.47) | succeeded | 44.1 s | 0.23 m |
| -> middle of aisle 4 (12.0, 4.41), facing the front | succeeded | 30.5 s | 0.24 m |

### Recording a run

`scripts/record_bridge_mcap.py` records everything the bridge serves into an
MCAP file, message for message (CDR payloads with the bridge's own schemas), so
Foxglove or any MCAP reader plays it back. `scripts/mcap_report.py` turns a
recording into SLAM map snapshots, a comparison with the store map
(`coverage.json`) and CCTV grid frames for a clip. Both run in the
`supermarket/tools` image (`docker/tools`):

```bash
docker build -t supermarket/tools:latest docker/tools
docker run -d --name supermarket-recorder --network host -v "$PWD":/w -w /w supermarket/tools:latest \
  python3 scripts/record_bridge_mcap.py ws://127.0.0.1:8790 recordings/run.mcap 2700
docker stop supermarket-recorder        # ends the file cleanly
docker run --rm -v "$PWD":/w -w /w supermarket/tools:latest python3 scripts/mcap_report.py \
  recordings/run.mcap out/map/store_map.yaml out/scene_manifest.json recordings/run_report
```

Each robot is `/World/Robots/<namespace>` and carries a semantic class equal
to its model name. While serving, each publishes ground truth: `/<ns>/odom`,
`/<ns>/joint_states` (arm and gripper joints included, URDF names), `/<ns>/imu`
on every Go2, the payload's sensors, and TF; CONTRACT.md has topics, frames and
rates. Every Go2 also publishes `/<ns>/robot_description` (Unitree's URDF,
renamed to the store's frames, payload link included) with every link's live
pose on `/tf`, so Foxglove draws the robot as it walks. The robot and lidar
assets are referenced from NVIDIA's asset server,
so opening the stage needs network access.

## What is in the stage

| Prim | What |
| --- | --- |
| `/World/Store/Floor`, `FloorCollider`, `Walls/*`, `Ceiling` | the shell; every wall, the floor and the ceiling collide |
| `/World/Store/Gondolas/Run<r>/*` | gondola runs 0..4, boxes for back panel, end panels, plinths, boards, uprights, price channels; all collide |
| `/World/Store/Endcaps/E<r>/*` | end-caps on the entrance end of runs 1-3; collide |
| `/World/Store/Checkout/Lane<n>/*` | counters, belts, registers; collide |
| `/World/Store/Tags/*` | shelf-edge price labels, one per block of facings of a SKU |
| `/World/Store/Signs/*` | hanging aisle signs, end-cap headers, checkout and store-name signs |
| `/World/Products/<zone>/<slot>__<SKU>/u<k>` | product units, instanceable references to `usd/products/<SKU>.usda` |
| `/World/CCTV/<cam>/Camera` | security cameras, housings under the same Xform |
| `/World/Lights/*` | strip RectLights over aisles and promenades, dim dome |
| `/World/SpawnPoints/*`, `/World/RenderCameras/*`, `/World/PhysicsScene` | |

**Naming.** A facing is a column of units of one SKU, front to back. Its id is
`<zone>-<side>-B<bay>-S<level>-P<slot>`, e.g. `A1-L-B03-S2-P04`: aisle 1, left
side walking towards +x, bay 3 from the entrance end, level 2 from the bottom
(level 1 is the base deck), 4th facing towards +x. End-caps are zone
`E<run>`, side `F`, numbered from +y to -y. The prim is
`/World/Products/A1/A1_L_B03_S2_P04__BEV_COLA_355`; its units are `u0` (front)
to `u2` (back). The facing prim carries `store:sku`, `store:slot_id`,
`store:quantity` and `store:capacity` attributes.

**Semantics.** Every stocked facing has a UsdSemantics `class` label equal to
its SKU, inherited by its units, so Replicator's semantic and instance
segmentation identify each product type and each unit. Structure has class
labels too: `floor`, `wall`, `ceiling`, `shelf`, `checkout`, `price_tag`,
`sign`, `light_fixture`, `cctv_camera`.

**Out of stock.** Facings can be empty (`out_of_stock_rate`, plus the ids in
`stocking.forced_empty`) or low (`low_stock_rate`: the front units are gone).
An empty facing keeps its prim (no units) and its price tag, as in a real store.

**Physics.** Store structure is static colliders (no rigid bodies). Products
are visual only by default; `products.physics: collider` gives each unit an
invisible box collider, `rigid` also makes them dynamic rigid bodies
(0.4 kg). Expect `rigid` to be slow with 12,000 units.

## Config

`config/store.yaml` (every key has a default in `sim/store/config.py`; unknown
keys are rejected):

| Section | Controls |
| --- | --- |
| `scene_id`, `seed` | name in the manifest; seed for every random choice |
| `store` | length, width, wall height, entrance width/height/position, ceiling, floor tile size, store name |
| `aisles` | aisle count and width, minimum width the checker enforces, where runs start, bays per run, bay width, category per aisle |
| `gondola` | height, shelf depth, board thickness, level heights, back panel, uprights |
| `endcaps` | which runs get an end-cap and its category |
| `stocking` | units per facing, facings per SKU block, gaps, out-of-stock and low-stock rates, forced-empty slot ids, position and yaw jitter |
| `products` | catalog file, whether YCB items are used (default no), physics mode |
| `robot_models`, `robots` | the model table file; which robots, their namespaces and spawn points |
| `checkout` | number of lanes, position, counter size |
| `lighting` | strip height, width, intensity, colour temperature, dome |
| `cctv` | default resolution, housings, the camera list (position, look_at, hfov, optional aisle) |
| `ros` | camera publish rate, robot state rate, domain id, topic prefix |
| `spawn_points` | id, x, y or aisle, yaw |
| `render` | the overhead and extra verification views, warm-up frames |
| `output` | stage path, output dir, map resolution |

`config/catalog.yaml` holds the categories (label, sign colour) and the SKUs.
A SKU is either a YCB object or a drawn shape (box, can, bottle, jug, roll)
with invented branding. Adding a SKU there is enough for the stocker to use it
on any shelf of its category where it fits.

## Outputs

| Path | Written by | What |
| --- | --- | --- |
| `usd/supermarket.usd` | launcher | the stage |
| `usd/products/*.usda`, `usd/tags/*.usda`, `usd/signs/*.usda`, `usd/textures/` | launcher | generated assets |
| `usd/vendor/ycb/` | `scripts/fetch_ycb.sh` | YCB models |
| `out/scene_manifest.json`, `out/inventory_ground_truth.json` | launcher, checker | the contract files ([CONTRACT.md](CONTRACT.md)) |
| `out/inventory.csv` | launcher, checker | every facing with slot pose, pick pose of the front-most unit, status, price |
| `out/map/store_map.{pgm,yaml}` | launcher, checker | Nav2 occupancy grid of the floor footprint, 5 cm |
| `out/verification.json` | launcher with `--render` / `--check-physics` | render paths, visible classes, collision results |
| `docs/media/renders/*.png` | launcher with `--render` | overhead, robot-eye, human-eye and CCTV frames, CCTV grid, semantic view |

## Code

```
sim/
  launch_supermarket.py  the app: build, verify, serve
  store/
    config.py            loads and validates the YAML                 (no Kit)
    layout.py            every box, facing, unit, light, camera       (no Kit)
    exports.py           manifest, inventory, occupancy map           (no Kit)
    shapes.py            meshes for drawn products, tags, signs       (no Kit)
    artwork.py           label, tag, sign and floor textures (Pillow) (no Kit)
    assets.py            per-SKU, tag and sign .usda files            (no Kit)
    scene.py             writes usd/supermarket.usd                   (pxr)
    frames.py            sensor frame rotations                       (no Kit)
    ros_graphs.py        ROS 2 graphs for every camera and lidar, /clock (Kit)
    robots.py            robot stage, standing check, ROS 2 ground truth (Kit)
    payloads.py          payload links, D1-T arm, sensor prims, RTX lidar (Kit)
    locomotion.py        Go2 walking policy runner and walk check     (Kit, torch)
    g1_loco/             G1 GR00T policy runner (walker.py, groot_policy.py) (Kit, NumPy)
    description.py       robot URDFs for /<ns>/robot_description      (no Kit)
    verify.py            renders, semantic check, collision probes    (Kit)
scripts/
  check_layout.py        layout checks without Isaac Sim; --write writes out/
  fetch_ycb.sh           downloads the YCB products
  import_d1.py           imports the D1-T URDF into usd/vendor/d1/     (Kit)
  run_sim.sh             launcher wrapper: ROS 2 environment, WebRTC endpoint
  cctv_relay.sh          JPEG republishers + WebSocket bridge (cctv-relay service)
  run_nav.sh             starts Nav2, RTAB-Map or exploration for one robot once /clock runs
  record_bridge_mcap.py  records everything the bridge serves into an MCAP file
  mcap_report.py         map snapshots, map-vs-reference numbers and CCTV frames from a recording
  lidar_latency.py       measures the lag between a lidar cloud's stamp and its pose, from a recording
docker/cctv-relay/       ROS 2 Jazzy image for the relay
docker/nav2/             ROS 2 Jazzy image with Nav2, RTAB-Map and explore_lite
docker/tools/            Python image for recordings (mcap, websockets, numpy, Pillow, ffmpeg)
nav2/                    launch files and parameters for Nav2, RTAB-Map and exploration
  tools/cloud_restamp.py republishes the lidar cloud with the stamp of the pose it was taken from
policy/go2_flat_terrain/ the Go2 walking policy (TorchScript) and its env.yaml
policy/groot_g1/         the G1 GR00T Balance and Walk policies (NumPy weights) and their config
ros/store_description/   robot meshes and URDF sources, laid out as a ROS package for the bridge
```

## Assets and licences

| Asset | Source | Licence |
| --- | --- | --- |
| YCB objects 002, 003, 004, 005, 006, 007, 008, 009, 010, 021 | YCB Object and Model Set (https://www.ycbbenchmarks.com), USD versions from the Isaac Sim 5.1 asset library `Isaac/Props/YCB/Axis_Aligned` | CC BY 4.0 (YCB); the USD conversions are NVIDIA Isaac Sim assets under the NVIDIA Isaac Sim license terms |
| Drawn products, tags, signs, floor | generated by `sim/store/artwork.py` and `shapes.py` | this project |
| Font | Pillow's bundled font, or DejaVu Sans Bold when the system has it | Pillow: MIT-CMU (bundled Aileron font: CC0); DejaVu: Bitstream Vera licence |
| Store geometry, lights, cameras | generated by `sim/store/layout.py` and `scene.py` | this project |
| Unitree D1-T arm (D1-550) URDF and STL meshes | https://github.com/lakminagamage/unitree_D1-T_arm_gazebo_simulation, commit 9b7dbbed23f9d01605e2ccb61e8deab4ff417ec6, `src/d1_550_description`; copied unmodified to `usd/vendor/d1_550_description` (`SOURCE.txt` there) | Unclear. The repository has no LICENSE file and GitHub reports none; its `package.xml` declares `BSD` with a placeholder maintainer. The meshes describe Unitree Robotics' D1-550. Check with the author and Unitree before redistributing or publishing renders |
| Lidar sensor profile | Isaac Sim 5.1 sensor asset `HESAI_XT32_SD10` (`Isaac/Sensors/HESAI/XT32_SD10`), referenced; every other emitter kept; its vendor housing mesh is hidden | NVIDIA Isaac Sim asset terms |
| G1 Balance and Walk policies | `policy/groot_g1` (`SOURCE.txt` there): NVIDIA GR00T-WholeBodyControl (https://github.com/NVlabs/GR00T-WholeBodyControl, commit `45c03fa`), decoupled whole-body-control policies for the G1; `g1_gear_wbc.yaml` is the repository's runtime config | weights: NVIDIA Open Model License (copy in `policy/groot_g1/`); `g1_gear_wbc.yaml`: Apache-2.0 |
| Go2 walking policy | `policy/go2_flat_terrain` (`SOURCE.txt` there): trained with Isaac Lab's Go2 flat-terrain velocity task and RSL-RL; weights from this team's earlier training run | Isaac Lab and RSL-RL: BSD-3-Clause; the weights carry no separate licence |
| Unitree Go2 URDF and meshes (`go2_description`) | https://github.com/unitreerobotics/unitree_ros, commit a3b70cae6fd4a82c0e1ece633d5c6f97e88c9d76, in `ros/store_description` (`SOURCE.txt` there) | BSD-3-Clause, Copyright 2016-2022 Unitree Robotics |
| RTAB-Map | ROS 2 Jazzy package `ros-jazzy-rtabmap-ros` 0.23, installed in `docker/nav2` | BSD-3-Clause |
| explore_lite (frontier exploration) | https://github.com/robo-friends/m-explore-ros2, commit 326cf8a0b487c34246bb8f3326afbcd69576dc60, built in `docker/nav2` | BSD (Copyright 2015-2016 Carlos Alvarez) |
| mcap, websockets (Python) | PyPI, installed in `docker/tools` | MIT; BSD-3-Clause |
| Nav2 | ROS 2 Jazzy packages `ros-jazzy-navigation2`, `ros-jazzy-nav2-bringup` 1.3.14, installed in `docker/nav2`; parameters derived from nav2_bringup's defaults | Apache-2.0 (most packages; a few are BSD or LGPL, per package) |
| Foxglove bridge, image_transport plugins | ROS 2 Jazzy packages `ros-jazzy-foxglove-bridge`, `ros-jazzy-image-transport-plugins`, installed in `docker/cctv-relay` | MIT; BSD-3-Clause |
| Unitree Go2, Unitree G1 (29 DoF, Dex3 hands) | Isaac Sim 5.1 asset library, `Isaac/Robots/Unitree/Go2/go2.usd` and `Isaac/Robots/Unitree/G1/g1.usd`, referenced, not copied | Unitree Robotics models under MPL-2.0 (`Isaac/Robots/Unitree/unitree-LICENSE.txt`, copyright Unitree Robotics); the USD conversions are NVIDIA Isaac Sim assets under the NVIDIA Isaac Sim license terms |

YCB items are off by default (`products.use_ycb: false`): their textures show
the real retail packaging the objects were scanned from (brand names and
logos), which should not appear in public video. With the default, every
product on the shelves is an invented brand. The robot bodies carry the
Unitree name, as the real robots do.
