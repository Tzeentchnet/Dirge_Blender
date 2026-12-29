# SPDX-License-Identifier: GPL-3.0-or-later
"""The Dirge tab in the sidebar of the 3D viewport."""
import bpy

from . import session
from .build import expression, face_rig
from .operators import expressions, expressive


class DIRGE_UL_characters(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index):
        layout.label(text=item.name, icon="MESH_DATA" if item.letter in "wmgo" else "ARMATURE_DATA")

    def filter_items(self, context, data, property):
        items = getattr(data, property)
        flags = bpy.types.UI_UL_list.filter_items_by_name(
            self.filter_name, self.bitflag_filter_item, items, "name") if self.filter_name else \
            [self.bitflag_filter_item] * len(items)
        if data.category not in ("ALL", ""):
            flags = [f if i.letter == data.category else 0 for f, i in zip(flags, items)]
        return flags, []


class DIRGE_UL_clips(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index):
        split = layout.split(factor=0.62)
        row = split.row(align=True)
        row.prop(item, "use", text="")
        row.label(text=item.name)
        row = split.row(align=True)
        row.label(text=item.source)
        row.label(text=str(item.frames))


class DIRGE_UL_zones(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index):
        split = layout.split(factor=0.85)
        split.label(text=item.name, icon="WORLD")
        split.label(text=str(item.parts))


class _Panel:
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Dirge"


def _chosen(items, index):
    return items[index] if 0 <= index < len(items) else None


class DIRGE_PT_main(_Panel, bpy.types.Panel):
    bl_label = "Dirge of Cerberus"
    bl_idname = "DIRGE_PT_main"

    def draw(self, context):
        layout, state = self.layout, context.window_manager.dirge
        catalog = session.current()
        if catalog is None or not state.characters:
            source = session.default_source()
            if source:
                layout.label(text=bpy.path.basename(source), icon="DISC")
                layout.operator("dirge.open_disc", text="Open This Disc", icon="IMPORT").again = True
            layout.operator("dirge.open_disc", text="Choose Disc Image...", icon="FILEBROWSER").again = False
            return
        row = layout.row(align=True)
        row.label(text=catalog.archive.serial or bpy.path.basename(catalog.archive.source), icon="DISC")
        row.operator("dirge.open_disc", text="", icon="FILEBROWSER").again = False
        layout.row().prop(state, "mode", expand=True)


class _Child(_Panel):
    bl_parent_id = "DIRGE_PT_main"
    mode = ""

    @classmethod
    def poll(cls, context):
        state = context.window_manager.dirge
        return session.current() is not None and len(state.characters) > 0 and state.mode == cls.mode


def _model_arguments(operator, state, key):
    operator.key, operator.detail, operator.scale = key, state.detail, state.scale
    operator.shading, operator.join_parts = state.character_shading, state.join_parts
    operator.merge_seams, operator.reflections = state.merge_seams, state.reflections
    operator.markers = state.markers
    operator.tex_anims, operator.cloth_data = state.tex_anims, state.cloth_data
    operator.bake_cloth = state.bake_cloth
    operator.root_motion, operator.set_fps = state.root_motion, state.set_fps


class DIRGE_PT_models(_Child, bpy.types.Panel):
    bl_label = "Models"
    mode = "CHARACTER"

    def draw(self, context):
        layout, state = self.layout, context.window_manager.dirge
        layout.prop(state, "category", text="")
        layout.template_list("DIRGE_UL_characters", "", state, "characters", state, "character", rows=8)
        chosen = _chosen(state.characters, state.character)
        if chosen is None:
            return
        operator = layout.operator("dirge.import_character", text="Import %s" % chosen.name, icon="IMPORT")
        _model_arguments(operator, state, chosen.key)
        operator.clips = "NONE"


class DIRGE_PT_model_options(_Child, bpy.types.Panel):
    bl_label = "Options"
    bl_options = {"DEFAULT_CLOSED"}
    mode = "CHARACTER"

    def draw(self, context):
        layout, state = self.layout, context.window_manager.dirge
        layout.use_property_split = True
        layout.use_property_decorate = False
        for name in ("scale", "detail", "character_shading", "join_parts", "merge_seams",
                     "reflections", "markers", "tex_anims", "cloth_data", "bake_cloth"):
            layout.prop(state, name)
        layout.operator("dirge.game_colours", icon="COLOR")


class DIRGE_PT_clips(_Child, bpy.types.Panel):
    bl_label = "Animations"
    mode = "CHARACTER"

    def draw(self, context):
        layout, state = self.layout, context.window_manager.dirge
        chosen = _chosen(state.characters, state.character)
        if chosen is None:
            return
        layout.row().prop(state, "clip_source", expand=True)
        if not state.clips:
            layout.label(text="None. Try another source", icon="INFO")
            return
        layout.template_list("DIRGE_UL_clips", "", state, "clips", state, "clip", rows=8)
        row = layout.row(align=True)
        for text, value in (("All", True), ("None", False)):
            operator = row.operator("dirge.tick", text=text)
            operator.target, operator.value = "clips", value
        row = layout.row()
        row.prop(state, "root_motion")
        row.prop(state, "set_fps")
        ticked = sum(c.use for c in state.clips)
        column = layout.column(align=True)
        column.enabled = ticked > 0
        operator = column.operator("dirge.import_character", icon="IMPORT",
                                   text="Import Model with %d Animations" % ticked)
        _model_arguments(operator, state, chosen.key)
        operator.clips = "SELECTED"
        operator = column.operator("dirge.import_animation", text="Add %d to the Active Model" % ticked, icon="ACTION")
        operator.key, operator.clips = chosen.key, "SELECTED"
        operator.root_motion, operator.set_fps = state.root_motion, state.set_fps
        operator.bake_cloth = state.bake_cloth


class DIRGE_PT_expressions(_Panel, bpy.types.Panel):
    """For the active model, whether or not a disc is open"""
    bl_label = "Expressions"
    bl_parent_id = "DIRGE_PT_main"

    @classmethod
    def poll(cls, context):
        return expressive(context) is not None

    def draw(self, context):
        layout, state = self.layout, context.window_manager.dirge
        armature = expressive(context)
        helper = expressions(armature)
        if helper is expression:
            column = layout.column()
            column.use_property_split = True               # with the diamond that keys the property
            column.prop(armature.data, expression.PATH, text="Expression")

        shown = helper.current(armature)
        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for name, label, _description, chosen in helper.choices(armature):
            operator = grid.operator("dirge.key_expression", text=label, depress=shown == chosen)
            operator.name, operator.insert, operator.blend = name, state.expression_keys, state.expression_blend
        row = layout.row()
        row.prop(state, "expression_keys")
        if helper is face_rig:
            sub = row.row()
            sub.active = state.expression_keys
            sub.prop(state, "expression_blend")
            header, body = layout.panel("dirge_face_sliders", default_closed=True)
            header.label(text="Sliders")
            if body:
                body.use_property_split = True
                for label, path in face_rig.sliders(armature):
                    body.prop(armature.data, path, text=label, slider=True)

        animations = helper.runs(armature)
        if animations:
            layout.label(text="Key a whole animation:")
            grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for run in animations:
                grid.operator("dirge.play_expression", text=run["label"], icon="PLAY").name = run["name"]
        row = layout.row(align=True)
        row.operator("dirge.clear_expression", text="Remove Key", icon="KEY_DEHLT").everything = False
        row.operator("dirge.clear_expression", text="Remove All", icon="TRASH").everything = True


class DIRGE_PT_levels(_Child, bpy.types.Panel):
    bl_label = "Levels"
    mode = "LEVEL"

    def draw(self, context):
        layout, state = self.layout, context.window_manager.dirge
        layout.template_list("DIRGE_UL_zones", "", state, "zones", state, "zone", rows=10)
        chosen = _chosen(state.zones, state.zone)
        if chosen is None:
            return
        layout.label(text="Parts")
        grid = layout.grid_flow(row_major=True, columns=6, even_columns=True, align=True)
        for part in state.parts:
            grid.prop(part, "use", text="%02X" % part.number, toggle=True)
        row = layout.row(align=True)
        for text, value in (("All", True), ("None", False)):
            operator = row.operator("dirge.tick", text=text)
            operator.target, operator.value = "parts", value
        column = layout.column()
        column.use_property_split = True
        column.use_property_decorate = False
        for name in ("scale", "level_shading", "level_animations", "level_environments",
                     "level_occluders", "level_collision", "level_eib", "level_lights",
                     "level_stage", "level_stage_models"):
            column.prop(state, name)
        parts = [p.number for p in state.parts if p.use]
        column = layout.column(align=True)
        column.enabled = bool(parts)
        operator = column.operator("dirge.import_level", text="Import %d Parts" % len(parts), icon="IMPORT")
        operator.zone, operator.parts = chosen.number, ",".join(map(str, parts))
        operator.scale, operator.shading = state.scale, state.level_shading
        operator.animations = state.level_animations
        operator.environments = state.level_environments
        operator.occluders = state.level_occluders
        operator.collision = state.level_collision
        operator.eib = state.level_eib
        operator.lights = state.level_lights
        operator.stage = state.level_stage
        operator.stage_models = state.level_stage_models
        layout.operator("dirge.game_colours", icon="COLOR")


_classes = (DIRGE_UL_characters, DIRGE_UL_clips, DIRGE_UL_zones,
            DIRGE_PT_main, DIRGE_PT_expressions, DIRGE_PT_models, DIRGE_PT_clips, DIRGE_PT_model_options,
            DIRGE_PT_levels)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
