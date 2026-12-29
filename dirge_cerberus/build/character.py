# SPDX-License-Identifier: GPL-3.0-or-later
"""Armature, skinned mesh and actions of a character."""
import bpy
import numpy as np
from mathutils import Matrix

from ..catalog import rig
from ..core import smd, texture
from ..core.skeleton import quat_matrix
from . import common, materials

CHARACTER, AXIS, SCALE = "dirge_character", "dirge_bone_axis", "dirge_scale"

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


def build_mesh(collection, armature, name, parts, table, source, options):
    """One mesh object made of decoded ``smd`` parts."""
    positions, normals, faces, uv, colour, index, loops = [], [], [], [], [], [], []
    weights, slots, made, used = [], [], {}, 0
    for part in parts:
        if not part.draws:
            continue
        positions.append(part.positions)
        normals.append(part.normals)
        v, b, w = part.influences
        weights.append((v + used, b, w))
        for d in part.draws:
            tri = d.indices[:, [0, 2, 1]]                  # the front is clockwise in the game
            key = (d.slot, d.environment if d.is_reflection else -1, d.alpha_test)
            if key not in made:
                made[key] = len(slots)
                slots.append(_material(name, key, table, source, options))
            faces.append(tri + used)
            loops.append(part.normals[tri].reshape(-1, 3))
            uv.append(d.uv[:, [0, 2, 1]].reshape(-1, 2))
            colour.append(d.colour[:, [0, 2, 1]].reshape(-1, 4))
            index.append(np.full(len(tri), made[key]))
        used += len(part.positions)
    if not faces:
        return None
    positions, faces = np.concatenate(positions), np.concatenate(faces)
    v, b, w = (np.concatenate([x[k] for x in weights]) for k in range(3))
    keep = np.flatnonzero(w > 1e-4)
    v, b, w = v[keep], b[keep], w[keep]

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
    mesh = common.new_mesh(
        name, common.points(positions, options["scale"]), blocks,
        np.concatenate(uv)[corner], np.concatenate(colour)[corner],
        np.concatenate(index)[good], common.points(np.concatenate(loops)[corner]))
    for m in slots:
        mesh.materials.append(m)
    ob = bpy.data.objects.new(name, mesh)
    collection.objects.link(ob)

    groups = [ob.vertex_groups.new(name=bone_name(i)) for i in range(len(armature.data.bones))]
    levels = np.round(w * 1000).astype(int)
    order = np.lexsort((levels, b))
    if len(order):
        cut = np.flatnonzero(np.diff(b[order]) | np.diff(levels[order])) + 1
        for block in np.split(order, cut):
            groups[b[block[0]]].add(v[block].tolist(), float(levels[block[0]]) / 1000.0, "ADD")
    ob.parent = armature
    modifier = ob.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    return ob


def _material(name, key, table, source, options):
    slot, environment, alpha = key

    def picture(number):
        decoded = table.image(number) if table is not None and number is not None and number >= 0 else None
        if decoded is None:
            return None
        return materials.image(decoded, "%s/%d" % (source, number), "%s_%s" % (name, decoded.name))

    base = picture(slot)
    shine = None
    if environment >= 0 and options["reflections"] and table is not None:
        shine = picture(table.environment_slot(environment if environment not in (0, 255) else 1))
    label = "%s_%02d" % (name, slot) if slot >= 0 else name + "_plain"
    if alpha:
        label += "_alpha"
    if environment >= 0:
        label += "_env"
    return materials.build(label, base, "ALPHA" if alpha else "OPAQUE", options["shading"],
                           reflection=shine, two_sided=False)


DEFAULTS = {"scale": 0.1, "variant": 0, "shading": "LIT", "join_parts": True, "merge_seams": True,
            "reflections": True, "markers": False}


def build(context, catalog, character, options=None):
    """Import a character. Returns (armature, [mesh objects])."""
    options = {**DEFAULTS, **(options or {})}
    buf = catalog.model(character)
    skeleton, markers, detail = rig(buf)
    variant = options["variant"] if options["variant"] in detail else (detail[0] if detail else 0)
    table = texture.MaterialTable(catalog.textures(character), variant)
    parts = smd.load(buf, skeleton, variant)

    collection = common.collection(character.title, context.scene.collection)
    armature = build_armature(context, collection, character.key, skeleton, options["scale"])
    armature[CHARACTER] = character.key
    armature[SCALE] = options["scale"]
    source = "%08x/%d" % (character.code, variant)
    groups = [(character.key + "_mesh", parts)]
    if not options["join_parts"]:
        groups = []
        for p in parts:                                    # chunk names repeat; number them
            same = sum(1 for n, _q in groups if n.startswith(p.name))
            groups.append((p.name + ("_%d" % same if same else ""), [p]))
    meshes = [build_mesh(collection, armature, n, p, table, source, options) for n, p in groups]
    if options["markers"]:
        build_markers(collection, armature, markers, options["scale"])
    return armature, [m for m in meshes if m is not None]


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
    action.use_frame_range = True
    action.frame_start, action.frame_end = start, start + max(clip.frames - 1, 1)
    action.use_fake_user = True
    return action, slot
