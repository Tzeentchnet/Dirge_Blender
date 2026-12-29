# SPDX-License-Identifier: GPL-3.0-or-later
"""Operators. The import operators take plain arguments, so scripts can call them:

    bpy.ops.dirge.import_character(source="game.iso", key="p000", clips="ALL")
    bpy.ops.dirge.import_animation(key="p000", names="h_wk,h_rn")
    bpy.ops.dirge.import_level(zone=128, parts="0,3")
"""
import struct
import time
import traceback

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from . import session
from .build import character as build_character
from .build import collision as build_collision
from .build import common, expression, face_rig
from .build import level as build_level
from .build import stage as build_stage
from .catalog import rig
from .core import smd
from .core.archive import ArchiveError
from .core.collision import CollisionError
from .core.level import LevelError
from .core.motion import MotionError
from .core.skeleton import SkeletonError
from .core.smd import MeshError
from .core.stage import StageError
from .core.tad import TadError
from .properties import SHADING

_ERRORS = (ArchiveError, SkeletonError, MeshError, MotionError, LevelError, CollisionError,
           StageError, TadError, KeyError, ValueError, struct.error, OSError)


def _text(error):
    return str(error.args[0]) if isinstance(error, KeyError) and error.args else str(error)


# -- lists of the sidebar -----------------------------------------------------

def _selected(items, index):
    return items[index] if 0 <= index < len(items) else None


def list_disc(state, catalog):
    state.characters.clear()
    for c in catalog.characters:
        item = state.characters.add()
        item.name, item.key, item.letter = c.title, c.key, c.letter
    state.zones.clear()
    for z in catalog.zones:
        item = state.zones.add()
        item.name, item.number, item.parts = "%d  %s" % (z.number, z.name), z.number, len(z.chunks)
    state.character = state.zone = 0


def clip_refs(catalog, character, source):
    """Clips that fit a character: its own, those of cut scenes, or of models with its skeleton."""
    if source == "SCENES":
        return catalog.event_clips(character)
    if source == "OTHERS":
        return catalog.related_clips(character)
    return catalog.clips(character)


def list_clips(state):
    state.clips.clear()
    catalog = session.current()
    chosen = _selected(state.characters, state.character)
    if catalog is None or chosen is None:
        return
    try:
        refs = clip_refs(catalog, catalog.character(chosen.key), state.clip_source)
    except _ERRORS as e:
        print("Dirge: cannot list the animations of %s: %s" % (chosen.key, _text(e)))
        return
    for r in refs:
        item = state.clips.add()
        item.name, item.source, item.frames = r.name, r.source, r.frames
        item.code, item.index = "%08x" % r.code, r.index
    state.clip = 0


def list_parts(state):
    state.parts.clear()
    catalog = session.current()
    chosen = _selected(state.zones, state.zone)
    if catalog is None or chosen is None:
        return
    for number in catalog.zone(chosen.number).chunks:
        item = state.parts.add()
        item.number, item.name = number, "Part %02X" % number


# -- disc ---------------------------------------------------------------------

class DIRGE_OT_open_disc(bpy.types.Operator, ImportHelper):
    """Choose the disc image of Dirge of Cerberus: Final Fantasy VII and list what it holds"""
    bl_idname = "dirge.open_disc"
    bl_label = "Open Dirge of Cerberus Disc"

    filter_glob: StringProperty(default="*.iso;*.bin;*.img;*.dat", options={"HIDDEN"})
    again: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        source = session.default_source()
        if self.again and source:
            self.filepath = source
            return self.execute(context)
        self.filepath = source or self.filepath
        return ImportHelper.invoke(self, context, event)

    def execute(self, context):
        try:
            catalog = session.open_disc(self.filepath)
        except _ERRORS as e:
            self.report({"ERROR"}, _text(e))
            return {"CANCELLED"}
        prefs = session.preferences()
        if prefs:
            prefs.source = self.filepath
        list_disc(context.window_manager.dirge, catalog)
        self.report({"INFO"}, "%s: %d models, %d levels. See the Dirge tab in the 3D viewport's sidebar (N)" % (
            catalog.archive.serial or "Disc", len(catalog.characters), len(catalog.zones)))
        for area in context.screen.areas if context.screen else ():
            if area.type == "VIEW_3D":
                area.spaces.active.show_region_ui = True
                area.tag_redraw()
        return {"FINISHED"}


class _Import:
    """What the import operators share."""
    bl_options = {"REGISTER", "UNDO"}

    source: StringProperty(name="Disc Image", options={"SKIP_SAVE"},
                           description="ISO of the game. Empty: the one that is open, or set in the preferences")

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode first")
            return False
        return True

    def execute(self, context):
        try:
            if self.source or session.current() is None:
                catalog = session.open_disc(self.source or session.default_source())
            else:
                catalog = session.current()
            start = time.perf_counter()
            text = self.run(context, catalog)
        except _ERRORS as e:
            if isinstance(e, (struct.error, OSError)):     # not a mistake of the user
                traceback.print_exc()
            self.report({"ERROR"}, _text(e) or type(e).__name__)
            return {"CANCELLED"}
        self.report({"INFO"}, "%s in %.1f s" % (text, time.perf_counter() - start))
        return {"FINISHED"}


# -- characters ---------------------------------------------------------------

CLIPS = [("NONE", "None", "Only the model"), ("SELECTED", "Selected", "The animations ticked in the sidebar"),
         ("ALL", "All", "Every animation of the list")]


def _import_clips(operator, context, catalog, armature, character, refs):
    """Make actions of clips, with the settings of an operator that has the _Clips options."""
    model_buf = catalog.model(character)
    skeleton = rig(model_buf)[0]
    parts, meshes = [], [o for o in armature.children if o.type == "MESH"]
    if operator.bake_cloth and refs:
        parts = smd.load(model_buf, skeleton, armature.get(build_character.DETAIL, 0))
        if not any(p.cloth_groups for p in parts):
            parts = []
        elif build_character.CLOTH not in armature:
            operator.report({"WARNING"}, "%s was imported without cloth data, so its cloth is not baked" % armature.name)
            parts = []
    refs = [r for r in refs if r.bones == skeleton.count]
    first = None
    window = context.window_manager
    window.progress_begin(0, max(len(refs), 1))
    try:
        for i, ref in enumerate(refs):
            clip = catalog.load_clip(ref)
            made = build_character.build_action(
                armature, skeleton, clip, "%s_%s" % (armature.get(build_character.CHARACTER, character.key), ref.name),
                root_motion=operator.root_motion)
            made[0]["dirge_source"] = "%08x/%d %s" % (ref.code, ref.index, ref.source)
            if parts:
                build_character.bake_cloth_action(armature, meshes, parts, skeleton, clip, *made)
            first = first or (made, clip)
            window.progress_update(i)
    finally:
        window.progress_end()
    if first:
        (action, slot), clip = first
        common.assign_action(armature, action, slot)
        if operator.set_fps:
            scene = context.scene
            scene.render.fps, scene.render.fps_base = common.FRAME_RATE, 1.0
            scene.frame_start, scene.frame_end = 1, max(clip.frames, 2)
            scene.frame_set(1)
    return len(refs)


def _wanted(state, catalog, character, which, names, source):
    """Clip references for the clips / names arguments of the operators."""
    refs = clip_refs(catalog, character, source) if which == "ALL" or names else []
    if names:
        wanted = [n.strip() for n in names.split(",") if n.strip()]
        found = [r for r in refs if r.name in wanted]
        missing = sorted(set(wanted) - {r.name for r in found})
        if missing:
            raise ValueError("%s has no animation %s" % (character.key, ", ".join(missing)))
        return found
    if which == "SELECTED":
        ticked = {(int(c.code, 16), c.index) for c in state.clips if c.use}
        shown = clip_refs(catalog, character, state.clip_source)
        return [r for r in shown if (r.code, r.index) in ticked]
    return refs


class _Clips:
    clips: EnumProperty(name="Animations", items=CLIPS, default="NONE", options={"SKIP_SAVE"})
    names: StringProperty(name="Animation Names", options={"SKIP_SAVE"},
                          description="Import the animations with these names, separated by commas")
    clip_source: EnumProperty(name="Animation Source", options={"SKIP_SAVE"}, items=[
        ("OWN", "Own", "Stored with the model"), ("SCENES", "Cutscenes", "From the cutscenes"),
        ("OTHERS", "Same Skeleton", "From other models")])
    root_motion: BoolProperty(name="Root Motion", default=True,
                              description="Keep the movement over the ground")
    set_fps: BoolProperty(name="Scene to 30 fps", default=True,
                          description="Match the frame rate and range of the scene to the animation")
    bake_cloth: BoolProperty(name="Bake Cloth Simulation", default=False,
                             description="Add the game's cloth movement at the start of the animations as shape keys")


class DIRGE_OT_import_character(_Import, _Clips, bpy.types.Operator):
    """Import a character, weapon or prop with its armature and materials"""
    bl_idname = "dirge.import_character"
    bl_label = "Import Dirge of Cerberus Model"

    key: StringProperty(name="Model", description="Letter and number of the model, such as p000")
    detail: IntProperty(name="Detail Level", min=0, max=7)
    scale: FloatProperty(name="Scale", default=0.1, min=0.0001, max=100.0)
    shading: EnumProperty(name="Shading", items=SHADING, default="LIT")
    join_parts: BoolProperty(name="Join Parts", default=True)
    merge_seams: BoolProperty(name="Merge Seams", default=True)
    reflections: BoolProperty(name="Reflections", default=True)
    markers: BoolProperty(name="Attachment Points", default=False)
    tex_anims: BoolProperty(name="Texture Animations", default=True)
    cloth_data: BoolProperty(name="Cloth Data", default=True)

    def run(self, context, catalog):
        character = catalog.character(self.key)
        refs = _wanted(context.window_manager.dirge, catalog, character, self.clips, self.names, self.clip_source)
        armature, meshes = build_character.build(context, catalog, character, {
            "scale": self.scale, "variant": self.detail, "shading": self.shading,
            "join_parts": self.join_parts, "merge_seams": self.merge_seams,
            "reflections": self.reflections, "markers": self.markers,
            "tex_anims": self.tex_anims, "cloth_data": self.cloth_data or self.bake_cloth})
        count = _import_clips(self, context, catalog, armature, character, refs)
        if not meshes:
            self.report({"WARNING"}, "%s has bones but no geometry" % character.key)
        return "Imported %s%s" % (character.title, " with %d animations" % count if count else "")


class DIRGE_OT_import_animation(_Import, _Clips, bpy.types.Operator):
    """Import animations as actions for the active armature"""
    bl_idname = "dirge.import_animation"
    bl_label = "Import Dirge of Cerberus Animations"

    key: StringProperty(name="Model", description="Model that the animations are listed for. "
                                                  "Empty: the one the armature was imported from")

    @classmethod
    def poll(cls, context):
        if not super().poll(context):
            return False
        if _armature(context) is None:
            cls.poll_message_set("Select a model that was imported with this add-on")
            return False
        return True

    def run(self, context, catalog):
        armature = _armature(context)
        own = catalog.character(armature[build_character.CHARACTER])
        character = catalog.character(self.key) if self.key else own
        if catalog.bones(character) != len(armature.data.bones):
            raise ValueError("The animations of %s do not fit %s: %d bones against %d" % (
                character.key, armature.name, catalog.bones(character), len(armature.data.bones)))
        which = "ALL" if self.clips == "NONE" and not self.names else self.clips
        refs = _wanted(context.window_manager.dirge, catalog, character, which, self.names, self.clip_source)
        if not refs:
            raise ValueError("No animation is ticked in the list")
        # Keys are stored relative to the rest pose, so it must be that of the armature itself.
        count = _import_clips(self, context, catalog, armature, own, refs)
        return "Imported %d animations for %s" % (count, armature.name)


def _armature(context):
    ob = context.active_object
    if ob is not None and ob.type != "ARMATURE":
        ob = ob.parent
    if ob is not None and ob.type == "ARMATURE" and build_character.CHARACTER in ob:
        return ob
    return None


# -- expressions ---------------------------------------------------------------

def expressive(context):
    """Armature of the active model when it has facial expressions, or None."""
    armature = _armature(context)
    return armature if armature is not None and expressions(armature) else None


def expressions(armature):
    """The module that handles the expressions of a model: pictures of eyes or bones. None without any."""
    if expression.EXPRESSION in armature.data:
        return expression
    return face_rig if face_rig.FACE in armature.data else None


class _Expression:
    bl_options = {"REGISTER", "UNDO"}

    frame: IntProperty(name="Frame", options={"SKIP_SAVE"}, description="Scripts may leave it out for the current frame")

    @classmethod
    def poll(cls, context):
        if expressive(context) is None:
            cls.poll_message_set("Select a model that was imported with facial expressions")
            return False
        return True

    def execute(self, context):
        if not self.properties.is_property_set("frame"):
            self.frame = context.scene.frame_current
        armature = expressive(context)
        try:
            text = self.run(context, armature)
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, text)
        return {"FINISHED"}


class DIRGE_OT_key_expression(_Expression, bpy.types.Operator):
    """Show this expression and key it. It holds until the next key"""
    bl_idname = "dirge.key_expression"
    bl_label = "Key Expression"

    name: StringProperty(name="Expression", description="Name or label of the expression, such as Angry")
    insert: BoolProperty(name="Insert Key", default=True, options={"SKIP_SAVE"}, description="Off: only show the expression")
    blend: IntProperty(name="Blend", default=6, min=0, soft_max=30, options={"SKIP_SAVE"},
                       description="Frames in which a face with bones changes; it is done at the key. Pictures change at once")

    def run(self, context, armature):
        helper = expressions(armature)
        _name, label, _description, chosen = expression.find(helper.choices(armature), self.name)
        if not self.insert:
            helper.show(armature, chosen)
            return "%s shows, without a key" % label
        helper.choose(armature, chosen, self.frame, self.blend)
        helper.refresh(armature, context.scene.frame_current)
        return "Keyed %s at frame %d" % (label, self.frame)


class DIRGE_OT_play_expression(_Expression, bpy.types.Operator):
    """Key this whole animation from the current frame on, at the speed of the game.
The expression from before returns at its end"""
    bl_idname = "dirge.play_expression"
    bl_label = "Key Expression Animation"

    name: StringProperty(name="Animation", description="Name or label of the animation, such as Blink")
    repeat: IntProperty(name="Repeat", default=1, min=1, soft_max=20, options={"SKIP_SAVE"})

    def run(self, context, armature):
        helper, render = expressions(armature), context.scene.render
        run = expression.find(helper.runs(armature), self.name)
        end = helper.play(armature, run, self.frame, render.fps / render.fps_base, self.repeat)
        helper.refresh(armature, context.scene.frame_current)
        return "Keyed %s from frame %d to %d" % (run["label"], self.frame, end)


class DIRGE_OT_clear_expression(_Expression, bpy.types.Operator):
    """Remove the expression key at the current frame"""
    bl_idname = "dirge.clear_expression"
    bl_label = "Remove Expression Key"

    everything: BoolProperty(name="All Keys", options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        return "Remove all expression keys of the model" if properties.everything else cls.__doc__

    def run(self, context, armature):
        helper = expressions(armature)
        if not helper.clear(armature, None if self.everything else self.frame):
            raise ValueError("No expression is keyed" + ("" if self.everything else " at frame %d" % self.frame))
        helper.refresh(armature, context.scene.frame_current)
        return "Removed all expression keys" if self.everything else "Removed the key at frame %d" % self.frame


# -- levels -------------------------------------------------------------------

class DIRGE_OT_import_level(_Import, bpy.types.Operator):
    """Import a level with its materials and moving pieces"""
    bl_idname = "dirge.import_level"
    bl_label = "Import Dirge of Cerberus Level"

    zone: IntProperty(name="Zone", description="Number of the zone, such as 128 for Kalm")
    parts: StringProperty(name="Parts", options={"SKIP_SAVE"},
                          description="Numbers of the parts to import, separated by commas. Empty: all")
    scale: FloatProperty(name="Scale", default=0.1, min=0.0001, max=100.0)
    shading: EnumProperty(name="Shading", items=SHADING, default="UNLIT")
    animations: BoolProperty(name="Animations", default=True)
    environments: BoolProperty(name="Environment Light & Fog", default=True)
    occluders: BoolProperty(name="Occluder Quads", default=False)
    collision: BoolProperty(name="Collision & Walk Mesh", default=False)
    eib: BoolProperty(name="Area Streaming Boxes", default=False)
    lights: BoolProperty(name="Light Grid", default=False)
    stage: BoolProperty(name="Stage Placements", default=False)
    stage_models: BoolProperty(name="Spawn Stage Models", default=False)

    def run(self, context, catalog):
        zone = catalog.zone(self.zone)
        parts = [int(p, 0) for p in self.parts.split(",") if p.strip()] or None
        unknown = [p for p in parts or [] if p not in zone.chunks]
        if unknown:
            raise ValueError("Zone %d has no part %s" % (zone.number, ", ".join(map(str, unknown))))
        window = context.window_manager
        window.progress_begin(0, 1)
        try:
            builder, objects = build_level.build(context, catalog, zone, parts, {
                "scale": self.scale, "shading": self.shading, "animations": self.animations,
                "environments": self.environments, "occluders": self.occluders},
                window.progress_update)
            if self.collision or self.eib or self.lights:
                numbers = [n for n in (parts if parts is not None else zone.chunks) if n in zone.chunks]
                for number in numbers:
                    if catalog.has_collision(zone.number, number):
                        cid, eib_boxes = catalog.collision(zone.number, number)
                        objects += build_collision.build_chunk(
                            builder.collection, "%s_c%02x" % (builder.label, number),
                            cid, eib_boxes, scale=self.scale,
                            import_cid=self.collision, import_eib=self.eib,
                            import_lights=self.lights)
            if self.stage and catalog.has_stage(zone.number):
                objects += build_stage.build(
                    context, catalog, zone, scale=self.scale,
                    spawn_models=self.stage_models, parent_collection=builder.collection)
        finally:
            window.progress_end()
        if builder.missing:
            self.report({"WARNING"}, "Textures missing on the disc: %s" % ", ".join(
                "%02x" % n for n in sorted(builder.missing)))
        for area in context.screen.areas if context.screen else ():
            if area.type == "VIEW_3D":                     # levels are large: look far enough
                area.spaces.active.clip_end = max(area.spaces.active.clip_end, 50000 * self.scale)
        return "Imported %s: %d objects" % (zone.name, len(objects))


class DIRGE_OT_import_collision(_Import, bpy.types.Operator):
    """Import CID collision/walk meshes and EIB area streaming boxes for a zone"""
    bl_idname = "dirge.import_collision"
    bl_label = "Import Dirge of Cerberus Collision"

    zone: IntProperty(name="Zone", description="Number of the zone, such as 128 for Kalm")
    parts: StringProperty(name="Parts", options={"SKIP_SAVE"},
                          description="Numbers of the parts to import, separated by commas. Empty: all")
    scale: FloatProperty(name="Scale", default=0.1, min=0.0001, max=100.0)
    collision: BoolProperty(name="Collision & Walk Mesh", default=True)
    eib: BoolProperty(name="Area Streaming Boxes", default=True)
    lights: BoolProperty(name="Light Grid", default=False)

    def run(self, context, catalog):
        zone = catalog.zone(self.zone)
        parts = [int(p, 0) for p in self.parts.split(",") if p.strip()] or None
        objects = build_collision.build(context, catalog, zone, parts, scale=self.scale,
                                        import_cid=self.collision, import_eib=self.eib,
                                        import_lights=self.lights)
        return "Imported %s collision: %d objects" % (zone.name, len(objects))


class DIRGE_OT_import_stage(_Import, bpy.types.Operator):
    """Import stage placements, triggers, ladders, gimmicks and sound volumes for a zone"""
    bl_idname = "dirge.import_stage"
    bl_label = "Import Dirge of Cerberus Stage"

    zone: IntProperty(name="Zone", description="Number of the zone, such as 128 for Kalm")
    scale: FloatProperty(name="Scale", default=0.1, min=0.0001, max=100.0)
    spawn_models: BoolProperty(name="Spawn Stage Models", default=False)

    def run(self, context, catalog):
        zone = catalog.zone(self.zone)
        if not catalog.has_stage(zone.number):
            raise ValueError("Zone %d has no stage file" % zone.number)
        objects = build_stage.build(context, catalog, zone, scale=self.scale,
                                    spawn_models=self.spawn_models)
        return "Imported %s stage: %d objects" % (zone.name, len(objects))


# -- helpers ------------------------------------------------------------------

class DIRGE_OT_tick(bpy.types.Operator):
    """Tick or untick every entry of the list"""
    bl_idname = "dirge.tick"
    bl_label = "Tick All"
    bl_options = {"INTERNAL"}

    target: EnumProperty(items=[("clips", "Animations", ""), ("parts", "Parts", "")])
    value: BoolProperty()

    @classmethod
    def description(cls, _context, properties):
        return "Tick every entry of the list" if properties.value else "Untick every entry of the list"

    def execute(self, context):
        for item in getattr(context.window_manager.dirge, self.target):
            item.use = self.value
        return {"FINISHED"}


class DIRGE_OT_game_colours(bpy.types.Operator):
    """Show colours without Blender's film look: sets the view transform of the scene to Standard"""
    bl_idname = "dirge.game_colours"
    bl_label = "Use Game Colours"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        context.scene.view_settings.view_transform = "Standard"
        return {"FINISHED"}


_classes = (DIRGE_OT_open_disc, DIRGE_OT_import_character, DIRGE_OT_import_animation,
            DIRGE_OT_key_expression, DIRGE_OT_play_expression, DIRGE_OT_clear_expression,
            DIRGE_OT_import_level, DIRGE_OT_import_collision, DIRGE_OT_import_stage,
            DIRGE_OT_tick, DIRGE_OT_game_colours)


def _menu(self, _context):
    self.layout.operator(DIRGE_OT_open_disc.bl_idname, text="Dirge of Cerberus disc (.iso)")


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.TOPBAR_MT_file_import.append(_menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu)
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
