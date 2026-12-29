# SPDX-License-Identifier: GPL-3.0-or-later
"""Preferences and the state of the sidebar."""
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)

from . import names, session


class DirgePreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    source: StringProperty(
        name="Disc image", subtype="FILE_PATH",
        description="ISO of the game, or a folder that holds FILELIST.BIN and KEL.DAT")

    def draw(self, context):
        self.layout.prop(self, "source")
        self.layout.label(text="Open the disc in the 3D viewport: Sidebar (N) > Dirge")


class DirgeCharacterItem(bpy.types.PropertyGroup):
    key: StringProperty()
    letter: StringProperty()


class DirgeZoneItem(bpy.types.PropertyGroup):
    number: IntProperty()
    parts: IntProperty()


class DirgeClipItem(bpy.types.PropertyGroup):
    use: BoolProperty(name="Import", description="Import this animation")
    code: StringProperty()
    index: IntProperty()
    frames: IntProperty()
    source: StringProperty()


class DirgePartItem(bpy.types.PropertyGroup):
    use: BoolProperty(name="Import", description="Import this part of the level", default=True)
    number: IntProperty()


_items = []


def _categories(_self, _context):
    # Blender needs the strings of dynamic enums to stay alive, hence the module-level list.
    catalog = session.current()
    letters = {c.letter for c in catalog.characters} if catalog else set(names.CATEGORIES)
    _items[:] = [("ALL", "All", "Every model")] + [
        (k, title, text) for k, (title, text) in names.CATEGORIES.items() if k in letters]
    return _items


def refresh_clips(self, _context):
    from .operators import list_clips
    list_clips(self)


def refresh_parts(self, _context):
    from .operators import list_parts
    list_parts(self)


SHADING = [("LIT", "Lit", "Principled shader that reacts to the lights of the scene"),
           ("UNLIT", "Unlit", "Show texture and vertex colours as they are, like the game does")]


class DirgeState(bpy.types.PropertyGroup):
    """Lives in the window manager: it is about the disc, not about the blend file."""
    mode: EnumProperty(name="Show", items=[("CHARACTER", "Models", "Characters, weapons and props"),
                                           ("LEVEL", "Levels", "Zones of the game")])

    category: EnumProperty(name="Category", items=_categories)
    characters: CollectionProperty(type=DirgeCharacterItem)
    character: IntProperty(update=refresh_clips)
    detail: IntProperty(name="Detail Level", min=0, max=7, default=0,
                        description="0 is the finest; models have up to a few coarser versions")
    character_shading: EnumProperty(name="Shading", items=SHADING, default="LIT")
    join_parts: BoolProperty(name="Join Parts", default=True,
                             description="Make one mesh instead of one for every part in the file")
    merge_seams: BoolProperty(name="Merge Seams", default=True,
                              description="Weld points that coincide and are weighted alike")
    reflections: BoolProperty(name="Reflections", default=True,
                              description="Add the reflection maps to shiny materials")
    markers: BoolProperty(name="Attachment Points", default=False,
                          description="Add empties where the game attaches weapons and effects")
    tex_anims: BoolProperty(name="Texture Animations", default=True,
                            description="Import blinks and the other expressions of the face, as pictures or as sliders")
    expression_keys: BoolProperty(name="Insert Keys", default=True,
                                  description="Key an expression at the current frame when it is chosen. "
                                              "Off: only show it")
    expression_blend: IntProperty(name="Blend", default=6, min=0, soft_max=30,
                                  description="Frames in which the face changes. It is done at the key")
    cloth_data: BoolProperty(name="Cloth Data", default=True,
                             description="Create pin vertex group and store PS2 cloth parameters")
    bake_cloth: BoolProperty(name="Bake Cloth Simulation", default=False,
                             description="Bake exact PS2 cloth settle windows as shape keys when importing clips")

    clip_source: EnumProperty(name="Animations", update=refresh_clips, items=[
        ("OWN", "Own", "Animations stored with this model"),
        ("SCENES", "Cutscenes", "Cutscene animations for a skeleton with as many bones. "
                                "The first use reads all scenes and takes a few seconds"),
        ("OTHERS", "Same Skeleton", "Animations of other models that have the same skeleton")])
    clips: CollectionProperty(type=DirgeClipItem)
    clip: IntProperty()
    root_motion: BoolProperty(name="Root Motion", default=True,
                              description="Keep the movement over the ground. Off: animate in place")

    zones: CollectionProperty(type=DirgeZoneItem)
    zone: IntProperty(update=refresh_parts)
    parts: CollectionProperty(type=DirgePartItem)
    level_shading: EnumProperty(name="Shading", items=SHADING, default="UNLIT")
    level_animations: BoolProperty(name="Animations", default=True,
                                   description="Import moving pieces and scrolling textures. Pieces that a "
                                               "script starts get a muted NLA track")
    level_environments: BoolProperty(name="Environment Light & Fog", default=True,
                                     description="Import BMD slot-0 directional sun light and fog/clip metadata")
    level_occluders: BoolProperty(name="Occluder Quads", default=False,
                                  description="Import BMD occluder quads as a hidden wireframe mesh")
    level_collision: BoolProperty(name="Collision & Walk Mesh", default=False,
                                  description="Import CID walk mesh, raycast geometry, and primitives")
    level_eib: BoolProperty(name="Area Streaming Boxes", default=False,
                            description="Import EIB streaming trigger volumes as wireframe boxes")
    level_lights: BoolProperty(name="Light Grid", default=False,
                               description="Import CID +0x98 point and spot light grid records")
    level_stage: BoolProperty(name="Stage Placements", default=False,
                              description="Import actor placements, triggers, ladders, gimmicks, and sound volumes")
    level_stage_models: BoolProperty(name="Spawn Stage Models", default=False,
                                     description="Instance character and gimmick models at stage placements")

    scale: FloatProperty(name="Scale", default=0.1, min=0.0001, max=100.0, precision=4,
                         description="Metres for one game unit. A soldier is about 19 units tall")
    set_fps: BoolProperty(name="Scene to 30 fps", default=True,
                          description="Set the frame rate of the scene to the game's 30 frames per second, "
                                      "and its range to the imported animation")


_classes = (DirgePreferences, DirgeCharacterItem, DirgeZoneItem, DirgeClipItem, DirgePartItem, DirgeState)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.dirge = PointerProperty(type=DirgeState)


def unregister():
    del bpy.types.WindowManager.dirge
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
    session.close()
