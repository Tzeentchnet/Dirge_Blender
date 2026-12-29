# SPDX-License-Identifier: GPL-3.0-or-later
"""Import CID collision/walk meshes and EIB area-streaming boxes into Blender."""
import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

from ..core import collision as core
from . import common


def _wire_box(collection, name, mat_world, bmin, bmax, props=None):
    """Create a hidden-from-render wireframe box mesh transformed by ``mat_world``."""
    corners = np.array([
        [x, y, z]
        for z in (bmin[2], bmax[2])
        for y in (bmin[1], bmax[1])
        for x in (bmin[0], bmax[0])
    ], float)
    edges = [
        (0, 1), (1, 3), (3, 2), (2, 0),
        (4, 5), (5, 7), (7, 6), (6, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    ]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners.tolist(), edges, [])
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    ob.matrix_world = Matrix(mat_world.tolist())
    ob.display_type = "WIRE"
    ob.hide_render = True
    if props:
        for k, v in props.items():
            ob[k] = v
    collection.objects.link(ob)
    return ob


def _tri_mesh(collection, name, verts, tris, scale, attrs=None):
    if not len(tris):
        return None
    used, tris = np.unique(tris, return_inverse=True)      # the points of other objects stay out
    mesh = common.new_mesh(name, common.points(verts[used], scale), [tris.reshape(-1, 3)[:, [0, 2, 1]]])
    if attrs:
        for attr_name, values in attrs.items():
            layer = mesh.attributes.new(attr_name, "INT", "FACE")
            layer.data.foreach_set("value", np.asarray(values, np.int32))
    ob = bpy.data.objects.new(name, mesh)
    ob.display_type = "WIRE"
    ob.hide_render = True
    collection.objects.link(ob)
    return ob


def _build_lights(parent_collection, label, grid, scale):
    """Import CID ``+0x98`` light grid records as Blender POINT/SPOT lights."""
    if grid is None or not grid.lights:
        return []
    lcol = common.collection(label + "_lights", parent_collection)
    out = []
    for lr in grid.lights:
        kind = "SPOT" if lr.is_spot else "POINT"
        ldata = bpy.data.lights.new("%s_l%03d" % (label, lr.index), kind)
        ldata.color = tuple(max(0.0, float(c)) for c in lr.rgb)
        # DirgePC FUN_00270d08: col = rgb * k * 100 / d^2 (Blender point/spot watts ~ 4*pi * intensity).
        ldata.energy = max(0.0, float(lr.intensity) * 100.0 * scale * scale)
        if lr.is_spot:
            cos_lim = max(-1.0, min(1.0, lr.spot_cos))
            ldata.spot_size = 2.0 * math.acos(cos_lim)
        ob = bpy.data.objects.new(ldata.name, ldata)
        ob.location = common.points(np.asarray([lr.position], float), scale)[0].tolist()
        if lr.is_spot:
            dvec = np.asarray(lr.spot_dir, float)
            norm = float(np.linalg.norm(dvec))
            if norm > 1e-6:
                bdir = common.points((dvec / norm)[None, :], 1.0)[0]
                ob.rotation_euler = Vector((0.0, 0.0, -1.0)).rotation_difference(Vector(bdir.tolist())).to_euler()
        ob["dirge_light_type"] = lr.light_type
        ob["dirge_light_k"] = float(lr.intensity)
        lcol.objects.link(ob)
        out.append(ob)
    return out


def build_chunk(parent_collection, label, cid, eib, scale=0.1, import_cid=True, import_eib=False,
                import_lights=False):
    """Import one chunk's ``cid`` and/or ``eib`` data. Returns list of created objects."""
    has_lights = import_lights and cid is not None and cid.light_grid is not None
    if (not import_cid or cid is None) and (not import_eib or not eib) and not has_lights:
        return []
    col = common.collection(label + "_col", parent_collection)
    out = []
    if import_cid and cid is not None:
        col["dirge_cid_version"] = cid.version
        col["dirge_surf_table_count"] = len(cid.surf_table)

        # Sub-tree-0 tag-0 walk mesh (preserving polygon flags and footstep material words)
        if cid.walk_polys:
            wverts, polys, seen = common.points(cid.walk_verts, scale).tolist(), [], set()
            for p in cid.walk_polys:
                corners = list(p.verts)[::-1]
                if frozenset(corners) in seen:             # a repeated face needs its own points
                    wverts += [wverts[v] for v in corners]
                    corners = list(range(len(wverts) - len(corners), len(wverts)))
                seen.add(frozenset(p.verts))
                polys.append(corners)
            mesh = bpy.data.meshes.new(label + "_walk")
            mesh.from_pydata(wverts, [], polys)
            flags_attr = mesh.attributes.new("dirge_walk_flags", "INT", "FACE")
            flags_attr.data.foreach_set("value", np.array([p.flags for p in cid.walk_polys], np.int32))
            mat_attr = mesh.attributes.new("dirge_walk_material", "INT", "FACE")
            mat_attr.data.foreach_set("value", np.array([p.material for p in cid.walk_polys], np.int32))
            mesh.update()
            ob = bpy.data.objects.new(label + "_walk", mesh)
            ob.display_type = "WIRE"
            ob.hide_render = True
            col.objects.link(ob)
            out.append(ob)

        # Raycast / visibility collision (sub-tree 1, excluding primitives)
        if len(cid.triangles):
            ray_sel = (cid.subtree == 1) & (cid.source != core.SRC_PRIM)
            if ray_sel.any():
                ob = _tri_mesh(col, label + "_raycast", cid.vertices, cid.triangles[ray_sel], scale, {
                    "dirge_mask": cid.mask[ray_sel],
                    "dirge_surf_index": cid.surf_index[ray_sel],
                })
                if ob:
                    out.append(ob)

            # Inline v2 geometry
            inl_sel = cid.source == core.SRC_INLINE
            if inl_sel.any():
                ob = _tri_mesh(col, label + "_inline", cid.vertices, cid.triangles[inl_sel], scale)
                if ob:
                    out.append(ob)

            # Oriented primitives (tag-1)
            prim_sel = cid.source == core.SRC_PRIM
            if prim_sel.any():
                ob = _tri_mesh(col, label + "_primitives", cid.vertices, cid.triangles[prim_sel], scale, {
                    "dirge_subtree": cid.subtree[prim_sel],
                    "dirge_class": cid.mask[prim_sel],
                })
                if ob:
                    out.append(ob)

    if import_eib and eib:
        eib_col = common.collection(label + "_eib", col)
        half = 0.5 * scale                                 # the transform scales positions only
        for box in eib:
            try:
                inv = np.linalg.inv(box.matrix)
            except np.linalg.LinAlgError:
                continue
            mat_b = common.transform(inv, scale)
            props = {
                "dirge_eib_index": box.index,
                "dirge_eib_type": box.box_type,
                "dirge_eib_flags": box.flags,
                "dirge_eib_chunks": "%02x,%02x" % box.chunks,
            }
            out.append(_wire_box(eib_col, "%s_eib_%02d_%02x_%02x" % (label, box.index, box.chunks[0], box.chunks[1]),
                                 mat_b, (-half,) * 3, (half,) * 3, props))
    if import_lights and cid is not None and cid.light_grid is not None:
        out += _build_lights(col, label, cid.light_grid, scale)
    return out


def build(context, catalog, zone, chunks=None, scale=0.1, import_cid=True, import_eib=False,
          import_lights=False):
    """Standalone import of collision, light grid, and EIB boxes for a zone."""
    label = "z%03d" % zone.number
    root = common.collection("%s %s Collision" % (label, zone.name), context.scene.collection)
    out = []
    numbers = [n for n in (chunks if chunks is not None else zone.chunks) if n in zone.chunks]
    for number in numbers:
        if not catalog.has_collision(zone.number, number):
            continue
        cid, eib = catalog.collision(zone.number, number)
        out += build_chunk(root, "%s_c%02x" % (label, number), cid, eib,
                           scale=scale, import_cid=import_cid, import_eib=import_eib,
                           import_lights=import_lights)
    return out
