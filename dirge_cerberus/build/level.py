# SPDX-License-Identifier: GPL-3.0-or-later
"""Level parts: static geometry, movable pieces and their animation."""
import math

import bpy
import numpy as np
from mathutils import Matrix

from ..core import level as core
from . import common, materials

ZONE, CHUNK, NODE = "dirge_zone", "dirge_chunk", "dirge_node"
NORMAL = "dirge_normal"                # mesh attribute: the direction that a reflecting corner faces
SECOND = "Color 2"                     # colour attribute and shape key: what an object fades to
FADE_SHAPE = "Crossfade"
WELD = 0.03

DEFAULTS = {"scale": 0.1, "shading": "UNLIT", "animations": True, "weld": True,
            "environments": True, "occluders": False}


class Builder:
    def __init__(self, context, catalog, zone, options=None):
        self.context, self.catalog, self.zone = context, catalog, zone
        self.options = {**DEFAULTS, **(options or {})}
        self.scale = self.options["scale"]
        self.label = "z%03d" % zone.number
        self.collection = common.collection("%s %s" % (self.label, zone.name), context.scene.collection)
        self._images, self._materials = {}, {}
        self._env_imported = False
        self.missing = set()

    # -- materials -----------------------------------------------------------

    def _image(self, number, raw_alpha=False):
        cache_key = (number, bool(raw_alpha))
        if cache_key not in self._images:
            decoded = self.catalog.level_texture(self.zone.number, number)
            if decoded is None:
                self.missing.add(number)
            source = "z%03d/%02x" % (self.zone.number, number)
            self._images[cache_key] = decoded and materials.image(
                decoded, source, "%s_%02x" % (self.label, number), raw_alpha=raw_alpha)
        return self._images[cache_key]

    def _key(self, level, chain):
        """What makes two chains look alike."""
        first = level.textures[chain.slot] if 0 <= chain.slot < len(level.textures) else None
        second = None
        if chain.extra_pass == core.OWN_MAP and chain.second < len(level.textures):
            second = level.textures[chain.second]
        aref = chain.alpha_ref if chain.blend == core.ALPHA else None
        sort_bucket = chain.sort_bucket if chain.blend != core.OPAQUE else -1
        fades = chain.crossfade and not np.array_equal(chain.colour, chain.second_colour)
        return first, second, chain.blend, chain.two_sided, aref, sort_bucket, chain.extra_pass, fades

    def _material(self, key, private=None):
        """Material for a key; ``private`` names one that an animation will drive."""
        if (key, private) not in self._materials:
            first, second, blend, two_sided, aref, sort_bucket, extra_pass, fades = key
            name = "%s_%s" % (self.label, "%02x" % first if first is not None else "plain")
            if second is not None:
                name += "_%02x" % second
            if blend != core.OPAQUE:
                name += "_" + blend.lower()
            if two_sided:
                name += "_2s"
            if extra_pass:
                name += "_env"
            if fades:
                name += "_fade"
            if private:
                name = "%s_%s" % (name, private)
            shown = reflection = None
            if extra_pass == core.SHARED_MAP:
                shown = materials.highlight(self.catalog.highlight())
            elif extra_pass == core.OWN_MAP and second is not None:
                shown = self._image(second)
            if shown is not None:
                reflection = materials.Reflection(shown, core.SHINE, coloured=False, normal=NORMAL)
            raw_alpha = blend == core.ADD
            alpha_scale = (255.0 / 128.0) if raw_alpha else 1.0
            alpha_ref = (aref / 128.0) if aref is not None else None
            mat = materials.build(
                name, self._image(first, raw_alpha=raw_alpha) if first is not None else None,
                blend, self.options["shading"],
                second_colour=SECOND if fades else None,
                reflection=reflection, two_sided=two_sided, scroll=private is not None,
                alpha_scale=alpha_scale, alpha_ref=alpha_ref)
            if sort_bucket >= 0:
                mat["dirge_sort_bucket"] = int(sort_bucket)
            if extra_pass:
                mat["dirge_extra_pass"] = int(extra_pass)
                if second is not None:
                    mat["dirge_second_texture"] = int(second)
            self._materials[key, private] = mat
        return self._materials[key, private]

    # -- geometry --------------------------------------------------------------

    def _mesh(self, name, level, chains, private=None):
        chains = [c for c in chains if len(c.positions)]
        if not chains:
            return None
        made, used = {}, 0
        positions, uv, colour, normal, tris, quads, tri_mat, quad_mat = [], [], [], [], [], [], [], []
        moved, second_colour = [], []
        for c in chains:
            slot = made.setdefault(self._key(level, c), len(made))
            positions.append(c.positions)
            uv.append(c.uv)
            colour.append(c.colour)
            normal.append(c.normal if c.normal is not None else np.zeros((len(c.positions), 3)))
            moved.append(c.second_positions if c.crossfade else c.positions)
            second_colour.append(c.second_colour if c.crossfade else c.colour)
            tris.append(c.triangles + used)
            quads.append(c.quads + used)
            tri_mat.append(np.full(len(c.triangles), slot))
            quad_mat.append(np.full(len(c.quads), slot))
            used += len(c.positions)
        positions, uv, colour = (np.concatenate(a) for a in (positions, uv, colour))
        tris, quads = np.concatenate(tris).reshape(-1, 3), np.concatenate(quads).reshape(-1, 4)
        tri_mat, quad_mat = np.concatenate(tri_mat), np.concatenate(quad_mat)
        moved, second_colour = np.concatenate(moved), np.concatenate(second_colour)
        if np.array_equal(moved, positions):
            moved = None
        to = np.arange(len(positions))
        if self.options["weld"]:
            # Points that part when the object fades stay apart.
            apart = None if moved is None else np.round((moved - positions) / WELD).astype(np.int64)
            welded, to = common.weld(positions, apart, step=WELD)
            if moved is not None:
                moved = moved[np.unique(to, return_index=True)[1]]
            positions = welded

        # A quad may repeat a corner: draw it as the triangle it is, or not at all.
        q = to[quads]
        same = np.stack([q[:, k] == q[:, (k + 1) % 4] for k in range(4)], 1)
        whole = ~same.any(1) & (q[:, 0] != q[:, 2]) & (q[:, 1] != q[:, 3])
        halves, half_mat = [], []
        for corners in ((0, 1, 2), (0, 2, 3)):
            halves.append(quads[~whole][:, corners])
            half_mat.append(quad_mat[~whole])
        tris, tri_mat = np.concatenate([tris] + halves), np.concatenate([tri_mat] + half_mat)
        quads, quad_mat = quads[whole], quad_mat[whole]
        t = to[tris]
        solid = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
        tris, tri_mat = tris[solid], tri_mat[solid]

        blocks, extra = common.split_doubles(len(positions), [to[tris], to[quads]])
        if len(extra):
            positions = np.concatenate([positions, positions[extra]])
            moved = None if moved is None else np.concatenate([moved, moved[extra]])
        corners = np.concatenate([tris.ravel(), quads.ravel()])
        mesh = common.new_mesh(name, common.points(positions, self.scale), blocks,
                               uv[corners], colour[corners], np.concatenate([tri_mat, quad_mat]))
        if any(key[-1] for key in made):
            common.add_colour(mesh, SECOND, second_colour[corners])
        if moved is not None:
            holder = bpy.data.objects.new(name, mesh)      # shape keys can only be added through an object
            holder.shape_key_add(name="Basis", from_mix=False)
            shape = holder.shape_key_add(name=FADE_SHAPE, from_mix=False)
            shape.value = 0.0
            shape.data.foreach_set("co", common.points(moved, self.scale).astype(np.float32).ravel())
            bpy.data.objects.remove(holder)
        if any(c.normal is not None for c in chains):
            # Blender's custom normals would change the shading of the rest of the mesh as well.
            layer = mesh.attributes.new(NORMAL, "FLOAT_VECTOR", "CORNER")
            layer.data.foreach_set("vector", common.points(np.concatenate(normal)[corners]).astype(np.float32).ravel())
        for key in made:
            mesh.materials.append(self._material(key, private))
        return mesh

    def _object(self, collection, name, mesh, chunk):
        ob = bpy.data.objects.new(name, mesh)
        ob[ZONE], ob[CHUNK] = self.zone.number, chunk
        collection.objects.link(ob)
        return ob

    # -- one part of the zone --------------------------------------------------

    def chunk(self, number):
        """Import one part; returns its objects."""
        level, animations = self.catalog.level(self.zone.number, number)
        name = "%s_c%02x" % (self.label, number)
        collection = common.collection(name, self.collection)
        out = []
        groups = {}
        for c in level.static:                             # scripts can hide a visibility group
            groups.setdefault(c.group if c.group < core.ALWAYS else core.ALWAYS, []).append(c)
        for group, chains in sorted(groups.items(), reverse=True):
            label = name if group == core.ALWAYS else "%s_group%02x" % (name, group)
            mesh = self._mesh(label, level, chains)
            if mesh is not None:
                out.append(self._object(collection, label, mesh, number))

        driven, scrolls = self._scrolls(animations) if self.options["animations"] else ({}, [])
        pieces, shared = {}, {}
        for node in level.nodes:
            label = "%s_n%02d" % (name, node.index)
            private = "%02x_s%02d" % (number, driven[node.index]) if node.index in driven else None
            key = private, tuple(c.offset for c in node.chains)
            if key not in shared:
                shared[key] = self._mesh(label, level, node.chains, private)
            if shared[key] is None:
                continue
            ob = self._object(collection, label, shared[key], number)
            ob[NODE] = node.index
            ob.matrix_world = Matrix(common.transform(node.matrix, self.scale).tolist())
            if node.group < core.ALWAYS:
                ob["dirge_group"] = node.group
            pieces[node.index] = ob
            out.append(ob)
        if self.options["animations"]:
            for a in animations:
                self._moves(name, a, pieces)
            for i, tracks in enumerate(scrolls):
                private = "%02x_s%02d" % (number, i)
                used = [m for (_key, p), m in self._materials.items() if p == private]
                self._scroll("%s_s%02d" % (name, i), tracks, used)
                self._fade("%s_f%02d" % (name, i), tracks, [m.shape_keys for (p, _c), m in shared.items()
                                                            if p == private and m is not None and m.shape_keys])
        if self.options.get("environments", True) and not self._env_imported and level.environments:
            out += self._import_environment(level.environments[0])
            self._env_imported = True
        if self.options.get("occluders", False) and level.occluders:
            out.append(self._import_occluders(collection, name, level.occluders))
        return out

    def _import_environment(self, env):
        """Create a directional SUN light and record BMD slot-0 fog/clip/ambient metadata."""
        self.collection["dirge_env_light_col_a"] = list(env.light_col_a)
        self.collection["dirge_env_light_col_b"] = list(env.light_col_b)
        self.collection["dirge_env_fog_enabled"] = env.fog_enabled
        self.collection["dirge_env_fog_col"] = list(env.fog_col)
        self.collection["dirge_env_fog_near"] = float(env.fog_near * self.scale)
        self.collection["dirge_env_fog_far"] = float(env.fog_far * self.scale)
        self.collection["dirge_env_fog_floor"] = float(env.fog_floor)
        self.collection["dirge_env_clip_near"] = float(env.clip_near * self.scale)
        self.collection["dirge_env_clip_far"] = float(env.clip_far * self.scale)
        direction = np.asarray(env.light_dir1, float)
        norm = float(np.linalg.norm(direction))
        if norm < 1e-6:
            return []
        # FUN_0026afe8 negates light_dir1 to point toward the light source.
        to_light = common.points((-direction / norm)[None, :], 1.0)[0]
        ldata = bpy.data.lights.new("%s_sun" % self.label, "SUN")
        ldata.color = tuple(c / 255.0 for c in env.light_col_a)
        ldata.energy = 2.0
        sun = bpy.data.objects.new("%s_sun" % self.label, ldata)
        sun.hide_render = self.options["shading"] == "UNLIT"
        # Align Blender SUN's -Z axis to -to_light (light shines along -Z).
        from mathutils import Vector
        sun.rotation_euler = Vector((0.0, 0.0, -1.0)).rotation_difference(Vector((-to_light).tolist())).to_euler()
        self.collection.objects.link(sun)
        return [sun]

    def _import_occluders(self, collection, name, quads):
        """Import BMD occluder quads (+0x18) as a hidden-from-render wireframe mesh."""
        verts = []
        edges = []
        for q in quads:
            b = len(verts)
            pts = common.points(np.asarray(q, float), self.scale)
            # Strip order 0, 1, 2, 3 -> quad boundary loop 0-1-3-2-0
            verts.extend(pts.tolist())
            edges.extend([(b + 0, b + 1), (b + 1, b + 3), (b + 3, b + 2), (b + 2, b + 0)])
        mesh = bpy.data.meshes.new("%s_occluders" % name)
        mesh.from_pydata(verts, edges, [])
        mesh.update()
        ob = bpy.data.objects.new("%s_occluders" % name, mesh)
        ob.display_type = "WIRE"
        ob.hide_render = True
        collection.objects.link(ob)
        return ob

    # -- animation ---------------------------------------------------------------

    @staticmethod
    def _scrolls(animations):
        """Texture movement of a part: ({node: set}, [set]), a set being the (animation,
        track) pairs that drive it. Nodes that move alike share a set and its materials."""
        nodes = {}
        for a in animations:
            for t in a.tracks:
                if any(c is not None and np.any(c[:, 1:]) for c in (t.u, t.v, t.blend)):
                    nodes.setdefault(t.node, []).append((a, t))
        sets, numbers, driven = [], {}, {}
        for node, tracks in nodes.items():
            key = tuple((a.autoplay, a.loop, a.held, a.index if not a.autoplay else -1)
                        + tuple(None if c is None else c.tobytes() for c in (t.u, t.v, t.blend))
                        for a, t in tracks)
            if key not in numbers:
                numbers[key] = len(sets)
                sets.append(tracks)
            driven[node] = numbers[key]
        return driven, sets

    def _moves(self, name, animation, pieces):
        """Autoplay animations run right away; the others become muted NLA strips."""
        for track in animation.tracks:
            ob = pieces.get(track.node)
            if ob is None or not track.moves:
                continue
            label = "%s_a%02d_n%02d" % (name, animation.index, track.node)
            ob.rotation_mode = "XZY"
            action, slot, bag = common.new_action(label, "OBJECT", ob.name)
            # Curves: tenths of a unit and degrees, Y and Z reversed; Blender's Y is the
            # game's Z and its Z the game's -Y, so two signs cancel out.
            for channel, source, sign in ((0, 0, 1), (1, 2, -1), (2, 1, 1)):
                for path, curves, unit in (("location", track.position, 10 * self.scale),
                                           ("rotation_euler", track.rotation, math.radians(1))):
                    if curves[source] is not None:
                        common.hermite_curve(bag, path, channel, curves[source], sign * unit, 1,
                                             animation.loop and animation.autoplay)
            self._attach(ob, action, slot, animation, label)

    def _scroll(self, name, tracks, used):
        """Drive the "Scroll" and "Crossfade" nodes of the materials of one set."""
        for animation, track in tracks:
            label = "%s_a%02d" % (name, animation.index)
            action = slot = None
            for material in used:
                tree = material.node_tree
                if action is None:
                    action, slot, bag = common.new_action(label, "NODETREE", "Scroll")
                    for path, index, curve, factor in (
                            ('nodes["Scroll"].inputs[1].default_value', 0, track.u, 1.0),
                            ('nodes["Scroll"].inputs[1].default_value', 1, track.v, 1.0),
                            ('nodes["Crossfade"].outputs[0].default_value', 0, track.blend, 0.01)):
                        if curve is not None:
                            common.hermite_curve(bag, path, index, curve, factor, 1,
                                                 animation.loop and animation.autoplay)
                self._attach(tree, action, slot, animation, label)

    def _fade(self, name, tracks, used):
        """Drive the shape keys of the meshes of one set."""
        for animation, track in tracks:
            if not used or track.blend is None:
                continue
            label = "%s_a%02d" % (name, animation.index)
            action, slot, bag = common.new_action(label, "KEY", FADE_SHAPE)
            common.hermite_curve(bag, 'key_blocks["%s"].value' % FADE_SHAPE, 0, track.blend, 0.01, 1,
                                 animation.loop and animation.autoplay)
            for keys in used:
                self._attach(keys, action, slot, animation, label)

    @staticmethod
    def _attach(owner, action, slot, animation, label):
        action.use_fake_user = True
        data = owner.animation_data or owner.animation_data_create()
        if animation.autoplay and not animation.held and data.action is None:
            common.assign_action(owner, action, slot)
            return
        track = data.nla_tracks.new()
        track.name = label
        strip = track.strips.new(label, 1, action)
        strip.action_slot = slot
        track.mute = True


def build(context, catalog, zone, chunks=None, options=None, progress=None):
    """Import parts of a zone (all by default). Returns (builder, [objects])."""
    builder = Builder(context, catalog, zone, options)
    out = []
    numbers = [n for n in (chunks if chunks is not None else zone.chunks) if n in zone.chunks]
    for i, number in enumerate(numbers):
        out += builder.chunk(number)
        if progress:
            progress((i + 1) / len(numbers))
    return builder, out
