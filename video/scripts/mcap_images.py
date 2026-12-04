#!/usr/bin/env python3
"""Turn a CompressedImage topic of an MCAP into a 30 fps H.264 clip.

Each JPEG is shown from its log time until the next one, so the clip keeps the
recording's timing (time 0 = first message of the topic).

Usage: mcap_images.py <file.mcap> <topic> <out.mp4>
"""
import os
import shutil
import sys
import tempfile

from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory

from vidlib import ffmpeg_bin, run


def main():
    mcap_path, topic, out = sys.argv[1:4]
    tmp = tempfile.mkdtemp(prefix="mcap_images_")
    times = []
    reader = make_reader(open(mcap_path, "rb"), decoder_factories=[DecoderFactory()])
    for _, _, msg, dec in reader.iter_decoded_messages(topics=[topic]):
        open(os.path.join(tmp, f"{len(times):06d}.jpg"), "wb").write(bytes(dec.data))
        times.append(msg.log_time / 1e9)
    if not times:
        sys.exit(f"no messages on {topic} in {mcap_path}")
    with open(os.path.join(tmp, "concat.txt"), "w") as f:
        for i, t in enumerate(times):
            nxt = times[i + 1] if i + 1 < len(times) else t + 1.0
            f.write(f"file '{i:06d}.jpg'\nduration {max(nxt - t, 0.001):.3f}\n")
        f.write(f"file '{len(times) - 1:06d}.jpg'\n")
    run([ffmpeg_bin(), "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
         "-i", os.path.join(tmp, "concat.txt"), "-vf", "fps=30,format=yuv420p",
         "-c:v", "libx264", "-preset", "fast", "-crf", "16", out])
    shutil.rmtree(tmp)
    print(f"{len(times)} frames over {times[-1] - times[0]:.1f} s -> {out}")


if __name__ == "__main__":
    main()
