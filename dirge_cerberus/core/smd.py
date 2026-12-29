# SPDX-License-Identifier: GPL-3.0-or-later
"""Skinned character meshes (``smd`` chunks, SM2)."""
import struct

import numpy as np

from . import container, vif

MAGIC = b"SM2\0"
ALPHA_TEST = 0x02          # descriptor flag: cut out / blended by texture alpha (AREF 100)
ENVIRONMENT = 0x60         # descriptor flags: reflection pass drawn over the base pass
NOT_ON_OPAQUE = 0x100      # descriptor flag: no reflection where the texture's alpha is 0x80 or more
GS_AREF = 100              # FUN_005b19b8: TEST 0x5364d -> ATE GEQUAL AREF 100
POOL = 256


class ClothGroup:
    """One simulated cloth group from ``P+0x24`` (``FUN_005b0d30``)."""
    __slots__ = ("gravity", "blend", "damping", "verts", "pinned",
                 "ca", "cb", "pa", "pb", "rest")

    def __init__(self, gravity, blend, damping, verts, pinned, ca, cb, pa, pb, rest):
        self.gravity = float(gravity)
        self.blend = float(blend)
        self.damping = float(damping)
        self.verts = verts          # np.ndarray [nv] cloth vertex indices
        self.pinned = pinned        # np.ndarray [nv] bool
        self.ca = ca                # np.ndarray [nc] endpoint A cloth vertex index
        self.cb = cb                # np.ndarray [nc] endpoint B cloth vertex index
        self.pa = pa                # np.ndarray [nc] bool
        self.pb = pb                # np.ndarray [nc] bool
        self.rest = rest            # np.ndarray [nc] rest lengths

    def to_dict(self):
        return {
            "gravity": self.gravity,
            "blend": self.blend,
            "damping": self.damping,
            "vertex_count": len(self.verts),
            "pinned_count": int(np.sum(self.pinned)),
            "constraint_count": len(self.rest),
        }


class MeshError(Exception):
    pass


class Draw:
    """A run of triangles that share one material."""
    __slots__ = ("slot", "environment", "shine", "flags", "group", "deferred", "draw_order",
                 "indices", "uv", "colour")

    @property
    def alpha_test(self):
        return bool(self.flags & ALPHA_TEST)

    @property
    def is_reflection(self):
        return bool(self.flags & ENVIRONMENT)


class Mesh:
    """One ``smd`` chunk at its rest pose, in model space.

    ``influences`` holds (vertex, bone, weight) as three arrays; ``draws`` index ``positions``."""
    __slots__ = ("name", "version", "variant", "positions", "normals", "influences", "draws",
                 "cloth", "cloth_groups", "cloth_vertex_map", "spread", "problems")

    @property
    def triangle_count(self):
        return sum(len(d.indices) for d in self.draws)


class _Pool:
    """The 256 vertices of a group while its skinning batches run."""

    def __init__(self):
        self.position = np.zeros((POOL, 3))
        self.normal = np.zeros((POOL, 3))
        self.seen = np.zeros(POOL, bool)
        self.parts = [[] for _ in range(POOL)]       # [(bone, weight, posed position)]


def _skin_batches(buf, base, group, world, problems):
    pool = _Pool()
    offset = struct.unpack_from("<I", buf, group + 0x0C)[0]
    if not offset or base + offset + 0x10 > len(buf):
        return pool
    head = base + offset
    count, scale, control, raw = struct.unpack_from("<ifii", buf, head)
    scale /= 4096.0
    raw += head
    for i in range(max(count, 0)):
        at = head + control + 8 * i
        if at + 8 > len(buf):
            problems.append("skin control list runs past the file")
            break
        bone, fresh, added, qwc, stride = struct.unpack_from("<hBBhh", buf, at)
        start, raw = raw, raw + max(stride, 0)
        total = fresh + added
        if not total or qwc <= 0:
            continue
        if not 0 <= bone < len(world):
            problems.append("skin batch names bone %d" % bone)
            continue
        position = attribute = weight = None
        for cmd, u in vif.walk(buf, start, start + 16 * qwc, dma_tags=False):
            if cmd < 0x60:
                continue
            if u.components == 1 and u.bits == 32:
                weight = u.data[:, 0].astype(float)
            elif u.components == 3 and u.bits == 16:
                position = u.data.astype(float)
            elif u.components == 4 and u.bits == 8:
                attribute = u.data
        if position is None or attribute is None or min(len(position), len(attribute)) < total:
            problems.append("short skin batch")
            continue
        if weight is None or len(weight) < total:
            weight = np.ones(total)
            fresh = total
        rot, origin = world[bone][:3, :3], world[bone][:3, 3]
        posed = position[:total] * scale @ rot.T + origin
        normal = attribute[:total, :3] / 128.0 @ rot.T
        slots = (attribute[:total, 3].astype(int) + 0x80) & 0xFF
        for k in range(total):
            s, w = slots[k], weight[k]
            if k < fresh:                               # the first part starts the vertex anew
                pool.position[s] = w * posed[k]
                pool.normal[s] = w * normal[k]
                pool.parts[s] = [(bone, w, posed[k])]
                pool.seen[s] = True
            else:                                       # the rest adds one more bone to it
                pool.position[s] += w * posed[k]
                pool.normal[s] += w * normal[k]
                pool.parts[s].append((bone, w, posed[k]))
                if not pool.seen[s]:
                    problems.append("added weight before the first")
    return pool


def _cloth_skin(buf, base, world, vertices):
    """Skinning records of a cloth mesh (capes, coats): {vertex: [(bone, weight, posed, normal)]}.

    The game simulates such vertices and pulls them towards this skinned pose, which the
    animations drive like any other bone."""
    out = {}
    records = struct.unpack_from("<h", buf, base + 0x0C)[0]
    at = base + struct.unpack_from("<I", buf, base + 0x18)[0]
    scale = struct.unpack_from("<f", buf, base + 0x2C)[0] / 4096.0
    for _ in range(records):
        bone, count = struct.unpack_from("<hB", buf, at)
        at += 8
        for _ in range(count):
            x, y, z, v, nx, ny, nz, weight = struct.unpack_from("<4h3bxf", buf, at)
            at += 16
            if 0 <= v < vertices and 0 <= bone < len(world):
                rot, origin = world[bone][:3, :3], world[bone][:3, 3]
                out.setdefault(v, []).append((bone, weight, rot @ (np.array([x, y, z]) * scale) + origin,
                                              rot @ (np.array([nx, ny, nz]) / 128.0)))
    return out


def _cloth_groups(buf, base, end, count):
    """Parse ``count`` cloth simulation groups from ``P+0x24`` (``FUN_005b0d30``)."""
    groups = []
    if count <= 0 or base + 0x28 > end:
        return groups
    table_rel = struct.unpack_from("<I", buf, base + 0x24)[0]
    table = base + table_rel
    if not table_rel or table + 4 * count > end:
        return groups
    for gi in range(count):
        g_rel = struct.unpack_from("<I", buf, table + 4 * gi)[0]
        g = base + g_rel
        if not g_rel or g + 0x20 > end:
            continue
        gravity, blend, damping = struct.unpack_from("<3f", buf, g)
        nc, nv = struct.unpack_from("<2h", buf, g + 0x12)
        if nc < 0 or nv <= 0 or g + 0x20 + nc * 8 + nv * 2 > end:
            continue
        lst = struct.unpack_from("<%dH" % nv, buf, g + 0x20 + nc * 8)
        verts = np.array([x & 0x7FFF for x in lst], int)
        pinned = np.array([bool(x & 0x8000) for x in lst], bool)
        ca, cb, pa, pb, rest = [], [], [], [], []
        for k in range(nc):
            a_idx, b_idx = buf[g + 0x20 + 8 * k], buf[g + 0x21 + 8 * k]
            rlen = struct.unpack_from("<f", buf, g + 0x24 + 8 * k)[0]
            if a_idx < nv and b_idx < nv:
                ca.append(lst[a_idx] & 0x7FFF)
                cb.append(lst[b_idx] & 0x7FFF)
                pa.append(bool(lst[a_idx] & 0x8000))
                pb.append(bool(lst[b_idx] & 0x8000))
                rest.append(rlen)
        groups.append(ClothGroup(
            gravity, blend, damping, verts, pinned,
            np.array(ca, int), np.array(cb, int),
            np.array(pa, bool), np.array(pb, bool),
            np.array(rest, float)))
    return groups


def _add_cloth(buf, base, group, pool, cloth):
    """Copy the cloth vertices a group uses into its pool. The group lists {slot, vertex}
    pairs, slot 0xff meaning that it does not use that vertex. Returns {slot: cloth_vertex}."""
    count, table = struct.unpack_from("<2I", buf, group + 0x10)
    mapping = {}
    for i in range(count):
        slot, vertex = struct.unpack_from("<2H", buf, base + table + 4 * i)
        if slot >= 0xFF or vertex not in cloth:
            continue
        parts = cloth[vertex]
        pool.parts[slot] = [(b, w, p) for b, w, p, _n in parts]
        pool.position[slot] = sum(w * p for _b, w, p, _n in parts)
        pool.normal[slot] = sum(w * n for _b, w, _p, n in parts)
        pool.seen[slot] = True
        mapping[slot] = vertex
    return mapping


def _descriptors(buf, base, group):
    """Draw descriptors of a group: [(offset, vif offset)] relative to the payload."""
    count = buf[group + 2]
    table = struct.unpack_from("<I", buf, group + 0x08)[0]
    out = []
    for off in struct.unpack_from("<%dI" % count, buf, base + table):
        out.append((off, struct.unpack_from("<I", buf, base + off + 0x14)[0]))
    return out


def _triangles(count, listed):
    """Corner numbers of the triangles of one GS primitive run."""
    if listed:
        return np.arange(count - count % 3).reshape(-1, 3)
    if count < 3:
        return np.zeros((0, 3), int)
    i = np.arange(count - 2)[:, None] + np.array([0, 1, 2])
    i[1::2] = i[1::2][:, [1, 0, 2]]
    return i


def _packets(buf, start, end):
    """(is triangle list, colour, uv, index) per drawing packet of a descriptor."""
    listed, colour, uv, index = False, None, None, None
    for cmd, u in vif.walk(buf, start, end):
        if cmd == vif.MSCNT:
            if index is not None:
                yield listed, colour, uv, index
            listed, colour, uv, index = False, None, None, None
        elif cmd >= 0x60:
            if u.components == 4 and u.bits == 32 and len(u.data):
                low = struct.unpack("<Q", u.data[0, :2].tobytes())[0]
                listed = bool(low >> 46 & 1) and (low >> 47) & 7 == 3
            elif u.components == 4 and u.bits == 8:
                colour = u.data.view(np.uint8)
            elif u.components == 2 and u.bits == 16:
                uv = u.data
            elif u.components == 1 and u.bits == 8:
                index = u.data[:, 0].view(np.uint8).astype(int)
    if index is not None:
        yield listed, colour, uv, index


def load_mesh(buf, chunk, world):
    """Decode one ``smd`` chunk against the rest matrices of its skeleton."""
    base = chunk.payload
    if buf[base:base + 4] != MAGIC:
        raise MeshError("%s: no SM2 mesh" % chunk.name)
    mesh = Mesh()
    mesh.name, mesh.problems = chunk.name, []
    mesh.version = buf[base + 4]
    groups, = struct.unpack_from("<H", buf, base + 0x0A)
    mesh.variant, = struct.unpack_from("<h", buf, base + 0x12)
    table, = struct.unpack_from("<I", buf, base + 0x20)
    # Cloth header fields at +0x0C..+0x11 exist on SM2 version >= 4 only; v3 stores other data here
    # (e.g. w003 has 0xffb8 at +0x10 and 0x10 at +0x24).
    if mesh.version >= 4:
        records, cloth_vertices, cloth_groups = struct.unpack_from("<3h", buf, base + 0x0C)
        mesh.cloth = records > 0 and cloth_groups > 0
    else:
        records = cloth_vertices = cloth_groups = 0
        mesh.cloth = False
    mesh.cloth_groups = _cloth_groups(buf, base, chunk.end, cloth_groups) if mesh.cloth else []
    mesh.cloth_vertex_map = {}

    starts = [base + o for o in struct.unpack_from("<%dI" % groups, buf, base + table)]
    described = [_descriptors(buf, base, g) for g in starts]
    stops = sorted({v for d in described for _o, v in d})
    after = {a: (b,) for a, b in zip(stops, stops[1:])}

    positions, normals, inf_v, inf_b, inf_w = [], [], [], [], []
    mesh.draws, mesh.spread = [], 0.0
    used = 0
    cloth = _cloth_skin(buf, base, world, cloth_vertices) if mesh.cloth else None
    for number, group in enumerate(starts):
        pool = _skin_batches(buf, base, group, world, mesh.problems)
        slot_to_cloth = _add_cloth(buf, base, group, pool, cloth) if cloth else {}
        remap = np.full(POOL, -1)
        live = np.flatnonzero(pool.seen)
        remap[live] = np.arange(len(live)) + used
        for s, cv in slot_to_cloth.items():
            if remap[s] >= 0:
                mesh.cloth_vertex_map[int(remap[s])] = int(cv)
        positions.append(pool.position[live])
        normals.append(pool.normal[live])
        for s in live:
            total = sum(w for _b, w, _p in pool.parts[s])
            for bone, w, posed in pool.parts[s]:
                inf_v.append(remap[s])
                inf_b.append(bone)
                inf_w.append(w)
                if w > 0.01 and total:
                    mesh.spread = max(mesh.spread, float(np.abs(posed - pool.position[s] / total).max()))
            if abs(total - 1.0) > 0.02:
                mesh.problems.append("weights sum to %.3f" % total)
        used += len(live)

        group_flags = struct.unpack_from("<H", buf, group)[0]
        # FUN_005b2550: deferred groups (bit 0) go into 32 LIFO buckets (word & 0x3e) >> 1.
        bucket = (group_flags & 0x3E) >> 1
        draw_order = (1, bucket, -number) if (group_flags & 1) else (0, number, 0)
        for off, vif_start in described[number]:
            d = Draw()
            d.group, d.deferred, d.draw_order = number, bool(group_flags & 1), draw_order
            d.slot, d.environment, d.shine, d.flags = struct.unpack_from("<BxBBH", buf, base + off)
            d.shine /= 255.0                                # strength of the reflection
            d.slot = -1 if d.slot == 0xFF else d.slot
            end = min([base + v for v in after.get(vif_start, ())]
                      + [g for g in starts if g > base + vif_start] + [chunk.end])
            tris, uvs, cols = [], [], []
            for listed, colour, uv, index in _packets(buf, base + vif_start, end):
                corner = _triangles(len(index), listed)
                vertex = remap[index]
                if (vertex < 0).any():
                    mesh.problems.append("strip uses a vertex that is never written")
                t = vertex[corner]
                keep = (t >= 0).all(1) & (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
                corner = corner[keep]
                tris.append(t[keep])
                if uv is not None and len(uv) >= len(index):
                    uvs.append(uv[corner] / 4096.0)
                else:
                    uvs.append(np.zeros((len(corner), 3, 2)))
                if colour is not None and len(colour) >= len(index):
                    cols.append(colour[corner] / 128.0)
                else:                                   # filled from the row register: neutral
                    cols.append(np.ones((len(corner), 3, 4)))
            if not tris:
                continue
            d.indices, d.uv, d.colour = np.concatenate(tris), np.concatenate(uvs), np.concatenate(cols)
            if len(d.indices):
                mesh.draws.append(d)
    if positions:
        mesh.positions, mesh.normals = np.concatenate(positions), np.concatenate(normals)
    else:
        mesh.positions = mesh.normals = np.zeros((0, 3))
    mesh.influences = (np.array(inf_v, int), np.array(inf_b, int), np.array(inf_w, float))
    return mesh


def variants(buf):
    """Detail levels in a model container: sorted list of variant numbers, 0 = finest."""
    out = set()
    for c in container.parse(buf):
        if c.ext == "smd" and buf[c.payload:c.payload + 4] == MAGIC:
            out.add(struct.unpack_from("<h", buf, c.payload + 0x12)[0])
    return sorted(out)


def load(buf, skeleton, variant=0):
    """Meshes of one detail level."""
    out = []
    for c in container.parse(buf):
        if c.ext != "smd" or buf[c.payload:c.payload + 4] != MAGIC:
            continue
        if struct.unpack_from("<h", buf, c.payload + 0x12)[0] == variant:
            out.append(load_mesh(buf, c, skeleton.world))
    return out
