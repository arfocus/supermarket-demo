# Supermarket robotics demo

A simulated supermarket where a small fleet of Unitree robots maps the store,
keeps its inventory, patrols it and fetches products. The demo is the source
for a series of short videos. Each episode shows one capability, and every
video is made from simulation and screen capture only.

| Episode | What it shows |
| --- | --- |
| 1. Scout | A Go2 explores and maps the store with SLAM, navigates with Nav2, detects products and builds the inventory |
| 2. Patrol | After-hours surveillance rounds on the CCTV cameras and the robots' own sensors |
| 3. Fetch | A mobile manipulator collects the items on a shopping list |
| 4. Operate | The three.js digital twin and fleet console: live state, commands, inventory |
| 5. CI/CD | Simulation regression tests that gate every change to the robot stack |
| 6. OTA | Staged software rollout to the fleet, with health checks and rollback |

![The store from a shopper's eye height](evidence/environment/human_eye_cinematic.png)

## A look at the demo

**The fleet console**, connected live to the simulation: the three.js twin of the store with the robots where Isaac Sim has them, the stock heatmap, the fleet and alerts panels, and the eight CCTV feeds streamed from Isaac Sim.

![Fleet console with the 3D twin and live Isaac Sim CCTV](evidence/dashboard/live_operations.png)

**The CCTV wall**: the eight store cameras, streamed live from Isaac Sim into the dashboard.

![Live CCTV wall](evidence/dashboard/live_cctv_wall.png)

| Inventory: every facing with its SKU, shelf, level and slot | The CCTV views rendered by Isaac Sim |
| --- | --- |
| ![Inventory panel](evidence/dashboard/inventory.png) | ![CCTV grid](evidence/environment/cctv_grid.png) |

**Videos** (in the project's Google Drive evidence folder; team access needed):
- [The scout explores and maps the whole store on its own](https://drive.google.com/file/d/1QFSl75f8ftXGxmb7VEFu6HubTNPuVVsJ/view) (six CCTV cameras, 4× speed)
- [The scout drives to a Nav2 goal down aisle 2](https://drive.google.com/file/d/1JhxgeFs9kx2wZxqc0hboCgiNYJt_qnos/view) (CCTV camera 5)
- [The G1 walks and turns in aisle 1](https://drive.google.com/file/d/1b4KRHeORz5CeZACyTiR9rei1JhvT9onS/view)

## Repository layout

```
supermarket-demo/
├── README.md             this file
├── isaac_sim/            the simulation: Isaac Sim store, robots, ROS 2 graph, SLAM and Nav2
│   ├── config/           store layout, product catalogue, robot models, payloads
│   ├── sim/              stage builder and launcher (sim/store/*), G1 locomotion (sim/store/g1_loco/)
│   ├── nav2/             launch files and parameters for RTAB-Map, Nav2 and frontier exploration
│   ├── docker/           images for the CCTV relay + foxglove_bridge, Nav2/SLAM, and tools
│   ├── policy/           walking policies: Go2 (Isaac Lab RL), G1 (NVIDIA GR00T whole-body control)
│   ├── ros/              robot descriptions published on ROS 2 (Unitree Go2 URDF and meshes)
│   ├── usd/              generated stage, product, sign and texture assets
│   ├── scripts/          run, check, record and measure scripts
│   ├── out/              generated contracts: scene manifest, inventory ground truth, 2D map
│   ├── docs/             architecture notes and renders
│   ├── compose.yml       services: isaac-sim, cctv-relay, slam, nav2, explore
│   ├── CONTRACT.md       topics, frames, rates, DDS setup: the interface every other part uses
│   └── README.md         how to build, run and check the simulation
├── twin_dashboard/       digital twin and fleet console (FastAPI server + React/three.js web app)
│   ├── server/           twin_server: scene, robot state, inventory; ROS 2 or Foxglove WebSocket source
│   ├── web/              React + Vite + Tailwind + three.js; robot models in web/public/robots/
│   ├── config/           mock, supermarket_mock, sim (bridge) and sim_dds sources
│   ├── fixtures/         a copy of isaac_sim/out/ so mock mode runs without the sim host
│   ├── tools/            a local foxglove_bridge for DDS-only setups
│   └── scripts/          run.sh, stop.sh, fetch_scene.sh, screenshot helpers
├── video/                episode videos: storyboard, Foxglove layouts, capture and edit pipeline
│   ├── storyboard/       one YAML file per episode: shots, durations, overlay text
│   ├── foxglove/         Foxglove Studio layouts used in the captures
│   ├── scripts/          record (MCAP from the bridge), capture (Foxglove, dashboard), compose (ffmpeg)
│   ├── work/             recordings and frames (git-ignored)
│   └── out/              rendered episodes (git-ignored)
├── evidence/             screenshots, clips and check results that back each finished ticket
└── scripts/
    ├── sim_sync.sh       copy isaac_sim/ to and from the sim host
    └── sim.env.example   sim host settings template (copy to scripts/sim.env, git-ignored)
```

## How the parts fit together

```
 sim host (GPU)                                       workstation
┌──────────────────────────────────────┐           ┌───────────────────────────────┐
│ Isaac Sim 5.1: store, CCTV, robots   │  ROS 2    │ twin_dashboard  :8090         │
│   RL walking policies (Go2, G1)      │  over the │   CCTV wall, 3D twin,         │
│ RTAB-Map SLAM + Nav2 + explore_lite  │──bridge──▶│   fleet console, inventory    │
│ cctv-relay: JPEG + foxglove_bridge   │  :8790    │ Foxglove Studio               │
│   (WebSocket :8790)                  │           │ video pipeline (MCAP → mp4)   │
└──────────────────────────────────────┘           └───────────────────────────────┘
```

- **Isaac Sim** runs on a machine with an RTX GPU (16 GB is enough). It builds
  the store from `isaac_sim/config/` and a seed, so the same config always
  gives the same store.
- **ROS 2 Jazzy**, domain 78, Fast DDS. Everything leaves the sim host through
  one foxglove_bridge WebSocket on port 8790. The bridge carries compressed
  camera images, lidar, TF, maps, costmaps, plans and robot descriptions. It
  accepts goals and velocity commands from clients.
- **`isaac_sim/CONTRACT.md`** is the interface. The dashboard and the video
  pipeline depend on its topic names and on the files in `isaac_sim/out/`
  (`scene_manifest.json`, `inventory_ground_truth.json`, `map/`).
- **The dashboard** runs anywhere. In mock mode it needs no simulator; in sim
  mode it connects to the bridge.

## The robots

| Name | Robot | Payload | Role |
| --- | --- | --- | --- |
| `go2_01` | Unitree Go2 | 360° camera ring + lidar | Scout: mapping, inventory, patrol. Runs SLAM and Nav2 |
| `go2_02` | Unitree Go2 | Unitree D1-T arm + wrist camera | Manipulation |
| `go2_03` | Unitree Go2 | Tote | Carrying |
| `g1_01` | Unitree G1 (29 DoF, Dex3 hands) | — | Humanoid; walks with the GR00T policies |

All Go2s walk with the same Isaac Lab flat-terrain RL policy on
`/<name>/cmd_vel`. The G1 walks with NVIDIA's pretrained GR00T Balance and
Walk policies, run sim-to-sim without retraining.

## Running it

On the sim host, in the deployed copy of `isaac_sim/`:

```bash
docker compose up -d isaac-sim                                            # build the store and serve it
docker compose --profile relay --profile nav up -d cctv-relay slam nav2   # bridge, SLAM, Nav2 for go2_01
docker compose --profile explore up -d explore                            # optional: autonomous exploration
docker compose --profile relay --profile nav --profile explore down       # stop everything
```

On the workstation:

```bash
cd twin_dashboard
scripts/run.sh store --background                                   # mock mode, no simulator needed
TWIN_BRIDGE_URL=ws://<sim host>:8790 scripts/run.sh sim --background  # live mode against the bridge
scripts/stop.sh
```

Open <http://localhost:8090>. In Foxglove Studio, connect to
`ws://<sim host>:8790` and publish a pose on `/go2_01/goal_pose` to send the
scout somewhere. `isaac_sim/README.md`, `twin_dashboard/README.md` and
`video/README.md` have the details, the checks and the measured results.

## Working on the simulation

`isaac_sim/` in this repository is the source of truth. The sim host runs a
deployed copy, and `scripts/sim_sync.sh` moves changes between the two:

```bash
cp scripts/sim.env.example scripts/sim.env   # once: fill in SIM_HOST and SIM_DIR
scripts/sim_sync.sh diff                     # what a push would change
scripts/sim_sync.sh push                     # workstation → sim host
scripts/sim_sync.sh pull                     # sim host → workstation, after editing there
```

Some files stay on the sim host and are never synced or committed: MCAP
recordings (several GB each), downloaded vendor assets in `usd/vendor/`
(`scripts/fetch_ycb.sh` and `scripts/import_d1.py` fetch them), Isaac Sim logs
and `.env`.

## Rules for this project

- **No machine addresses in tracked files.** Call it "the sim host" and keep
  its address in `scripts/sim.env` or `.env`, which are git-ignored. The
  dashboard masks addresses in its own UI.
- **Videos show real data only.** Every Foxglove view comes from the running
  simulation and robot stack: SLAM maps, Nav2 costmaps and plans, real
  detections. No scripted or synthetic topics. If a piece of the stack does not
  exist yet, the shot waits. `video/scripts/make_rehearsal.py` makes
  placeholder topics for pipeline tests and is never used in a published video.
- **Foxglove appears as Foxglove.** Captures keep the app's own interface in
  frame: toolbar, panel headers, topic list, playback bar. They come from MCAP
  playback, so no connection address shows in the title bar.
- **Brand-free shelves.** Products are invented brands drawn by
  `isaac_sim/sim/store/artwork.py`. The YCB objects, which show real retail
  packaging, are off by default.
- **Evidence for every finished ticket.** Each ticket closes with
  screenshots, clips or check output in `evidence/` and with instructions to
  reproduce it. Work is tracked in the RD Jira project.

## Licences and open questions

- Unitree Go2 and G1 models: Unitree Robotics. The Isaac Sim USD conversions
  are under MPL-2.0 and NVIDIA's Isaac Sim terms. The Go2 URDF and meshes are
  from `unitree_ros`, BSD-3-Clause.
- G1 policies: NVIDIA GR00T-WholeBodyControl. The weights are under the NVIDIA
  Open Model License (a copy is in `isaac_sim/policy/groot_g1/`); the config is
  Apache-2.0.
- Go2 policy: trained with Isaac Lab and RSL-RL (both BSD-3-Clause).
- **The D1-T arm model's licence is unclear.** Its source repository has no
  licence file. Settle this before any public video shows the arm.
- The full table of assets, sources and licences is in `isaac_sim/README.md`.

## Known limitations

- The scout's odometry is the simulator's exact pose, so SLAM never has drift
  to correct.
- With the G1 free to walk, the simulator runs at about half real time. With
  the G1 anchored it runs at about real time.
- Live CCTV through the dashboard shows 1–2 frames per second per camera when
  all eight cameras stream at once.
- Foxglove under a virtual display renders in software.
