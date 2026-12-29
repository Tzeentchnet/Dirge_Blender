# SPDX-License-Identifier: GPL-3.0-or-later
"""Skeletal animation clips (``mod`` chunks)."""
import struct

import numpy as np

from . import container

VERSIONS = (0x10, 0x11, 0x12, 0x13)
TICKS_PER_FRAME = 2                    # the game runs at 60 Hz and clips at 30 frames per second
SEGMENT = 255                      # frames per segment
FRAME_RATE = 30.0                  # clips advance half a frame per 60 Hz tick


class MotionError(Exception):
    pass


def is_clip(buf, base):
    if base + 0x18 > len(buf):
        return False
    version, bones, frames, segments = struct.unpack_from("<4I", buf, base + 4)
    return version in VERSIONS and 0 < bones <= 1024 and 0 < frames < 1 << 20 and 0 < segments < 4096


def bone_count(buf, base):
    return struct.unpack_from("<I", buf, base + 8)[0]


def _vectors(buf, at):
    """Translation or scale keys: (times, values [n,3], next offset)."""
    count = struct.unpack_from("<H", buf, at)[0]
    at += 2
    wide, count = count & 0x8000, count & 0x7FFF
    kind = np.dtype([("t", "<i2"), ("v", "<i4" if wide else "<i2", 3)])
    keys = np.frombuffer(buf, kind, count, at)
    return keys["t"].astype(int), keys["v"] / 256.0, at + count * kind.itemsize


def _rotations(buf, at):
    """Rotation keys: (times, quaternions [n,4] as x y z w, next offset)."""
    count = struct.unpack_from("<H", buf, at)[0]
    at += 2
    raw = np.frombuffer(buf, np.dtype([("t", "u1"), ("y", "u1"), ("a", "<u2"), ("b", "<u2")]), count, at)
    a, b = raw["a"].astype(int), raw["b"].astype(int)
    unit = np.pi / 8192.0
    ax = (b >> 4) * unit
    ay = (raw["y"].astype(int) << 4 | b & 0xF) * unit
    az = (a >> 3) * unit
    sx, sy, sz = (np.where(a & bit, -1.0, 1.0) for bit in (1, 2, 4))
    sin = np.sin(az)
    quat = np.stack([sx * np.cos(ax) * np.cos(ay) * sin, sy * np.cos(ay) * np.sin(ax) * sin,
                     sz * np.sin(ay) * sin, np.cos(az)], 1)
    return raw["t"].astype(int), quat, at + count * 6


def _join(parts, width):
    """Merge the per-segment keys of a track; a later segment wins a shared frame."""
    parts = [p for p in parts if len(p[0])]
    if not parts:
        return np.zeros(0, int), np.zeros((0, width))
    times = np.concatenate([p[0] for p in parts])
    values = np.concatenate([p[1] for p in parts])
    order = np.argsort(times, kind="stable")
    times, values = times[order], values[order]
    keep = np.append(times[1:] != times[:-1], True)
    return times[keep], values[keep]


class Clip:
    """Sparse keys per bone. An empty track means: rest translation, scale 1, no rotation."""

    def __init__(self, buf, chunk):
        base = chunk.payload
        if not is_clip(buf, base):
            raise MotionError("%s: not a motion clip" % chunk.name)
        self.name = chunk.name
        self.version, self.bones, self.frames, segments, table = struct.unpack_from("<5I", buf, base + 4)
        # FUN_005a95f0: byte +0x19 == 2 arms cloth settle window of 2 * u16(+0x1a) ticks; 0 clears it.
        self.cloth_flag = buf[base + 0x19] if base + 0x1C <= chunk.end else 0
        raw_window = struct.unpack_from("<H", buf, base + 0x1A)[0] if base + 0x1C <= chunk.end else 0
        self.cloth_window = 2 * raw_window if self.cloth_flag == 2 else 0
        parts = [([], [], []) for _ in range(self.bones)]
        try:
            for number, off in enumerate(struct.unpack_from("<%dI" % segments, buf, base + table)):
                at, first = base + off, number * SEGMENT
                for bone in parts:
                    for kind, read in enumerate((_vectors, _vectors, _rotations)):
                        times, values, at = read(buf, at)
                        bone[kind].append((times + first, values))
        except (struct.error, ValueError) as e:
            raise MotionError("%s: damaged key data (%s)" % (chunk.name, e)) from e
        self.translation = [_join(b[0], 3) for b in parts]
        self.scale = [_join(b[1], 3) for b in parts]
        self.rotation = [continuous(*_join(b[2], 4)) for b in parts]

    @property
    def has_scale(self):
        return any(len(v) and np.abs(v - 1.0).max() > 1e-3 for _t, v in self.scale)

    def pose(self, frame, skeleton):
        """(translations, rotations, scales) at a frame, ready for Skeleton.compose."""
        t, q, s = [], [], []
        for b in range(self.bones):
            v = sample(*self.translation[b], frame)
            t.append(skeleton.translation[b] if v is None else v)
            v = sample(*self.rotation[b], frame)
            q.append(np.array([0.0, 0.0, 0.0, 1.0]) if v is None else v)
            v = sample(*self.scale[b], frame)
            s.append(np.ones(3) if v is None else v)
        return t, q, s


def continuous(times, quats):
    """Flip signs so that neighbouring keys take the short way round, as the game does."""
    if len(quats) > 1:
        flips = np.where((quats[1:] * quats[:-1]).sum(1) < 0, -1.0, 1.0)
        quats = quats.copy()
        quats[1:] *= np.cumprod(flips)[:, None]
    return times, quats


def sample(times, values, frame):
    """Linear interpolation that holds the first and last key; None for an empty track."""
    if not len(times):
        return None
    i = int(np.searchsorted(times, frame, "right"))
    if i == 0:
        return values[0]
    if i == len(times):
        return values[-1]
    f = (frame - times[i - 1]) / (times[i] - times[i - 1])
    return values[i - 1] * (1 - f) + values[i] * f


def clips(buf):
    """Clip chunks of a motion container, in file order."""
    return [c for c in container.parse(buf) if c.ext == "mod" and is_clip(buf, c.payload)]
