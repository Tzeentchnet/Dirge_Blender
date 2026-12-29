# SPDX-License-Identifier: GPL-3.0-or-later
"""Skeletons (``skd`` / SK2) and attachment markers (``mkd``)."""
import struct

import numpy as np

from . import container

MAGIC = b"SK2\0"


class SkeletonError(Exception):
    pass


def quat_matrix(q):
    """3x3 rotation of a quaternion given as (x, y, z, w)."""
    x, y, z, w = q
    n = x * x + y * y + z * z + w * w
    s = 2.0 / n if n else 0.0
    return np.array([[1 - s * (y * y + z * z), s * (x * y - z * w), s * (x * z + y * w)],
                     [s * (x * y + z * w), 1 - s * (x * x + z * z), s * (y * z - x * w)],
                     [s * (x * z - y * w), s * (y * z + x * w), 1 - s * (x * x + y * y)]])


class Skeleton:
    """Bone hierarchy with its rest pose. ``world[i]`` maps bone space to model space."""

    def __init__(self, buf, base):
        if buf[base:base + 4] != MAGIC:
            raise SkeletonError("no SK2 skeleton at %#x" % base)
        count, table = struct.unpack_from("<iI", buf, base + 0x14)
        if not 0 < count <= 1024:
            raise SkeletonError("implausible bone count %d" % count)
        self.count = count
        self.parent, self.translation, self.rotation = [], [], []
        for off in struct.unpack_from("<%dI" % count, buf, base + table):
            node = base + off
            self.translation.append(np.array(struct.unpack_from("<3f", buf, node + 0x20), float))
            q = np.array(struct.unpack_from("<4f", buf, node + 0x30), float)
            n = np.linalg.norm(q)
            self.rotation.append(q / n if n > 1e-6 else np.array([0.0, 0.0, 0.0, 1.0]))
            self.parent.append(struct.unpack_from("<h", buf, node + 0xC0)[0])
        self.order = self._topological()
        self.world = self.compose(self.translation, self.rotation)

    def _topological(self):
        """Parents before children. A bad parent index makes the bone a root."""
        n = self.count
        for i, p in enumerate(self.parent):
            if not 0 <= p < n or p == i:
                self.parent[i] = -1
        order, state = [], [0] * n
        for start in range(n):
            path, i = [], start
            while i >= 0 and state[i] == 0:
                state[i] = 1
                path.append(i)
                i = self.parent[i]
            if i >= 0 and state[i] == 1:                 # a loop: cut it
                self.parent[path[-1]] = -1
            for j in reversed(path):
                state[j] = 2
                order.append(j)
        return order

    def compose(self, translation, rotation, scale=None):
        """World matrices the way the game builds them: scale multiplies down the chain per
        axis and never shears the rotation."""
        n = self.count
        rot, pos, scl = [None] * n, [None] * n, [None] * n
        out = np.zeros((n, 4, 4))
        for i in self.order:
            local = quat_matrix(rotation[i])
            s = np.ones(3) if scale is None or scale[i] is None else np.asarray(scale[i], float)
            p = self.parent[i]
            if p < 0:
                rot[i], pos[i], scl[i] = local, np.asarray(translation[i], float), s
            else:
                rot[i] = rot[p] @ local
                pos[i] = pos[p] + rot[p] @ (scl[p] * translation[i])
                scl[i] = scl[p] * s
            out[i, :3, :3] = rot[i] * scl[i][None, :]
            out[i, :3, 3] = pos[i]
            out[i, 3, 3] = 1.0
        return out


def load(buf):
    """Skeleton of a model container, or None."""
    for c in container.parse(buf):
        if c.ext == "skd":
            return Skeleton(buf, c.payload)
    return None


class MarkerInfo:
    """Extended ``mk2`` marker header metadata used for footfall detection (``FUN_005ae828``)."""
    __slots__ = ("points", "extra_legs", "foot_thresholds", "is_mk2")

    def __init__(self, points, extra_legs=0, foot_thresholds=(-3.0, -3.0), is_mk2=False):
        self.points = points                  # [(index, bone, (x, y, z))]
        self.extra_legs = int(extra_legs)     # +0x20: >0 also tests markers 4 and 5
        self.foot_thresholds = foot_thresholds  # +0x24/+0x28: Y threshold in game space
        self.is_mk2 = bool(is_mk2)


def marker_info(buf):
    """Return :class:`MarkerInfo` for a model container's ``mkd`` / ``mk2`` chunk."""
    for c in container.parse(buf):
        if c.ext != "mkd" or buf[c.payload:c.payload + 4] not in (b"mk2\0", b"mkd\0"):
            continue
        p = c.payload
        is_mk2 = buf[p:p + 3] == b"mk2"
        count, table = struct.unpack_from("<H2xI", buf, p + 4)
        extra_legs = 0
        thresholds = (-3.0, -3.0)
        if is_mk2 and p + 0x2C <= c.end and table >= 0x2C:
            extra_legs = struct.unpack_from("<i", buf, p + 0x20)[0]
            t0, t1 = struct.unpack_from("<2f", buf, p + 0x24)
            thresholds = (t0 if t0 != 0.0 else -3.0, t1 if t1 != 0.0 else -3.0)
        out = []
        for i in range(count):
            at = p + table + 16 * i
            if at + 16 > c.end:
                break
            x, y, z, bone = struct.unpack_from("<3fi", buf, at)
            out.append((i, bone, (x, y, z)))
        return MarkerInfo(out, extra_legs, thresholds, is_mk2)
    return MarkerInfo([])


def markers(buf):
    """[(index, bone, (x, y, z))]: attachment points (hands, muzzle, effects...).

    The position is in the space of the bone; bone -1 means model space. Markers 15 and
    16 are the sockets that hold the weapons of slot 0 and 1."""
    return marker_info(buf).points
