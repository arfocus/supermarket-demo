# Architecture

Two containers and one browser.

```
                 host network
 ┌──────────────────────────────────────────────┐
 │  isaac-sim  (network_mode: host)             │
 │                                              │
 │   sim/launch_supermarket.py                         │
 │     ├── omni.kit.livestream.webrtc           │
 │     │     TCP 49100 signaling                │
 │     │     UDP 47998 media  ────────────────┐ │
 │     └── isaacsim.code_editor.vscode        │ │
 │           TCP 8226  ◀── sim/remote_client  │ │
 └────────────────────────────────────────────┼─┘
                                              │
 ┌──────────────────────────────┐             │
 │  webrtc  (bridge, :5556)     │             │
 │   Vite dev server ── serves ─┼──▶ Chrome ◀─┘
 └──────────────────────────────┘
```

The browser fetches the page from the `webrtc` container and then talks
**directly** to the simulator's signaling and media ports. Nothing is proxied;
the frontend only ever hands the streaming library a host and two port numbers.

## Why the simulator uses host networking

WebRTC media is UDP, and the simulator advertises its own address to the browser
inside its ICE candidates (`publicEndpointAddress`). On a NAT'd bridge network
it would advertise a `172.x` address the browser cannot route to, so signaling
succeeds and media never arrives. Host networking sidesteps the whole problem,
and `scripts/run_sim.sh` fills in the right advertised address.

That is also why `run_sim.sh` pins the media port with `fixedHostPort` instead of
letting Kit pick a free one: the client has to be told the port up front.

## Why NGC's image, and where ROS 2 comes from

The image builds on `nvcr.io/nvidia/isaac-sim:5.1.0` directly. It already ships
the EGL/Vulkan vendor configuration and cache layout that headless RTX
rendering needs.

ROS 2 is not installed in the image. `isaacsim.ros2.bridge` loads the Jazzy
libraries bundled with Isaac Sim; `scripts/run_sim.sh` sets `ROS_DISTRO`,
`RMW_IMPLEMENTATION` and `LD_LIBRARY_PATH` for them before the simulator
starts, and compose sets `ROS_DOMAIN_ID`. Tools that need a full ROS 2 install
(the CCTV relay) run in their own `ros:jazzy` container; see CONTRACT.md.

## Startup ordering, which is not negotiable

Kit extensions read their bind settings once, during their own startup. Every
`set_setting` therefore has to come **before** the matching `enable_extension`:

```python
simulation_app.set_setting("/exts/isaacsim.code_editor.vscode/port", 8227)
enable_extension("isaacsim.code_editor.vscode")   # binds 8227
```

Set it afterwards and nothing complains — the server has simply already bound
whatever was in the registry at that moment. The same applies to the
livestream's `/app/livestream/*` settings, which `scripts/run_sim.sh` passes as
Kit command-line args so they are in the registry before `launch_supermarket.py` runs
at all.

## Interface vs viewport, and why it is a launch-time choice

What the stream carries is decided by which Kit *experience* the simulator
loads, in `sim/launch_supermarket.py::_resolve_experience`:

| Mode | Experience | What streams |
| --- | --- | --- |
| `--ui` (default) | `isaacsim.exp.full.streaming.kit` | the whole editor |
| `--no-ui` | `isaacsim.exp.base.python.kit` (SimulationApp's default) | viewport only |

Both halves matter, and each one alone is a trap:

- **The experience** decides whether the editor — menu bar, layouts, the docked
  stage/property/content panels — is part of the app at all. It is chosen when
  Kit launches, which is why this is a restart rather than a runtime toggle.
- **`hide_ui`** decides whether any of it is drawn. SimulationApp appends
  `--/app/window/hideUi=1` whenever it passes `--no-window`, which headless
  always does. Load the full experience without overriding this and the editor
  comes up and is then rendered away: a fully loaded interface streaming a bare
  viewport. `hide_ui=False` in the launch config is the override, and
  SimulationApp's docstring names this exact case ("set to false to override
  this behavior when live streaming").

Note that the viewport-only experience still enables a fair number of UI
extensions — `omni.kit.window.stage`, `omni.kit.window.property` and friends are
on in both modes. They are simply never drawn. So "is extension X enabled" does
not tell you which mode you are in; `/app/window/hideUi` and
`isaacsim.exp.full` do, and that is what `tests/e2e/ui-mode.spec.ts` asserts on.

## The camera, and blank streams

`--headless` is exactly the case that *has* a viewport — a remote one. Code that
aims the camera only when `not headless` therefore skips the one mode whose
viewer cannot re-aim it, and the result is a healthy 1280x720 stream of nothing.
`launch_supermarket.py` asks `get_active_viewport()` whether there is a viewport rather
than inferring it from the flag, and the e2e test asserts the decoded frame is
not a flat colour so this cannot regress quietly.

## Single session

Isaac Sim's livestream drives one capture device. A second browser negotiating
while the first holds it wedges the stream for both, and a reconnect makes the
simulator re-initialise a device it has not released. Hence
`maxReconnects: 0` in `../webrtc/src/config.ts`, no `React.StrictMode` in
`main.tsx` (it double-invokes effects, so `connect()` would fire twice), and
`workers: 1` in the Playwright config.
