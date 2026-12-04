#!/usr/bin/env python3
"""Capture Foxglove Studio desktop playing an MCAP into an H.264 clip.

Runs Foxglove on a virtual X display (Xvfb, started if needed) with software
WebGL, through foxglove_driver.cjs, and records the screen with XGetImage.
Playwright's own screenshots and video recording stall while Foxglove renders
3D, so frames come from the X server instead.

Usage:
  capture_foxglove.py --mcap work/mcap/ep1.mcap --tab Mapping --speed 1 \
      --duration 60 --out work/clips/fox_mapping.mp4 [--layout "Ep1 Scout"]

Writes <out>.json next to the clip with the data seconds played per wall-clock
second ("data_rate"). Foxglove's playback clock is read every 5 s during the
capture; the rate comes from the samples before playback first wraps to the start.

Needs node with Playwright (PLAYWRIGHT_MODULE, default: video/node_modules/playwright),
Xvfb, and python-mss in the venv.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import threading
import time

from vidlib import VIDEO_DIR, Xvfb, grab_display


def data_time(driver):
    """Ask the driver for Foxglove's playback clock; seconds since the epoch, local time."""
    driver.stdin.write("TIME\n")
    driver.stdin.flush()
    line = driver.stdout.readline().strip()
    text = " ".join(line.split()[1:4])      # date, clock, AM/PM; the zone is the same at both ends
    return datetime.datetime.strptime(text, "%Y-%m-%d %I:%M:%S.%f %p").timestamp()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mcap", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--layout", default="Ep1 Scout")
    ap.add_argument("--tab", default="")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--display", default=os.environ.get("CAPTURE_DISPLAY", ":99"))
    ap.add_argument("--size", default="1920x1080")
    args = ap.parse_args()
    w, h = (int(v) for v in args.size.split("x"))

    xvfb = Xvfb(args.display, w, h)
    env = dict(os.environ, DISPLAY=args.display)
    env.setdefault("PLAYWRIGHT_MODULE", os.path.join(VIDEO_DIR, "node_modules", "playwright"))
    speed = int(args.speed) if float(args.speed).is_integer() else args.speed
    opts = {"mcap": os.path.abspath(args.mcap), "layout": args.layout, "tab": args.tab,
            "speed": speed, "width": w, "height": h}
    driver = subprocess.Popen(["node", os.path.join(VIDEO_DIR, "scripts", "foxglove_driver.cjs"),
                               json.dumps(opts)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, env=env)
    try:
        line = driver.stdout.readline().strip()
        if line != "READY":
            sys.exit(f"Foxglove driver failed (got {line!r})")
        driver.stdin.write("PLAY\n")
        driver.stdin.flush()
        if driver.stdout.readline().strip() != "PLAYING":
            sys.exit("Foxglove did not start playback")
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        samples = [(time.time(), data_time(driver))]
        done = threading.Event()

        def sample():
            while not done.wait(5.0):
                samples.append((time.time(), data_time(driver)))

        sampler = threading.Thread(target=sample, daemon=True)
        sampler.start()
        grab_display(args.display, w, h, args.duration, args.out)
        done.set()
        sampler.join()
        # Keep the samples up to the first wrap (data time going backwards).
        mono = [samples[0]]
        for s in samples[1:]:
            if s[1] < mono[-1][1]:
                break
            mono.append(s)
        rate = (mono[-1][1] - mono[0][1]) / max(mono[-1][0] - mono[0][0], 1e-3)
        json.dump({"data_rate": rate, "wrapped": len(mono) < len(samples),
                   "samples": [[round(a - samples[0][0], 2), round(b - samples[0][1], 2)] for a, b in samples]},
                  open(os.path.splitext(args.out)[0] + ".json", "w"), indent=1)
        print(f"Foxglove played data at {rate:.2f}x wall-clock"
              + (" (playback wrapped to the start)" if len(mono) < len(samples) else ""), file=sys.stderr)
    finally:
        try:
            driver.stdin.write("QUIT\n")
            driver.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass
        try:
            driver.wait(timeout=15)
        except subprocess.TimeoutExpired:
            driver.kill()
        xvfb.stop()


if __name__ == "__main__":
    main()
