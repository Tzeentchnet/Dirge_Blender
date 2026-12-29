# SPDX-License-Identifier: GPL-3.0-or-later
"""Axes, units and small helpers shared by the builders."""
import bpy
import numpy as np

# Game space: X right, Y down, Z forward. Blender: Z up. This is a pure rotation, so nothing
# is mirrored; characters face -Y.
AXES = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
FRAME_RATE = 30


def points(array, scale=1.0):
    """Game-space vectors [n, 3] in Blender's axes."""
    return np.asarray(array, float) @ AXES.T * scale


def transform(matrix, scale=1.0):
    """A game-space 4x4 transform as a Blender-space transform of converted points."""
    out = np.eye(4)
    out[:3, :3] = AXES @ matrix[:3, :3] @ AXES.T
    out[:3, 3] = AXES @ matrix[:3, 3] * scale
    return out


def linear(colour):
    """Vertex colours multiply the texture in display space. Bringing the factor to linear
    light the same way keeps the product right in Blender. Values above 1 are kept."""
    c = np.maximum(np.asarray(colour, np.float32), 0.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def collection(name, parent):
    c = bpy.data.collections.new(name)
    parent.children.link(c)
    return c


def new_mesh(name, positions, polygons, uv=None, colour=None, material_index=None, normals=None):
    """Create a mesh from arrays.

    polygons: list of int arrays [n, corners]; the per-corner arrays (uv, colour, normals)
    follow the polygons in the same order."""
    mesh = bpy.data.meshes.new(name)
    sizes = np.concatenate([np.full(len(p), p.shape[1]) for p in polygons]) if polygons else np.zeros(0, int)
    corners = np.concatenate([p.ravel() for p in polygons]) if polygons else np.zeros(0, int)
    mesh.vertices.add(len(positions))
    mesh.vertices.foreach_set("co", np.asarray(positions, np.float32).ravel())
    mesh.loops.add(len(corners))
    mesh.loops.foreach_set("vertex_index", corners.astype(np.int32))
    mesh.polygons.add(len(sizes))
    mesh.polygons.foreach_set("loop_start", (np.cumsum(sizes) - sizes).astype(np.int32))
    if material_index is not None:
        mesh.polygons.foreach_set("material_index", np.asarray(material_index, np.int32))
    if uv is not None:
        uv = np.array(uv, np.float32)
        uv[:, 1] = 1.0 - uv[:, 1]                         # Blender counts V from the bottom
        mesh.uv_layers.new(name="UVMap").uv.foreach_set("vector", uv.ravel())
    if colour is not None:
        add_colour(mesh, "Color", colour)
    mesh.update(calc_edges=True)
    if normals is not None:
        mesh.polygons.foreach_set("use_smooth", np.ones(len(sizes), bool))
        n = np.asarray(normals, np.float32)
        length = np.linalg.norm(n, axis=1, keepdims=True)
        mesh.normals_split_custom_set(np.where(length > 1e-6, n / np.maximum(length, 1e-6), 0.0))
    return mesh


def add_colour(mesh, name, colour):
    """Colour attribute from display values, one RGBA per corner."""
    layer = mesh.color_attributes.new(name, "FLOAT_COLOR", "CORNER")
    data = np.array(colour, np.float32)
    data[:, :3] = linear(data[:, :3])
    layer.data.foreach_set("color", data.ravel())


def weld(positions, signature=None, step=1e-3):
    """Merge equal points: (unique positions, index of each input point in them).

    ``signature``: extra integer column(s) that must match too."""
    if not len(positions):
        return positions, np.zeros(0, int)
    keys = np.round(np.asarray(positions) / step).astype(np.int64)
    if signature is not None:
        keys = np.column_stack([keys, signature])
    _u, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    return positions[first], inverse.reshape(-1)


def split_doubles(count, polygons):
    """Give repeated faces their own points; Blender allows each set of corners only once.

    Returns (polygons, source point of every added point)."""
    extra, seen, out = [], set(), []
    for block in polygons:
        block = block.copy()
        ordered = np.sort(block, axis=1)
        _u, first, inverse = np.unique(ordered, axis=0, return_index=True, return_inverse=True)
        repeated = first[inverse.reshape(-1)] != np.arange(len(block))
        for i in np.flatnonzero(repeated):
            source = block[i].copy()
            block[i] = count + len(extra) + np.arange(len(source))
            extra += source.tolist()
        out.append(block)
    return out, np.array(extra, int)


# -- animation ----------------------------------------------------------------

def new_action(name, owner_type, slot_name):
    """(action, slot, channel bag) ready for curves."""
    action = bpy.data.actions.new(name)
    slot = action.slots.new(id_type=owner_type, name=slot_name)
    strip = action.layers.new("Layer").strips.new(type="KEYFRAME")
    return action, slot, strip.channelbag(slot, ensure=True)


def assign_action(owner, action, slot):
    data = owner.animation_data or owner.animation_data_create()
    data.action = action
    data.action_slot = slot


_LINEAR = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["LINEAR"].value
_BEZIER = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["BEZIER"].value
_FREE = bpy.types.Keyframe.bl_rna.properties["handle_left_type"].enum_items["FREE"].value


def linear_curve(bag, path, index, frames, values, group=None):
    curve = bag.fcurves.new(path, index=index, group_name=group or "")
    keys = curve.keyframe_points
    keys.add(len(frames))
    co = np.empty(2 * len(frames), np.float32)
    co[0::2], co[1::2] = frames, values
    keys.foreach_set("co", co)
    keys.foreach_set("interpolation", np.full(len(frames), _LINEAR, np.int32))
    curve.update()
    return curve


def hermite_curve(bag, path, index, keys_in, factor, start, loop, group=None):
    """Curve from (time, value, in tangent, out tangent) keys, exact as Bezier segments."""
    curve = bag.fcurves.new(path, index=index, group_name=group or "")
    k = np.asarray(keys_in, float)
    n = len(k)
    t, v = k[:, 0] + start, k[:, 1] * factor
    before = np.diff(t, prepend=t[0] - 3.0) / 3.0
    after = np.diff(t, append=t[-1] + 3.0) / 3.0
    keys = curve.keyframe_points
    keys.add(n)
    keys.foreach_set("co", np.column_stack([t, v]).astype(np.float32).ravel())
    keys.foreach_set("interpolation", np.full(n, _BEZIER, np.int32))
    keys.foreach_set("handle_left_type", np.full(n, _FREE, np.int32))
    keys.foreach_set("handle_right_type", np.full(n, _FREE, np.int32))
    keys.foreach_set("handle_left", np.column_stack(
        [t - before, v - k[:, 2] * factor * before]).astype(np.float32).ravel())
    keys.foreach_set("handle_right", np.column_stack(
        [t + after, v + k[:, 3] * factor * after]).astype(np.float32).ravel())
    if loop:
        curve.modifiers.new("CYCLES")
    curve.update()
    return curve
