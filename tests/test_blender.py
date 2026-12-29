# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests that run inside Blender against your own disc image.

    blender -b --factory-startup --python-exit-code 1 -P tests/test_blender.py -- <game.iso>
"""
import os
import sys
import tempfile
import unittest

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
ISO = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.environ.get("DIRGE_ISO", "")

import dirge_cerberus                                      # noqa: E402
from dirge_cerberus import faces, session                  # noqa: E402
from dirge_cerberus.build import character, common, expression, face_rig, materials     # noqa: E402
from dirge_cerberus.core import cloth, skeleton, smd, tad, texture     # noqa: E402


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
        # The pin mask for Blender's own cloth is a group too, but no bone: it moves nothing.
        pins = mesh.vertex_groups["dirge_cloth_pin"].index
        self.assertNotIn("dirge_cloth_pin", armature.data.bones)
        self.assertTrue(any(g.group == pins for v in mesh.data.vertices for g in v.groups))
        for v in mesh.data.vertices:
            self.assertAlmostEqual(sum(g.weight for g in v.groups if g.group != pins), 1.0, delta=0.02)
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

    def cloth_error(self, armature, key, clip, frames, merged=True):
        """(largest distance between the cloth in Blender and the game's solver, largest distance
        of the solver from the skinned pose), in metres."""
        catalog = session.current()
        buf = catalog.model(catalog.character(key))
        bones, worst, size = skeleton.load(buf), 0.0, 0.0
        expected, places = {}, {}
        for number, part in enumerate(smd.load(buf, bones, 0)):
            if not part.cloth_groups:
                continue
            v, b, w = part.influences
            rest = np.c_[part.positions, np.ones(len(part.positions))]
            targets = np.zeros((2 * clip.frames - 1, 256, 3))
            for tick in range(len(targets)):               # the solver runs at 60 Hz
                world = bones.compose(*clip.pose(tick / 2, bones)) @ np.linalg.inv(bones.world)
                skinned = np.zeros((len(rest), 3))
                np.add.at(skinned, v, np.einsum("nij,nj->ni", world[b], rest[v])[:, :3] * w[:, None])
                for point, i in part.cloth_vertex_map.items():
                    targets[tick, i] = skinned[point]
                    places[number, i] = tuple(np.round(part.positions[point], 3))
            for group in part.cloth_groups:
                moved, _k = cloth.simulate_sequence(group, targets, clip.cloth_flag, clip.cloth_window)
                for i in group.verts:
                    expected[number, int(i)] = moved[::2, i], targets[::2, i]
        checked = set()
        for frame in frames:
            bpy.context.scene.frame_set(1 + frame)
            graph = bpy.context.evaluated_depsgraph_get()
            for ob in (o for o in armature.children if o.type == "MESH"):
                if character.CLOTH_VERTEX not in ob.data.attributes:
                    continue
                ids = [a.value for a in ob.data.attributes[character.CLOTH_VERTEX].data]
                owners = [a.value for a in ob.data.attributes[character.CLOTH_PART].data]
                points = ob.evaluated_get(graph).data.vertices
                for point, owner, i in zip(points, owners, ids):
                    if i >= 0:
                        moved, target = (common.points(x[frame], armature[character.SCALE]) for x in expected[owner, i])
                        worst = max(worst, np.linalg.norm(np.array(point.co) - moved))
                        size = max(size, np.linalg.norm(moved - target))
                        checked.add((owner, i))
        # Merging the seams joins the two sides of the cloth, which then move as one.
        self.assertEqual({places[c] for c in checked}, set(places.values()))
        if not merged:
            self.assertEqual(checked, set(expected))
        return worst, size

    def play(self, armature, key, name):
        catalog = session.current()
        action = bpy.data.actions["%s_%s" % (key, name)]
        common.assign_action(armature, action, action.slots[0])
        return catalog.load_clip(next(c for c in catalog.clips(catalog.character(key)) if c.name == name))

    def test_cloth_bake(self):
        """p001 has six groups of cloth in three parts."""
        for key, names, options in (("p000", ("h_rn", "h_wk"), {}), ("p001", ("rn",), {}),
                                    ("p001", ("rn",), {"join_parts": False, "merge_seams": False})):
            with self.subTest(key=key, **options):
                self.setUp()
                bpy.ops.dirge.import_character(key=key, names=",".join(names), bake_cloth=True, **options)
                armature = bpy.context.active_object
                for name in names:                         # the cloth follows the action
                    clip = self.play(armature, key, name)
                    error, size = self.cloth_error(armature, key, clip, (0, 1, 3, 8, clip.frames - 1),
                                                   options.get("merge_seams", True))
                    self.assertLess(error, 5e-3, name)
                    self.assertGreater(size, 0.05, name)

    def test_cloth_bake_later(self):
        catalog = session.current()
        still = next(c.name for c in catalog.clips(catalog.character("p000")) if not catalog.load_clip(c).cloth_window)
        bpy.ops.dirge.import_character(key="p000", names=still)
        armature = bpy.context.active_object
        self.assertEqual(bpy.ops.dirge.import_animation(names="h_rn", bake_cloth=True), {"FINISHED"})
        self.assertLess(self.cloth_error(armature, "p000", self.play(armature, "p000", "h_rn"), (3, 10))[0], 5e-3)
        self.play(armature, "p000", still)                 # a clip without cloth movement hides all shapes
        bpy.context.scene.frame_set(4)
        mesh = next(o for o in armature.children if o.type == "MESH").evaluated_get(
            bpy.context.evaluated_depsgraph_get()).data
        self.assertFalse(any(k.value for k in mesh.shape_keys.key_blocks[1:]) if mesh.shape_keys else False)
        self.assertEqual(armature.evaluated_get(bpy.context.evaluated_depsgraph_get())[character.CLOTH], 0)

    def test_blink(self):
        """Every picture of a blink shows, at 60 Hz, and then the untouched face until the next."""
        catalog = session.current()
        owner = catalog.character("p000")
        blink = next(a for a in tad.load(catalog.model(owner)) if a.autoplay)
        bpy.ops.dirge.import_character(key="p000")
        material = next(m for m in bpy.data.materials if m.get("dirge_tad_name") == blink.name)
        curve = material.node_tree.animation_data.action.layers[0].strips[0].channelbags[0].fcurves[0]
        atlas = next(n.image for n in material.node_tree.nodes if n.type == "TEX_IMAGE" and "dirge_atlas_frames" in n.image)
        plain = texture.MaterialTable(catalog.textures(owner), 0).image(int(atlas["dirge_source"].split("/")[-1]))
        width, height = plain.size
        self.assertEqual(tuple(atlas.size), (width * atlas["dirge_atlas_frames"], height))
        got = np.empty(4 * atlas.size[0] * height, np.float32)
        atlas.pixels.foreach_get(got)
        tiles = np.split(got.reshape(height, -1, 4), atlas["dirge_atlas_frames"], axis=1)
        source = tad.decode_source_for_target(catalog.textures(owner), blink.src_entry, blink.dst_entry)
        expected = tad.compose_frames(blink, plain.rgba, source.rgba) + [plain.rgba]
        scale = plain.rgba_float()[::-1, :, 3].max() / plain.rgba[..., 3].max()
        period = blink.frames + (blink.wait_min + blink.wait_max) // 2
        for tick in range(2 * period + 5):
            at = tick % period
            tile = tiles[round(curve.evaluate(1.1 + tick / 2))][::-1]
            picture = expected[blink.key_at(at) if at < blink.frames else -1]
            np.testing.assert_allclose(tile[..., :3], picture[..., :3] / 255, atol=1 / 255, err_msg=str(tick))
            np.testing.assert_allclose(tile[..., 3], picture[..., 3] * scale, atol=1 / 255)

    def tile(self, key):
        """Tile that the material of the eyes shows now, worked out from its nodes at u = 0.25."""
        tree = next(m for m in bpy.data.materials if "dirge_tad_name" in m and m.name.startswith(key)).evaluated_get(
            bpy.context.evaluated_depsgraph_get()).node_tree

        def value(socket):
            if not socket.is_linked:
                return socket.default_value
            node = socket.links[0].from_node
            if node.type == "SEPARATE_XYZ" or node.type == "SEPXYZ":
                return 0.25
            if node.type == "VALUE":
                return node.outputs[0].default_value
            inputs = {s.identifier: value(s) for s in node.inputs if s.enabled}
            if node.type == "MIX":
                factor = min(max(inputs["Factor_Float"], 0), 1)
                return (1 - factor) * inputs["A_Float"] + factor * inputs["B_Float"]
            first, second = list(inputs.values())[:2]
            return {"ADD": first + second, "SUBTRACT": first - second, "MULTIPLY": first * second,
                    "WRAP": first}[node.operation]

        picture = next(n for n in tree.nodes if n.type == "TEX_IMAGE" and "dirge_atlas_frames" in n.image)
        place = value(picture.inputs[0].links[0].from_node.inputs[0]) * picture.image["dirge_atlas_frames"] - 0.25
        self.assertAlmostEqual(place, round(place), 4)
        return round(place)

    def shown(self, armature, frames):
        """{frame: label of the expression} where it changes."""
        labels = {number: label for _name, label, _description, number in expression.choices(armature)}
        out, last = {}, None
        for frame in frames:
            bpy.context.scene.frame_set(frame)
            number = armature.evaluated_get(bpy.context.evaluated_depsgraph_get()).data[expression.EXPRESSION]
            if number:
                self.assertEqual(self.tile(armature[character.CHARACTER]), number - 1)
            if number != last:
                out[frame] = labels[number]
            last = number
        return out

    def test_expressions(self):
        bpy.ops.dirge.import_character(key="n012")
        armature = bpy.context.active_object
        self.assertEqual([c[:2] for c in expression.choices(armature)], [
            ("auto", "Automatic"), ("neutral", "Neutral"), ("eye_clo", "Eyes Closed"), ("ang", "Angry"),
            ("ikari_c", "Angry, Eyes Closed"), ("eye_2", "Eyes Half Closed")])
        self.assertEqual([r["label"] for r in expression.runs(armature)], ["Blink"])
        bpy.context.scene.frame_set(1)
        seen = set()
        for name, label, _description, number in expression.choices(armature):
            self.assertEqual(bpy.ops.dirge.key_expression(name=name, insert=False), {"FINISHED"})
            self.assertEqual(armature.data[expression.EXPRESSION], number, label)
            seen.add(self.tile("n012"))
        self.assertEqual(len(seen), 6)                     # frame 1 begins with a blink
        self.assertIsNone(armature.data.animation_data)
        with self.assertRaisesRegex(RuntimeError, "There are: Automatic; Neutral;"):
            bpy.ops.dirge.key_expression(name="Happy")

    def test_expression_keys(self):
        bpy.ops.dirge.import_character(key="n012")
        armature, scene = bpy.context.active_object, bpy.context.scene
        scene.render.fps = 30
        bpy.context.view_layer.objects.active = armature.children[0]                  # its mesh will do
        for frame, name in ((1, "Neutral"), (20, "ang"), (60, "Neutral")):
            scene.frame_set(frame)
            self.assertEqual(bpy.ops.dirge.key_expression(name=name), {"FINISHED"})
        self.assertEqual(self.shown(armature, range(1, 80)), {1: "Neutral", 20: "Angry", 60: "Neutral"})
        # Two blinks: closed 1 frame after they begin, opening at 3 and over at 6; the next 9.5 frames later.
        self.assertEqual(bpy.ops.dirge.play_expression(name="Blink", frame=30, repeat=2), {"FINISHED"})
        blinks = {1: "Neutral", 20: "Angry", 30: "Eyes Half Closed", 31: "Eyes Closed", 33: "Eyes Half Closed",
                  36: "Angry", 40: "Eyes Half Closed", 41: "Eyes Closed", 43: "Eyes Half Closed", 45: "Angry",
                  60: "Neutral"}
        self.assertEqual(self.shown(armature, range(1, 80)), blinks)
        self.assertEqual(bpy.ops.dirge.play_expression(name="eye", frame=30, repeat=2), {"FINISHED"})   # again
        self.assertEqual(self.shown(armature, range(1, 80)), blinks)
        self.assertEqual(bpy.ops.dirge.play_expression(name="Blink", frame=57), {"FINISHED"})  # into the next key
        self.assertEqual(list(self.shown(armature, range(55, 80)).items())[-1], (63, "Neutral"))
        action = armature.data.animation_data.action
        self.assertTrue(action.use_fake_user)
        bpy.ops.dirge.import_animation(names=session.current().clips(session.current().character("n012"))[0].name)
        self.assertEqual(armature.data.animation_data.action, action)                 # the body has its own
        scene.frame_set(20)
        self.assertEqual(bpy.ops.dirge.clear_expression(), {"FINISHED"})
        self.assertEqual(armature.data[expression.EXPRESSION], expression.NEUTRAL)
        with self.assertRaises(RuntimeError):
            bpy.ops.dirge.clear_expression()
        self.assertEqual(bpy.ops.dirge.clear_expression(everything=True), {"FINISHED"})
        self.assertEqual(self.shown(armature, (1, 30, 60)), {1: "Automatic"})
        # Without earlier keys, the face before the blink stays as it was.
        self.assertEqual(bpy.ops.dirge.play_expression(name="Blink", frame=40), {"FINISHED"})
        self.assertEqual(self.shown(armature, range(1, 60)), {
            1: "Automatic", 40: "Eyes Half Closed", 41: "Eyes Closed", 43: "Eyes Half Closed", 46: "Automatic"})

    def test_expression_of_two_eyes(self):
        """The eyes of Cid are apart in the texture, so the game has one animation for each."""
        catalog = session.current()
        anims = {a.name: a for a in tad.load(catalog.model(catalog.character("n003")))}
        bpy.ops.dirge.import_character(key="n003")
        atlas = next(i for i in bpy.data.images if "dirge_atlas_frames" in i)
        got = np.empty(4 * atlas.size[0] * atlas.size[1], np.float32)
        atlas.pixels.foreach_get(got)
        tiles = np.split(got.reshape(atlas.size[1], -1, 4)[::-1], atlas["dirge_atlas_frames"], axis=1)
        numbers = {label: number for _name, label, _d, number in expression.choices(bpy.context.active_object)}
        for label in ("Eyes Closed", "Look Right", "Frown"):
            for eye in (anims["@_eye"], anims["@_eye2"]):
                at = np.s_[eye.dy:eye.dy + eye.height, eye.dx:eye.dx + eye.width]
                self.assertGreater(np.abs(tiles[numbers[label] - 1][at] - tiles[0][at]).max(), 0.02, label)

    def head(self, armature, head, clip=None, frame=0):
        """Matrices of the bones against the head, now in Blender or in a frame of a clip of the game."""
        if clip is None:
            pose = armature.evaluated_get(bpy.context.evaluated_depsgraph_get()).pose.bones
            world = [np.array(pose[character.bone_name(i)].matrix) for i in range(len(pose))]
        else:
            bones = skeleton.load(session.current().model(session.current().character(armature[character.CHARACTER])))
            world = []
            for i, m in enumerate(bones.compose(*clip.pose(frame, bones))):
                world.append(np.eye(4))
                world[i][:3, :3] = common.AXES @ m[:3, :3] @ character._BONE_AXES[armature[character.AXIS][i]]
                world[i][:3, 3] = common.points(m[None, :3, 3], armature[character.SCALE])[0]
        return np.array([np.linalg.inv(world[head]) @ m for m in world])

    #         head, eyes, and a moment of a scene that is none of the expressions
    FACES = {"p005": (5, (17, 18), 0x0C2DA42A, "tr322vn", 966), "p014": (5, (17, 18), 0x0C2DA42A, "tr322vn", 966),
             "p009": (32, (43, 44), 0x0C460406, "md403vn", 606), "n002": (5, (49, 50), 0x0C3F240E, "zm605yf", 240),
             "n013": (7, (31, 32), 0x0C2DA406, "tr703sk", 530)}

    def test_face_poses(self):
        """Every expression is the one of its clip; the eyes and the body stay with the clip that plays."""
        self.assertEqual(set(self.FACES), set(faces.FACES))
        for key, moment in self.FACES.items():
            with self.subTest(key):
                self.face_poses(key, *moment)

    def face_poses(self, key, head, eyes, code, name, frame):
        catalog, face = session.current(), faces.FACES[key]
        bpy.ops.dirge.import_character(key=key)
        armature, scene = bpy.context.active_object, bpy.context.scene
        choices, posed = face_rig.choices(armature), list(face.bones)
        self.assertEqual([c[1] for c in choices], ["Automatic"] + [p.label for p in face.poses])
        self.assertEqual(len({p.name for p in face.poses}), len(face.poses))
        self.assertGreaterEqual(len(face.poses), 10)
        root = armature.data.bones[character.bone_name(eyes[0])].parent
        below = {i for i, b in enumerate(armature.data.bones) if root in b.parent_recursive}
        self.assertEqual(set(posed), below - set(eyes), "all of the face but the eyes")
        bpy.ops.dirge.import_animation(clip_source="SCENES", names=name)
        scene.frame_set(1 + frame)
        body = self.head(armature, head, catalog.clip(code, name), frame)
        np.testing.assert_allclose(self.head(armature, head), body, atol=2e-3)
        others, seen = [i for i in range(len(armature.data.bones)) if i not in posed], {"the clip": body}
        for pose, (_name, label, _description, _property) in zip(face.poses, choices[1:]):
            self.assertEqual(bpy.ops.dirge.key_expression(name=label, insert=False), {"FINISHED"})
            got = self.head(armature, head)
            expected = self.head(armature, head, catalog.clip(pose.code, pose.clip), pose.frame)
            np.testing.assert_allclose(got[posed], expected[posed], atol=2e-3, err_msg=label)
            np.testing.assert_allclose(got[others], body[others], atol=2e-3, err_msg=label)
            for other, matrices in seen.items():
                self.assertGreater(np.abs(got - matrices).max(), 0.05, (label, other))
            seen[label] = got
        lids, place = list(face.blink.bones), [np.array(b.head_local) for b in armature.data.bones]
        near = sorted(posed, key=lambda b: min(np.linalg.norm(place[b] - place[eye]) for eye in eyes))
        self.assertEqual(sorted(lids), sorted(near[:4]), "the two lids of each eye")
        armature.data["face_blink"] = 1.0                  # over the last expression
        armature.data.update_tag()
        blinking = self.head(armature, head)
        shut = self.head(armature, head, catalog.clip(face.blink.code, face.blink.clip), face.blink.frame)
        np.testing.assert_allclose(blinking[lids], shut[lids], atol=2e-3)
        armature.data["face_blink"] = 0.0
        bpy.ops.dirge.key_expression(name="auto", insert=False)
        np.testing.assert_allclose(self.head(armature, head), body, atol=2e-3)
        self.assertIsNone(armature.data.animation_data)

    def sliders(self, armature, frames):
        """{frame: {slider: value}} of what is not 0."""
        out = {}
        for frame in frames:
            bpy.context.scene.frame_set(frame)
            data = armature.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
            out[frame] = {n[5:]: round(data[n], 3) for n in data.keys() if n.startswith("face_") and data[n] > 5e-4}
        return out

    def test_face_keys(self):
        bpy.ops.dirge.import_character(key="n013")
        armature, scene, op = bpy.context.active_object, bpy.context.scene, bpy.ops.dirge
        scene.render.fps = 30
        op.key_expression(name="Smile", frame=20)
        op.key_expression(name="Sad", frame=60, blend=10)
        only = self.sliders(armature, (1, 14, 17, 20, 40, 50, 55, 60, 90))
        self.assertEqual({f: only[f] for f in (1, 14, 20, 40, 50, 60, 90)},
                         {1: {}, 14: {}, 20: {"smile": 1}, 40: {"smile": 1}, 50: {"smile": 1}, 60: {"sad": 1}, 90: {"sad": 1}})
        self.assertAlmostEqual(only[17]["smile"], 0.5, 2)
        self.assertAlmostEqual(only[55]["smile"] + only[55]["sad"], 1, 2)
        # One in between holds until the next one fades in, although that was keyed before.
        op.key_expression(name="angry", frame=35)
        self.assertEqual(self.sliders(armature, (20, 29, 35, 50, 60)), {
            20: {"smile": 1}, 29: {"smile": 1}, 35: {"angry": 1}, 50: {"angry": 1}, 60: {"sad": 1}})
        op.key_expression(name="Shout", frame=35)          # instead of it
        self.assertEqual(self.sliders(armature, (29, 35, 50, 60)), {29: {"smile": 1}, 35: {"shout": 1}, 50: {"shout": 1}, 60: {"sad": 1}})
        op.key_expression(name="Glare", frame=57, blend=0)  # inside the fade of the next one
        self.assertEqual(self.sliders(armature, (50, 56, 57, 60)), {50: {"shout": 1}, 56: {"shout": 1}, 57: {"glare": 1}, 60: {"sad": 1}})
        scene.frame_set(57)
        self.assertEqual(op.clear_expression(), {"FINISHED"})
        op.clear_expression(frame=35)
        self.assertEqual(self.sliders(armature, (20, 35, 60)), {20: {"smile": 1}, 35: {"smile": 1}, 60: {"sad": 1}})
        with self.assertRaises(RuntimeError):
            op.clear_expression(frame=35)
        op.clear_expression(frame=20)                      # the first one: nothing shows until the next
        self.assertEqual(self.sliders(armature, (1, 20, 55, 60)), {1: {}, 20: {}, 55: {}, 60: {"sad": 1}})
        op.key_expression(name="Smile", frame=20)
        self.assertEqual(self.sliders(armature, (1, 14, 20, 55, 60)), {1: {}, 14: {}, 20: {"smile": 1}, 55: {"smile": 1}, 60: {"sad": 1}})
        # A blink: shut after 2 frames, opening at 4, over at 7; the next begins 12 frames later.
        for _again in range(2):
            self.assertEqual(op.play_expression(name="Blink", frame=70, repeat=2), {"FINISHED"})
            self.assertEqual(self.sliders(armature, (69, 70, 72, 74, 77, 80, 82, 84, 86, 89, 95)), {
                f: {"sad": 1, "blink": 1} if f in (72, 74, 84, 86) else {"sad": 1} for f in (69, 70, 72, 74, 77, 80, 82, 84, 86, 89, 95)})
        op.play_expression(name="Blink", frame=73)         # replaces the first one, which it overlaps
        self.assertEqual([f for f, s in self.sliders(armature, range(68, 92)).items() if s.get("blink") == 1], [75, 76, 77, 84, 85, 86])
        op.clear_expression(frame=74)                      # only the one that runs then
        self.assertEqual(self.sliders(armature, (1, 76, 85)), {1: {}, 76: {"sad": 1}, 85: {"sad": 1, "blink": 1}})
        # The face keeps its keys when the body plays something else.
        action = armature.data.animation_data.action
        op.import_animation(clip_source="SCENES", names="md502sk")
        self.assertEqual(armature.data.animation_data.action, action)
        self.assertEqual(op.clear_expression(everything=True), {"FINISHED"})
        self.assertEqual(self.sliders(armature, (1, 20, 60, 85)), {1: {}, 20: {}, 60: {}, 85: {}})
        self.assertEqual(op.key_expression(name="Automatic", frame=10), {"FINISHED"})

    def test_no_expressions(self):
        for options in ({"key": "p000", "tex_anims": False}, {"key": "n013", "tex_anims": False}, {"key": "w003"}):
            bpy.ops.dirge.import_character(**options)
            self.assertNotIn(expression.EXPRESSION, bpy.context.active_object.data)
            self.assertNotIn(face_rig.FACE, bpy.context.active_object.data)
            self.assertFalse(bpy.ops.dirge.key_expression.poll())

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


class Reflections(Case):
    def test_strength(self):
        """The strength of every reflection is imported; the headband shines much less than the metal."""
        bpy.ops.dirge.import_character(source=ISO, key="p000")
        found = set()
        for m in bpy.context.active_object.children[0].data.materials:
            pictures = [n.image.name.split("_mesh_")[1] for n in m.node_tree.nodes if n.type == "TEX_IMAGE"]
            shine = [p for p in pictures if "envmap" in p]
            self.assertEqual(len(shine), "dirge_reflection" in m, m.name)
            if shine:
                base = next(p for p in pictures if p not in shine)
                found.add((base, shine[0], round(m["dirge_reflection"] * 255)))
        self.assertEqual(found, {("p000_1_b", "envmap1", 128), ("p000_1_b", "envmap1", 172), ("p000_1_c", "envmap2", 48)})

    def test_shared_map(self):
        """Parts that name no map of their model get the one that all models share."""
        def maps(key):
            bpy.ops.dirge.import_character(source=ISO, key=key)
            return {(round(m["dirge_reflection"] * 255), n.image.name.split("_mesh_")[-1])
                    for m in bpy.context.active_object.children[0].data.materials if "dirge_reflection" in m
                    for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and ("envmap" in n.image.name or n.image.name == "dirge_highlight")}
        # The glasses have 192.
        self.assertEqual(maps("n014"), {(192, "dirge_highlight"), (42, "dirge_highlight"), (48, "envmap2"), (80, "envmap1")})
        self.assertEqual({name for _strength, name in maps("m000")}, {"dirge_highlight"})     # one picture for both
        self.addCleanup(session.close)                     # the other tests need it again
        for key in ("n014", "m000"):
            session.current()._highlight = None            # as with a folder that lacks the program
            bpy.ops.dirge.import_character(source=ISO, key=key)
            self.assertFalse(any("dirge_highlight" in n.image.name for m in bpy.context.active_object.children[0].data.materials
                                 for n in m.node_tree.nodes if n.type == "TEX_IMAGE"), key)

    def test_colours(self):
        """Rendered colours are those of the console: texture + map x strength x alpha of the texture.

        Vertex colours that fade to others do so in display values too."""
        def picture(name, *rows):
            pixels = np.array(rows, np.uint8).repeat(8, 0).repeat(8, 1)
            return materials.image(texture.Image(name, pixels, 0), "test/" + name, name)

        base, shine, turned = np.array([100, 40, 60]), np.array([120, 60, 200]), np.array([30, 180, 90])
        plain, half, solid = (picture("%d" % a, [[*base, a]] * 2, [[*base, a]] * 2) for a in (0, 64, 128))
        # A surface that faces the camera shows the middle; one turned up and to the right, that corner.
        even = picture("even", [[*shine, 128]] * 2, [[*shine, 128]] * 2)
        corner = picture("corner", [[0, 0, 0, 128], [*turned, 128]], [[0, 0, 0, 128]] * 2)
        up_right = np.array([1.0, 1, 1]) / 3 ** 0.5
        cases = (   # texture, reflection, vertex colour, normal, expected
            (half, (even, 0.4), 1.0, None, base + shine * 0.4 * 0.5),
            (solid, (even, 0.4), 1.0, None, base + shine * 0.4),
            (plain, (even, 1.0), 1.0, None, base),
            (half, (even, 1.0, True), 1.0, None, base + shine * 0.5),
            (solid, (even, 1.0, True), 1.0, None, base),
            (solid, (even, 0.4), 0.5, None, (base + shine * 0.4) * 0.5),
            (solid, (even, 0.4, False, False), 0.5, None, base * 0.5 + shine * 0.4),
            (solid, (corner, 1.0), 1.0, up_right, base + turned),
            (solid, (corner, 1.0, False, True, "own"), 1.0, None, base + turned),
            (solid, None, (0.4, 1.6, 0.0), None, base * 0.4),
            (solid, None, (0.4, 1.6, 0.5), None, base),        # mixed as light it would be a fifth brighter
            (solid, None, (0.4, 1.6, 1.0), None, base * 1.6),
            (solid, (even, 0.4), (0.4, 1.6, 0.25), None, (base + shine * 0.4) * 0.7),
            (solid, None, (1.0, 1.0, 0.25, 0.2), None, base))  # and fades to an alpha of 0.2
        scene = bpy.context.scene
        for i, (surface, reflection, grey, normal, _expected) in enumerate(cases):
            grey, *others = grey if isinstance(grey, tuple) else (grey,)      # colour to fade to, and how far
            mesh = bpy.data.meshes.new("quad")
            mesh.from_pydata([(i, 0, 0), (i + 1, 0, 0), (i + 1, 1, 0), (i, 1, 0)], [], [(0, 1, 2, 3)])
            mesh.uv_layers.new(name="UVMap")
            mesh.color_attributes.new("Color", "FLOAT_COLOR", "CORNER").data.foreach_set(
                "color", [*[grey ** 2.2] * 3, 1.0] * 4)
            if others:
                mesh.color_attributes.new("Other", "FLOAT_COLOR", "CORNER").data.foreach_set(
                    "color", [*[others[0] ** 2.2] * 3, others[2] if others[2:] else 1.0] * 4)
            mesh.attributes.new("own", "FLOAT_VECTOR", "CORNER").data.foreach_set("vector", [*up_right] * 4)
            if normal is not None:
                mesh.normals_split_custom_set([normal] * 4)
            mesh.materials.append(materials.build("quad", surface, "ALPHA" if others[2:] else "OPAQUE", "UNLIT",
                                                  second_colour="Other" if others else None,
                                                  reflection=materials.Reflection(*reflection) if reflection else None))
            if others:
                mesh.materials[0].node_tree.nodes["Crossfade"].outputs[0].default_value = others[1]
            scene.collection.objects.link(bpy.data.objects.new("quad", mesh))
        camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
        scene.collection.objects.link(camera)
        camera.data.type, camera.data.ortho_scale = "ORTHO", len(cases)
        camera.location = len(cases) / 2, 0.5, 5
        scene.camera = camera
        render = scene.render
        render.engine, render.resolution_x, render.resolution_y = "BLENDER_EEVEE", 16 * len(cases), 16
        scene.eevee.taa_render_samples = 4
        scene.view_settings.view_transform = "Standard"
        render.film_transparent = True
        self.addCleanup(setattr, render, "film_transparent", False)
        with tempfile.TemporaryDirectory() as folder:
            render.filepath = os.path.join(folder, "quads.png")
            bpy.ops.render.render(write_still=True)
            image = bpy.data.images.load(render.filepath)
            pixels = np.array(image.pixels[:]).reshape(16, -1, 4) * 255
        for i, case in enumerate(cases):
            # The nodes use a plain 2.2 curve, which differs a little from the screen's in the dark.
            np.testing.assert_allclose(pixels[8, 16 * i + 8, :3], case[-1], atol=7, err_msg="case %d" % i)
            fade = case[2][2:] if isinstance(case[2], tuple) else ()
            shown = pixels[2:14, 16 * i + 2:16 * i + 14, 3].mean() / 255       # Eevee dithers transparency
            self.assertAlmostEqual(shown, 1 + (fade[1] - 1) * fade[0] if fade[1:] else 1, delta=0.05, msg="case %d" % i)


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

    def test_puddles(self):
        """The puddles of Edge reflect the sky, each corner by its own normal."""
        for zone, part, count, picture in ((131, 5, 5, "z131_7e"), (200, 3, 2, "dirge_highlight")):
            with self.subTest(zone=zone):
                self.setUp()
                bpy.ops.dirge.import_level(zone=zone, parts=str(part))
                level = session.current().level(zone, part)[0]
                shiny = [c for c in level.static if c.extra_pass]
                self.assertEqual(len(shiny), count)
                for m in (m for m in bpy.data.materials if "dirge_reflection" in m):
                    self.assertEqual(m["dirge_reflection"], 0.5)
                    self.assertIn(picture, [n.image.name for n in m.node_tree.nodes if n.type == "TEX_IMAGE"])
                    self.assertNotIn("Crossfade", m.node_tree.nodes)
                points = np.concatenate([common.points(c.positions, 0.1) for c in shiny])
                normals = np.concatenate([common.points(c.normal) for c in shiny])
                corners = 0
                for mesh in {o.data for o in bpy.data.objects if o.type == "MESH"}:
                    self.assertNotIn("custom_normal", mesh.attributes)          # would change the shading elsewhere
                    self.assertEqual("dirge_normal" in mesh.attributes, any("dirge_reflection" in m for m in mesh.materials))
                    for f in (f for f in mesh.polygons if "dirge_reflection" in mesh.materials[f.material_index]):
                        for i in f.loop_indices:
                            corners += 1
                            at = np.abs(points - mesh.vertices[mesh.loops[i].vertex_index].co).max(1) < 4e-3
                            got = mesh.attributes["dirge_normal"].data[i].vector
                            self.assertLess(np.abs(normals[at] - got).max(1).min(), 1e-3)
                            if mesh.materials[f.material_index].use_backface_culling:
                                self.assertGreater(got @ f.normal, 0)
                self.assertGreater(corners, 30)

    def test_two_versions(self):
        """An object that fades shows its first colours and shape, and has the second ones to fade to."""
        for zone, part, autoplay, shapes, fading in ((128, 3, True, 4, 3), (142, 0, False, 11, 9)):
            with self.subTest(zone=zone):
                self.setUp()
                bpy.ops.dirge.import_level(zone=zone, parts=str(part))
                level, animations = session.current().level(zone, part)
                scene, seen = bpy.context.scene, [0, 0]
                for o in (o for o in bpy.data.objects if "dirge_node" in o):
                    chains, mesh = level.nodes[o["dirge_node"]].chains, o.data
                    fades = any(c.crossfade for c in chains)
                    for m in mesh.materials:
                        if "dirge_reflection" not in m:        # there is no second picture
                            self.assertLess(sum(n.type == "TEX_IMAGE" for n in m.node_tree.nodes), 2, m.name)
                    if not fades:
                        self.assertIsNone(mesh.shape_keys)
                        self.assertNotIn("Color 2", mesh.color_attributes)
                        continue
                    tracks = [(a, t.blend) for a in animations for t in a.tracks
                              if t.node == o["dirge_node"] and t.blend is not None]
                    self.assertTrue(tracks and all(a.autoplay == autoplay for a, _b in tracks))

                    def display(light):
                        light = np.array(light).clip(0)
                        return np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)

                    def corners(second):
                        """Position, texture coordinates and colour of every corner, from the file and from Blender."""
                        pick = [(c.second_positions, c.uv, c.second_colour) if second and c.crossfade else
                                (c.positions, c.uv, c.colour) for c in chains]
                        want = np.concatenate([np.c_[common.points(p, 0.1), u, k] for p, u, k in pick])
                        moves, name = second and mesh.shape_keys, "Color 2" if second and "Color 2" in mesh.color_attributes else "Color"
                        points = [p.co for p in mesh.shape_keys.key_blocks["Crossfade"].data] if moves else [v.co for v in mesh.vertices]
                        got = np.array([(*points[l.vertex_index], u.uv[0], 1 - u.uv[1], *display(k.color[:3]), k.color[3])
                                        for l, u, k in zip(mesh.loops, mesh.uv_layers[0].data, mesh.color_attributes[name].data)])
                        return want, got

                    sides = [corners(False), corners(True)]
                    want, got = (np.concatenate(s, 1) for s in zip(*sides))
                    for corner in np.unique(got, axis=0):
                        self.assertLess(np.abs(want - corner).max(1).min(), 5e-3, o.name)
                    moves = bool(np.abs(sides[0][0][:, :3] - sides[1][0][:, :3]).max() > 0)
                    changes = bool(np.abs(sides[0][0][:, 5:] - sides[1][0][:, 5:]).max() > 0)
                    self.assertEqual((moves, changes), (mesh.shape_keys is not None, "Color 2" in mesh.color_attributes), o.name)
                    mixers = [m.node_tree for m in mesh.materials if "Crossfade" in m.node_tree.nodes]
                    self.assertEqual(bool(mixers), changes, o.name)
                    seen[0] += moves
                    seen[1] += changes

                    for frame in (0, 20, 45):
                        scene.frame_set(1 + frame)
                        graph = bpy.context.evaluated_depsgraph_get()
                        fade = 0.0
                        if autoplay:
                            keys = np.array(tracks[0][1])
                            i = min(max(np.searchsorted(keys[:, 0], frame % keys[-1, 0], "right") - 1, 0), len(keys) - 2)
                            (t0, v0, _i, m0), (t1, v1, m1, _o) = keys[i], keys[i + 1]
                            s = (frame % keys[-1, 0] - t0) / (t1 - t0)
                            fade = ((2 * s ** 3 - 3 * s * s + 1) * v0 + (s ** 3 - 2 * s * s + s) * (t1 - t0) * m0
                                    + (3 * s * s - 2 * s ** 3) * v1 + (s ** 3 - s * s) * (t1 - t0) * m1) / 100
                        for tree in mixers:
                            self.assertAlmostEqual(tree.evaluated_get(graph).nodes["Crossfade"].outputs[0].default_value, fade, 3)
                        if moves:
                            shown = np.array([v.co for v in o.evaluated_get(graph).data.vertices])
                            ends = [np.array([p.co for p in k.data]) for k in mesh.shape_keys.key_blocks]
                            np.testing.assert_allclose(shown, ends[0] * (1 - fade) + ends[1] * fade, atol=2e-2)
                self.assertGreaterEqual(seen, [shapes, fading])
                print(zone, part, seen)

    def test_collision(self):
        for zone in (128, 146):                                # the second repeats a face
            with self.subTest(zone=zone):
                self.setUp()
                self.assertEqual(bpy.ops.dirge.import_collision(zone=zone), {"FINISHED"})
                boxes = 0
                for o in (o for o in bpy.data.objects if o.type == "MESH"):
                    if "dirge_eib_index" not in o:
                        self.assertFalse(o.data.validate(), o.name)
                        used = np.empty(len(o.data.loops), np.int32)
                        o.data.loops.foreach_get("vertex_index", used)
                        self.assertEqual(len(np.unique(used)), len(o.data.vertices), o.name)
                        continue
                    boxes += 1                             # the game tests for a unit cube
                    box = session.current().collision(zone, int(o.name.split("_")[1][1:], 16))[1][o["dirge_eib_index"]]
                    corners = np.array([o.matrix_world @ v.co for v in o.data.vertices]) / 0.1 @ common.AXES
                    unit = np.c_[corners, np.ones(8)] @ box.matrix.T
                    np.testing.assert_allclose(np.abs(unit[:, :3]), 0.5, atol=1e-3)
                if zone == 128:
                    self.assertGreater(boxes, 20)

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
        self.assertEqual(sum("dirge_source" in a for a in bpy.data.actions), 2)    # there is a blink too
        state.zone = 5
        self.assertGreater(len(state.parts), 0)
        bpy.ops.dirge.tick(target="parts", value=False)
        self.assertFalse(any(p.use for p in state.parts))


if __name__ == "__main__":
    if not os.path.exists(ISO):
        sys.exit("Give the path of the disc image after --")
    result = unittest.main(argv=["test_blender"], exit=False, verbosity=2).result
    sys.exit(not result.wasSuccessful())
