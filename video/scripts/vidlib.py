"""Shared helpers for the capture and compose scripts: paths, ffmpeg, Xvfb and screen grabs."""
import os
import shutil
import subprocess
import sys
import time

VIDEO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ffmpeg_bin():
    """The ffmpeg to use: $FFMPEG, else the one on PATH."""
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        sys.exit("ffmpeg not found: set FFMPEG to an ffmpeg with libx264, drawtext and xfade")
    return exe


def ffprobe_bin():
    exe = ffmpeg_bin()
    probe = os.path.join(os.path.dirname(exe), "ffprobe")
    return probe if os.path.exists(probe) else (shutil.which("ffprobe") or "ffprobe")


def run(cmd, **kw):
    """Run a command, echoing it shortened, and fail loudly."""
    short = " ".join(str(c) for c in cmd)
    print("+ " + (short if len(short) < 300 else short[:300] + " ..."), file=sys.stderr)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def duration_of(path):
    out = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


class Xvfb:
    """A virtual X display. Reuses one that is already running on the same number."""

    def __init__(self, display=":99", width=1920, height=1080):
        self.display, self.proc = display, None
        sock = f"/tmp/.X11-unix/X{display.lstrip(':')}"
        if not os.path.exists(sock):
            self.proc = subprocess.Popen(["Xvfb", display, "-screen", "0", f"{width}x{height}x24",
                                          "-nolisten", "tcp"], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
            for _ in range(50):
                if os.path.exists(sock):
                    break
                time.sleep(0.1)

    def stop(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=10)


def grab_display(display, width, height, duration, out_path, fps=30):
    """Record the X display to an H.264 file at a constant frame rate.

    Frames are read with XGetImage (python-mss). When a grab takes longer than one
    frame interval, the last frame is repeated, so the file keeps wall-clock timing.
    """
    import mss
    os.environ["DISPLAY"] = display
    enc = subprocess.Popen([ffmpeg_bin(), "-loglevel", "error", "-y", "-f", "rawvideo",
                            "-pix_fmt", "bgra", "-s", f"{width}x{height}", "-framerate", str(fps),
                            "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14",
                            "-pix_fmt", "yuv420p", out_path], stdin=subprocess.PIPE)
    n_total = int(duration * fps)
    grabbed = 0
    with mss.mss(display=display) as sct:
        mon = {"left": 0, "top": 0, "width": width, "height": height}
        t0 = time.time()
        frame = sct.grab(mon).raw
        for i in range(n_total):
            due = t0 + i / fps
            now = time.time()
            if now < due:
                time.sleep(due - now)
            if time.time() < due + 1.0 / fps:      # on schedule: take a fresh frame
                frame = sct.grab(mon).raw
                grabbed += 1
            enc.stdin.write(frame)
    enc.stdin.close()
    enc.wait()
    print(f"grabbed {grabbed}/{n_total} fresh frames ({grabbed / max(duration, 1e-9):.1f} fps)",
          file=sys.stderr)
