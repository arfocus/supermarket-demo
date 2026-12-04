# Running

## The one-command path

```bash
docker compose up
```

- Frontend: <http://localhost:5556>
- Simulator log: the `isaac-sim` service. Wait for `[STAGE] READY — simulation running`.

`docker compose up --build` after changing the Dockerfile; `docker compose down`
to stop. Cache volumes survive `down`; `docker compose down -v` throws them away
and makes the next start slow again.

## Ports

| Port | Proto | What |
| --- | --- | --- |
| 5556 | TCP | Vite dev server (the frontend page) |
| 49100 | TCP | Isaac Sim WebRTC signaling |
| 47998 | UDP | Isaac Sim WebRTC media |
| 8226 | TCP | `isaacsim.code_editor.vscode` remote scripting |

Change the WebRTC pair in `.env` (`ISAAC_SIGNAL_PORT` / `ISAAC_MEDIA_PORT`) —
both services read them, so the simulator and the client cannot drift apart.
Change the scripting port with `SIM_EXTRA_ARGS=--remote-scripting-port 8227`.

## Interface, or just the viewport

```bash
docker compose up                  # full Isaac Sim editor in the stream (default)
ISAAC_SIM_UI=0 docker compose up    # bare rendered viewport
```

Inside the devcontainer: `scripts/run_sim.sh --headless --no-ui`.

It selects the Kit experience at launch, so it cannot be flipped while the
simulator is running — restart it to change modes. Confirm which mode you got
from the first line of the log:

```
[STAGE] streaming the full Isaac Sim interface
[STAGE] streaming the viewport only (--ui to include the interface)
```

The editor loads a lot of extensions, so the interface mode takes noticeably
longer to reach READY and uses more VRAM.

## Watching from another machine

Set `ISAAC_LIVESTREAM_HOST` in `.env` to the address the *browser* dials, then
`docker compose up`. Left empty, `scripts/run_sim.sh` detects this host's LAN IP,
which is right for a viewer on the same subnet and wrong behind NAT or a
port-forward.

The signaling port is TCP and the media port is UDP; a firewall that passes only
the first gives you a connection that never produces a picture.

## Running pieces by hand

Inside the devcontainer:

```bash
scripts/run_sim.sh --headless          # headless + WebRTC livestream
scripts/run_sim.sh                     # windowed, needs a local display
scripts/run_sim.sh --headless --no-remote-scripting
isaac-python sim/launch_supermarket.py --help
```

The frontend, from the host:

```bash
cd ../webrtc && npm install && npm run dev
```

## Running the tests

```bash
scripts/e2e.sh            # start the stack, wait for it, run the suite, tear down
scripts/e2e.sh --fresh    # docker compose down first
scripts/e2e.sh --keep-up  # leave the stack running afterwards
```

Run it from the **host**, not from inside the devcontainer: the suite drives a
real Google Chrome and reaches the simulator over the host's own network.

Useful knobs: `E2E_BASE_URL`, `E2E_SIM_HOST`, `E2E_SIGNAL_PORT`,
`E2E_SCRIPTING_PORT`, `E2E_SIM_BOOT_TIMEOUT_MS`, and `E2E_HEADED=1` to watch it
happen in a visible browser.

## Troubleshooting

**Nothing happens for minutes on the first run.** Expected. RTX shader
compilation precedes the first frame. It is cached in the `supermarket-cache-*`
volumes, so this is a one-time cost per image.

**`Session start failed: "No offer is received from remote."`** The browser
reached signaling but the simulator answered to an address the browser cannot
route to. Set `ISAAC_LIVESTREAM_HOST` to the address you typed in the browser.

**Connected, badge says `streaming`, picture is black.** Either the browser
cannot decode H.264 (use Google Chrome, not Chromium — see
`tests/e2e/playwright.config.ts`), or the media UDP port is blocked, or the
viewport camera is aimed at nothing. `docs/ARCHITECTURE.md` covers the last one.

**Stream wedges after a reload.** The livestream is single-session and does not
always release its capture device cleanly. Restart the `isaac-sim` service.

**`Empty reply` from `sim/remote_client.py`.** The simulator is not running, or
was launched with `--no-remote-scripting`, or is still loading. Confirm the
`[STAGE] remote scripting socket on …` line appeared in its log.

**`address already in use` in the simulator log.** Another Isaac Sim on this
host already holds 8226 or 49100. Give this one its own ports (see above).

**Tests fail with "Timed out waiting for Isaac Sim WebRTC signaling".**
`docker compose up` is not running, or the simulator is still compiling shaders.
Raise the budget with `E2E_SIM_BOOT_TIMEOUT_MS`.
