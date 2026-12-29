# SPDX-License-Identifier: GPL-3.0-or-later
"""Armature, skinned mesh and actions of a character."""
import bpy
import numpy as np
from mathutils import Matrix

from ..catalog import rig
from ..core import cloth as core_cloth
from ..core import smd, tad, texture
from ..core.motion import TICKS_PER_FRAME
from ..core.skeleton import marker_info, quat_matrix
from . import common, materials

CHARACTER, AXIS, SCALE = "dirge_character", "dirge_bone_axis", "dirge_scale"
DETAIL = "dirge_detail"
# The armature property CLOTH holds the number of the baked cloth shape to show, 0 for none.
CLOTH, CLOTH_SHAPES = "dirge_cloth", "dirge_cloth_shapes"
CLOTH_PATH = '["%s"]' % CLOTH
CLOTH_VERTEX, CLOTH_PART = "dirge_cloth_vid", "dirge_cloth_part"        # point attributes

# Blender bones point along their Y axis; game limbs mostly run along +X. Every matrix maps
# bone axes to game axes, is a rotation and only swaps axes, so scale stays per axis.
_BONE_AXES = {
    "+x": np.array([[0.0, 1, 0], [1, 0, 0], [0, 0, -1]]),
    "-x": np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]]),
    "+y": np.eye(3),
    "-y": np.array([[-1.0, 0, 0], [0, -1, 0], [0, 0, 1]]),
    "+z": np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]]),
    "-z": np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]]),
}


def bone_name(index):
    return "bone_%03d" % index


# -- quaternions as arrays [n, 4] in x y z w order -----------------------------

def _multiply(a, b):
    ax, ay, az, aw = np.moveaxis(np.atleast_2d(a), 1, 0)
    bx, by, bz, bw = np.moveaxis(np.atleast_2d(b), 1, 0)
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], 1)


def _conjugate(q):
    return np.asarray(q, float) * [-1.0, -1.0, -1.0, 1.0]


def _quaternion(matrix):
    q = Matrix(matrix.tolist()).to_quaternion()
    return np.array([q.x, q.y, q.z, q.w])


# -- armature ------------------------------------------------------------------

def _limbs(skeleton):
    """Pointing axis and length of every bone, from where its children sit."""
    children = [[] for _ in range(skeleton.count)]
    for i, p in enumerate(skeleton.parent):
        if p >= 0:
            children[p].append(i)
    axes, lengths = ["+x"] * skeleton.count, [0.0] * skeleton.count
    for i in skeleton.order:
        best = None
        for c in children[i]:
            t = skeleton.translation[c]
            size = float(np.linalg.norm(t))
            if size < 1e-2:
                continue
            k = int(np.argmax(np.abs(t)))
            straight = abs(t[k]) / size
            rank = (straight > 0.95, len(children[c]) > 0, size)
            if best is None or rank > best[0]:
                best = rank, ("-" if t[k] < 0 else "+") + "xyz"[k], abs(t[k]), straight
        if best is not None and best[3] > 0.95:
            axes[i], lengths[i] = best[1], best[2]
        elif best is not None:
            lengths[i] = best[2]
        else:
            p = skeleton.parent[i]
            lengths[i] = 0.5 * lengths[p] if p >= 0 else 1.0
    size = float(np.ptp(skeleton.world[:, :3, 3], axis=0).max()) or 1.0
    return axes, [min(max(v, size * 0.01), size * 0.5) for v in lengths]


def build_armature(context, collection, name, skeleton, scale):
    data = bpy.data.armatures.new(name)
    data.display_type = "STICK"
    armature = bpy.data.objects.new(name, data)
    armature.show_in_front = True
    collection.objects.link(armature)
    for other in context.selected_objects:
        other.select_set(False)
    context.view_layer.objects.active = armature
    armature.select_set(True)
    axes, lengths = _limbs(skeleton)
    bpy.ops.object.mode_set(mode="EDIT")
    for i in range(skeleton.count):
        bone = data.edit_bones.new(bone_name(i))
        bone.head, bone.tail = (0, 0, 0), (0, lengths[i] * scale, 0)
        rest = np.eye(4)
        rest[:3, :3] = common.AXES @ skeleton.world[i][:3, :3] @ _BONE_AXES[axes[i]]
        rest[:3, 3] = common.points(skeleton.world[i][:3, 3], scale)
        bone.matrix = Matrix(rest.tolist())
        bone.inherit_scale = "NONE"          # the game's scale does not shear; actions hold the total
    for i, p in enumerate(skeleton.parent):
        if p >= 0:
            data.edit_bones[bone_name(i)].parent = data.edit_bones[bone_name(p)]
    bpy.ops.object.mode_set(mode="OBJECT")
    for bone in armature.pose.bones:
        bone.rotation_mode = "QUATERNION"
    armature[AXIS] = axes
    return armature


def build_markers(collection, armature, markers, scale):
    """Empties at the attachment points, carried by their bones."""
    out = []
    for index, bone, position in markers:
        if not 0 <= bone < len(armature.data.bones):
            continue
        pose = armature.data.bones[bone_name(bone)]
        empty = bpy.data.objects.new("%s_marker_%02d" % (armature.name, index), None)
        empty.empty_display_type, empty.empty_display_size = "ARROWS", 0.5 * scale
        collection.objects.link(empty)
        empty.parent, empty.parent_type, empty.parent_bone = armature, "BONE", pose.name
        axis = _BONE_AXES[armature[AXIS][bone]]
        local = np.array(position) @ axis * scale          # bones carry children at their tail
        empty.location = local[0], local[1] - pose.length, local[2]
        out.append(empty)
    return out


# -- mesh ----------------------------------------------------------------------

GAP = 0.01                         # game units between the two sides of cloth, 1 mm for a person


def _part_sides(positions, faces):
    """Cloth is stored twice, once for each side, in the very same place. Move the sides a hair
    apart, so that they do not fight for the same place on screen.

    Returns (positions, faces, source point of every added point)."""
    none = np.zeros(0, int)
    if not len(faces):
        return positions, faces, none
    place = common.weld(positions)[1]                      # points of both sides may be separate
    order = np.argsort(place[faces], axis=1)
    corners = np.take_along_axis(faces, order, 1)
    at = place[corners]
    turned = np.isin(order @ [9, 3, 1], (7, 11, 21))       # the odd permutations of 0 1 2
    group = np.unique(at, axis=0, return_inverse=True)[1].reshape(-1)
    sides = np.zeros((group.max() + 1, 2), bool)
    sides[group, turned.astype(int)] = True
    double = sides.all(1)[group]
    if not double.any():
        return positions, faces, none
    a, b, c = (positions[corners[:, k]] for k in range(3))
    normal = np.cross(b - a, c - a)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)

    # Call one side the upper one in every place: that of the first face there, then the average.
    here, each = at[double].ravel(), np.repeat(normal[double], 3, axis=0)
    _u, first = np.unique(here, return_index=True)
    up = np.zeros((place.max() + 1, 3))
    up[here[first]] = each[first]
    total = np.zeros_like(up)
    np.add.at(total, here, np.where(((each * up[here]).sum(1) < 0)[:, None], -each, each))
    up = total / np.maximum(np.linalg.norm(total, axis=1, keepdims=True), 1e-12)

    lower = np.empty_like(faces, bool)
    np.put_along_axis(lower, order, ((normal[:, None] * up[at]).sum(2) < 0) ^ turned[:, None], 1)
    split = np.zeros(place.max() + 1, bool)
    split[here] = True
    lower &= split[place[faces]]
    used = np.zeros((2, len(positions)), bool)
    used[0, faces[~lower]] = used[1, faces[lower]] = True
    both = np.flatnonzero(used.all(0))                     # a point of both sides needs a copy
    shift = up[place] * GAP / 2
    copy = np.arange(len(positions))
    copy[both] = len(positions) + np.arange(len(both))
    moved = np.where((used[1] & ~used[0])[:, None], positions - shift, positions + shift)
    return np.concatenate([moved, positions[both] - shift[both]]), np.where(lower, copy[faces], faces), both


def _attach_tad_action(material, anim, name, tile_map=None):
    """Attach a stepped CONSTANT flipbook action driving ``nodes["TadFrame"]``.

    Tile 0 is the untouched picture; ``tile_map[k]`` (default ``k + 1``) shows key ``k``.
    The game waits for a random time between two runs, with the untouched picture; the
    action always waits for the average."""
    if not anim.keys:
        return
    tiles = list(tile_map) if tile_map is not None else [i + 1 for i in range(len(anim.keys))]
    ends = [k.end_frame for k in anim.keys]
    steps = {0: tiles[0]}
    steps.update((end, tiles[i + 1]) for i, end in enumerate(ends[:-1]))
    steps.setdefault(ends[-1], tiles[0])                   # past the last key, key 0 shows again
    steps = {tick: tile for tick, tile in steps.items() if tick < anim.frames}
    wait = (anim.wait_min + anim.wait_max) / 2 if anim.wait_max > 0 else 0
    if wait > 0:
        steps[anim.frames] = 0
    steps[anim.frames + wait] = tiles[0]                   # the cycle ends where it began
    steps = sorted(steps.items())
    tree = material.node_tree
    action, slot, bag = common.new_action(name, "NODETREE", "TadFrame")
    path = 'nodes["TadFrame"].outputs[0].default_value'
    curve = bag.fcurves.new(path, index=0, group_name="TadFrame")
    keys = curve.keyframe_points
    keys.add(len(steps))
    co = np.empty(2 * len(steps), np.float32)
    co[0::2] = [1.0 + tick / TICKS_PER_FRAME for tick, _tile in steps]
    co[1::2] = [tile for _tick, tile in steps]
    keys.foreach_set("co", co)
    const_val = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["CONSTANT"].value
    keys.foreach_set("interpolation", np.full(len(steps), const_val, np.int32))
    curve.modifiers.new("CYCLES")
    curve.update()
    action.use_fake_user = True
    data = tree.animation_data or tree.animation_data_create()
    if anim.autoplay and data.action is None:
        common.assign_action(tree, action, slot)
    else:
        track = data.nla_tracks.new()
        track.name = name
        strip = track.strips.new(name, 1, action)
        strip.action_slot = slot
        track.mute = not anim.autoplay


def _build_tad_flipbook(name, slot, table, tex_buf, tad_anims, source):
    """Build ``(atlas_image, tile_count, [(anim, tile_map), ...])`` for all ``tad_anims``
    targeting ``slot``. Tile 0 is the untouched picture."""
    if not tex_buf or not tad_anims or table is None:
        return None
    entry_idx = table.entry_index(slot)
    if entry_idx is None:
        return None
    matches = [a for a in tad_anims if a.dst_entry == entry_idx and a.keys]
    if not matches:
        return None
    dst_im = table.image(slot)
    if dst_im is None:
        return None
    src_images = {}
    valid = []
    for a in matches:
        pair = (a.src_entry, a.dst_entry)
        if pair not in src_images:
            im = tad.decode_source_for_target(tex_buf, a.src_entry, a.dst_entry)
            if im is not None:
                src_images[pair] = im.rgba
        if pair in src_images:
            valid.append(a)
    if not valid:
        return None
    frames, tile_maps = tad.build_multi_atlas(valid, dst_im.rgba, src_images)
    tag = "_".join(a.name for a in valid)
    atlas = materials.atlas_image(
        frames, "%s/tad/%d/%s" % (source, slot, tag), "%s_tad_%s" % (name, tag))
    return atlas, len(frames), list(zip(valid, tile_maps))


def build_mesh(collection, armature, name, parts, table, source, options, tex_buf=b"", tad_anims=()):
    """One mesh object made of decoded ``smd`` parts, given as (number in the model, part)."""
    positions, normals, faces, uv, colour, index, loops = [], [], [], [], [], [], []
    weights, slots, made, used = [], [], {}, 0
    pin_verts = []
    cloth_ids = []
    cloth_meta = []
    for number, part in parts:
        if not part.draws:
            continue
        positions.append(part.positions)
        normals.append(part.normals)
        v, b, w = part.influences
        weights.append((v + used, b, w))
        part_cids = np.full(len(part.positions), -1, np.int32)
        if options.get("cloth_data", True) and part.cloth_groups:
            for mesh_v, cloth_v in part.cloth_vertex_map.items():
                if 0 <= mesh_v < len(part_cids):
                    part_cids[mesh_v] = number << 16 | int(cloth_v)
            for cg in part.cloth_groups:
                cloth_meta.append(cg.to_dict())
                pinned_set = set(int(cv) for cv, p in zip(cg.verts, cg.pinned) if p)
                for mesh_v, cloth_v in part.cloth_vertex_map.items():
                    if cloth_v in pinned_set:
                        pin_verts.append(used + mesh_v)
        cloth_ids.append(part_cids)
        for d in sorted(part.draws, key=lambda x: x.draw_order):
            tri = d.indices[:, [0, 2, 1]]                  # the front is clockwise in the game
            key = (d.slot, d.environment if d.is_reflection else -1, d.alpha_test)
            if key not in made:
                made[key] = len(slots)
                slots.append(_material(name, key, table, source, options, tex_buf, tad_anims))
            faces.append(tri + used)
            loops.append(part.normals[tri].reshape(-1, 3))
            uv.append(d.uv[:, [0, 2, 1]].reshape(-1, 2))
            colour.append(d.colour[:, [0, 2, 1]].reshape(-1, 4))
            index.append(np.full(len(tri), made[key]))
        used += len(part.positions)
    if not faces:
        return None
    positions, faces = np.concatenate(positions), np.concatenate(faces)
    cloth_vid = np.concatenate(cloth_ids)
    v, b, w = (np.concatenate([x[k] for x in weights]) for k in range(3))
    keep = np.flatnonzero(w > 1e-4)
    v, b, w = v[keep], b[keep], w[keep]
    pin_arr = np.array(sorted(set(pin_verts)), int) if pin_verts else np.zeros(0, int)

    if options["merge_seams"]:
        # Points that coincide and move alike are one: compare a hash of their weights.
        total = np.zeros(len(positions), np.int64)
        np.add.at(total, v, (b.astype(np.int64) + 7) * 1000003 * np.round(w * 100).astype(np.int64))
        merged, to = common.weld(positions, total)
        faces = to[faces]
        first = np.full(len(merged), -1)
        first[to[::-1]] = np.arange(len(positions))[::-1]
        mine = first[to[v]] == v
        v, b, w, positions = to[v[mine]], b[mine], w[mine], merged
        new_cvid = np.full(len(merged), -1, np.int32)
        np.maximum.at(new_cvid, to, cloth_vid)
        cloth_vid = new_cvid
        if len(pin_arr):
            pin_arr = np.unique(to[pin_arr])
    good = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
    corner = np.repeat(good, 3)
    count = len(positions)
    positions, faces, below = _part_sides(positions, faces[good])
    blocks, extra = common.split_doubles(len(positions), [faces])
    extra = extra.astype(int)                              # repeated faces get their own points
    positions = np.concatenate([positions, positions[extra]])
    extra = np.concatenate([below, np.concatenate([np.arange(count), below])[extra]])
    if len(extra):                                         # added points move like their source
        order = np.argsort(v, kind="stable")
        v, b, w = v[order], b[order], w[order]
        lo, hi = np.searchsorted(v, extra), np.searchsorted(v, extra, "right")
        pick = np.concatenate([np.arange(x, y) for x, y in zip(lo, hi)] or [np.zeros(0, int)])
        v = np.concatenate([v, np.repeat(np.arange(len(extra)) + count, hi - lo)])
        b, w = np.concatenate([b, b[pick]]), np.concatenate([w, w[pick]])
        cloth_vid = np.concatenate([cloth_vid, cloth_vid[extra]])
        if len(pin_arr):
            pin_set = set(pin_arr.tolist())
            added_pins = [count + i for i, src in enumerate(extra) if int(src) in pin_set]
            if added_pins:
                pin_arr = np.concatenate([pin_arr, np.array(added_pins, int)])
    mesh = common.new_mesh(
        name, common.points(positions, options["scale"]), blocks,
        np.concatenate(uv)[corner], np.concatenate(colour)[corner],
        np.concatenate(index)[good], common.points(np.concatenate(loops)[corner]))
    for m in slots:
        mesh.materials.append(m)
    if (cloth_vid >= 0).any():
        cloth = cloth_vid >= 0
        for attribute, values in ((CLOTH_VERTEX, cloth_vid & 0xFFFF), (CLOTH_PART, cloth_vid >> 16)):
            mesh.attributes.new(attribute, "INT", "POINT").data.foreach_set(
                "value", np.where(cloth, values, -1).astype(np.int32))
    ob = bpy.data.objects.new(name, mesh)
    collection.objects.link(ob)

    groups = [ob.vertex_groups.new(name=bone_name(i)) for i in range(len(armature.data.bones))]
    levels = np.round(w * 1000).astype(int)
    order = np.lexsort((levels, b))
    if len(order):
        cut = np.flatnonzero(np.diff(b[order]) | np.diff(levels[order])) + 1
        for block in np.split(order, cut):
            groups[b[block[0]]].add(v[block].tolist(), float(levels[block[0]]) / 1000.0, "ADD")
    if len(pin_arr):
        pin_group = ob.vertex_groups.new(name="dirge_cloth_pin")
        pin_group.add(pin_arr.tolist(), 1.0, "REPLACE")
    if cloth_meta:
        ob["dirge_cloth_groups"] = len(cloth_meta)
        ob["dirge_cloth_gravity"] = cloth_meta[0]["gravity"]
        ob["dirge_cloth_blend"] = cloth_meta[0]["blend"]
        ob["dirge_cloth_damping"] = cloth_meta[0]["damping"]
    ob.parent = armature
    modifier = ob.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    return ob


def _material(name, key, table, source, options, tex_buf=b"", tad_anims=()):
    slot, environment, alpha = key

    def picture(number):
        decoded = table.image(number) if table is not None and number is not None and number >= 0 else None
        if decoded is None:
            return None
        return materials.image(decoded, "%s/%d" % (source, number), "%s_%s" % (name, decoded.name))

    flip = None
    if options.get("tex_anims", True) and slot >= 0:
        flip = _build_tad_flipbook(name, slot, table, tex_buf, tad_anims, source)
    base = None if flip is not None else picture(slot)
    shine = None
    if environment >= 0 and options["reflections"] and table is not None:
        shine = picture(table.environment_slot(environment if environment not in (0, 255) else 1))
    label = "%s_%02d" % (name, slot) if slot >= 0 else name + "_plain"
    if alpha:
        label += "_alpha"
    if environment >= 0:
        label += "_env"
    if flip is not None:
        atlas, nframes, entries = flip
        primary = next((a for a, _t in entries if a.autoplay), entries[0][0])
        mat = materials.build(label, base, "ALPHA" if alpha else "OPAQUE", options["shading"],
                              reflection=shine, two_sided=False,
                              alpha_ref=smd.GS_AREF / 128.0 if alpha else None,
                              flipbook=(atlas, nframes))
        mat["dirge_tad_name"] = primary.name
        mat["dirge_tad_anims"] = ",".join(a.name for a, _t in entries)
        mat["dirge_tad_autoplay"] = primary.autoplay
        mat["dirge_tad_wait"] = "%d,%d" % (primary.wait_min, primary.wait_max)
        # Attach autoplay animation first so it occupies the active action slot.
        ordered = sorted(entries, key=lambda pair: not pair[0].autoplay)
        for anim, tile_map in ordered:
            _attach_tad_action(mat, anim, "%s_%s" % (label, anim.name), tile_map=tile_map)
        return mat
    return materials.build(label, base, "ALPHA" if alpha else "OPAQUE", options["shading"],
                           reflection=shine, two_sided=False,
                           alpha_ref=smd.GS_AREF / 128.0 if alpha else None)


DEFAULTS = {"scale": 0.1, "variant": 0, "shading": "LIT", "join_parts": True, "merge_seams": True,
            "reflections": True, "markers": False, "tex_anims": True, "cloth_data": True}


def build(context, catalog, character, options=None):
    """Import a character. Returns (armature, [mesh objects])."""
    options = {**DEFAULTS, **(options or {})}
    buf = catalog.model(character)
    tex_buf = catalog.textures(character)
    tad_anims = tad.load(buf) if options.get("tex_anims", True) else []
    skeleton, markers, detail = rig(buf)
    variant = options["variant"] if options["variant"] in detail else (detail[0] if detail else 0)
    table = texture.MaterialTable(tex_buf, variant)
    parts = smd.load(buf, skeleton, variant)

    collection = common.collection(character.title, context.scene.collection)
    armature = build_armature(context, collection, character.key, skeleton, options["scale"])
    armature[CHARACTER] = character.key
    armature[SCALE], armature[DETAIL] = options["scale"], variant
    source = "%08x/%d" % (character.code, variant)
    groups = [(character.key + "_mesh", list(enumerate(parts)))]
    if not options["join_parts"]:
        groups = []
        for i, p in enumerate(parts):                      # chunk names repeat; number them
            same = sum(1 for n, _q in groups if n.startswith(p.name))
            groups.append((p.name + ("_%d" % same if same else ""), [(i, p)]))
    meshes = [build_mesh(collection, armature, n, p, table, source, options, tex_buf, tad_anims)
              for n, p in groups]
    meshes = [m for m in meshes if m is not None]
    if any(CLOTH_VERTEX in m.data.attributes for m in meshes):
        armature[CLOTH] = 0.0
    if options["markers"]:
        build_markers(collection, armature, markers, options["scale"])
        info = marker_info(buf)
        if info.is_mk2:
            armature["dirge_extra_legs"] = info.extra_legs
            armature["dirge_foot_threshold_0"] = float(info.foot_thresholds[0])
            armature["dirge_foot_threshold_1"] = float(info.foot_thresholds[1])
    return armature, meshes


# -- actions -------------------------------------------------------------------

def _reduced(times, values):
    """Drop the keys of a channel set that never changes."""
    if len(times) > 1 and np.abs(values - values[0]).max() < 1e-6:
        return times[:1], values[:1]
    return times, values


def _sampled(times, values, at):
    return np.stack([np.interp(at, times, values[:, k]) for k in range(values.shape[1])], 1)


def _total_scales(clip, skeleton):
    """Scale of every bone times that of its ancestors: {bone: (times, values)}."""
    out = {}
    for i in skeleton.order:
        times, values = clip.scale[i]
        own = len(times) and np.abs(values - 1.0).max() > 1e-4
        above = out.get(skeleton.parent[i])
        if own and above:
            # The product of two moving scales bends between keys: write every frame.
            at = np.arange(min(times[0], above[0][0]), max(times[-1], above[0][-1]) + 1)
            out[i] = at, _sampled(times, values, at) * _sampled(*above, at)
        elif own:
            out[i] = times, values
        elif above:
            out[i] = above
    return out


def build_action(armature, skeleton, clip, name, start=1, root_motion=True):
    """Action that plays a clip on an imported armature. Returns (action, slot)."""
    if clip.bones != skeleton.count:
        raise ValueError("clip %s is for %d bones, the armature has %d"
                         % (clip.name, clip.bones, skeleton.count))
    scale, axes = armature[SCALE], armature[AXIS]
    action, slot, bag = common.new_action(name, "OBJECT", armature.name)
    totals = _total_scales(clip, skeleton)
    for i in range(skeleton.count):
        bone = bone_name(i)
        path = 'pose.bones["%s"].' % bone
        axis = _BONE_AXES[axes[i]]
        turn, rest = _quaternion(axis), skeleton.rotation[i]
        back = _multiply(_conjugate(turn), _conjugate(rest))[0]

        times, values = clip.rotation[i]
        if not len(times):                                 # no keys: not turned against the parent
            times, values = np.zeros(1, int), np.array([[0.0, 0.0, 0.0, 1.0]])
        quats = _multiply(_multiply(np.broadcast_to(back, values.shape), values),
                          np.broadcast_to(turn, values.shape))
        if quats[0, 3] < 0:
            quats = -quats
        times, quats = _reduced(times, quats)
        for channel, column in enumerate((3, 0, 1, 2)):    # Blender stores w first
            common.linear_curve(bag, path + "rotation_quaternion", channel, times + start,
                                quats[:, column], bone)

        times, values = clip.translation[i]
        if len(times):
            values = values - skeleton.translation[i]
            if i == 1 and not root_motion:
                values = values * [0.0, 1.0, 0.0]
            values = values @ quat_matrix(rest) @ axis * scale
        else:
            times, values = np.zeros(1, int), np.zeros((1, 3))
        times, values = _reduced(times, values)
        for channel in range(3):
            common.linear_curve(bag, path + "location", channel, times + start, values[:, channel], bone)

        times, values = totals.get(i, (np.zeros(1, int), np.ones((1, 3))))
        times, values = _reduced(times, values @ np.abs(axis))
        for channel in range(3):
            common.linear_curve(bag, path + "scale", channel, times + start, values[:, channel], bone)
    if CLOTH in armature:                                  # no cloth shape, unless one is baked
        common.linear_curve(bag, CLOTH_PATH, 0, [start], [0.0])
    action.use_frame_range = True
    action.frame_start, action.frame_end = start, start + max(clip.frames - 1, 1)
    action.use_fake_user = True
    if clip.cloth_flag == 2:
        action["dirge_cloth_window"] = clip.cloth_window
    return action, slot


def _cloth_shape(ob, armature, name, number, co):
    """Shape key that shows while the armature's CLOTH property is at ``number``."""
    key = ob.shape_key_add(name=name, from_mix=False)
    key.data.foreach_set("co", co.ravel())
    driver = key.driver_add("value").driver
    variable = driver.variables.new()
    variable.name = "shape"
    variable.targets[0].id, variable.targets[0].data_path = armature, CLOTH_PATH
    driver.expression = "max(0, 1 - abs(shape - %d))" % number


def bake_cloth_action(armature, meshes, parts, skeleton, clip, action, slot, start=1):
    """Bake the game's cloth simulation (``FUN_005b0d30``) of a clip, one shape key per frame.

    ``parts`` are all meshes of the armature's detail level; ``action`` and ``slot`` come from
    build_action. The action animates the armature's CLOTH property, which drives the shape
    keys, so the cloth follows whatever action the armature plays. Returns the frames baked."""
    if CLOTH not in armature:
        return 0
    offsets, frames = {}, 0
    for number, part in enumerate(parts):
        moved = core_cloth.clip_offsets(part, skeleton, clip)
        moving = np.flatnonzero(np.abs(moved).max(axis=(1, 2)) >= 1e-4) if moved is not None else ()
        if len(moving):
            offsets[number] = common.points(moved, float(armature[SCALE]))
            frames = max(frames, int(moving[-1]) + 1)
    first, baked = int(armature.get(CLOTH_SHAPES, 0)) + 1, False
    for ob in meshes:
        mesh = ob.data
        if CLOTH_VERTEX not in mesh.attributes or CLOTH_PART not in mesh.attributes:
            continue
        vertex, owner = np.empty((2, len(mesh.vertices)), np.int32)
        mesh.attributes[CLOTH_VERTEX].data.foreach_get("value", vertex)
        mesh.attributes[CLOTH_PART].data.foreach_get("value", owner)
        moves = np.zeros((frames, len(vertex), 3), np.float32)
        for number, moved in offsets.items():
            mine = np.flatnonzero((owner == number) & (vertex >= 0) & (vertex < moved.shape[1]))
            moves[:, mine] = moved[:frames, vertex[mine]]
        if not moves.any():
            continue
        if mesh.shape_keys is None:
            ob.shape_key_add(name="Basis", from_mix=False)
        rest = np.empty(3 * len(vertex), np.float32)
        mesh.vertices.foreach_get("co", rest)
        for f in range(frames):
            _cloth_shape(ob, armature, "%s_cloth_%03d" % (clip.name, f), first + f, rest.reshape(-1, 3) + moves[f])
        baked = True
    if not baked:
        return 0
    bag = action.layers[0].strips[0].channelbag(slot)
    bag.fcurves.remove(bag.fcurves.find(CLOTH_PATH))
    curve = common.linear_curve(bag, CLOTH_PATH, 0, start + np.arange(frames + 1),
                                np.append(first + np.arange(frames), 0))
    curve.keyframe_points[frames - 1].interpolation = "CONSTANT"   # not through the other shapes
    armature[CLOTH_SHAPES] = first + frames - 1
    return frames
