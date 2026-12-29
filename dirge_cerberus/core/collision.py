# SPDX-License-Identifier: GPL-3.0-or-later
"""Level collision (``cid``) and area streaming boxes (``eib``) inside ``06ZZCC11`` files.

Supports both CID families shipped on the disc:
- v2 (test/tutorial maps): inline type-7 quad leaves.
- v9-v19 (all retail maps): three collision sub-trees (``+0x38`` walk mesh & character
  primitives, ``+0x58`` raycast/visibility, ``+0x78`` physics-prop primitives) holding
  tag-0 indexed faces, tag-1 oriented primitives, and tag-2 VU/VIF-packed packets, the
  surface visibility bitmask table at ``+0x20/+0x24``, and (for ``version >= 0x12``) the
  ``+0x98`` light grid (``tag == 3`` records of stride ``0x70``, ``FUN_00270d08``).
"""
import math
import struct

import numpy as np

from . import container

SRC_INLINE, SRC_INDEXED, SRC_VU_PACKED, SRC_PRIM = 0, 1, 2, 3
SUBTREE_OFFS = (0x38, 0x58, 0x78, 0x98)
_MAX_POLY = 65536
_MAX_VERT = 65536


class CollisionError(Exception):
    pass


class WalkPoly:
    """One sub-tree-0 tag-0 walk-mesh polygon (``FUN_00357d48``)."""
    __slots__ = ("verts", "flags", "material", "neighbors")

    def __init__(self, verts, flags, material, neighbors):
        self.verts = verts          # tuple of 3 or 4 vertex indices into walk_verts
        self.flags = flags          # u16 +0x04
        self.material = material    # u16 +0x06 (footstep surface class)
        self.neighbors = neighbors  # tuple of 4 poly indices (-1 = boundary wall)


class EibBox:
    """One area-streaming trigger volume from an ``eib`` chunk (``FUN_00271b60``)."""
    __slots__ = ("index", "matrix", "box_type", "flags", "chunks")

    def __init__(self, index, matrix, box_type, flags, chunks):
        self.index = index
        self.matrix = matrix        # 4x4 float, column-vector transform (inverse world->unit cube)
        self.box_type = box_type
        self.flags = flags
        self.chunks = chunks        # (chunk_a, chunk_b)


class LightRecord:
    """One point or spot light from a CID ``+0x98`` light grid (``tag == 3``, stride ``0x70``)."""
    __slots__ = ("index", "offset", "position", "light_type", "spot_dir", "spot_cos",
                 "rgb", "intensity")

    def __init__(self, index, offset, position, light_type, spot_dir, spot_cos, rgb, intensity):
        self.index = int(index)
        self.offset = int(offset)
        self.position = tuple(float(x) for x in position)
        self.light_type = int(light_type)       # 2 = spot light
        self.spot_dir = tuple(float(x) for x in spot_dir)
        self.spot_cos = float(spot_cos)
        self.rgb = tuple(float(x) for x in rgb)
        self.intensity = float(intensity)

    @property
    def is_spot(self):
        return self.light_type == 2


class LightGrid:
    """Cell-indexed room light grid at CID ``payload+0x98`` (``version >= 0x12``, ``FUN_00270d08``)."""
    __slots__ = ("cell_size", "x0", "z0", "nx", "nz", "cells", "lights")

    def __init__(self, cell_size, x0, z0, nx, nz, cells, lights):
        self.cell_size = float(cell_size)
        self.x0 = float(x0)
        self.z0 = float(z0)
        self.nx = int(nx)
        self.nz = int(nz)
        self.cells = cells          # list[list[int]] indices into self.lights
        self.lights = lights        # list[LightRecord]


class CollisionData:
    """Decoded ``cid`` payload."""
    __slots__ = ("version", "vertices", "triangles", "surface", "subtree", "source",
                 "mask", "surf_index", "walk_verts", "walk_polys", "surf_table",
                 "light_grid", "problems")

    def __init__(self, version=0):
        self.version = version
        self.vertices = np.zeros((0, 3), np.float32)
        self.triangles = np.zeros((0, 3), np.int32)
        self.surface = np.zeros(0, np.uint32)
        self.subtree = np.zeros(0, np.uint8)
        self.source = np.zeros(0, np.uint8)
        self.mask = np.zeros(0, np.uint16)
        self.surf_index = np.zeros(0, np.int16)
        self.walk_verts = np.zeros((0, 3), np.float32)
        self.walk_polys = []
        self.surf_table = []        # list of (u32, u32, u32, u32) visibility bitmasks
        self.light_grid = None      # LightGrid or None
        self.problems = []


def _parse_light_grid(buf, base, limit):
    """Parse CID ``payload+0x98`` light grid (``version >= 0x12``, ``FUN_0026a710`` / ``FUN_00270d08``)."""
    if base + 0xB0 > limit:
        return None
    count = struct.unpack_from("<i", buf, base + 0x98)[0]
    grid_rel = struct.unpack_from("<I", buf, base + 0xA8)[0]
    if count <= 0 or not grid_rel:
        return None
    g = base + grid_rel
    if g + 0x10 > limit:
        return None
    cell_size, x0, z0 = struct.unpack_from("<3f", buf, g)
    nx, nz = struct.unpack_from("<2h", buf, g + 0x0C)
    ncells = nx * nz
    if nx <= 0 or nz <= 0 or ncells > 1000000 or g + 0x10 + 4 * ncells > limit:
        return None
    lights, by_rel, cells = [], {}, []
    for c in range(ncells):
        cl_rel = struct.unpack_from("<I", buf, g + 0x10 + 4 * c)[0]
        cell_list = []
        if cl_rel:
            cl = base + cl_rel
            if cl + 16 <= limit:
                n = struct.unpack_from("<i", buf, cl)[0]
                if 0 < n < 100000 and cl + 16 + 4 * n <= limit:
                    for k in range(n):
                        r_rel = struct.unpack_from("<I", buf, cl + 16 + 4 * k)[0]
                        if r_rel not in by_rel:
                            ro = base + r_rel
                            if ro + 0x70 > limit:
                                continue
                            pos = struct.unpack_from("<3f", buf, ro + 0x40)
                            ltype = struct.unpack_from("<i", buf, ro + 0x4C)[0]
                            spot = struct.unpack_from("<4f", buf, ro + 0x50)
                            rgb = struct.unpack_from("<3f", buf, ro + 0x60)
                            intensity = struct.unpack_from("<f", buf, ro + 0x6C)[0]
                            by_rel[r_rel] = len(lights)
                            lights.append(LightRecord(
                                by_rel[r_rel], r_rel, pos, ltype, spot[:3], spot[3], rgb, intensity))
                        cell_list.append(by_rel[r_rel])
        cells.append(cell_list)
    return LightGrid(cell_size, x0, z0, nx, nz, cells, lights) if lights else None


def _parse_v2(buf, base, end, out):
    """Scan inline type-7 quad-soup leaves (FORMAT.md section 2)."""
    verts, tris = [], []
    p = base + 0x20
    limit = end - 0x34
    while p <= limit:
        w_c = struct.unpack_from("<f", buf, p + 0x0C)[0]
        w_h = struct.unpack_from("<f", buf, p + 0x1C)[0]
        cnt, tag = struct.unpack_from("<II", buf, p + 0x24)
        if w_c == 1.0 and w_h == 1.0 and tag == 7 and 0 < cnt < 100000:
            qstart = p + 0x34
            qend = qstart + cnt * 0x34 - 4
            if qend <= end:
                for q in range(cnt):
                    o = qstart + q * 0x34
                    v = np.frombuffer(buf, "<f4", 12, o).reshape(4, 3).copy()
                    b = len(verts) * 4
                    verts.append(v)
                    tris.append((b + 0, b + 1, b + 2))
                    tris.append((b + 2, b + 1, b + 3))
                p = (qend + 3) & ~3
                continue
        p += 4
    if verts:
        out.vertices = np.concatenate(verts).astype(np.float32)
        out.triangles = np.asarray(tris, np.int32)
        n = len(tris)
        out.surface = np.zeros(n, np.uint32)
        out.subtree = np.zeros(n, np.uint8)
        out.source = np.full(n, SRC_INLINE, np.uint8)
        out.mask = np.zeros(n, np.uint16)
        out.surf_index = np.full(n, -1, np.int16)


def _read_unpack_ints(buf, byte_off, count, ncomp, bits, unsigned):
    """Read VIF UNPACK elements as int64 array [count, ncomp]."""
    total = count * ncomp
    if bits == 32:
        fmt = "<u4" if unsigned else "<i4"
        return np.frombuffer(buf, fmt, total, byte_off).reshape(count, ncomp).astype(np.int64)
    if bits == 16:
        fmt = "<u2" if unsigned else "<i2"
        return np.frombuffer(buf, fmt, total, byte_off).reshape(count, ncomp).astype(np.int64)
    fmt = "u1" if unsigned else "i1"
    return np.frombuffer(buf, fmt, total, byte_off).reshape(count, ncomp).astype(np.int64)


def _parse_tag2_packet(buf, pkt, end):
    """Decode one tag-2 VIF0 packet -> (verts [N,3], tris [(a,b,c,surf)], surf_idx) or None."""
    if pkt + 0x10 > end:
        return None
    qwc = struct.unpack_from("<H", buf, pkt + 0x0E)[0]
    nwords = int(qwc) * 4
    pend = pkt + nwords * 4
    if nwords == 0 or pend > end:
        # Fallback: scan conservatively until end if qwc header is absent/invalid
        pend = end

    mode = 0
    row = np.zeros(4, np.int64)
    ntri = -1
    surf_idx = -1
    facew = None
    p = pkt
    while p + 4 <= pend:
        code = struct.unpack_from("<I", buf, p)[0]
        p += 4
        cmd = (code >> 24) & 0x7F
        num = (code >> 16) & 0xFF
        imm = code & 0xFFFF
        if cmd in (0x00, 0x01, 0x10, 0x11, 0x13, 0x14, 0x15, 0x17):
            continue
        if cmd == 0x05:
            mode = imm & 3
            continue
        if cmd == 0x20:
            p += 4
            continue
        if cmd == 0x31:
            p += 16
            continue
        if cmd == 0x30:
            if p + 16 > pend:
                return None
            row = np.frombuffer(buf, "<i4", 4, p).astype(np.int64)
            p += 16
            continue
        if (cmd & 0x60) != 0x60:
            continue

        ncomp = ((cmd >> 2) & 3) + 1
        vl = cmd & 3
        bits = 32 if vl == 0 else (16 if vl == 1 else (8 if vl == 2 else 16))
        unsigned = (imm & 0x4000) != 0
        addr = imm & 0x3FF
        data_words = (num * ncomp * bits + 31) // 32
        data_off = p
        p += data_words * 4
        if p > pend:
            return None

        if ncomp == 1 and bits == 16 and addr == 0:
            hdr = _read_unpack_ints(buf, data_off, num, 1, 16, unsigned)[:, 0]
            if num >= 1:
                ntri = int(hdr[0])
            if num >= 4:
                raw_idx = int(hdr[3]) & 0xFFFF
                surf_idx = raw_idx - 0x10000 if raw_idx >= 0x8000 else raw_idx
        elif ncomp == 1 and bits == 32:
            if 0 < num <= _MAX_POLY:
                facew = _read_unpack_ints(buf, data_off, num, 1, 32, True)[:, 0]
        elif ncomp == 3 and bits in (16, 32):
            if ntri < 0 or facew is None or num > _MAX_VERT:
                return None
            nfaces = len(facew)
            nquad = nfaces - ntri
            if nquad < 0 or 3 * ntri + 4 * nquad != num:
                return None
            raw = _read_unpack_ints(buf, data_off, num, 3, bits, unsigned)
            if mode == 2:
                pts = np.cumsum(raw, axis=0) + row[:3]
            elif mode == 1:
                pts = raw + row[:3]
            else:
                pts = raw
            verts = pts.astype(np.float32) / 16.0
            if not np.isfinite(verts).all():
                return None
            tris = []
            vi = 0
            for f in range(ntri):
                sw = int(facew[f])
                tris.append((vi, vi + 1, vi + 2, sw))
                vi += 3
            for f in range(ntri, nfaces):
                sw = int(facew[f])
                tris.append((vi, vi + 1, vi + 2, sw))
                tris.append((vi, vi + 2, vi + 3, sw))
                vi += 4
            return verts, tris, surf_idx
    return None


def _tessellate_primitive(shape_type, mat_4x4):
    """Tessellate a unit tag-1 primitive (half/radius 10) transformed by ``mat_4x4`` (row-vec)."""
    # Row-vector matrix from file: [x y z 1] @ M
    if shape_type in (0, 1):
        # Sphere: 6 rings x 12 segments
        rings, segs = 6, 12
        local = [[0.0, 10.0, 0.0]]
        for r in range(1, rings):
            phi = math.pi * r / rings
            y, rad = 10.0 * math.cos(phi), 10.0 * math.sin(phi)
            for s in range(segs):
                th = 2.0 * math.pi * s / segs
                local.append([rad * math.cos(th), y, rad * math.sin(th)])
        local.append([0.0, -10.0, 0.0])
        tris = []
        for s in range(segs):
            sn = (s + 1) % segs
            tris.append((0, 1 + sn, 1 + s))
        for r in range(rings - 2):
            a = 1 + r * segs
            b = a + segs
            for s in range(segs):
                sn = (s + 1) % segs
                tris.append((a + s, a + sn, b + s))
                tris.append((a + sn, b + sn, b + s))
        bot = len(local) - 1
        base = 1 + (rings - 2) * segs
        for s in range(segs):
            sn = (s + 1) % segs
            tris.append((bot, base + s, base + sn))
    elif shape_type in (3, 4):
        # Cylinder around local Y, y in [-10, 10], radius 10
        segs = 12
        local = []
        for y in (-10.0, 10.0):
            for s in range(segs):
                th = 2.0 * math.pi * s / segs
                local.append([10.0 * math.cos(th), y, 10.0 * math.sin(th)])
        c_bot, c_top = len(local), len(local) + 1
        local.append([0.0, -10.0, 0.0])
        local.append([0.0, 10.0, 0.0])
        tris = []
        for s in range(segs):
            sn = (s + 1) % segs
            tris.append((s, sn, segs + s))
            tris.append((sn, segs + sn, segs + s))
            tris.append((c_bot, sn, s))
            tris.append((c_top, segs + s, segs + sn))
    else:
        # Box [-10..10]^3 (type 2 or fallback)
        local = [[x, y, z] for z in (-10.0, 10.0) for y in (-10.0, 10.0) for x in (-10.0, 10.0)]
        tris = [
            (0, 2, 1), (1, 2, 3),  # -z
            (4, 5, 6), (5, 7, 6),  # +z
            (0, 1, 4), (1, 5, 4),  # -y
            (2, 6, 3), (3, 6, 7),  # +y
            (0, 4, 2), (2, 4, 6),  # -x
            (1, 3, 5), (3, 7, 5),  # +x
        ]
    pts = np.asarray(local, np.float64)
    hom = np.column_stack([pts, np.ones(len(pts))])
    world = (hom @ mat_4x4)[:, :3].astype(np.float32)
    return world, tris


def parse_cid(buf, base, end=None):
    """Decode one ``cid`` payload starting at ``base``."""
    limit = len(buf) if end is None else min(end, len(buf))
    if base + 0x20 > limit:
        raise CollisionError("cid payload too short")
    version = struct.unpack_from("<I", buf, base + 4)[0]
    out = CollisionData(version)
    if version < 9:
        _parse_v2(buf, base, limit, out)
        return out

    # Visibility surface bitmask table at +0x20 / +0x24
    st_count = struct.unpack_from("<i", buf, base + 0x20)[0]
    st_ptr = struct.unpack_from("<I", buf, base + 0x24)[0]
    if 0 < st_count < 65536 and base + st_ptr + st_count * 16 <= limit:
        for i in range(st_count):
            out.surf_table.append(struct.unpack_from("<4I", buf, base + st_ptr + i * 16))

    all_verts = []
    all_tris = []
    all_surf = []
    all_sub = []
    all_src = []
    all_mask = []
    all_sidx = []
    vert_total = 0

    walk_verts_map = {}
    walk_verts = []
    walk_poly_records = []       # (face_offset_rel, verts, flags, material, nbr_ptrs)
    walk_face_to_idx = {}

    # For version >= 0x12, sub-tree 3 (+0x98) holds tag-3 light-grid records, not collision geometry.
    if version >= 0x12:
        out.light_grid = _parse_light_grid(buf, base, limit)
    col_subtrees = SUBTREE_OFFS[:3] if version >= 0x12 else SUBTREE_OFFS

    for sub_idx, sub_off in enumerate(col_subtrees):
        if base + sub_off + 0x14 > limit:
            continue
        ncount = struct.unpack_from("<i", buf, base + sub_off)[0]
        pool_rel, arr_rel = struct.unpack_from("<II", buf, base + sub_off + 8)
        if not (0 < ncount <= 2000000) or base + arr_rel + ncount * 4 > limit:
            continue
        pool_ok = base + pool_rel < limit

        for i in range(ncount):
            node_rel = struct.unpack_from("<I", buf, base + arr_rel + i * 4)[0]
            node = base + node_rel
            if node + 0x40 > limit:
                continue
            tag, count = struct.unpack_from("<II", buf, node)

            if tag == 0 and pool_ok:
                if node + 0x40 + count * 0x20 > limit:
                    continue
                pool = base + pool_rel
                for f in range(count):
                    fo_rel = node_rel + 0x40 + f * 0x20
                    fo = base + fo_rel
                    w0, flags, mat = struct.unpack_from("<IHH", buf, fo)
                    nv = w0 & 0x0F
                    if nv not in (3, 4):
                        continue
                    idx = struct.unpack_from("<4H", buf, fo + 8)[:nv]
                    pts = []
                    bad = False
                    for vi in idx:
                        vo = pool + vi * 0x10
                        if vo + 12 > limit:
                            bad = True
                            break
                        pts.append(struct.unpack_from("<3f", buf, vo))
                    if bad:
                        continue
                    local_base = vert_total
                    all_verts.append(np.asarray(pts, np.float32))
                    vert_total += nv
                    sw = w0 >> 4
                    for k in range(1, nv - 1):
                        all_tris.append((local_base, local_base + k, local_base + k + 1))
                        all_surf.append(sw)
                        all_sub.append(sub_idx)
                        all_src.append(SRC_INDEXED)
                        all_mask.append(0)
                        all_sidx.append(-1)

                    if sub_idx == 0:
                        mapped = []
                        for vi in idx:
                            if vi not in walk_verts_map:
                                walk_verts_map[vi] = len(walk_verts)
                                vo = pool + vi * 0x10
                                walk_verts.append(struct.unpack_from("<3f", buf, vo))
                            mapped.append(walk_verts_map[vi])
                        nbrs = struct.unpack_from("<4I", buf, fo + 0x10)
                        walk_face_to_idx[fo_rel] = len(walk_poly_records)
                        walk_poly_records.append((mapped, flags, mat, nbrs))

            elif tag == 1:
                if node + 0xA0 > limit:
                    continue
                shape_type, class_word, flag_word = struct.unpack_from("<III", buf, node + 0x40)
                mat = np.frombuffer(buf, "<f4", 16, node + 0x60).reshape(4, 4).astype(np.float64)
                pts, tris = _tessellate_primitive(shape_type, mat)
                local_base = vert_total
                all_verts.append(pts)
                vert_total += len(pts)
                mask = class_word & 0xFFFF
                for a, b, c in tris:
                    all_tris.append((local_base + a, local_base + b, local_base + c))
                    all_surf.append(flag_word)
                    all_sub.append(sub_idx)
                    all_src.append(SRC_PRIM)
                    all_mask.append(mask)
                    all_sidx.append(-1)

            elif tag == 2:
                if node + 0x40 + count * 4 > limit:
                    continue
                for k in range(count):
                    pkt_rel = struct.unpack_from("<I", buf, node + 0x40 + k * 4)[0]
                    pkt = base + pkt_rel
                    if pkt + 0x10 > limit:
                        continue
                    pkt_mask = struct.unpack_from("<H", buf, pkt + 0x08)[0]
                    decoded = _parse_tag2_packet(buf, pkt, limit)
                    if decoded is None:
                        continue
                    verts, tris, sidx = decoded
                    local_base = vert_total
                    all_verts.append(verts)
                    vert_total += len(verts)
                    for a, b, c, sw in tris:
                        all_tris.append((local_base + a, local_base + b, local_base + c))
                        all_surf.append(sw)
                        all_sub.append(sub_idx)
                        all_src.append(SRC_VU_PACKED)
                        all_mask.append(pkt_mask)
                        all_sidx.append(sidx)

    if all_verts:
        out.vertices = np.concatenate(all_verts).astype(np.float32)
        out.triangles = np.asarray(all_tris, np.int32)
        out.surface = np.asarray(all_surf, np.uint32)
        out.subtree = np.asarray(all_sub, np.uint8)
        out.source = np.asarray(all_src, np.uint8)
        out.mask = np.asarray(all_mask, np.uint16)
        out.surf_index = np.asarray(all_sidx, np.int16)

    if walk_verts:
        out.walk_verts = np.asarray(walk_verts, np.float32)
        for vidx, flags, mat, nbr_ptrs in walk_poly_records:
            resolved = tuple(walk_face_to_idx.get(ptr, -1) if ptr else -1 for ptr in nbr_ptrs)
            out.walk_polys.append(WalkPoly(tuple(vidx), flags, mat, resolved))
    return out


def parse_eib(buf, base, end=None):
    """Decode an ``eib`` area-streaming box list starting at ``base``."""
    limit = len(buf) if end is None else min(end, len(buf))
    if base + 8 > limit:
        return []
    count = struct.unpack_from("<i", buf, base)[0]
    if not (0 < count < 4096) or base + 8 + count * 4 > limit:
        return []
    out = []
    for i in range(count):
        rel = struct.unpack_from("<I", buf, base + 8 + i * 4)[0]
        at = base + rel
        if at + 0x54 > limit:
            continue
        # File stores row-vector matrix; transpose for column-vector math.
        mat = np.frombuffer(buf, "<f4", 16, at).reshape(4, 4).astype(np.float64).T
        btype, flags = struct.unpack_from("<II", buf, at + 0x40)
        ca, cb = buf[at + 0x50], buf[at + 0x51]
        out.append(EibBox(i, mat, btype, flags, (ca, cb)))
    return out


def load(buf):
    """Load ``(CollisionData | None, [EibBox])`` from a ``06ZZCC11`` RFD container."""
    cid = None
    eib = []
    for c in container.parse(buf):
        if c.ext == "cid":
            cid = parse_cid(buf, c.payload, c.end)
        elif c.ext == "eib":
            eib = parse_eib(buf, c.payload, c.end)
    return cid, eib
