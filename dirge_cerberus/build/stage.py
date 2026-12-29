# SPDX-License-Identifier: GPL-3.0-or-later
"""Import stage files (``06ZZ0001``): actor placements, triggers, ladders, gimmicks, sounds."""
import bpy
import numpy as np
from mathutils import Matrix

from . import character as build_character
from . import common


def _empty(collection, name, mat_world, props=None, size=0.5, display="ARROWS"):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_type = display
    ob.empty_display_size = size
    ob.matrix_world = Matrix(mat_world.tolist())
    if props:
        for k, v in props.items():
            ob[k] = v
    collection.objects.link(ob)
    return ob


def _box_wire(collection, name, mat_world, bmin, bmax, props=None):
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


def _spawn_instance(collection, name, mat_world, template, scale):
    """Place a linked copy of an already-imported character hierarchy."""
    armature, meshes = template
    root = _empty(collection, name, mat_world, {"dirge_model": armature.get(build_character.CHARACTER, "")},
                  size=0.3 * scale, display="PLAIN_AXES")
    arm_copy = armature.copy()
    arm_copy.name = name + "_rig"
    arm_copy.parent = root
    collection.objects.link(arm_copy)
    for m in meshes:
        mc = m.copy()
        mc.name = name + "_mesh"
        mc.parent = arm_copy
        for mod in mc.modifiers:
            if mod.type == "ARMATURE" and mod.object is armature:
                mod.object = arm_copy
        collection.objects.link(mc)
    return root


def build(context, catalog, zone, stage=None, scale=0.1, spawn_models=False, parent_collection=None):
    """Import a zone's stage file metadata into Blender. Returns list of created objects."""
    if stage is None:
        stage = catalog.stage(zone.number)
    if stage is None:
        return []
    label = "z%03d" % zone.number
    parent = parent_collection or context.scene.collection
    root = common.collection("%s_stage" % label, parent)
    root["dirge_stage_magic"] = stage.magic
    root["dirge_stage_version"] = stage.version
    root["dirge_path_count"] = stage.path_count
    root["dirge_weapon_count"] = stage.weapon_count
    out = []

    # Cache for optional linked model instancing
    templates = {}
    template_col = None

    def get_template(model_key):
        nonlocal template_col
        if model_key in templates:
            return templates[model_key]
        if not model_key:
            templates[model_key] = None
            return None
        try:
            ch = catalog.character(model_key)
        except KeyError:
            templates[model_key] = None
            return None
        if template_col is None:
            template_col = common.collection("%s_stage_templates" % label, root)
            template_col.hide_viewport = True
            template_col.hide_render = True
        arm, meshes = build_character.build(context, catalog, ch, {
            "scale": scale, "variant": 0, "shading": "LIT",
            "join_parts": True, "merge_seams": True, "reflections": True, "markers": False})
        # Move template objects into the hidden templates collection
        for obj in [arm] + meshes:
            for c in list(obj.users_collection):
                c.objects.unlink(obj)
            template_col.objects.link(obj)
        templates[model_key] = (arm, meshes)
        return templates[model_key]

    # Section 1: actor placements
    if stage.placements:
        actors_col = common.collection("%s_actors" % label, root)
        for p in stage.placements:
            mat_b = common.transform(p.matrix, scale)
            name = "%s_actor_%03d_%s" % (label, p.index, p.tag or p.model or "none")
            props = {
                "dirge_rec": p.index,
                "dirge_model": p.model,
                "dirge_tag": p.tag,
                "dirge_group": p.group,
                "dirge_ai_mode": p.ai_mode,
                "dirge_flags": p.flags,
            }
            if spawn_models:
                tpl = get_template(p.model)
                if tpl is not None:
                    inst = _spawn_instance(actors_col, name, mat_b, tpl, scale)
                    for k, v in props.items():
                        inst[k] = v
                    out.append(inst)
                    continue
            out.append(_empty(actors_col, name, mat_b, props, size=5.0 * scale))

    # Section 8: triggers and ladders
    if stage.triggers:
        trig_col = common.collection("%s_triggers" % label, root)
        lad_col = common.collection("%s_ladders" % label, root)
        for t in stage.triggers:
            mat_b = common.transform(t.matrix, scale)
            bmin_b = common.points(t.box_min, scale)
            bmax_b = common.points(t.box_max, scale)
            lo = np.minimum(bmin_b, bmax_b)
            hi = np.maximum(bmin_b, bmax_b)
            props = {
                "dirge_rec": t.index,
                "dirge_trigger_kind": t.kind,
                "dirge_pair": t.pair,
            }
            if t.is_ladder:
                kind_name = "bot" if t.kind == 1 else "top"
                out.append(_box_wire(lad_col, "%s_ladder_%03d_%s" % (label, t.index, kind_name),
                                     mat_b, lo, hi, props))
            else:
                out.append(_box_wire(trig_col, "%s_trigger_%03d" % (label, t.index),
                                     mat_b, lo, hi, props))

    # Section 15: gimmicks / props / items
    if stage.gimmicks:
        gim_col = common.collection("%s_gimmicks" % label, root)
        for g in stage.gimmicks:
            mat_b = common.transform(g.matrix, scale)
            props = {
                "dirge_rec": g.index,
                "dirge_model": g.model,
                "dirge_type": g.type_index,
                "dirge_script": g.script,
                "dirge_flags": g.flags,
                "dirge_area": g.area,
                "dirge_shape": g.shape,
            }
            name = "%s_gimmick_%03d_%s" % (label, g.index, g.model or "box")
            if spawn_models and g.model:
                tpl = get_template(g.model)
                if tpl is not None:
                    inst = _spawn_instance(gim_col, name, mat_b, tpl, scale)
                    for k, v in props.items():
                        inst[k] = v
                    out.append(inst)
                    continue
            out.append(_empty(gim_col, name, mat_b, props, size=3.0 * scale, display="CUBE"))

    # Section 22: placed sound volumes
    if stage.sounds:
        snd_col = common.collection("%s_sounds" % label, root)
        for s in stage.sounds:
            mat_b = common.transform(s.matrix, scale)
            bmin_b = common.points(s.box_min, scale)
            bmax_b = common.points(s.box_max, scale)
            lo = np.minimum(bmin_b, bmax_b)
            hi = np.maximum(bmin_b, bmax_b)
            props = {
                "dirge_rec": s.index,
                "dirge_sound": s.name,
                "dirge_shape": s.shape,
                "dirge_volume": s.volume,
                "dirge_is_area": s.is_area,
                "dirge_linked_actor": s.linked_actor,
                "dirge_reverb": s.reverb,
            }
            out.append(_box_wire(snd_col, "%s_snd_%03d_%s" % (label, s.index, s.name or "amb"),
                                 mat_b, lo, hi, props))

    return out
