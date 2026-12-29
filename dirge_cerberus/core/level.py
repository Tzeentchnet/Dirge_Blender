# SPDX-License-Identifier: GPL-3.0-or-later
"""Level geometry (``bmd`` chunks) and level animation (``anm.kfd`` files)."""
import struct

import numpy as np

from . import container, vif

MAGIC = b"BMD\0"
POSITION_SCALE = 1.0 / 16.0
UV_SCALE = 1.0 / 4096.0
PACKET = b"\x04\x04\x00\x01"           # STCYCL CL 4, WL 4: starts every drawing packet

OPAQUE, ALPHA, ADD, SUBTRACT = "OPAQUE", "ALPHA", "ADD", "SUBTRACT"
FLAG_TWO_SIDED, FLAG_BLENDED, FLAG_CROSSFADE = 0x01, 0x02, 0x100
SHARED_MAP, OWN_MAP = 1, 2             # ``extra_pass``: reflects the map all models share, or ``second``
SHINE = 0.5                            # strength of the reflections
NORMALS = 5                            # where a packet puts its normals; only reflecting objects have any
SECOND_POSITIONS, SECOND_COLOURS = 6, 7     # and the version that a fading object fades to
ALWAYS = 0x80                          # visibility groups from here on are never hidden
ENV_OFF, ENV_STRIDE, ENV_SLOTS = 0x24, 0xC4, 32
MIN_ENV_VERSION = 4                    # FUN_0026afe8 skips env table for BMD version <= 3
FOG_SCALE = 10.0                       # clip/fog near & far are multiplied by 10 into world units


class LevelError(Exception):
    pass


class Environment:
    """One BMD lighting and fog slot from header ``+0x24`` (``FUN_0026afe8`` / ``FUN_005ab0b0``)."""
    __slots__ = ("index", "colour0", "light_col_a", "light_col_b", "light_dir1",
                 "clip_near", "clip_far", "fog_col", "fog_near", "fog_far",
                 "fog_floor", "light_dir2", "i90")

    def __init__(self, index, raw_words, raw_floats, light_dir2, i90):
        def rgb(w):
            return (w & 0xFF, (w >> 8) & 0xFF, (w >> 16) & 0xFF)
        self.index = index
        self.colour0 = rgb(raw_words[0])
        self.light_col_a = rgb(raw_words[1])
        self.light_col_b = rgb(raw_words[2])
        self.light_dir1 = tuple(raw_floats[3:6])
        self.clip_near = raw_floats[7] * FOG_SCALE
        self.clip_far = raw_floats[8] * FOG_SCALE
        self.fog_col = rgb(raw_words[9])
        self.fog_near = raw_floats[10] * FOG_SCALE
        self.fog_far = raw_floats[11] * FOG_SCALE
        self.fog_floor = raw_floats[12]
        self.light_dir2 = tuple(light_dir2)
        self.i90 = int(i90)

    @property
    def fog_enabled(self):
        return self.fog_far > self.fog_near and self.fog_floor < 255.0


class Chain:
    """A run of triangles and quads with one material.

    Faces wind counter-clockwise seen from their visible side (the game itself draws the
    clockwise side). ``quads`` start on the diagonal the game splits them along.
    ``normal`` is None for objects without a reflection. ``second_positions`` and
    ``second_colour`` are what an object with ``crossfade`` fades to, None for the others.
    ``second`` is the slot of the texture that it reflects."""
    __slots__ = ("offset", "slot", "second", "flags", "bucket", "alpha_ref", "extra_pass",
                 "group", "environment", "two_sided", "positions", "uv", "colour", "normal",
                 "second_positions", "second_colour",
                 "triangles", "quads", "box")

    @property
    def blend(self):
        if not self.flags & FLAG_BLENDED:
            return OPAQUE
        return (ALPHA, ADD, SUBTRACT, ALPHA)[(self.flags & 0xC) >> 2]

    @property
    def crossfade(self):
        """True when the chain fades to its second positions and colours (level animation drives it)."""
        return bool(self.flags & FLAG_CROSSFADE)

    @property
    def sort_bucket(self):
        """Runtime bucket index from ``FUN_0026ce60`` (bucket 0 maps to 0x17)."""
        return 0x17 if self.bucket == 0 else self.bucket


class Node:
    """A movable piece of a level. ``matrix`` (4x4, column vectors) places its chains."""
    __slots__ = ("index", "matrix", "group", "chains")


class Level:
    __slots__ = ("version", "textures", "static", "nodes", "environments", "occluders", "problems")


def _chain(buf, base, offset, problems):
    at = base + offset
    if at + 0xB0 > len(buf) or struct.unpack_from("<I", buf, at + 0xA4)[0] != offset:
        problems.append("bad draw object at %#x" % offset)
        return None
    c = Chain()
    c.offset = offset
    c.flags, c.environment, c.bucket = struct.unpack_from("<HBB", buf, at + 0x94)
    c.slot = struct.unpack_from("<h", buf, at + 0x98)[0]
    c.alpha_ref, c.extra_pass, c.group, c.second = buf[at + 0xA8:at + 0xAC]
    c.two_sided = bool(c.flags & FLAG_TWO_SIDED)
    c.box = np.frombuffer(buf, "<f4", 36, at).reshape(9, 4)[:, :3].astype(float)

    positions, uvs, colours, normals, tris, quads = [], [], [], [], [], []
    second_positions, second_colours = [], []
    used, p = 0, at + 0xB0
    while buf[p:p + 4] == PACKET:
        listed, mode, row, sided = False, 0, np.zeros(4, int), 0
        pos = uv = col = normal = floats = other_pos = other_col = None
        stop = None
        for cmd, u in vif.walk(buf, p, len(buf), dma_tags=False):
            if cmd == vif.STMOD:
                mode = u & 3
            elif cmd == vif.STROW:
                row = u.astype(np.int64)
            elif cmd == vif.MSCNT:
                stop = True
                break
            elif cmd >= 0x60:
                if u.components == 4 and u.bits == 32 and u.address == 0:
                    sided = u.data[0, 3:4].view("<u4")[0] & 0xFFFF
                    listed = bool(u.data[1, 1:2].view("<u4")[0] & 0x8000)
                elif u.components == 3:
                    # Large pieces use 32-bit integers.
                    points = (u.data if u.bits == 16 else u.data.view("<i4")).astype(np.int64)
                    if mode == 2:                        # each value adds to the previous one
                        points = np.cumsum(points, 0) + row[:3]
                    elif mode == 1:
                        points = points + row[:3]
                    if u.address == SECOND_POSITIONS:
                        other_pos = points
                    else:
                        floats, pos = u.data, points
                elif u.components == 4 and u.bits == 8 and u.address == NORMALS:
                    normal = u.data[:, :3]
                elif u.components == 4 and u.bits == 8 and u.address == SECOND_COLOURS:
                    other_col = u.data.view(np.uint8)
                elif u.components == 4 and u.bits == 8:
                    col = u.data.view(np.uint8)
                elif u.components == 2:
                    uv = u.data
                    if u.bits == 32:                     # early format: all plain floats
                        uv, pos = uv / UV_SCALE, floats / POSITION_SCALE
        if not stop:
            problems.append("packet at %#x does not end" % (p - base))
            break
        p = _after_mscnt(buf, p)
        if pos is None or uv is None or col is None or not len(pos) == len(uv) == len(col):
            problems.append("incomplete packet in chain %#x" % offset)
            continue
        n = len(pos)
        positions.append(pos)
        uvs.append(uv)
        colours.append(col)
        if normal is not None and len(normal) == n:
            normals.append(normal)
        if c.crossfade:
            whole = other_pos is not None and other_col is not None and len(other_pos) == len(other_col) == n
            if not whole:
                problems.append("no second version in chain %#x" % offset)
            second_positions.append(other_pos if whole else pos)
            second_colours.append(other_col if whole else col)
        c.two_sided |= bool(sided & 0x20)
        if listed:
            tris.append(np.arange(n - n % 3).reshape(-1, 3)[:, ::-1] + used)
            left = n % 3
        else:
            first = np.arange(0, n - n % 4, 4)[:, None]
            quads.append(first + np.array([2, 3, 1, 0]) + used)
            left = n % 4
            if left == 3:
                tris.append(np.array([[n - 1, n - 2, n - 3]]) + used)
                left = 0
        if left:
            problems.append("%d stray vertices in chain %#x" % (left, offset))
        used += n
    c.positions = np.concatenate(positions) * POSITION_SCALE if positions else np.zeros((0, 3))
    c.uv = np.concatenate(uvs) * UV_SCALE if uvs else np.zeros((0, 2))
    c.colour = np.concatenate(colours) / 128.0 if colours else np.zeros((0, 4))
    c.normal = np.concatenate(normals) / 127.0 if normals and len(normals) == len(positions) else None
    c.second_positions = np.concatenate(second_positions) * POSITION_SCALE if second_positions else None
    c.second_colour = np.concatenate(second_colours) / 128.0 if second_colours else None
    c.triangles = np.concatenate(tris) if tris else np.zeros((0, 3), int)
    c.quads = np.concatenate(quads) if quads else np.zeros((0, 4), int)
    return c


def _after_mscnt(buf, start):
    """Offset behind the MSCNT that ends the packet at ``start`` (matching DirgePC bmd_chains.py)."""
    p = start
    end = len(buf)
    while p + 4 <= end:
        word = struct.unpack_from("<I", buf, p)[0]
        cmd, num = (word >> 24) & 0x7F, (word >> 16) & 0xFF
        if cmd == vif.MSCNT:
            return p + 4
        if cmd >= 0x60:
            n = num or 256
            bits = 16 * n if (cmd & 0xF) == 0xF else ((cmd >> 2 & 3) + 1) * (32, 16, 8, 16)[cmd & 3] * n
            p += 4 + ((bits + 31) // 32) * 4
        elif cmd == 0x4A:                               # MPG
            p += 4 + (num or 256) * 8
        elif cmd in (0x50, 0x51):                       # DIRECT / DIRECTHL
            p += 4 + ((word & 0xFFFF) or 65536) * 16
        elif cmd == vif.STMASK:
            p += 8
        elif cmd in (vif.STROW, vif.STCOL):
            p += 20
        else:
            p += 4
    return end


def _tree(buf, base, root, problems):
    """Draw objects of the static box tree, each once, in tree order."""
    out, seen, todo = [], set(), [root]
    while todo:
        off = todo.pop()
        if not off or off in seen or base + off + 0xB0 > len(buf):
            continue
        seen.add(off)
        count = struct.unpack_from("<I", buf, base + off + 0xA0)[0]
        if base + off + 0xB0 + 16 * count > len(buf):
            problems.append("bad box tree node at %#x" % off)
            continue
        out += [struct.unpack_from("<I", buf, base + off + 0xB0 + 16 * i)[0] for i in range(count)]
        todo += reversed(struct.unpack_from("<8I", buf, base + off + 0x80))
    return list(dict.fromkeys(out))


def load(buf):
    """Decode the level model of a ``model.rfd`` container."""
    chunk = next((c for c in container.parse(buf) if c.ext == "bmd"), None)
    if chunk is None or buf[chunk.payload:chunk.payload + 4] != MAGIC:
        raise LevelError("no level model in this file")
    base = chunk.payload
    level = Level()
    level.problems = []
    level.version, node_count, _unused, texture_count, mesh_count = struct.unpack_from("<I4H", buf, base + 4)
    textures, meshes, occluders_off, nodes, root = struct.unpack_from("<5I", buf, base + 0x10)
    level.textures = [e & 0xFF for e in struct.unpack_from("<%dI" % texture_count, buf, base + textures)]
    level.environments = []
    if level.version >= MIN_ENV_VERSION:
        for i in range(ENV_SLOTS):
            eo = base + ENV_OFF + i * ENV_STRIDE
            if eo + ENV_STRIDE > chunk.end:
                break
            words = struct.unpack_from("<13I", buf, eo)
            floats = struct.unpack_from("<13f", buf, eo)
            dir2 = struct.unpack_from("<3f", buf, eo + 0x84)
            i90 = struct.unpack_from("<i", buf, eo + 0x90)[0]
            level.environments.append(Environment(i, words, floats, dir2, i90))
    level.occluders = []
    if occluders_off and base + occluders_off + 0x10 <= chunk.end:
        oc_base = base + occluders_off
        oc_count = struct.unpack_from("<I", buf, oc_base)[0]
        if oc_base + 0x10 + 0xE0 * oc_count <= chunk.end:
            for i in range(oc_count):
                eo = oc_base + 0x10 + 0xE0 * i
                quad = [struct.unpack_from("<3f", buf, eo + 16 * j) for j in range(4)]
                level.occluders.append(quad)
    level.static = []
    for off in _tree(buf, base, root, level.problems) if len(buf) > base + root else []:
        c = _chain(buf, base, off, level.problems)
        if c is not None:
            level.static.append(c)
    level.nodes = []
    for i in range(node_count):
        at = base + struct.unpack_from("<I", buf, base + nodes + 4 * i)[0]
        node = Node()
        node.index = i
        node.matrix = np.frombuffer(buf, "<f4", 16, at).reshape(4, 4).astype(float).T
        node.matrix[3] = 0.0, 0.0, 0.0, 1.0
        mesh, node.group = struct.unpack_from("<HxB", buf, at + 0xC4)
        count = struct.unpack_from("<I", buf, at + 0xC8)[0]
        node.chains = []
        if mesh < mesh_count:
            entry = base + struct.unpack_from("<I", buf, base + meshes + 4 * mesh)[0]
            table = base + struct.unpack_from("<I", buf, entry + 8)[0]
            for off in struct.unpack_from("<%dI" % count, buf, table):
                c = _chain(buf, base, off, level.problems)
                if c is not None:
                    node.chains.append(c)
        else:
            level.problems.append("node %d names mesh %d" % (i, mesh))
        level.nodes.append(node)
    return level


# -- animation ----------------------------------------------------------------

class Track:
    """Curves that drive one node: each is an array [key, (time, value, in, out)] or None.

    ``position`` is in tenths of a unit and ``rotation`` in degrees, both with Y and Z the
    other way round than the geometry; ``u``/``v`` scroll the texture, ``blend`` (percent)
    fades to the second version of a chain."""
    __slots__ = ("node", "position", "rotation", "u", "v", "blend")

    @property
    def moves(self):
        return any(c is not None for c in self.position + self.rotation)


class LevelAnimation:
    __slots__ = ("index", "autoplay", "loop", "held", "tracks")

    @property
    def length(self):
        curves = [c for t in self.tracks for c in t.position + t.rotation + [t.u, t.v, t.blend]]
        return max((float(c[-1, 0]) for c in curves if c is not None and len(c)), default=0.0)


def load_animations(buf):
    """Animations of an ``anm.kfd`` file. Times are frames at 30 per second."""
    out = []
    if len(buf) < 4:
        return out
    count = struct.unpack_from("<I", buf, 0)[0]
    if 4 + 4 * count > len(buf):
        raise LevelError("not a level animation file")
    for i, at in enumerate(struct.unpack_from("<%dI" % count, buf, 4)):
        tracks, flags, _x, held = struct.unpack_from("<4h", buf, at)
        track_table, curve_table = struct.unpack_from("<2I", buf, at + 8)

        def curve(number):
            if number < 0:
                return None
            c = struct.unpack_from("<I", buf, curve_table + 4 * number)[0]
            keys = struct.unpack_from("<H", buf, c)[0]
            return np.frombuffer(buf, "<f4", 4 * keys, c + 4).reshape(-1, 4).astype(float) if keys else None

        a = LevelAnimation()
        a.index, a.autoplay, a.loop, a.held, a.tracks = i, bool(flags & 1), not flags & 2, bool(held), []
        for j in range(tracks):
            e = struct.unpack_from("<I", buf, track_table + 4 * j)[0]
            t = Track()
            t.node = struct.unpack_from("<h", buf, e + 0x10)[0]
            c = struct.unpack_from("<12h", buf, e + 0x14)
            t.position, t.rotation = [curve(n) for n in c[0:3]], [curve(n) for n in c[3:6]]
            t.u, t.v, t.blend = curve(c[9]), curve(c[10]), curve(c[11])
            if t.node >= 0:
                a.tracks.append(t)
        out.append(a)
    return out
