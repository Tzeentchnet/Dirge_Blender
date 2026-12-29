# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage files (``06ZZ0001``, ``bzd*``): actor placements, triggers, ladders, gimmicks and sounds.

Verified section strides from ``DirgePC``:
- section 0: parameter sets (``0x20c`` B, model name at ``+0x20``)
- section 1: actor placements (``0x74`` B, matrix ``FUN_0055a168``)
- section 8: triggers & ladders (``0xc0`` B; ``+0xaa`` == 1 bottom, 2 top)
- section 9: paths (``0x20`` B header)
- section 14: gimmick types (``0x48`` B)
- section 15: gimmick instances (``0x90`` B)
- section 22: placed sound volumes (``0xc0`` B; ``+0xaa`` == 7)
- section 24: enemy weapon records (``0x104`` B)
"""
import struct

import numpy as np

SEC0_STRIDE = 0x20C
SEC1_STRIDE = 0x74
SEC8_STRIDE = 0xC0
SEC9_STRIDE = 0x20
SEC14_STRIDE = 0x48
SEC15_STRIDE = 0x90
SEC22_STRIDE = 0xC0
SEC24_STRIDE = 0x104


class StageError(Exception):
    pass


class Placement:
    """One actor placement from section 1."""
    __slots__ = ("index", "param_set", "model", "group", "ai_mode", "pos", "face",
                 "up", "flags", "tag", "matrix")

    def __init__(self, index, param_set, model, group, ai_mode, pos, face, up, flags, tag):
        self.index = index
        self.param_set = param_set
        self.model = model
        self.group = group
        self.ai_mode = ai_mode
        self.pos = pos
        self.face = face
        self.up = up
        self.flags = flags
        self.tag = tag
        # FUN_0055a168: rows = (up x face, up, face, pos); transpose to column-vector 4x4.
        r0 = np.cross(up, face)
        mat = np.eye(4, dtype=np.float64)
        mat[:3, 0] = r0
        mat[:3, 1] = up
        mat[:3, 2] = face
        mat[:3, 3] = pos
        self.matrix = mat


class Trigger:
    """One trigger or ladder box from section 8."""
    __slots__ = ("index", "kind", "pair", "matrix", "box_min", "box_max")

    def __init__(self, index, kind, pair, matrix, box_min, box_max):
        self.index = index
        self.kind = kind            # 1 = ladder bottom, 2 = ladder top, other = trigger
        self.pair = pair
        self.matrix = matrix        # 4x4 column-vector matrix
        self.box_min = box_min
        self.box_max = box_max

    @property
    def is_ladder(self):
        return self.kind in (1, 2)


class GimmickType:
    """One gimmick definition from section 14."""
    __slots__ = ("index", "model", "material", "flags", "cls", "shape", "hp", "size")

    def __init__(self, index, model, material, flags, cls, shape, hp, size):
        self.index = index
        self.model = model
        self.material = material
        self.flags = flags
        self.cls = cls
        self.shape = shape
        self.hp = hp
        self.size = size


class Gimmick:
    """One placed gimmick / prop / item from section 15."""
    __slots__ = ("index", "type_index", "model", "matrix", "script", "flags", "area", "shape", "size")

    def __init__(self, index, type_index, model, matrix, script, flags, area, shape, size):
        self.index = index
        self.type_index = type_index
        self.model = model
        self.matrix = matrix        # 4x4 column-vector matrix
        self.script = script
        self.flags = flags
        self.area = area
        self.shape = shape
        self.size = size


class PlacedSound:
    """One placed sound / ambience volume from section 22 (``+0xaa == 7``)."""
    __slots__ = ("index", "name", "matrix", "box_min", "box_max", "shape",
                 "volume", "is_area", "linked_actor", "reverb")

    def __init__(self, index, name, matrix, box_min, box_max, shape,
                 volume, is_area, linked_actor, reverb):
        self.index = index
        self.name = name
        self.matrix = matrix
        self.box_min = box_min
        self.box_max = box_max
        self.shape = shape          # 0 box, 1 ellipsoid, 2 cylinder
        self.volume = volume
        self.is_area = is_area
        self.linked_actor = linked_actor
        self.reverb = reverb


class Stage:
    """Parsed ``06ZZ0001`` stage data."""
    __slots__ = ("magic", "version", "sections", "placements", "triggers",
                 "gimmick_types", "gimmicks", "sounds", "path_count", "weapon_count")

    def __init__(self, magic, version, sections):
        self.magic = magic
        self.version = version
        self.sections = sections
        self.placements = []
        self.triggers = []
        self.gimmick_types = []
        self.gimmicks = []
        self.sounds = []
        self.path_count = 0
        self.weapon_count = 0


def _cstr(raw):
    return raw.split(b"\0")[0].decode("latin-1").strip()


def _section_table(buf, max_sections=28):
    out = []
    for n in range(max_sections):
        at = 0x24 + 16 * n
        if at + 12 > len(buf):
            break
        off, count, stride = struct.unpack_from("<III", buf, at)
        out.append((off, count, stride))
    return out


def _col_matrix(buf, at):
    return np.frombuffer(buf, "<f4", 16, at).reshape(4, 4).astype(np.float64).T


def load(buf):
    """Parse a ``bzd*`` stage file buffer."""
    if len(buf) < 0x34 or buf[:3] != b"bzd":
        raise StageError("not a bzd stage file")
    magic = buf[:6].split(b"\0")[0].decode("latin-1")
    try:
        version = int(magic[3:])
    except ValueError:
        version = 0
    sections = _section_table(buf)
    stage = Stage(magic, version, sections)

    # Section 0 + 1: actor parameter sets and placements
    if len(sections) > 1:
        (o0, c0, s0), (o1, c1, s1) = sections[0], sections[1]
        if s0 == SEC0_STRIDE and s1 == SEC1_STRIDE and o0 + c0 * s0 <= len(buf) and o1 + c1 * s1 <= len(buf):
            for i in range(c1):
                o = o1 + i * s1
                ps = struct.unpack_from("<I", buf, o)[0]
                if ps >= c0:
                    continue
                model = _cstr(buf[o0 + ps * s0 + 0x20:o0 + ps * s0 + 0x28])
                group = struct.unpack_from("<H", buf, o + 4)[0]
                ai_mode = struct.unpack_from("<I", buf, o + 8)[0]
                pos = np.asarray(struct.unpack_from("<3f", buf, o + 0x0C), float)
                face = np.asarray(struct.unpack_from("<3f", buf, o + 0x1C), float)
                up = np.asarray(struct.unpack_from("<3f", buf, o + 0x2C), float)
                flags = struct.unpack_from("<I", buf, o + 0x40)[0]
                tag = _cstr(buf[o + 0x44:o + 0x4C])
                stage.placements.append(Placement(i, ps, model, group, ai_mode, pos, face, up, flags, tag))

    # Section 8: triggers & ladders
    if len(sections) > 8:
        o8, c8, s8 = sections[8]
        if s8 == SEC8_STRIDE and o8 + c8 * s8 <= len(buf):
            for i in range(c8):
                o = o8 + i * s8
                mat = _col_matrix(buf, o)
                bmin = np.asarray(struct.unpack_from("<3f", buf, o + 0x80), float)
                bmax = np.asarray(struct.unpack_from("<3f", buf, o + 0x90), float)
                pair = struct.unpack_from("<H", buf, o + 0xA6)[0]
                kind = buf[o + 0xAA]
                stage.triggers.append(Trigger(i, kind, pair, mat, bmin, bmax))

    # Section 9: paths count
    if len(sections) > 9:
        o9, c9, s9 = sections[9]
        if s9 == SEC9_STRIDE and o9 + c9 * s9 <= len(buf):
            stage.path_count = c9

    # Section 14 + 15: gimmick definitions and instances
    if len(sections) > 14:
        o14, c14, s14 = sections[14]
        if s14 == SEC14_STRIDE and o14 + c14 * s14 <= len(buf):
            for i in range(c14):
                o = o14 + i * s14
                model = _cstr(buf[o:o + 8])
                material = buf[o + 0x0A]
                flags = struct.unpack_from("<I", buf, o + 0x10)[0]
                cls, shape = buf[o + 0x14], buf[o + 0x15]
                hp = struct.unpack_from("<h", buf, o + 0x16)[0]
                size = struct.unpack_from("<3f", buf, o + 0x18)
                stage.gimmick_types.append(GimmickType(i, model, material, flags, cls, shape, hp, size))

    if len(sections) > 15:
        o15, c15, s15 = sections[15]
        if s15 == SEC15_STRIDE and o15 + c15 * s15 <= len(buf):
            types = stage.gimmick_types
            for i in range(c15):
                o = o15 + i * s15
                mat = _col_matrix(buf, o)
                ti = struct.unpack_from("<i", buf, o + 0x40)[0]
                script = struct.unpack_from("<h", buf, o + 0x44)[0]
                flags = struct.unpack_from("<I", buf, o + 0x48)[0]
                area = struct.unpack_from("<h", buf, o + 0x4C)[0]
                gtype = types[ti] if 0 <= ti < len(types) else (types[0] if types else None)
                stage.gimmicks.append(Gimmick(
                    i, ti, gtype.model if gtype else "", mat, script, flags, area,
                    gtype.shape if gtype else 0, gtype.size if gtype else (0.0, 0.0, 0.0)))

    # Section 22: placed sounds
    if len(sections) > 22:
        o22, c22, s22 = sections[22]
        if s22 == SEC22_STRIDE and o22 + c22 * s22 <= len(buf):
            for i in range(c22):
                o = o22 + i * s22
                if buf[o + 0xAA] != 7:
                    continue
                mat = _col_matrix(buf, o)
                bmin = np.asarray(struct.unpack_from("<3f", buf, o + 0x80), float)
                bmax = np.asarray(struct.unpack_from("<3f", buf, o + 0x90), float)
                linked = struct.unpack_from("<h", buf, o + 0xA8)[0]
                name = _cstr(buf[o + 0xB0:o + 0xB8])
                shape = buf[o + 0xB8]
                volume = buf[o + 0xBB]
                reverb = buf[o + 0xBC]
                is_area = buf[o + 0xBD] == 1
                stage.sounds.append(PlacedSound(i, name, mat, bmin, bmax, shape, volume,
                                                is_area, linked, reverb))

    # Section 24: enemy weapons count
    if len(sections) > 24:
        o24, c24, s24 = sections[24]
        if s24 == SEC24_STRIDE and o24 + c24 * s24 <= len(buf):
            stage.weapon_count = c24

    return stage
