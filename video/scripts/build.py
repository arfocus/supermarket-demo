#!/usr/bin/env python3
"""Build an episode from its storyboard: captures, segments, final videos, contact sheet.

Stages, in order:
  record     (--record) record the real MCAP from the sim host's bridge
  rehearsal  merge the real MCAP with the scripted rehearsal topics (make_rehearsal.py)
  layout     (--sync-layout) install foxglove/<layout>.json into the Foxglove account
  capture    make work/clips/<source>.mp4 for every source; a capture is reused while
             its storyboard entry is unchanged (--recapture forces it)
  compose    render each segment per output, crossfade them, write out/<ep>_<ver>_<out>.mp4
             and out/<ep>_<ver>_contact.png

Usage: build.py storyboard/ep1.yaml [--record] [--sync-layout] [--recapture [ID ...]]
                [--only-compose]
Environment: FFMPEG, SIM_HOST_ADDR (bridge and live dashboard), TWIN_PORT, CAPTURE_DISPLAY.
"""
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys

import yaml
from PIL import Image, ImageDraw, ImageFont

from vidlib import VIDEO_DIR, duration_of, ffmpeg_bin, run

PY = sys.executable
SCRIPTS = os.path.join(VIDEO_DIR, "scripts")


# ---------------------------------------------------------------- captures

def source_hash(src):
    return hashlib.sha1(json.dumps(src, sort_keys=True).encode()).hexdigest()[:12]


def capture(sid, src, sb, force):
    """Make work/clips/<sid>.mp4 unless an up-to-date one exists."""
    clip = os.path.join(VIDEO_DIR, "work", "clips", sid + ".mp4")
    stamp = clip + ".src"
    h = source_hash(src)
    if not force and os.path.exists(clip) and os.path.exists(stamp) and open(stamp).read() == h:
        return clip
    os.makedirs(os.path.dirname(clip), exist_ok=True)
    kind = src["type"]
    if kind == "image":
        # Stills are read directly by the compose stage.
        return os.path.join(VIDEO_DIR, src["path"])
    if kind == "foxglove":
        run([PY, os.path.join(SCRIPTS, "capture_foxglove.py"), "--mcap", src["mcap"], "--out", clip,
             "--tab", src.get("tab", ""), "--speed", str(src.get("speed", 1)),
             "--duration", str(src["duration"]), "--layout", src.get("layout", "Ep1 Scout")], cwd=VIDEO_DIR)
    elif kind == "dashboard":
        run([PY, os.path.join(SCRIPTS, "capture_dashboard.py"), "--view", src["view"], "--out", clip,
             "--duration", str(src["duration"]), "--mode", src.get("mode", "auto"),
             "--actions", json.dumps(src.get("actions", []))], cwd=VIDEO_DIR)
    elif kind == "mcap_images":
        run([PY, os.path.join(SCRIPTS, "mcap_images.py"), src["mcap"], src["topic"], clip], cwd=VIDEO_DIR)
    else:
        sys.exit(f"unknown source type {kind}")
    open(stamp, "w").write(h)
    return clip


def clip_meta(clip):
    p = os.path.splitext(clip)[0] + ".json"
    return json.load(open(p)) if os.path.exists(p) else {}


# ---------------------------------------------------------------- overlay graphics

def hexrgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


class Painter:
    """Draws the overlay PNGs (hints, tags, labels, cards) in one consistent style."""

    def __init__(self, style, size, out_name):
        self.s, (self.W, self.H), self.out = style, size, out_name
        self.u = self.W / 1920 if out_name == "16x9" else self.W / 1080   # size unit
        self.m = int(style["safe_margin"] * self.W)

    def font(self, px, medium=False):
        return ImageFont.truetype(self.s["font_medium" if medium else "font"], int(px))

    def canvas(self):
        return Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))

    def pill(self, d, xy, text, font, fg, bg, dot=None, pad=(14, 8)):
        x, y = xy
        tw = d.textlength(text, font=font)
        asc, desc = font.getmetrics()
        dw = (asc * 0.55 + pad[0] * 0.6) if dot else 0
        w, h = tw + 2 * pad[0] + dw, asc + desc + 2 * pad[1]
        d.rounded_rectangle([x, y, x + w, y + h], radius=h * 0.28, fill=bg)
        if dot:
            r = asc * 0.27
            cx, cy = x + pad[0] + r, y + h / 2
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=dot)
        d.text((x + pad[0] + dw, y + pad[1]), text, font=font, fill=fg)
        return w, h

    def hint(self, text):
        """Lower-third hint: accent bar plus white text on a dark box."""
        im = self.canvas()
        d = ImageDraw.Draw(im)
        f = self.font((46 if self.out == "16x9" else 44) * self.u)
        asc, desc = f.getmetrics()
        tw = d.textlength(text, font=f)
        pad = int(22 * self.u)
        h = asc + desc + 2 * pad
        if self.out == "16x9":
            x, y = self.m, self.H - self.m - h
        else:   # centred in the bottom band
            x, y = (self.W - tw - 2 * pad - 10 * self.u) / 2, self.H - 150 + (150 - h) / 2
        bar = int(8 * self.u)
        d.rounded_rectangle([x, y, x + tw + 2 * pad + bar, y + h], radius=int(10 * self.u),
                            fill=(8, 12, 18, 215))
        d.rectangle([x, y + int(6 * self.u), x + bar, y + h - int(6 * self.u)], fill=hexrgb(self.s["accent"]))
        d.text((x + bar + pad, y + pad), text, font=f, fill=hexrgb(self.s["text"]))
        return im

    def tags(self, tags, labels, draft=True):
        """Status tags (top left), tile labels and the draft mark, all static."""
        im = self.canvas()
        d = ImageDraw.Draw(im)
        f = self.font(24 * self.u)
        x = self.m if self.out == "16x9" else int(28 * self.u)
        y = int(28 * self.u) if self.out == "16x9" else int(150 - 2 * (24 * self.u + 22)) // 2 + 4
        for t in tags:
            col = hexrgb(self.s["real" if t["kind"] == "real" else "placeholder"])
            _, h = self.pill(d, (x, y), t["text"], f, (255, 255, 255, 255), (8, 12, 18, 225), dot=col)
            y += h + int(8 * self.u)
        fl = self.font(21 * self.u, medium=True)
        for text, (rx, ry, rw, rh) in labels:
            self.pill(d, (rx + int(12 * self.u), ry + rh - int(52 * self.u)), text, fl,
                      (230, 236, 242, 255), (8, 12, 18, 200), pad=(10, 5))
        if draft and self.s.get("draft_mark"):
            fd = self.font(20 * self.u)
            tw = d.textlength(self.s["draft_mark"], font=fd)
            self.pill(d, (self.W - tw - 2 * 12 - int(24 * self.u), int(24 * self.u)), self.s["draft_mark"], fd,
                      (255, 255, 255, 235), hexrgb(self.s["placeholder"], 200), pad=(12, 6))
        return im

    def card(self, seg):
        """Title or end card text over a darkening gradient."""
        im = self.canvas()
        grad = Image.linear_gradient("L").rotate(90 if self.out == "16x9" else 0, expand=True)
        grad = grad.resize((self.W, self.H)).point(lambda v: int(70 + v * 0.62))
        shade = Image.new("RGBA", (self.W, self.H), hexrgb(self.s["panel"]))
        shade.putalpha(grad)
        im.alpha_composite(shade)
        d = ImageDraw.Draw(im)
        x = self.m + int(20 * self.u)
        big = 150 if self.out == "16x9" else 130
        lines = [(seg.get("kicker", ""), self.font(30 * self.u), hexrgb(self.s["accent"])),
                 (seg.get("title", ""), self.font(big * self.u * (0.62 if len(seg.get("title", "")) > 12 else 1)),
                  hexrgb(self.s["text"])),
                 (seg.get("subtitle", ""), self.font(46 * self.u, medium=True), (225, 232, 240, 255))]
        heights = [d.multiline_textbbox((0, 0), t, font=f, spacing=int(10 * self.u))[3] for t, f, _ in lines]
        total = sum(heights) + int(40 * self.u) * 2 + int(26 * self.u)
        y = (self.H - total) / 2
        for i, ((t, f, c), h) in enumerate(zip(lines, heights)):
            d.multiline_text((x, y), t, font=f, fill=c, spacing=int(10 * self.u))
            y += h + int(40 * self.u)
            if i == 0:
                d.rectangle([x, y - int(24 * self.u), x + int(90 * self.u), y - int(18 * self.u)],
                            fill=hexrgb(self.s["accent"]))
        ff = self.font(28 * self.u, medium=True)
        d.text((x, self.H - self.m - int(40 * self.u)), seg.get("footer", ""), font=ff, fill=(190, 200, 212, 255))
        return im


# ---------------------------------------------------------------- segment rendering

def per_out(v, out_name):
    """A geometry value may be a list or {16x9: [...], 4x5: [...]}."""
    if isinstance(v, dict):
        return v.get(out_name)
    return v


def default_rect(out_name, size):
    W, H = size
    return [0, 0, W, H] if out_name == "16x9" else [0, 150, W, H - 300]


def render_segment(seg, sb, clips, out_name, size, workdir):
    W, H = size
    fps = sb["fps"]
    dur = float(seg["duration"])
    style = sb["style"]
    painter = Painter(style, size, out_name)
    path = os.path.join(workdir, f"{seg['id']}.mp4")
    pngdir = os.path.join(workdir, "png")
    os.makedirs(pngdir, exist_ok=True)
    inputs, filters = [], []
    panel = style["panel"].lstrip("#")
    filters.append(f"color=c=0x{panel}:s={W}x{H}:r={fps}:d={dur}[base]")
    last = "base"
    labels = []

    def add_input(args):
        inputs.extend(args)
        return len([a for a in inputs if a == "-i"]) - 1

    if seg.get("type") == "card":
        bg = clips[seg["background"]]
        idx = add_input(["-loop", "1", "-t", str(dur), "-i", bg])
        frames = int(dur * fps)
        filters.append(
            f"[{idx}:v]scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
            f"zoompan=z='1+0.05*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={fps},"
            f"trim=duration={dur},setpts=PTS-STARTPTS[bgz]")
        filters.append(f"[{last}][bgz]overlay=0:0[v0]")
        last = "v0"
        card = os.path.join(pngdir, f"{seg['id']}_card.png")
        painter.card(seg).save(card)
        idx = add_input(["-loop", "1", "-t", str(dur), "-i", card])
        filters.append(f"[{idx}:v]format=rgba[c]")
        filters.append(f"[{last}][c]overlay=0:0[v1]")
        last = "v1"
    else:
        for n, tile in enumerate(seg["tiles"]):
            if tile.get("only") and tile["only"] != out_name:
                continue
            clip = clips[tile["source"]]
            meta = clip_meta(clip)
            speed = float(tile.get("speed", 1.0))
            label = tile.get("label")
            if "timelapse" in tile:
                speed = float(tile["timelapse"]) / max(meta.get("data_rate", 1.0), 1e-3)
                label = label.format(timelapse=tile["timelapse"]) if label else None
            rx, ry, rw, rh = per_out(tile.get("rect"), out_name) or default_rect(out_name, size)
            crop = per_out(tile.get("crop"), out_name)
            need = dur * speed
            have = duration_of(clip) - float(tile.get("in", 0))
            if have < need - 0.05:
                print(f"warning: {seg['id']}: {tile['source']} has {have:.1f} s after 'in', needs {need:.1f} s;"
                      " the last frame is held", file=sys.stderr)
            idx = add_input(["-ss", str(tile.get("in", 0)), "-i", clip])
            chain = [f"setpts=(PTS-STARTPTS)/{speed:.4f}"]
            if crop:
                chain.append(f"crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]}")
            if tile.get("fit", "cover") == "cover":
                chain += [f"scale={rw}:{rh}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={rw}:{rh}"]
            else:
                chain += [f"scale={rw}:{rh}:force_original_aspect_ratio=decrease:flags=lanczos",
                          f"pad={rw}:{rh}:(ow-iw)/2:(oh-ih)/2:color=0x{panel}"]
            chain += [f"fps={fps}", f"tpad=stop_mode=clone:stop_duration={dur}", f"trim=duration={dur}",
                      "setpts=PTS-STARTPTS", "format=yuv420p"]
            filters.append(f"[{idx}:v]{','.join(chain)}[t{n}]")
            filters.append(f"[{last}][t{n}]overlay={rx}:{ry}[o{n}]")
            last = f"o{n}"
            if label:
                labels.append((label, (rx, ry, rw, rh)))

        tags = list(seg.get("tags", []))
        if seg.get("tags_from_source"):
            mode = clip_meta(clips[seg["tags_from_source"]]).get("mode", "mock")
            tags = [{"kind": "real", "text": "REAL: Isaac Sim camera feeds in the operator dashboard"}] \
                if mode == "live" else \
                [{"kind": "placeholder", "text": "PLACEHOLDER: dashboard in mock mode, simulated feeds"}]
            seg["_tags"] = tags
        static = os.path.join(pngdir, f"{seg['id']}_static.png")
        painter.tags(tags, labels).save(static)
        idx = add_input(["-loop", "1", "-t", str(dur), "-i", static])
        filters.append(f"[{idx}:v]format=rgba[st]")
        filters.append(f"[{last}][st]overlay=0:0[vs]")
        last = "vs"

    for k, h in enumerate(seg.get("hints", [])):
        png = os.path.join(pngdir, f"{seg['id']}_hint{k}.png")
        painter.hint(h["text"]).save(png)
        a, b = float(h["at"]), float(h.get("until", dur))
        idx = add_input(["-loop", "1", "-t", str(dur), "-i", png])
        filters.append(f"[{idx}:v]format=rgba,fade=in:st={a}:d=0.3:alpha=1,"
                       f"fade=out:st={b - 0.3}:d=0.3:alpha=1[h{k}]")
        filters.append(f"[{last}][h{k}]overlay=0:0:enable='between(t,{a},{b})'[vh{k}]")
        last = f"vh{k}"

    run([ffmpeg_bin(), "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(filters),
         "-map", f"[{last}]", "-t", str(dur), "-r", str(fps), "-c:v", "libx264", "-preset", "medium",
         "-crf", "17", "-pix_fmt", "yuv420p", path])
    return path


def crossfade(parts, durs, T, out, fps):
    inputs, filters = [], []
    for p in parts:
        inputs += ["-i", p]
    last, t = "0:v", durs[0]
    for i in range(1, len(parts)):
        off = t - T
        filters.append(f"[{last}][{i}:v]xfade=transition=fade:duration={T}:offset={off:.3f}[x{i}]")
        last = f"x{i}"
        t = off + durs[i]
    run([ffmpeg_bin(), "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(filters),
         "-map", f"[{last}]", "-r", str(fps), "-c:v", "libx264", "-preset", "slow", "-crf", "18",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", out])


def contact_sheet(sb, seg_files, out_png):
    """One row per segment: the 16x9 and 4x5 frame at 60% of the segment, plus a caption."""
    rows = []
    font = ImageFont.truetype(sb["style"]["font"], 26)
    small = ImageFont.truetype(sb["style"]["font_medium"], 22)
    for seg in sb["segments"]:
        thumbs = []
        for out_name, hgt in (("16x9", 360), ("4x5", 360)):
            p = seg_files[out_name][seg["id"]]
            t = float(seg["duration"]) * 0.6
            png = subprocess.run([ffmpeg_bin(), "-loglevel", "error", "-ss", str(t), "-i", p, "-frames:v", "1",
                                  "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, check=True).stdout
            im = Image.open(io.BytesIO(png)).convert("RGB")
            thumbs.append(im.resize((int(im.width * hgt / im.height), hgt), Image.LANCZOS))
        tags = seg.get("_tags", seg.get("tags", []))
        kind = "card" if seg.get("type") == "card" else \
            ("PLACEHOLDER" if any(t["kind"] == "placeholder" for t in tags) else "REAL")
        rows.append((seg, kind, thumbs, tags))
    W = 20 + 640 + 20 + 288 + 20 + 760
    sheet = Image.new("RGB", (W, 20 + len(rows) * 400), (11, 15, 20))
    d = ImageDraw.Draw(sheet)
    y = 20
    for i, (seg, kind, (a, b), tags) in enumerate(rows):
        sheet.paste(a, (20, y))
        sheet.paste(b, (680, y))
        x = 20 + 640 + 20 + 288 + 20
        d.text((x, y), f"{i + 1}. {seg['id']}  ({seg['duration']} s)", font=font, fill=(255, 255, 255))
        col = {"REAL": (34, 197, 94), "PLACEHOLDER": (245, 158, 11)}.get(kind, (56, 189, 248))
        d.text((x, y + 40), kind, font=font, fill=col)
        yy = y + 84
        for t in tags:
            d.text((x, yy), t["text"], font=small, fill=(200, 208, 218))
            yy += 30
        for h in seg.get("hints", []):
            d.text((x, yy), "hint: " + h["text"], font=small, fill=(150, 200, 240))
            yy += 30
        y += 400
    sheet.save(out_png)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("storyboard")
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--sync-layout", action="store_true")
    ap.add_argument("--recapture", nargs="*", default=None, help="source ids, or none for all")
    ap.add_argument("--only-compose", action="store_true", help="skip rehearsal and captures")
    args = ap.parse_args()
    os.chdir(VIDEO_DIR)
    sb = yaml.safe_load(open(args.storyboard))
    ep, ver = sb["episode"], sb["version"]

    if args.record:
        addr = os.environ.get("SIM_HOST_ADDR") or sys.exit("--record needs SIM_HOST_ADDR")
        cmd = [PY, os.path.join(SCRIPTS, "record_bridge.py"), "--url", f"ws://{addr}:8790",
               "--out", sb["rehearsal"]["real_mcap"], "--duration", str(sb["record"]["duration"]), "--wait", "600"]
        for t in sb["record"]["topics"]:
            cmd += ["--topic", t]
        run(cmd)
    if not args.only_compose:
        run([PY, os.path.join(SCRIPTS, "make_rehearsal.py"), args.storyboard])
    if args.sync_layout:
        env = dict(os.environ, DISPLAY=os.environ.get("CAPTURE_DISPLAY", ":99"))
        env.setdefault("PLAYWRIGHT_MODULE", os.path.join(VIDEO_DIR, "node_modules", "playwright"))
        from vidlib import Xvfb
        x = Xvfb(env["DISPLAY"])
        try:
            run(["node", os.path.join(SCRIPTS, "foxglove_layout.cjs"), "foxglove/Ep1 Scout.json"], env=env)
        finally:
            x.stop()

    clips = {}
    for sid, src in sb["sources"].items():
        force = args.recapture is not None and (not args.recapture or sid in args.recapture)
        if args.only_compose and src["type"] != "image":
            clips[sid] = os.path.join(VIDEO_DIR, "work", "clips", sid + ".mp4")
        else:
            clips[sid] = capture(sid, src, sb, force)

    os.makedirs("out", exist_ok=True)
    seg_files = {}
    for out_name, size in sb["outputs"].items():
        workdir = os.path.join(VIDEO_DIR, "work", "segments", ep, out_name)
        os.makedirs(workdir, exist_ok=True)
        files = {s["id"]: render_segment(s, sb, clips, out_name, size, workdir) for s in sb["segments"]}
        seg_files[out_name] = files
        out = os.path.join("out", f"{ep}_{ver}_{out_name}.mp4")
        crossfade([files[s["id"]] for s in sb["segments"]], [float(s["duration"]) for s in sb["segments"]],
                  float(sb["transition"]), out, sb["fps"])
        print(f"wrote {out} ({duration_of(out):.1f} s)")
    sheet = os.path.join("out", f"{ep}_{ver}_contact.png")
    contact_sheet(sb, seg_files, sheet)
    print(f"wrote {sheet}")


if __name__ == "__main__":
    main()
