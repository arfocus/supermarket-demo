#!/usr/bin/env python3
"""Capture a view of the twin dashboard into an H.264 clip.

Starts the dashboard server on its own port (TWIN_PORT, default 8095) in live mode
(the sim host's bridge) or mock mode, records the view with dashboard_driver.cjs,
stops the server and builds a 30 fps clip from the screencast frames.

  --mode live   scripts/run.sh sim with TWIN_BRIDGE_URL=ws://$SIM_HOST_ADDR:8790
  --mode mock   scripts/run.sh store (mock robots and CCTV on the real scene files)
  --mode auto   live when the bridge port answers, else mock

For the CCTV view in live mode, recording waits until the tiles show video; if
they stay at NO SIGNAL the capture is redone in mock mode.
Writes <out>.json with {"mode": "live" | "mock"}: the mode actually recorded. The dashboard directory is
DASHBOARD_DIR (default: ../twin_dashboard next to video/); nothing in it is changed.

Usage: capture_dashboard.py --view cctv --duration 16 --out work/clips/dash_cctv.mp4 [--mode auto]
"""
import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

from vidlib import VIDEO_DIR, ffmpeg_bin, run


def bridge_up(host, port=8790):
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def wait_http(url, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except OSError:
            time.sleep(1)
    sys.exit(f"dashboard did not answer at {url}")


def start_server(dash, mode, env, port):
    """Run the dashboard's run.sh in its own process group and wait for its API."""
    log = open(os.path.join(VIDEO_DIR, "work", f"dashboard_{port}.log"), "w")
    server = subprocess.Popen([os.path.join(dash, "scripts", "run.sh"), "sim" if mode == "live" else "store"],
                              env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    wait_http(f"http://127.0.0.1:{port}/api/config")
    return server


def stop_server(server):
    os.killpg(server.pid, signal.SIGTERM)
    try:
        server.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(server.pid, signal.SIGKILL)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--view", required=True, help="console | cctv | inventory")
    ap.add_argument("--duration", type=float, default=15)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", default="auto", choices=["auto", "live", "mock"])
    ap.add_argument("--actions", default="[]", help="JSON list, see dashboard_driver.cjs")
    ap.add_argument("--warmup", type=float, default=8)
    args = ap.parse_args()

    dash = os.environ.get("DASHBOARD_DIR", os.path.join(os.path.dirname(VIDEO_DIR), "twin_dashboard"))
    port = os.environ.get("TWIN_PORT", "8095")
    sim_addr = os.environ.get("SIM_HOST_ADDR", "")
    mode = args.mode
    if mode == "auto":
        mode = "live" if sim_addr and bridge_up(sim_addr) else "mock"
    env = dict(os.environ, TWIN_PORT=port)
    if mode == "live":
        if not sim_addr:
            sys.exit("live mode needs SIM_HOST_ADDR (the sim host's address)")
        env["TWIN_BRIDGE_URL"] = f"ws://{sim_addr}:8790"
    print(f"dashboard mode {mode}, port {port}", file=sys.stderr)

    frames = os.path.splitext(os.path.abspath(args.out))[0] + "_frames"
    shutil.rmtree(frames, ignore_errors=True)
    denv = dict(os.environ)
    denv.setdefault("PLAYWRIGHT_MODULE", os.path.join(VIDEO_DIR, "node_modules", "playwright"))
    while True:
        server = start_server(dash, mode, env, port)
        try:
            opts = {"url": f"http://127.0.0.1:{port}", "view": args.view, "duration": args.duration,
                    "warmup": args.warmup, "frames_dir": frames, "actions": json.loads(args.actions),
                    "wait_signal": mode == "live" and args.view == "cctv"}
            rc = subprocess.run(["node", os.path.join(VIDEO_DIR, "scripts", "dashboard_driver.cjs"),
                                 json.dumps(opts)], env=denv).returncode
        finally:
            stop_server(server)
        if rc == 3 and mode == "live":
            # Live tiles stayed empty: record the mock feeds, which the segment tags as PLACEHOLDER.
            print("no live camera frames from the bridge; recording mock mode", file=sys.stderr)
            mode = "mock"
            continue
        if rc != 0:
            sys.exit(f"dashboard_driver.cjs failed ({rc})")
        break

    # Frames arrive only when the page changes: give each one the time until the next.
    times = [float(t) for t in open(os.path.join(frames, "times.txt")).read().split()]
    times.append(args.duration)
    concat = os.path.join(frames, "concat.txt")
    with open(concat, "w") as f:
        for i in range(len(times) - 1):
            f.write(f"file '{i:06d}.jpg'\nduration {max(times[i + 1] - times[i], 0.001):.3f}\n")
        f.write(f"file '{len(times) - 2:06d}.jpg'\n")
    run([ffmpeg_bin(), "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", concat,
         "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "fast", "-crf", "14",
         "-t", str(args.duration), args.out])
    json.dump({"mode": mode}, open(os.path.splitext(args.out)[0] + ".json", "w"))
    shutil.rmtree(frames, ignore_errors=True)


if __name__ == "__main__":
    main()
