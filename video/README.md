# Demo video pipeline

Builds the short robotics demo videos (simulation and screen capture only) from a
storyboard. One command records or reuses the captures, renders every segment with
the same text style, crossfades them and writes two masters:

- `out/<ep>_<version>_16x9.mp4`: 1920x1080, H.264, for slides and the web
- `out/<ep>_<version>_4x5.mp4`: 1080x1350, H.264, for the LinkedIn feed
- `out/<ep>_<version>_contact.png`: one row per segment (16:9 and 4:5 frame, tags, hints)

```bash
FFENV=/path/to/ffenv SIM_HOST_ADDR=<sim host address> scripts/build.sh ep1
```

Edit `storyboard/ep1.yaml` and run the same command again. Captures are cached in
`work/clips/` and redone only when their `sources:` entry changes.

| Option | Effect |
| --- | --- |
| `--record` | record a new real MCAP from the sim host's foxglove_bridge first |
| `--sync-layout` | re-import `foxglove/Ep1 Scout.json` into the Foxglove account (also sets Dark) |
| `--recapture [id ...]` | redo every capture, or only the listed sources |
| `--only-compose` | skip the rehearsal MCAP and all captures; only render the videos |

## Pipeline

```
 sim host bridge (ws :8790) ──record_bridge.py──▶ work/rec/ep1_real.mcap ─┐
 scene files (scp, read-only) ──fetch_scene.sh──▶ work/scene/             ├─ make_rehearsal.py ─▶ work/mcap/ep1.mcap
                                                                          ┘
 work/mcap/ep1.mcap ──capture_foxglove.py (Xvfb + Foxglove desktop + XGetImage)──▶ work/clips/fox_*.mp4
                    ──mcap_images.py (one image topic)──────────────────────────▶ work/clips/cctv_feed.mp4 …
 twin dashboard ──capture_dashboard.py (own port, headless Chrome screencast)──▶ work/clips/dash_*.mp4
 renders (PNG) ─────────────────────────────────────────────────────────────────▶ title / end card backgrounds

 build.py: per output size, each segment = tiles + tags + tile labels + hints ─▶ crossfade ─▶ out/
```

| Script | What it does |
| --- | --- |
| `scripts/build.sh` | entry point; creates `.venv` and `node_modules` on first use, runs `build.py` |
| `scripts/build.py` | the stages above, segment rendering (ffmpeg filter graphs), overlays (Pillow), contact sheet |
| `scripts/fetch_scene.sh` | copies manifest, inventory, catalog, occupancy map and renders from the sim host into `work/scene/` (`SIM_HOST`, `SIM_SCENE_DIR`) |
| `scripts/record_bridge.py` | Foxglove WebSocket client (`foxglove.sdk.v1`) that writes the subscribed topics to MCAP unchanged |
| `scripts/make_rehearsal.py` | merges the real MCAP with the scripted rehearsal topics (below) |
| `scripts/capture_foxglove.py` + `foxglove_driver.cjs` | runs Foxglove Studio desktop on Xvfb with software WebGL, opens the MCAP, picks the layout and tab, plays, records the X screen; writes the measured playback rate next to the clip |
| `scripts/capture_dashboard.py` + `dashboard_driver.cjs` | starts the dashboard on `TWIN_PORT` (default 8095) in live or mock mode, records a view with the DevTools screencast, runs timed clicks, stops the server |
| `scripts/mcap_images.py` | one CompressedImage topic to a clip with the recording's timing |
| `scripts/foxglove_layout.cjs` | installs the layout JSON into the signed-in account (see below) |

## Storyboard

`storyboard/ep1.yaml` has five parts:

- `style`: one font (Lato), colours, safe margin, the draft mark.
- `rehearsal`: the scripted route, scan range, which camera gets product boxes.
- `record`: the bridge topics for `--record`.
- `sources`: every capture. Types: `foxglove` (tab, playback speed, wall seconds),
  `dashboard` (view, mode `live` / `mock` / `auto`, timed `actions`), `mcap_images`
  (topic), `image` (a still).
- `segments`: in order. A segment is either a `card` (title / end) or a list of
  `tiles`. Each tile names a source and sets `in` (seconds into the clip), `speed` or
  `timelapse`, `crop` (source pixels), `rect` (output pixels), `fit` (`cover` or
  `contain`), an optional `label`, and `only: 16x9|4x5`. Geometry can differ per
  output (`{16x9: [...], 4x5: [...]}`). Without a rect a tile fills the frame (16:9)
  or the 1080x1050 area between the 4:5 bands. `tags` are the REAL / PLACEHOLDER pills;
  `hints` are the lower-third texts with their start and end times.

`timelapse: 4` means four seconds of recorded data per second of video. Foxglove
renders in software here and plays slower than real time, so the capture records
its real playback rate (`work/clips/<id>.json`) and the speed-up is computed from it.

In 16:9 the tags sit top left and hints bottom left over the picture. In 4:5 the
top 150 px band holds the tags and the bottom 150 px band the hint.

## Real data and placeholders

Every segment that is not entirely real carries an amber `PLACEHOLDER:` tag on screen.

| Topic in `work/mcap/ep1.mcap` | Source |
| --- | --- |
| `/store/cctv/*/image_raw/compressed`, `/go2_01/cameras/*/image_raw/compressed`, `camera_info` | real, Isaac Sim via the bridge |
| `/go2_01/lidar/points`, `/tf`, `/go2_01/odom`, `joint_states`, other robots' `odom` | real |
| `/tf_static` (sensor mounts) | real, from the bridge and the scene manifest |
| `/map` | rehearsal: the store's `store_map.pgm` revealed by a simulated 360° scan along the route |
| `/global_costmap/costmap` | rehearsal: the revealed map inflated like a Nav2 costmap |
| `/plan`, `/goal_pose`, `/rehearsal/pose`, `/rehearsal/trail`, `/rehearsal/scan` | rehearsal: a scripted route through the four aisles |
| `/go2_01/cameras/front/detections` (`foxglove.ImageAnnotations`) | rehearsal: ground-truth products (`inventory_ground_truth.json` + catalog sizes) projected into each real front-camera frame, nearest first, hidden ones removed with the floor map |

### Swapping placeholders for the real stack

When the robot stack runs on the sim host:

1. **Walking, SLAM, Nav2.** Add the real topics to `record.topics` (for example
   `/map`, `/global_costmap/costmap`, `/local_costmap/costmap`, `/plan`,
   `/goal_pose`, RTAB-Map's `/rtabmap/cloud_map`), set `rehearsal.route: []` (or delete
   the `rehearsal` topics in `make_rehearsal.py`) so the scripted ones are not added,
   and run `build.sh ep1 --record --recapture`. The layout already shows `/map`,
   `/global_costmap/costmap` and `/plan`; add RTAB-Map topics to the 3D panel in the
   app and download the layout back to `foxglove/Ep1 Scout.json`.
2. **Detection.** Publish the detector's boxes as `foxglove.ImageAnnotations` (or
   `vision_msgs/Detection2DArray` converted) on `/go2_01/cameras/front/detections`,
   record it, and drop the projection step (`rehearsal.camera: null`).
3. **Inventory.** Set `sources.dash_inventory.mode: live` once the dashboard reads
   inventory from the robot.
4. In each segment, remove the `PLACEHOLDER` tag and change the `REAL` tag text.
   `tags_from_source` already switches the CCTV segment between REAL and PLACEHOLDER.

## Foxglove layout

`foxglove/Ep1 Scout.json` is a layout in Foxglove's export format: a Tab panel with
**Mapping** (3D panel: map, costmap, plan, rehearsal pose and scan, real lidar and TF;
a CCTV image; the scout's odometry as raw messages) and **Detection** (the front
camera with the detection annotations; left and right cameras).

It reaches the account through `scripts/foxglove_layout.cjs` (`build.sh ep1 --sync-layout`):
Layouts > Add > Import Personal Layout, with the file handed to the page's file picker.
The script only works on the layout named exactly `Ep1 Scout`: it refuses any other
file name, deletes an existing `Ep1 Scout` before importing, checks the delete
confirmation names that layout, and leaves every other layout alone. It also sets
the colour scheme to Dark. To edit the layout, change it in the app, use
Layouts > row menu > Download, and replace the JSON here.

## Requirements

- Linux with Xvfb (python-mss reads its screen), Node 18+,
  Google Chrome or Chromium (`CHROME_PATH`), Python 3.12 with `uv`.
- Foxglove Studio desktop (`/opt/Foxglove/foxglove-studio`, `FOXGLOVE_EXE` for the
  layout script), signed in. Capture closes no other Foxglove window, but Foxglove is
  single-instance: quit it before a capture.
- The twin dashboard next to this directory (`DASHBOARD_DIR` to override). It is only
  run, on `TWIN_PORT` (default 8095), never edited.
- ffmpeg with libx264, xfade and the concat demuxer. The tested one is conda-forge's:

  ```bash
  conda create -y -p ~/ffenv -c conda-forge --override-channels ffmpeg
  export FFENV=~/ffenv          # or FFMPEG=/path/to/ffmpeg
  ```
- Python packages: `requirements.txt` (into `.venv` by `build.sh`). Node: `package.json`
  (Playwright, used with the system Chrome and with Foxglove's Electron).

Environment: `FFMPEG` / `FFENV`, `SIM_HOST_ADDR` (address of the sim host: bridge on
port 8790 and live dashboard), `SIM_HOST` and `SIM_SCENE_DIR` (for `fetch_scene.sh`),
`TWIN_PORT`, `CAPTURE_DISPLAY` (default `:99`).

## Known limits

- Foxglove renders WebGL in software (SwiftShader): playback runs below real time,
  hence the measured-rate timelapse. Frames are grabbed from the X server because
  Playwright screenshots stall while Foxglove renders 3D.
- Bridge rates depend on the sim host's load and the network; CCTV in the recording
  can be well under 1 Hz. The scene is static, so this shows mostly in the lidar.
- Foxglove's tab bar stays light in Dark mode; the crops leave it out.
