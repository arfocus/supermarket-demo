# Supermarket scene: interface contract

What this subproject publishes for other tools (dashboards, digital twins,
robot stacks). Everything here is produced from `config/store.yaml` and its
seed. Rebuilding with the same config gives byte-identical JSON.

If anything below changes, this file changes in the same edit.

## Frames and units

- One frame, `map`: the store floor. +x runs from the entrance wall to the back
  wall, +y is to the left when facing +x, +z is up. The origin is on the floor
  at the inner face of the entrance wall, halfway across the store.
- Metres for lengths, radians for `yaw` fields, degrees only where a field name
  says `_deg`. Quaternions are `[x, y, z, w]`.

## Files

All files live in `out/` of this subproject, written by every build
(`sim/launch_supermarket.py`) and by `scripts/check_layout.py --write`.
Remote consumers read them over SSH from the sim host.

| File | Content |
| --- | --- |
| `out/scene_manifest.json` | store geometry, shelves, cameras, spawn points |
| `out/inventory_ground_truth.json` | one entry per shelf facing |
| `out/inventory.csv` | the same facings, flat, with pick poses and stock status |
| `out/map/store_map.pgm`, `store_map.yaml` | Nav2 map_server occupancy grid of the floor footprint |
| `out/verification.json` | results of the last `--render` / `--check-physics` run |

### `scene_manifest.json`

```jsonc
{
  "scene_id": "supermarket_v1",       // config scene_id
  "seed": 7,
  "units": "m",
  "frame_id": "map",
  "bounds": {"min": [x, y, z], "max": [x, y, z]},   // outer faces of the walls, floor to wall top
  "walls": [{"id": "back", "start": [x, y], "end": [x, y], "height": 4.0}],
      // wall centre lines; the front wall is two segments either side of the entrance
  "aisles": [{"id": "A1", "category": "beverages", "polygon": [[x, y], ...]}],
      // clear floor between the two shelf fronts, counter-clockwise
  "endcaps": [{"id": "E1", "category": "beverages", "polygon": [[x, y], ...]}],
      // end-cap shelf footprints at the entrance end of a gondola run
  "shelves": [{
      "id": "A1-L-B03",               // <aisle or end-cap>-<side>-B<bay>
      "aisle_id": "A1",               // "A<n>" for aisles, "E<run>" for end-caps
      "pose": {"position": [x, y, 0.0], "yaw": rad},
          // floor centre of the bay's shelf footprint; yaw is the direction the shelf faces
      "size": [l, w, h],              // along the shelf, depth, height
      "levels": 5,
      "level_heights": [0.12, ...],   // board-top heights, level 1 first
      "slots_per_level": [13, 13, 14, 15, 13]   // a list: facings differ per level
  }],
  "cameras": [{
      "id": "cam04", "name": "Aisle 1",
      "pose": {"position": [x, y, z], "quat_xyzw": [x, y, z, w]},
          // camera body frame: +x along the optical axis, +z up (REP 103 camera_link)
      "quat_xyzw_optical": [x, y, z, w],   // optical frame: +z forward, +x right, +y down
      "frame_id": "cam04_optical",         // header.frame_id of its images
      "look_at": [x, y, z],
      "hfov_deg": 85.0, "width": 1280, "height": 720,
      "image_topic": "/store/cctv/cam04/image_raw",
      "camera_info_topic": "/store/cctv/cam04/camera_info",
      "prim_path": "/World/CCTV/cam04/Camera"
  }],
  "spawn_points": [{"id": "start", "position": [x, y, 0.0], "yaw": rad}],
  "robots": [{
      "id": "go2_01", "namespace": "go2_01",
      "model": "unitree_go2",          // "unitree_go2" | "unitree_g1"
      "kind": "quadruped",             // "quadruped" | "humanoid"
      "payload": "scout_360",          // "scout_360" | "manipulator_d1" | "carrier_tote" | null
      "spawn_point": "start",          // an id from spawn_points
      "prim_path": "/World/Robots/go2_01",
      "base_frame": "go2_01/base_link",
      "odom_topic": "/go2_01/odom", "joint_states_topic": "/go2_01/joint_states",
      "sensors": [{
          "id": "front",               // unique within the robot
          "type": "camera",            // "camera" | "lidar" | "imu"
          "topic": "/go2_01/cameras/front/image_raw",
          "camera_info_topic": "/go2_01/cameras/front/camera_info",   // cameras only
          "frame_id": "go2_01/camera_front_optical",  // header.frame_id of the messages
          "link_frame": "go2_01/camera_front_link",   // cameras only: +x along the optical axis
          "parent_frame": "go2_01/base_link",
          "pose": {"position": [x, y, z], "quat_xyzw": [x, y, z, w]},
              // pose of link_frame (cameras) or frame_id (lidar, imu) in parent_frame;
              // absent when "dynamic" is true
          "dynamic": false,            // true: on a moving arm link, pose only on /tf
          "hz": 10,
          "width": 1280, "height": 720, "hfov_deg": 115,   // cameras only
          "model": "HESAI_XT32_SD10", "channels": 16       // lidar only
      }]
  }],
  "ros": {"distro": "jazzy", "domain_id": 78, "rmw_implementation": "rmw_fastrtps_cpp",
          "clock_topic": "/clock", "publish_hz": 5.0, "robot_state_hz": 50.0,
          "render_hz": 10.0, "ground_truth_tf": true},
  "files": {"usd": "usd/supermarket.usd", "usd_with_robots": "usd/supermarket_robots.usd",
            "inventory": "inventory_ground_truth.json", "map_yaml": "map/store_map.yaml"}
}
```

Sides: walking along an aisle towards +x, `L` is the shelf on the left (+y),
`R` the one on the right. End-caps face the entrance and use side `F`.

### `inventory_ground_truth.json`

A JSON list, one entry per facing (a column of units of one SKU, front to back):

```jsonc
{
  "sku": "BEV-COLA-355",          // planned SKU; kept when the facing is empty
  "name": "Fizz Cola 355 ml",
  "category": "beverages",
  "aisle_id": "A1",               // or "E<run>" for an end-cap
  "shelf_id": "A1-L-B03",         // matches scene_manifest shelves[].id
  "level": 2,                     // 1 = base deck
  "slot": 4,                      // facing number on that level, counted towards +x
                                  // (end-caps: from +y to -y)
  "position": [x, y, z],          // base centre of the front unit position, on the board
  "empty": false,                 // true = out of stock: the shelf tag is there, the product is not
  // fields beyond the required set:
  "slot_id": "A1-L-B03-S2-P04",
  "quantity": 3, "capacity": 3,   // units present / units the facing holds
  "prim_path": "/World/Products/A1/A1_L_B03_S2_P04__BEV_COLA_355"
}
```

A facing with `0 < quantity < capacity` is "low stock": its front units are
missing, so the first product sits further back than `position`.

## ROS 2

Published by the simulator (`docker compose up`):

| Topic | Type | Rate |
| --- | --- | --- |
| `/store/cctv/<camera_id>/image_raw` | `sensor_msgs/msg/Image`, `rgb8`, `width` x `height` of the camera | `ros.publish_hz`, default 5 Hz |
| `/store/cctv/<camera_id>/camera_info` | `sensor_msgs/msg/CameraInfo`, plumb_bob, zero distortion | same |
| `/clock` | `rosgraph_msgs/msg/Clock` | `ros.robot_state_hz`, default 50 Hz (with no robots configured: once per rendered frame) |
| `/<ns>/odom` | `nav_msgs/msg/Odometry` | `ros.robot_state_hz`, default 50 Hz |
| `/<ns>/joint_states` | `sensor_msgs/msg/JointState` | same |
| `/<ns>/imu` | `sensor_msgs/msg/Imu` (every Go2) | 50 Hz (`imu.hz` in robot_models.yaml) |
| `/<ns>/robot_description` | `std_msgs/msg/String`, URDF, transient local (every Go2) | once at start |
| `/<ns>/cameras/{front,left,right,rear}/image_raw`, `.../camera_info` | Image `rgb8` 1280 x 720, CameraInfo (scout payload) | 10 Hz |
| `/<ns>/lidar/points` | `sensor_msgs/msg/PointCloud2` (scout payload) | 10 Hz, one revolution per message |
| `/<ns>/wrist_camera/image_raw`, `.../camera_info` | Image `rgb8` 640 x 480, CameraInfo (manipulator payload) | 10 Hz |
| `/tf` | `tf2_msgs/msg/TFMessage`: per robot `map` -> `<ns>/odom` (only when `ros.ground_truth_tf`; by default RTAB-Map publishes it, see "Navigation"), `<ns>/odom` -> `<ns>/base_link` (when `ros.odom_tf`), `<ns>/base_link` -> each link of its description, and `<ns>/base_link` -> each sensor on a moving arm link | `ros.robot_state_hz` |
| `/tf_static` | `tf2_msgs/msg/TFMessage`, transient local: `<ns>/base_link` -> each body- or payload-fixed sensor link, each camera link -> its optical frame | once at start |
| `/<ns>/tf`, `/<ns>/tf_static` | the same transforms, only that robot's, for consumers that remap `/tf` into the namespace (the store's own Nav2 uses the global `/tf`) | as above |

Subscribed by the simulator:

| Topic | Type | What it does |
| --- | --- | --- |
| `/<ns>/cmd_vel` (every Go2) | `geometry_msgs/msg/Twist`, body frame: `linear.x`, `linear.y` (m/s), `angular.z` (rad/s) | drives the walking policy; see "Walking" |

Published by the relay (`docker compose --profile relay up cctv-relay`, on the sim host):

| Topic | Type | Rate |
| --- | --- | --- |
| `<image_topic>/compressed`, for every CCTV and robot camera | `sensor_msgs/msg/CompressedImage`, `format: "rgb8; jpeg compressed bgr8"`, quality 80 | same as the raw topic |

- Camera ids, resolutions and poses are in `scene_manifest.json` `cameras[]`.
  Default: `cam01` .. `cam08`, 1280 x 720.
- Stamps are simulation time (the `/clock` time base); the simulator paces
  itself to wall-clock time, so simulation time advances at real-time rate.
  `header.frame_id` is `<camera_id>_optical`. No TF is published; take camera
  poses from the manifest.
- Distro: ROS 2 Jazzy (the Jazzy libraries bundled with Isaac Sim 5.1's
  `isaacsim.ros2.bridge`; the relay uses the `ros:jazzy-ros-base` image).
- RMW: `rmw_fastrtps_cpp` (Fast DDS), default QoS of the Isaac Sim publishers
  (reliable, keep last).
- `ROS_DOMAIN_ID=78`. `ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET`; never
  `LOCALHOST`, and `ROS_LOCALHOST_ONLY` is not set. All containers use host
  networking, so DDS traffic is on the sim host's LAN interface.
- No custom DDS XML profile. The one Fast DDS setting used is
  `FASTDDS_BUILTIN_TRANSPORTS=UDPv4` in the relay container (see below).

### Robots

One entry per robot in `scene_manifest.json` `robots[]`; `<ns>` is its
`namespace`. Default: `go2_01`, `go2_02`, `go2_03` (Unitree Go2s with
payloads) and `g1_01` (Unitree G1).

- `odom`, `joint_states` and the TF below are ground truth read from the
  simulation, not estimates.
- `odom`: `header.frame_id` is `map`, `child_frame_id` is `<ns>/base_link`.
  Pose in `map`; twist in `<ns>/base_link`, as nav_msgs/Odometry specifies.
  Covariances are zero. (The TF tree has an `<ns>/odom` frame in between; the
  topic keeps its `map` pose so a viewer can place the robot from it alone.)
- `<ns>/base_link` is the asset's body link: `base` on the Go2, `pelvis` on
  the G1.
- `joint_states`: `header.frame_id` is empty; position (rad) and velocity
  (rad/s) for every joint of the articulation, effort empty. Names are the
  URDF joint names: `FL_hip_joint` ... `RR_calf_joint` for a Go2 (12), plus
  `Joint1` ... `Joint6`, `Joint_L`, `Joint_R` for the D1-T arm on `go2_02`;
  `left_hip_pitch_joint` ... `right_hand_thumb_2_joint` for the G1 (43).
- `robot_description`: Unitree's Go2 URDF, adapted to the store's frames: the
  root link is `<ns>/base_link`, every other link and joint is `<ns>/<name>`,
  only links that exist in the simulation are kept, and a payload with a link
  of its own (perception kit, tote) is added from its shapes. Mesh URIs are
  `package://store_description/meshes/go2/*.dae`; the Foxglove bridge serves
  them (asset fetching). Every link's pose is on `/tf` from the simulation, so
  a viewer draws the model as it moves without a robot_state_publisher. The
  D1-T arm is not in `go2_02`'s description yet; the G1 has none.
- The G1 stands free and walks on `/g1_01/cmd_vel` with NVIDIA's GR00T
  whole-body-control policies (see "Walking"). With `fixed_base: true` in
  `config/robot_models.yaml` its pelvis is bolted to the world instead, and
  `/g1_01/cmd_vel` is not subscribed.

### Walking

Every Go2 walks with a learned velocity policy (see the README). It follows
`/<ns>/cmd_vel`:

- A command is held for 0.5 s; with no new message the robot stops.
- Speeds are clipped to 1.0 m/s and 1.5 rad/s. A non-zero linear speed below
  0.15 m/s is raised to 0.15 m/s, and a pure turn below 0.4 rad/s to 0.4 rad/s:
  the gait ignores smaller commands.
- With no command for 0.25 s the legs go back to stiff standing drives at the
  default pose, so an idle robot does not creep.
- Measured (0.5 m/s straight, 0.6 rad/s on the spot, ground truth): linear
  speed 97-105 % of command, yaw 70-72 %, about 0.78 m of drift to the left
  over 5 m open loop.

The G1 (`g1_01`) follows `/g1_01/cmd_vel` too (geometry_msgs/Twist in the
pelvis frame: `linear.x`, `linear.y`, `angular.z`):

- A command is held for 0.5 s; with no new message it stops, and after 0.3 s
  of zero command the Balance policy holds it standing.
- Limits: 0.6 m/s forward and back, 0.3 m/s sideways, 0.8 rad/s. Non-zero
  commands below 0.15 m/s or, turning on the spot, 0.3 rad/s are raised to
  those.
- After a stop from 0.4 m/s it coasts about 0.17 m.
- For 2 s after the simulation starts, the Walk policy holds the landing from
  the 0.80 m spawn height.

### Navigation (`go2_01`)

`go2_01` maps the store with RTAB-Map and navigates on that map with Nav2;
frontier exploration can drive it through the whole store on its own. All of
it runs in the `nav2` image, every node in `/go2_01`, on the global `/tf`.

| Service (compose) | What it runs |
| --- | --- |
| `slam` (profile `nav`) | RTAB-Map 0.23: maps from `/go2_01/lidar/points_restamped` and the leg odometry on TF; publishes `map -> go2_01/odom` and `/go2_01/map`. Starts from an empty map. |
| `nav2` (profile `nav`) | Nav2 1.3.14 on RTAB-Map's live map (`MAP_SOURCE=slam`, the default), or on the store map with its own map_server (`MAP_SOURCE=static`, then set `ros.ground_truth_tf: true`) |
| `explore` (profile `explore`, on demand) | explore_lite: sends the nearest promising frontier as a NavigateToPose goal until none is left, then returns the robot to its start |

| Topic | Type | Direction |
| --- | --- | --- |
| `/go2_01/goal_pose` | `geometry_msgs/msg/PoseStamped`, `header.frame_id: "map"`, z ignored; stamp may be 0 | in: go to this pose (NavigateToPose); a new goal replaces the running one |
| `/go2_01/navigate_to_pose/_action/status` | `action_msgs/msg/GoalStatusArray` | out: 2 executing, 4 succeeded, 5 canceled, 6 aborted |
| `/go2_01/map` | `nav_msgs/msg/OccupancyGrid`, frame `map`, 0.05 m, transient local; -1 unknown, 0 free, 100 occupied | out: RTAB-Map's map, about once a second; it grows as the robot explores |
| `/go2_01/lidar/points_restamped` | `sensor_msgs/msg/PointCloud2`, the scout lidar cloud | out, from the `slam` service: `/go2_01/lidar/points` with its stamp moved one render frame later, RTAB-Map's input |
| `/go2_01/global_costmap/costmap`, `/go2_01/local_costmap/costmap` | `nav_msgs/msg/OccupancyGrid` (local in `go2_01/odom`, 5 x 5 m) | out, 1 Hz and 2 Hz |
| `/go2_01/global_costmap/published_footprint`, `/go2_01/local_costmap/published_footprint` | `geometry_msgs/msg/PolygonStamped` | out |
| `/go2_01/plan` | `nav_msgs/msg/Path`, frame `map` | out: global plan |
| `/go2_01/received_global_plan`, `/go2_01/lookahead_point`, `/go2_01/lookahead_collision_arc` | Path, PointStamped, Path | out: the controller's local plan (regulated pure pursuit) |
| `/go2_01/cmd_vel_nav`, `/go2_01/cmd_vel` | `geometry_msgs/msg/Twist` | out: controller output, and the collision monitor's output that drives the robot |
| `/go2_01/explore/frontiers` | `visualization_msgs/msg/MarkerArray` | out, while exploring: the frontiers explore_lite sees |

- Frames: `map` is the store's frame. Each robot's `odom` frame sits at the
  store origin (`ros.odom_origin: store`) and RTAB-Map starts its map at the
  first odom pose, so the SLAM map and the store's `map` coincide: goals in
  `map` mean the same place with or without SLAM. RTAB-Map corrects
  `map -> go2_01/odom` as it closes loops.
- Odometry: `go2_01/odom -> go2_01/base_link` is the simulator's leg
  odometry, which is ground truth (no drift). RTAB-Map keeps the odometry
  links and closes loops by proximity with lidar ICP, accepting a loop
  closure only when it corrects the odometry by at most 0.1 m and 0.02 rad.
- The lidar cloud has only x, y, z (no ring, intensity or per-point time), so
  scans are not deskewed: at 0.45 m/s a 0.1 s revolution skews by at most
  4.5 cm, and turning at 0.8 rad/s it sweeps 4.6°. Each cloud is stamped one
  render frame (1 / `ros.render_hz`) before the sensor pose its points are in.
  The `slam` service republishes it with the corrected stamp on
  `/<ns>/lidar/points_restamped` (`nav2/tools/cloud_restamp.py`), and RTAB-Map
  reads that topic.
- Goal tolerance 0.25 m, 0.5 rad. Controller: regulated pure pursuit,
  0.45 m/s, turning on the spot (0.8 rad/s) when the path heading is more
  than 0.6 rad off. Costmaps: the map plus the scout lidar for obstacles
  0.10-1.9 m above the floor; 0.70 m inflation (cost scaling 3.0); the global costmap keeps
  unknown space, and plans may cross it. The collision monitor stops only
  motion that would bring the footprint into a lidar point within 1.2 s.
- `/<ns>/mission` (std_msgs/String) is not served: nothing in the store
  subscribes to it yet. A zero `Twist` on `/<ns>/cmd_vel` stops the robot for
  0.5 s, but does not cancel a running Nav2 goal, which resumes commanding.
- No behaviour-tree log topic: this Nav2 build publishes none. The
  navigator's progress is in `/rosout` (node `go2_01.bt_navigator`).

### Robot sensors, frames and timestamps

The fleet (default): `go2_01` with `scout_360`, `go2_02` with `manipulator_d1`,
`go2_03` with `carrier_tote`, `g1_01` with no payload. `robots[].sensors` in the
manifest is the authoritative list.

Frame tree of one Go2 (every frame name is prefixed with `<ns>/`):

```
map ── odom ── base_link                  /tf (map -> odom: RTAB-Map, or the sim with ros.ground_truth_tf; odom -> base_link: ros.odom_tf)
                 ├── <leg and payload links>   /tf (live link poses)
                 ├── imu_link                  /tf_static
         ├── camera_{front,left,right,rear}_link ── camera_*_optical   /tf_static
         ├── lidar_link                   /tf_static
         └── wrist_camera_link ── wrist_camera_optical   /tf (live) + /tf_static
```

- `base_link` is the Go2 asset's `base` body. It is published under that name,
  so the robot's tree is a single tree rooted at `<ns>/base_link`.
- Camera images carry the optical frame (`z` forward, `x` right, `y` down);
  the `_link` frame has `x` forward and `z` up.
- `lidar_link` is the lidar's origin, `x` forward, `z` up. The cloud has fields
  `x, y, z` (float32, 12-byte points) in `lidar_link`; it has no intensity,
  ring or per-point time fields, and points are not motion compensated.
- The Go2's leg links and its payload link are on `/tf` from the simulation
  (`<ns>/FL_hip`, `<ns>/perception_kit`, ...). The D1-T arm's links are not;
  its `base_link` is fixed at (-0.02, 0, 0.057) in the Go2's `base_link`.
- IMU: ground truth from the base link's motion, no noise or bias: orientation
  in `map`, angular velocity and specific force (acceleration minus gravity)
  in `imu_link`. At rest it reads about +9.81 m/s^2 on z.
- Every stamp (images, clouds, odom, joint states, IMU, TF) is simulation time,
  the time base of `/clock`. Run consumers with `use_sim_time: true`; no
  restamping is needed. The simulator runs paced to wall-clock time.
- For a SLAM stack that publishes `map -> odom` itself, set
  `ros.ground_truth_tf: false`; if it also publishes `odom -> base_link`, set
  `ros.odom_tf: false`. `/<ns>/odom` (ground truth, frame `map`) and every
  sensor and link frame stay published.

Lidar model: Isaac Sim 5.1 ships no 16-channel lidar. The scout uses the
`HESAI_XT32_SD10` sensor asset with every other emitter kept: 16 channels from
+15 to -15 deg in 2 deg steps, 360 deg, 10 Hz, 0.18 deg azimuth step, about
30,000 points per revolution.

### Subscribing from another host

Three ways, best first for a dashboard:

1. **WebSocket (recommended across the network).** The relay runs
   foxglove_bridge on TCP port **8790** (`FOXGLOVE_PORT`), WebSocket
   subprotocol `foxglove.sdk.v1`. It serves a whitelist: `/clock`, `/tf`,
   `/tf_static`, `/rosout`, every `.../compressed` image and `camera_info`,
   and per robot `odom`, `joint_states`, `imu`, `lidar/points`,
   `robot_description` and every Nav2 topic in the table above (raw images
   stay on the sim host). Clients may publish (client-publish capability, JSON
   or CDR) only on `/<ns>/goal_pose`, `/<ns>/cmd_vel` and `/<ns>/mission`. Mesh
   files for the robot descriptions come through the bridge's asset fetching.
   Subscribe to the `.../image_raw/compressed` channels for video. Works over Wi-Fi and through anything
   that passes TCP.
2. **DDS, compressed.** Same `ROS_DOMAIN_ID=78`, any Jazzy RMW that talks to
   Fast DDS, subscribe to `.../image_raw/compressed`. If multicast does not
   pass between the hosts (common on Wi-Fi), set
   `ROS_STATIC_PEERS=<sim host address>` on the subscriber. Host firewalls must
   pass UDP 7400 + 250 x 78 and up (domain 78: ports 26900-27000).
3. **DDS, raw.** Only on a wired link: one 1280 x 720 rgb8 frame is 2.76 MB, so
   eight cameras at 5 Hz is about 110 MB/s.

Measured between the sim host and another host on the same LAN, both on Wi-Fi,
with all eight cameras publishing at 5 Hz (robot rows: measured at 30 Hz with two robots, before the default became 50 Hz):

| Path | Result |
| --- | --- |
| WebSocket, one compressed camera | 4.90 Hz, about 89 KB a frame |
| DDS compressed (static peer), two cameras at once | 2.73 and 2.55 Hz, 67 and 170 KB a frame |
| DDS raw (static peer) | camera_info about 3 Hz; 1 image in 40 s: unusable |
| DDS with multicast only, no static peer | not discovered |
| On the sim host, relay output | 5.00-5.03 Hz on every camera checked |
| On the sim host, full fleet serving (4 robots, 8 CCTV, 4 scout cameras, wrist camera, lidar) | scout cameras, wrist camera, lidar 10.0-10.5 Hz; CCTV 5.0 Hz; odom, joint_states 30.5 Hz; imu 58-59 Hz; `/tf` 28.5 Hz |
| Robot topics on the sim host (`odom`, `joint_states` for both robots, `/tf`, `/clock`) | 29.9-30.1 Hz each |
| Robot topics over WebSocket (`odom`, `joint_states` for both robots, `/tf`) | 29.5-29.7 Hz each |
| Robot topics over DDS (static peer), `odom` and `joint_states` for both robots | 28.5-29.0 Hz each |
| Nav2 goals sent as JSON PoseStamped through the WebSocket from another host | 7 goals, all succeeded (0.07-0.22 m from the goal), one more replaced by a newer goal as intended; costmaps, plans, footprint, odom and goal status all received over the WebSocket |

A wired link has not been measured.

### Same host, other containers

Fast DDS uses shared memory between participants it believes are on the same
host. Containers that do not share `/dev/shm` with the simulator discover its
topics but receive no data. Give such containers
`FASTDDS_BUILTIN_TRANSPORTS=UDPv4` (as the relay does) or `--ipc=host`.

## Changing things

- Rates and sizes: `ros.render_hz` (every camera and lidar renders at this
  rate), `ros.publish_hz` (CCTV), `cctv.width` / `height`, and `hz`, `width`,
  `height` of each sensor in `config/payloads.yaml`. Every sensor rate must
  divide `render_hz`. GPU memory on the RTX 5070 Ti host (16 GB): 3.8 GB for
  the 8 CCTV cameras alone; 4.5 GB serving everything (8 CCTV, 4 scout
  cameras, wrist camera, lidar, 4 robots, viewport stream), about 90 % GPU load.
- Domain: `ROS_DOMAIN_ID` in the environment of `docker compose` (both
  services read it); `ros.domain_id` in the config is what the manifest reports,
  so change both together.
