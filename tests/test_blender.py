# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests that run inside Blender against your own disc image.

    blender -b --factory-startup --python-exit-code 1 -P tests/test_blender.py -- <game.iso>
"""
import os
import sys
import unittest

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
ISO = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.environ.get("DIRGE_ISO", "")

import dirge_cerberus                                      # noqa: E402
from dirge_cerberus import session                         # noqa: E402
from dirge_cerberus.build import character, common         # noqa: E402
from dirge_cerberus.core import skeleton, smd              # noqa: E402


def setUpModule():
    dirge_cerberus.register()


def tearDownModule():
    dirge_cerberus.unregister()


class Case(unittest.TestCase):
    def setUp(self):
        for block in (bpy.data.objects, bpy.data.meshes, bpy.data.armatures, bpy.data.materials,
                      bpy.data.images, bpy.data.actions, bpy.data.collections):
            for item in list(block):
                block.remove(item)
        session.open_disc(ISO)


class Characters(Case):
    def pose_error(self, armature, key, clip, frame):
        """Largest distance, in game units, between Blender's bones and the game's own maths."""
        bones = skeleton.load(session.current().model(session.current().character(key)))
        bpy.context.scene.frame_set(1 + frame)
        world = bones.compose(*clip.pose(frame, bones))
        scale = armature[character.SCALE]
        worst = 0.0
        for i in range(bones.count):
            got = np.array(armature.pose.bones[character.bone_name(i)].matrix)
            axis = character._BONE_AXES[armature[character.AXIS][i]]
            worst = max(worst, np.abs(got[:3, 3] - common.points(world[i][:3, 3], scale)).max() / scale,
                        np.abs(got[:3, :3] - common.AXES @ world[i][:3, :3] @ axis).max())
        return worst

    def test_model(self):
        self.assertEqual(bpy.ops.dirge.import_character(source=ISO, key="p000"), {"FINISHED"})
        armature = bpy.context.active_object
        self.assertEqual(armature.type, "ARMATURE")
        self.assertEqual(len(armature.data.bones), 93)
        mesh = armature.children[0]
        self.assertFalse(mesh.data.validate())
        self.assertTrue(mesh.data.has_custom_normals)
        for v in mesh.data.vertices:
            self.assertAlmostEqual(sum(g.weight for g in v.groups), 1.0, delta=0.02)
        images = [n.image for m in mesh.data.materials for n in m.node_tree.nodes if n.type == "TEX_IMAGE"]
        self.assertTrue(images and all(i is not None and i.packed_file for i in images))
        height = max(v.co.z for v in mesh.data.vertices) - min(v.co.z for v in mesh.data.vertices)
        self.assertTrue(1.6 < height < 2.2, height)

    def test_poses(self):
        catalog = session.current()
        for key, names in (("p000", "h_wk,h_rn"), ("e027", ""), ("e001", ""), ("n004", "")):
            with self.subTest(key=key):
                owner = catalog.character(key)
                names = names or catalog.clips(owner)[0].name
                self.assertEqual(bpy.ops.dirge.import_character(key=key, names=names), {"FINISHED"})
                armature = bpy.context.active_object
                for ref in catalog.clips(owner):
                    if ref.name not in names.split(","):
                        continue
                    clip = catalog.load_clip(ref)
                    action = bpy.data.actions["%s_%s" % (key, ref.name)]
                    common.assign_action(armature, action, action.slots[0])
                    for frame in {0, clip.frames // 3, clip.frames // 2, clip.frames - 1}:
                        self.assertLess(self.pose_error(armature, key, clip, frame), 2e-3)
                    break

    def test_skinning(self):
        """Blender's armature modifier must move the points like the game's weighted sum."""
        catalog = session.current()
        owner = catalog.character("p000")
        bpy.ops.dirge.import_character(key="p000", names="h_rn", merge_seams=False)
        armature = bpy.context.active_object
        ref = next(c for c in catalog.clips(owner) if c.name == "h_rn")
        clip, frame = catalog.load_clip(ref), 7
        bones = skeleton.load(catalog.model(owner))
        world = bones.compose(*clip.pose(frame, bones)) @ np.linalg.inv(bones.world)
        expected = []
        for part in smd.load(catalog.model(owner), bones, 0):
            v, b, w = part.influences
            points = np.c_[part.positions, np.ones(len(part.positions))]
            moved = np.einsum("nij,nj->ni", world[b], points[v])[:, :3] * w[:, None]
            total = np.zeros((len(points), 3))
            np.add.at(total, v, moved)
            expected.append(total)
        expected = common.points(np.concatenate(expected), 0.1)
        bpy.context.scene.frame_set(1 + frame)
        mesh = armature.children[0].evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        got = np.empty(3 * len(mesh.vertices))
        mesh.vertices.foreach_get("co", got)
        self.assertLess(np.abs(got.reshape(-1, 3)[:len(expected)] - expected).max(), 5e-3)

    def test_cloth_sides(self):
        """The two sides of a coat may not lie in the same place, or they would mix on screen."""
        for merge in (True, False):
            with self.subTest(merge_seams=merge):
                bpy.ops.dirge.import_character(key="n014", merge_seams=merge)
                mesh = bpy.context.active_object.children[0].data
                self.assertTrue(all(m.use_backface_culling for m in mesh.materials))
                place = [tuple(round(c, 5) for c in v.co) for v in mesh.vertices]
                turns = set()
                for p in mesh.polygons:
                    a, b, c = (place[v] for v in p.vertices)
                    turns.add(min((a, b, c), (b, c, a), (c, a, b)))
                self.assertGreater(len(turns), 5000)
                self.assertFalse([t for t in turns if (t[0], t[2], t[1]) in turns])

    def test_add_animations(self):
        catalog = session.current()
        scene_clip = catalog.event_clips(catalog.character("p005"))[0]
        self.assertIn("vn", scene_clip.name)
        bpy.ops.dirge.import_character(key="p005")
        self.assertEqual(bpy.ops.dirge.import_animation(clip_source="SCENES", names=scene_clip.name), {"FINISHED"})
        self.assertIsNotNone(bpy.context.active_object.animation_data.action)
        with self.assertRaises(RuntimeError):              # 93 bones do not fit 146
            bpy.ops.dirge.import_animation(key="p000", clips="ALL")

    def test_markers_and_parts(self):
        bpy.ops.dirge.import_character(key="e027", markers=True, join_parts=False)
        kinds = [o.type for o in bpy.context.active_object.children]
        self.assertIn("EMPTY", kinds)
        self.assertGreater(kinds.count("MESH"), 1)


class Levels(Case):
    def test_level(self):
        self.assertEqual(bpy.ops.dirge.import_level(zone=128, parts="0,3"), {"FINISHED"})
        meshes = [o for o in bpy.data.objects if o.type == "MESH"]
        self.assertGreater(len(meshes), 40)
        for o in meshes:
            self.assertFalse(o.data.validate(), o.name)
        for m in bpy.data.materials:
            for n in m.node_tree.nodes:
                if n.type == "TEX_IMAGE":
                    self.assertIsNotNone(n.image)

    def test_bad_requests(self):
        for call in (lambda: bpy.ops.dirge.import_level(zone=5), lambda: bpy.ops.dirge.import_character(key="p999"),
                     lambda: bpy.ops.dirge.import_level(zone=128, parts="99"),
                     lambda: bpy.ops.dirge.import_character(source=ISO + ".missing", key="p000")):
            with self.assertRaises(RuntimeError):
                call()


class Sidebar(Case):
    def test_lists(self):
        self.assertEqual(bpy.ops.dirge.open_disc(filepath=ISO), {"FINISHED"})
        state = bpy.context.window_manager.dirge
        self.assertEqual(len(state.characters), 316)
        self.assertEqual(len(state.zones), 78)
        state.character = next(i for i, c in enumerate(state.characters) if c.key == "p000")
        self.assertGreater(len(state.clips), 100)
        for source in ("SCENES", "OTHERS", "OWN"):
            state.clip_source = source
            self.assertGreater(len(state.clips), 0, source)
        state.clips[0].use = state.clips[3].use = True
        self.assertEqual(bpy.ops.dirge.import_character(key="p000", clips="SELECTED"), {"FINISHED"})
        self.assertEqual(len(bpy.data.actions), 2)
        state.zone = 5
        self.assertGreater(len(state.parts), 0)
        bpy.ops.dirge.tick(target="parts", value=False)
        self.assertFalse(any(p.use for p in state.parts))


if __name__ == "__main__":
    if not os.path.exists(ISO):
        sys.exit("Give the path of the disc image after --")
    result = unittest.main(argv=["test_blender"], exit=False, verbosity=2).result
    sys.exit(not result.wasSuccessful())
