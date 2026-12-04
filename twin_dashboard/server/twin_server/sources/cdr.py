"""Minimal CDR decoders for the ROS 2 messages the bridge source reads.

foxglove_bridge forwards ROS 2 messages as serialized by the RMW: a 4-byte
encapsulation header (byte 1 = 0x01 for little endian) followed by XCDR1 data,
where every primitive is aligned to its own size, counted from the end of the
header. Only the fields the dashboard uses are returned; the decoders still
walk every field in order so the offsets stay right.
"""

from __future__ import annotations

import struct
from typing import Any


class CdrReader:
    def __init__(self, data: bytes):
        if len(data) < 4:
            raise ValueError("CDR message shorter than its header")
        self.le = data[1] & 0x01 == 1
        self.e = "<" if self.le else ">"
        self.buf = memoryview(data)[4:]
        self.pos = 0

    def _align(self, n: int) -> None:
        self.pos += (-self.pos) % n

    def _prim(self, fmt: str, size: int):
        self._align(size)
        v = struct.unpack_from(self.e + fmt, self.buf, self.pos)[0]
        self.pos += size
        return v

    def u32(self) -> int:
        return self._prim("I", 4)

    def i32(self) -> int:
        return self._prim("i", 4)

    def f64(self) -> float:
        return self._prim("d", 8)

    def f64s(self, n: int) -> list[float]:
        self._align(8)
        v = list(struct.unpack_from(f"{self.e}{n}d", self.buf, self.pos))
        self.pos += 8 * n
        return v

    def string(self) -> str:
        n = self.u32()  # length includes the trailing NUL
        s = bytes(self.buf[self.pos:self.pos + max(0, n - 1)]).decode("utf-8", "replace")
        self.pos += n
        return s

    def bytes_seq(self) -> bytes:
        n = self.u32()
        b = bytes(self.buf[self.pos:self.pos + n])
        self.pos += n
        return b

    def f64_seq(self) -> list[float]:
        return self.f64s(self.u32())

    def string_seq(self) -> list[str]:
        return [self.string() for _ in range(self.u32())]

    def time(self) -> float:
        sec = self.i32()
        nsec = self.u32()
        return sec + nsec * 1e-9

    def header(self) -> tuple[float, str]:
        return self.time(), self.string()


def compressed_image(data: bytes) -> dict[str, Any]:
    """sensor_msgs/CompressedImage -> {stamp, frame_id, format, data}."""
    r = CdrReader(data)
    stamp, frame = r.header()
    fmt = r.string()
    return {"stamp": stamp, "frame_id": frame, "format": fmt, "data": r.bytes_seq()}


def image(data: bytes) -> dict[str, Any]:
    """sensor_msgs/Image -> {stamp, height, width, encoding, step, data}."""
    r = CdrReader(data)
    stamp, frame = r.header()
    h, w = r.u32(), r.u32()
    enc = r.string()
    r.pos += 1  # is_bigendian (uint8), not needed for 8-bit encodings
    step = r.u32()
    return {"stamp": stamp, "frame_id": frame, "height": h, "width": w, "encoding": enc, "step": step,
            "data": r.bytes_seq()}


def _pose(r: CdrReader) -> dict[str, list[float]]:
    return {"position": r.f64s(3), "orientation": r.f64s(4)}  # orientation is x, y, z, w


def odometry(data: bytes) -> dict[str, Any]:
    """nav_msgs/Odometry -> {stamp, frame_id, child_frame_id, pose}."""
    r = CdrReader(data)
    stamp, frame = r.header()
    child = r.string()
    pose = _pose(r)
    return {"stamp": stamp, "frame_id": frame, "child_frame_id": child, "pose": pose}


def joint_state(data: bytes) -> dict[str, Any]:
    """sensor_msgs/JointState -> {stamp, name, position}."""
    r = CdrReader(data)
    stamp, _ = r.header()
    names = r.string_seq()
    pos = r.f64_seq()
    return {"stamp": stamp, "name": names, "position": pos}


def tf_message(data: bytes) -> list[dict[str, Any]]:
    """tf2_msgs/TFMessage -> [{stamp, frame_id, child_frame_id, translation, rotation}]."""
    r = CdrReader(data)
    out = []
    for _ in range(r.u32()):
        stamp, frame = r.header()
        child = r.string()
        out.append({"stamp": stamp, "frame_id": frame, "child_frame_id": child,
                    "translation": r.f64s(3), "rotation": r.f64s(4)})
    return out


def clock(data: bytes) -> float:
    """rosgraph_msgs/Clock -> time in seconds."""
    return CdrReader(data).time()
