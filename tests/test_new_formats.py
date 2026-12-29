# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic unit tests for all format decoders added from DirgePC research.
Needs Python 3.11+ and numpy (no disc image or Blender required).

    python tests/test_new_formats.py
"""
import importlib
import os
import struct
import sys
import tempfile
import types
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_package = types.ModuleType("dirge_cerberus")
_package.__path__ = [os.path.join(ROOT, "dirge_cerberus")]
sys.modules.setdefault("dirge_cerberus", _package)

cloth, collision, gs, level, motion, skeleton, smd, stage, tad, texture = (
    importlib.import_module("dirge_cerberus.core." + n)
    for n in ("cloth", "collision", "gs", "level", "motion", "skeleton", "smd", "stage", "tad", "texture")
)
archive, catalog = importlib.import_module("dirge_cerberus.core.archive"), importlib.import_module("dirge_cerberus.catalog")


def _make_rfd(name, chunks):
    """Build a minimal RFD container from ``[(chunk_name, ext, payload_bytes)]``."""
    count = len(chunks)
    header_size = (0x14 + 4 * count + 15) & ~15
    offsets = []
    body = bytearray()
    for cname, ext, payload in chunks:
        offsets.append(header_size + len(body))
        ch = bytearray(0x10)
        ch[:min(8, len(cname))] = cname.encode("latin-1")[:8]
        ch[8:8 + min(4, len(ext))] = ext.encode("latin-1")[:4]
        struct.pack_into("<I", ch, 0x0C, len(payload))
        body += ch + payload
        while len(body) % 16:
            body.append(0)
    hdr = bytearray(header_size)
    hdr[:min(8, len(name))] = name.encode("latin-1")[:8]
    hdr[8:12] = b"rfd\0"
    struct.pack_into("<I", hdr, 0x0C, header_size + len(body))
    struct.pack_into("<H", hdr, 0x10, count)
    for i, off in enumerate(offsets):
        struct.pack_into("<I", hdr, 0x14 + 4 * i, off)
    return bytes(hdr + body)


def _make_rst_8bit(width, height, indices, pal_rgba, levels=1, mips=()):
    """Build a minimal 8-bit paletted RST chunk payload (with optional extra mip blocks)."""
    buf = bytearray(0x10 + 0x30)
    struct.pack_into("<HHI", buf, 0x10, 0, 0, texture.RST_SIGNATURE)
    buf[0x10 + 0x0D] = 1
    buf[0x10 + 0x0E] = levels
    pal_block = bytearray(0x40)
    struct.pack_into("<3H", pal_block, 0x12, gs.PSMCT32, len(pal_rgba), 1)
    pal_raw = np.asarray(pal_rgba, np.uint8).tobytes()
    img_off = 0x30 + 0x40 + len(pal_raw)
    struct.pack_into("<I", buf, 0x10 + 0x18, img_off + 0x10)
    img_block = bytearray(0x40)
    struct.pack_into("<3H", img_block, 0x12, gs.PSMT8, width, height)
    img_raw = np.asarray(indices, np.uint8).tobytes()
    buf += pal_block + pal_raw + img_block + img_raw
    for mw, mh, mind in mips:
        mb = bytearray(0x40)
        struct.pack_into("<3H", mb, 0x12, gs.PSMT8, mw, mh)
        buf += mb + np.asarray(mind, np.uint8).tobytes()
    return bytes(buf)


class TestTad(unittest.TestCase):
    def test_parse_and_key_lookup(self):
        # Single tad animation with 2 keys
        entry = bytearray(0x20 + 2 * 8)
        entry[0], entry[1] = 0, 1  # src=0, dst=1
        struct.pack_into("<4h", entry, 4, 2, 1, 2, 2)  # dx, dy, w, h
        struct.pack_into("<Hh", entry, 0x0C, 20, 2)    # frames=20, nkeys=2
        entry[0x10:0x15] = b"@_eye"
        struct.pack_into("<2h", entry, 0x18, 128, 512)
        struct.pack_into("<3h", entry, 0x20, 0, 0, 8)
        struct.pack_into("<3h", entry, 0x28, 2, 0, 16)

        payload = bytearray(0x10)
        struct.pack_into("<II", payload, 8, 1, 0x10)
        payload += struct.pack("<I", 0x14) + entry
        rfd = _make_rfd("p000", [("texanm", "tad", bytes(payload))])

        anims = tad.load(rfd)
        self.assertEqual(len(anims), 1)
        a = anims[0]
        self.assertEqual((a.name, a.autoplay, a.src_entry, a.dst_entry), ("@_eye", True, 0, 1))
        self.assertEqual((a.dx, a.dy, a.width, a.height, a.frames), (2, 1, 2, 2, 20))
        self.assertEqual((a.wait_min, a.wait_max), (128, 512))
        self.assertEqual([a.key_at(f) for f in (0, 7, 8, 15, 16)], [0, 0, 1, 1, 0])

    def test_decode_uses_target_clut(self):
        # src has red palette; dst has blue palette -> GS copy must render src indices in blue!
        src_rst = _make_rst_8bit(4, 2, np.full((2, 4), 1, np.uint8),
                                 [[0, 0, 0, 0x80], [255, 0, 0, 0x80]])
        dst_rst = _make_rst_8bit(4, 4, np.zeros((4, 4), np.uint8),
                                 [[10, 10, 10, 0x80], [0, 0, 255, 0x80]])
        txd = _make_rfd("tex", [("src", "rst", src_rst), ("dst", "rst", dst_rst)])
        im = tad.decode_source_for_target(txd, 0, 1)
        self.assertIsNotNone(im)
        np.testing.assert_array_equal(im.rgba[0, 0], [0, 0, 255, 0x80])

        anim = tad.TexAnim("mouth", 0, 1, 1, 1, 2, 2, 10, 0, 0,
                           [tad.TexAnimKey(0, 0, 5), tad.TexAnimKey(2, 0, 10)])
        dst_rgba = np.full((4, 4, 4), [10, 10, 10, 0x80], np.uint8)
        frames = tad.compose_frames(anim, dst_rgba, im.rgba)
        self.assertEqual(len(frames), 2)
        np.testing.assert_array_equal(frames[0][1, 1], [0, 0, 255, 0x80])
        np.testing.assert_array_equal(frames[0][0, 0], [10, 10, 10, 0x80])

    def test_multi_anim_compositing_and_atlas(self):
        dst = np.full((4, 4, 4), [10, 10, 10, 0x80], np.uint8)
        src0 = np.full((2, 2, 4), [255, 0, 0, 0x80], np.uint8)
        src1 = np.full((2, 2, 4), [0, 255, 0, 0x80], np.uint8)
        a0 = tad.TexAnim("@_eye", 0, 1, 0, 0, 2, 2, 10, 0, 0, [tad.TexAnimKey(0, 0, 5)])
        a1 = tad.TexAnim("eye_clo", 2, 1, 1, 1, 2, 2, 10, 0, 0,
                         [tad.TexAnimKey(0, 0, 4), tad.TexAnimKey(0, 0, 8)])
        srcs = {(0, 1): src0, (2, 1): src1}
        # Overlapping active animations: a1 draws after a0 and wins at (1, 1)
        comp = tad.compose_state([a0, a1], dst, srcs, ((0, 0), (1, 0)))
        np.testing.assert_array_equal(comp[0, 0], [255, 0, 0, 0x80])
        np.testing.assert_array_equal(comp[1, 1], [0, 255, 0, 0x80])
        np.testing.assert_array_equal(comp[3, 3], [10, 10, 10, 0x80])
        # Multi-atlas: tile 0 is base, then each animation's keys get dedicated tiles
        frames, tile_maps = tad.build_multi_atlas([a0, a1], dst, srcs)
        self.assertEqual(len(frames), 4)
        self.assertEqual(tile_maps, [[1], [2, 3]])
        np.testing.assert_array_equal(frames[0], dst)
        np.testing.assert_array_equal(frames[1][0, 0], [255, 0, 0, 0x80])
        np.testing.assert_array_equal(frames[2][1, 1], [0, 255, 0, 0x80])

    def test_steps(self):
        def anim(frames, *ends):
            return tad.TexAnim("a", 0, 1, 0, 0, 1, 1, frames, 0, 0, [tad.TexAnimKey(0, 0, e) for e in ends])

        for a, expected in ((anim(20, 8, 16), [(0, 0), (8, 1), (16, 0)]), (anim(16, 8, 16), [(0, 0), (8, 1)]),
                            (anim(5, 5), [(0, 0)]), (anim(0, 1), [(0, 0)])):
            self.assertEqual(tad.steps(a), expected)
            for tick in range(a.frames):
                self.assertEqual([k for start, k in expected if start <= tick][-1], a.key_at(tick))

    def test_together(self):
        def anim(name, dx, frames=10):
            return tad.TexAnim(name, 0, 1, dx, 0, 4, 4, frames, 1, 2, [tad.TexAnimKey(0, 0, frames)])

        def names(*anims):
            return [[a.name for a in g] for g in tad.together(anims)]

        self.assertEqual(names(anim("@_eye", 0), anim("1_clo", 0), anim("@_eye2", 4), anim("1_clo2", 4)),
                         [["@_eye", "@_eye2"], ["1_clo", "1_clo2"]])
        self.assertEqual(names(anim("anim1", 0), anim("anim2", 3)), [["anim1"], ["anim2"]])      # same place
        self.assertEqual(names(anim("anim1", 0), anim("anim2", 4, 11)), [["anim1"], ["anim2"]])  # other time
        self.assertEqual(names(anim("eye", 0), anim("ang", 4)), [["eye"], ["ang"]])

    def test_face(self):
        """Pictures 1 to 6 of the source are plain fields. Two eyes of 2 x 2 lie at (0, 0) and (2, 0)."""
        grey = np.repeat(np.array([100, 110, 160, 200, 203, 150, 180], np.uint8)[:, None], 4, 1)
        src = _make_rst_8bit(14, 2, np.tile(np.repeat(np.arange(7), 2), (2, 1)), grey[::-1])
        dst = _make_rst_8bit(4, 4, np.zeros((4, 4), np.uint8), grey)
        txd = _make_rfd("tex", [("src", "rst", src), ("dst", "rst", dst)])
        table = types.SimpleNamespace(slot_of_entry={1: 5}.get, image=lambda slot: texture.Raster(
            txd, list(tad.container.parse(txd))[1]).decode() if slot == 5 else None)

        def anim(name, dx, *pictures, entry=1):
            return tad.TexAnim(name, 0, entry, dx, 0, 2, 2, 8 * len(pictures), 4, 6,
                               [tad.TexAnimKey(2 * p, 0, 8 * (i + 1)) for i, p in enumerate(pictures)])

        face = tad.load_face([anim("other", 0, 1, entry=2), anim("@_eye", 0, 1, 2, 4), anim("@_eye2", 2, 1, 2, 4),
                              anim("1_clo", 0, 3), anim("1_clo2", 2, 3), anim("ang", 0, 5)], txd, table)
        self.assertEqual(face.entry, 1)
        self.assertEqual([[a.name for a in r.anims] for r in face.runs], [["@_eye", "@_eye2"], ["1_clo", "1_clo2"], ["ang"]])
        self.assertEqual([t[0, :, 0].tolist() for t in face.tiles],
                         [[100] * 4, [110] * 4, [160] * 4, [203] * 4, [200] * 4, [150, 150, 100, 100]])
        self.assertEqual(face.runs[0].steps, [(0, 1), (8, 2), (16, 3)])
        # The blink begins with nearly the neutral face and ends with nearly the picture for closed eyes.
        self.assertEqual(face.stands_for, {0: 0, 1: 0, 2: 2, 3: 4, 4: 4, 5: 5})
        self.assertEqual([(p.run.name, p.key, p.tile, p.farthest) for p in face.pictures],
                         [("1_clo", 0, 4, True), ("ang", 0, 5, True), ("eye", 1, 2, False)])
        self.assertIsNone(tad.load_face([anim("other", 0, 1, entry=2)], txd, table))
        self.assertIsNone(tad.load_face([], txd, table))


class TestTextureEnhancements(unittest.TestCase):
    def test_raw_alpha_and_mips(self):
        base_ind = np.zeros((4, 4), np.uint8)
        mip_ind = np.zeros((2, 2), np.uint8)
        rst = _make_rst_8bit(4, 4, base_ind, [[100, 150, 200, 0xFF]],
                             levels=2, mips=[(2, 2, mip_ind)])
        txd = _make_rfd("lvl", [("t0", "rst", rst)])
        r = texture.rasters(txd)[0]
        self.assertEqual(r.mip_levels(), 2)
        self.assertEqual(r.decode(level=0).size, (4, 4))
        self.assertEqual(r.decode(level=1).size, (2, 2))
        im = r.decode(level=0)
        self.assertAlmostEqual(float(im.rgba_float()[0, 0, 3]), 1.0, places=5)
        self.assertAlmostEqual(float(im.rgba_float_raw()[0, 0, 3]), 255.0 / 128.0, places=5)
        self.assertAlmostEqual(float(im.rgba_float_packed()[0, 0, 3]), 1.0, places=5)


class TestHighlight(unittest.TestCase):
    def test_from_program(self):
        """The shared reflection map is found inside the program, wherever that puts it."""
        pixels = np.arange(4 * 2 * 4, dtype=np.uint8)
        tim = bytearray(0x40)
        tim[:4] = b"TIM3"
        struct.pack_into("<IIIHHBBBBHH", tim, 0x10, 0x30 + len(pixels), 0, len(pixels), 0x30, 0, 0, 1, 0, 3, 4, 2)
        spec = _make_rfd("spec", [("spec", "tm2", bytes(tim) + pixels.tobytes())])
        with tempfile.TemporaryDirectory() as folder:
            def add(name, data):
                with open(os.path.join(folder, name), "wb") as f:
                    f.write(data)
            add("FILELIST.BIN", struct.pack("<3I", 12, 12, 0))
            add("KEL.DAT", b"")
            add("SLUS-21419.iso", spec)                    # not the program
            self.assertIsNone(catalog.Catalog(archive.Archive(folder)).highlight())
            add("SLUS_214.19", b"code" * 5 + b"spec\0\0\0\0text" + spec + b"more")
            found = catalog.Catalog(archive.Archive(folder)).highlight()
        np.testing.assert_array_equal(found.rgba, pixels.reshape(2, 4, 4))


class TestCloth(unittest.TestCase):
    def test_stretch_only_and_pinning(self):
        grp = smd.ClothGroup(
            gravity=0.2, blend=0.1, damping=0.1,
            verts=np.array([0, 1]), pinned=np.array([True, False]),
            ca=np.array([0]), cb=np.array([1]),
            pa=np.array([True]), pb=np.array([False]),
            rest=np.array([1.0]),
        )
        self.assertEqual(cloth.settle_k(10, 10), 0.0)
        self.assertEqual(cloth.settle_k(10, 0), 1.0)
        self.assertEqual(cloth.settle_k(0, 0), 1.0)
        sim = cloth.ClothSim(grp, 2)
        targets = np.array([[0.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
        sim.reset(targets)
        out = sim.step(targets, k=0.0)
        # Pinned vertex stays fixed at target
        np.testing.assert_allclose(out[0], [0.0, 0.0, 0.0])
        # Free vertex moves down slightly under gravity, constrained back toward rest length 1.0
        self.assertGreater(out[1, 1], 1.0)
        self.assertLess(out[1, 1], 1.2)

    def test_smd_cloth_group_parse_and_draw_order(self):
        # Minimal SM2 with 1 cloth group and 2 draw groups (1 deferred, 1 opaque)
        buf = bytearray(0x200)
        buf[0:4] = b"SM2\0"
        struct.pack_into("<H", buf, 0x0A, 0)       # 0 draw groups for group parser check
        struct.pack_into("<3h", buf, 0x0C, 0, 2, 1)  # 0 skin recs, 2 verts, 1 cloth group
        struct.pack_into("<I", buf, 0x24, 0x40)    # cloth group table
        struct.pack_into("<I", buf, 0x40, 0x50)    # cloth group 0 offset
        g = 0x50
        struct.pack_into("<3f", buf, g, 0.2, 0.1, 0.1)
        struct.pack_into("<2h", buf, g + 0x12, 1, 2)  # 1 constraint, 2 verts
        # constraint: a=0, b=1, rest=2.5
        buf[g + 0x20], buf[g + 0x21] = 0, 1
        struct.pack_into("<f", buf, g + 0x24, 2.5)
        # vertex list: v0 pinned, v1 free
        struct.pack_into("<2H", buf, g + 0x28, 0x8000 | 0, 1)

        groups = smd._cloth_groups(bytes(buf), 0, len(buf), 1)
        self.assertEqual(len(groups), 1)
        self.assertAlmostEqual(groups[0].gravity, 0.2, places=6)
        self.assertEqual(groups[0].pinned.tolist(), [True, False])
        self.assertAlmostEqual(groups[0].rest[0], 2.5, places=6)


    def test_clip_offsets(self):
        """Every group moves, at 60 Hz, and the offsets are undone by the turn of the bone."""
        def group(vertex):
            none = np.zeros(0, int)
            return smd.ClothGroup(0.2, 0.1, 0.1, np.array([vertex]), np.array([False]),
                                  none, none, none.astype(bool), none.astype(bool), none.astype(float))
        part = types.SimpleNamespace(
            positions=np.array([[1.0, 0, 0], [9.0, 9, 9], [2.0, 0, 0]]), cloth_vertex_map={0: 0, 2: 1},
            influences=(np.arange(3), np.zeros(3, int), np.ones(3)), cloth_groups=[group(0), group(1)])
        turned = np.array([[0.0, -1, 0, 5], [1, 0, 0, 6], [0, 0, 1, 7], [0, 0, 0, 1]])
        bones = types.SimpleNamespace(world=np.eye(4)[None], compose=lambda matrix: matrix[None])
        clip = types.SimpleNamespace(cloth_flag=2, cloth_window=4, frames=10, pose=lambda _frame, _bones: (turned,))
        # Ticks 0 to 3 are inside the window: frames 0 and 1. By hand: 0.18, 0.36, then
        # (0.36 + 0.222) * (1 - 0.25). Game space +Y is the rest pose's +X here.
        expected = np.zeros((2, 2, 3))
        expected[0, :, 0], expected[1, :, 0] = 0.18, 0.4365
        np.testing.assert_allclose(cloth.clip_offsets(part, bones, clip), expected, atol=1e-12)
        clip.cloth_flag = 0
        self.assertIsNone(cloth.clip_offsets(part, bones, clip))

    def test_smd_v3_skips_cloth_header(self):
        # SM2 v3 (e.g. w003) stores non-cloth bytes at +0x0C..+0x11 (e.g. 0xffb8 at +0x10).
        buf = bytearray(0x60)
        buf[0:4] = b"SM2\0"
        buf[4] = 3
        struct.pack_into("<H", buf, 0x0A, 0)       # 0 draw groups
        struct.pack_into("<3h", buf, 0x0C, 5, 10, -72)
        struct.pack_into("<h", buf, 0x12, 0)
        struct.pack_into("<I", buf, 0x20, 0x40)
        struct.pack_into("<I", buf, 0x24, 0x10)
        rfd = _make_rfd("w003", [("w003_S01", "smd", bytes(buf))])
        m = smd.load(rfd, types.SimpleNamespace(world=np.eye(4)[None]), variant=0)[0]
        self.assertEqual(m.version, 3)
        self.assertFalse(m.cloth)
        self.assertEqual(m.cloth_groups, [])


class TestMotionClothHeader(unittest.TestCase):
    def test_cloth_window_fields(self):
        # Minimal MOD v0x10 with 1 bone, 2 frames, 1 segment (empty tracks)
        hdr = bytearray(0x20)
        hdr[0:4] = b"MOD\0"
        struct.pack_into("<5I", hdr, 4, 0x10, 1, 2, 1, 0x1C)
        hdr[0x19] = 2
        struct.pack_into("<H", hdr, 0x1A, 30)
        struct.pack_into("<I", hdr, 0x1C, 0x20)
        tracks = b"\x00\x00\x00\x00\x00\x00"  # empty trans, scale, rot
        rfd = _make_rfd("m", [("h_wk", "mod", bytes(hdr) + tracks)])
        chunk = motion.clips(rfd)[0]
        clip = motion.Clip(rfd, chunk)
        self.assertEqual((clip.cloth_flag, clip.cloth_window), (2, 60))


class TestSkeletonMarkers(unittest.TestCase):
    def test_mk2_foot_thresholds(self):
        payload = bytearray(0x2C + 16)
        payload[0:4] = b"mk2\0"
        struct.pack_into("<H2xI", payload, 4, 1, 0x2C)
        struct.pack_into("<i2f", payload, 0x20, 2, -2.2, -2.5)
        struct.pack_into("<3fi", payload, 0x2C, 1.0, 2.0, 3.0, 7)
        rfd = _make_rfd("p000", [("marker", "mkd", bytes(payload))])
        info = skeleton.marker_info(rfd)
        self.assertTrue(info.is_mk2)
        self.assertEqual(info.extra_legs, 2)
        self.assertAlmostEqual(info.foot_thresholds[0], -2.2, places=5)
        self.assertAlmostEqual(info.foot_thresholds[1], -2.5, places=5)
        self.assertEqual(skeleton.markers(rfd), [(0, 7, (1.0, 2.0, 3.0))])


class TestLevelEnhancements(unittest.TestCase):
    def test_bmd_env_occluders_and_sort_bucket(self):
        # Build minimal BMD v16 with 1 environment populated and 1 occluder quad
        env_end = 0x24 + 32 * 0xC4
        occl_off = env_end
        tex_off = occl_off + 0x10 + 0xE0
        pay = bytearray(tex_off + 16)
        pay[0:4] = b"BMD\0"
        struct.pack_into("<I4H", pay, 4, 16, 0, 0, 0, 0)
        struct.pack_into("<5I", pay, 0x10, tex_off, tex_off, occl_off, tex_off, len(pay))
        # Env slot 0
        eo = 0x24
        struct.pack_into("<3I", pay, eo, 0, 0x00406080, 0x00102030)
        struct.pack_into("<3f", pay, eo + 0x0C, 0.0, -1.0, 0.0)
        struct.pack_into("<2f", pay, eo + 0x1C, 0.1, 3000.0)
        struct.pack_into("<I3f", pay, eo + 0x24, 0x00112233, 10.0, 200.0, 32.0)
        # Occluder 0
        struct.pack_into("<I", pay, occl_off, 1)
        for j, pt in enumerate([(0, 0, 0), (10, 0, 0), (0, 10, 0), (10, 10, 0)]):
            struct.pack_into("<4f", pay, occl_off + 0x10 + 16 * j, pt[0], pt[1], pt[2], 1.0)
        rfd = _make_rfd("lvl", [("model", "bmd", bytes(pay))])
        lv = level.load(rfd)
        self.assertEqual(len(lv.environments), 32)
        env0 = lv.environments[0]
        self.assertEqual(env0.light_col_a, (0x80, 0x60, 0x40))
        self.assertEqual(env0.light_col_b, (0x30, 0x20, 0x10))
        self.assertAlmostEqual(env0.fog_near, 100.0)
        self.assertAlmostEqual(env0.fog_far, 2000.0)
        self.assertTrue(env0.fog_enabled)
        self.assertEqual(len(lv.occluders), 1)
        self.assertEqual(lv.occluders[0][1], (10.0, 0.0, 0.0))

        ch = level.Chain()
        ch.bucket = 0
        self.assertEqual(ch.sort_bucket, 0x17)
        ch.bucket = 5
        self.assertEqual(ch.sort_bucket, 5)

    def test_colours_and_normals(self):
        """Reflecting objects have a second array of four bytes: normals, which are no colours."""
        def unpack(kind, address, data):
            data = np.asarray(data)
            return struct.pack("<I", kind << 24 | len(data) << 16 | address) + data.tobytes()
        corners = np.array([[0, 0, 0], [16, 0, 0], [0, 0, 16]], "<i2")
        packet = struct.pack("<I", 0x01000404) + unpack(0x6C, 0, np.array([[0] * 4, [0, 0x8000, 0, 0]], "<u4"))
        packet += unpack(0x69, 2, corners) + b"\0\0" + unpack(0x6E, 3, np.array([[68, 72, 65, 128]] * 3, np.uint8))
        packet += unpack(0x65, 4, np.zeros((3, 2), "<i2"))
        end = struct.pack("<I", 0x17 << 24)
        for normals in (None, np.array([[0, -127, 0, 127], [127, 0, 0, 127], [0, 0, -127, 127]], np.int8)):
            head = bytearray(0x100 + 0xB0)
            struct.pack_into("<I", head, 0x100 + 0xA4, 0x100)
            more = unpack(0x6E, 5, normals) if normals is not None else b""
            problems = []
            c = level._chain(bytes(head) + packet + more + end, 0, 0x100, problems)
            self.assertEqual(problems, [])
            np.testing.assert_allclose(c.colour * 128, [[68, 72, 65, 128]] * 3)
            if normals is None:
                self.assertIsNone(c.normal)
            else:
                np.testing.assert_allclose(c.normal, [[0, -1, 0], [1, 0, 0], [0, 0, -1]])

    def test_two_versions(self):
        """An object that fades stores every corner twice; the first version is the one at rest."""
        def unpack(kind, address, data):
            data = np.asarray(data)
            return struct.pack("<I", kind << 24 | len(data) << 16 | address) + data.tobytes()

        def packet(first, second):
            out = struct.pack("<I", 0x01000404) + unpack(0x6C, 0, np.array([[0] * 4, [0, 0x8000, 0, 0]], "<u4"))
            for address, version in ((2, first), (6, second)):
                if version is not None:
                    corners, grey, steps = version
                    row = struct.pack("<I4i", 0x30 << 24, *corners[0], 0) + struct.pack("<I", 0x05 << 24 | 2) if steps else b""
                    data = np.diff(corners, axis=0, prepend=corners[:1]) if steps else np.array(corners)
                    out += row + unpack(0x69, address, data.astype("<i2")) + b"\0\0"
                    out += struct.pack("<I", 0x05 << 24)
                    out += unpack(0x6E, address + 1, np.array([[grey, grey, grey, 128]] * 3, np.uint8))
                if address == 2:
                    out += unpack(0x65, 4, np.zeros((3, 2), "<i2"))
            return out + struct.pack("<I", 0x17 << 24)

        here, there = [[16, 0, 0], [32, 0, 0], [16, 0, 16]], [[16, 160, 0], [48, 160, 0], [16, 160, 16]]
        for flags, second, steps in ((0x100, True, False), (0x100, True, True), (0x100, False, False), (0, False, False)):
            with self.subTest(flags=flags, second=second, steps=steps):
                head, problems = bytearray(0x100 + 0xB0), []
                struct.pack_into("<I", head, 0x100 + 0xA4, 0x100)
                struct.pack_into("<H", head, 0x100 + 0x94, flags)
                one = packet((here, 40, steps), (there, 200, steps) if second else None)
                c = level._chain(bytes(head) + one * 2, 0, 0x100, problems)        # two packets
                self.assertEqual(c.crossfade, flags > 0)
                np.testing.assert_allclose(c.positions * 16, here * 2)
                np.testing.assert_allclose(c.colour[:, 0] * 128, 40)
                self.assertEqual(len(problems), 2 * (flags > 0 and not second))
                if not flags:
                    self.assertIsNone(c.second_positions)
                    self.assertIsNone(c.second_colour)
                else:                                      # without a second version it stays as it is
                    np.testing.assert_allclose(c.second_positions * 16, (there if second else here) * 2)
                    np.testing.assert_allclose(c.second_colour[:, 0] * 128, 200 if second else 40)

    def test_after_mscnt_mpg_direct_v45(self):
        # Build packet: MPG (2 qw = 16B) + DIRECT (1 qw = 16B) + V4-5 (2 elems = 4B) + MSCNT
        pkt = bytearray()
        pkt += struct.pack("<I", (0x4A << 24) | (2 << 16)) + b"\x00" * 16
        pkt += struct.pack("<I", (0x50 << 24) | 1) + b"\x00" * 16
        pkt += struct.pack("<I", (0x6F << 24) | (2 << 16)) + b"\x00" * 4
        end_off = len(pkt) + 4
        pkt += struct.pack("<I", 0x17 << 24)
        self.assertEqual(level._after_mscnt(bytes(pkt), 0), end_off)


class TestCollision(unittest.TestCase):
    def test_v2_inline_quad(self):
        buf = bytearray(0x200)
        struct.pack_into("<I", buf, 4, 2)
        p = 0x40
        struct.pack_into("<f", buf, p + 0x0C, 1.0)
        struct.pack_into("<f", buf, p + 0x1C, 1.0)
        struct.pack_into("<II", buf, p + 0x24, 1, 7)
        verts = [(0, 0, 0), (1, 0, 0), (0, 0, 1), (1, 0, 1)]
        for i, v in enumerate(verts):
            struct.pack_into("<3f", buf, p + 0x34 + i * 12, *v)
        rfd = _make_rfd("mapid", [("z", "cid", bytes(buf))])
        cid, eib = collision.load(rfd)
        self.assertEqual(len(eib), 0)
        self.assertEqual(cid.version, 2)
        self.assertEqual(cid.triangles.shape, (2, 3))

    def test_v19_walk_mesh_tag2_and_eib(self):
        # Build v19 CID with surface table, sub-tree 0 tag-0 walk quad, sub-tree 1 tag-2 V3-16 packet, tag-1 box
        cid_buf = bytearray(0x400)
        struct.pack_into("<I", cid_buf, 4, 19)
        struct.pack_into("<iI", cid_buf, 0x20, 1, 0xC0)  # surf table @0xC0
        struct.pack_into("<4I", cid_buf, 0xC0, 0x01, 0x02, 0x03, 0x04)

        # Sub-tree 0 (+0x38): 1 tag-0 node @0x100, vertex pool @0x180
        struct.pack_into("<iIII", cid_buf, 0x38, 1, 0, 0x180, 0x0E0)
        struct.pack_into("<I", cid_buf, 0x0E0, 0x100)
        struct.pack_into("<II", cid_buf, 0x100, 0, 1)  # tag=0, 1 face
        struct.pack_into("<IHH4H", cid_buf, 0x140, 4 | (7 << 4), 0x0010, 3, 0, 1, 2, 3)
        for i, v in enumerate([(0, 0, 0), (10, 0, 0), (10, 0, 10), (0, 0, 10)]):
            struct.pack_into("<4f", cid_buf, 0x180 + i * 16, v[0], v[1], v[2], 1.0)

        # Sub-tree 1 (+0x58): 1 tag-2 node @0x200 pointing to packet @0x260
        pkt = bytearray()
        # UNPACK S-16 (0x61) x6 @addr 0: [ntri=1, nquad=0, mask=0x0a, sidx=0, 0, qwc=0]
        pkt += struct.pack("<I", (0x61 << 24) | (6 << 16) | 0)
        pkt += struct.pack("<6h", 1, 0, 0x0A, 0, 0, 0)
        # UNPACK S-32 (0x60) x1 @addr 6: surface word
        pkt += struct.pack("<I", (0x60 << 24) | (1 << 16) | 6)
        pkt += struct.pack("<I", 0x00020000)
        # STROW (160, 0, 0, 0) + STMOD 2
        pkt += struct.pack("<I4i", 0x30 << 24, 160, 0, 0, 0)
        pkt += struct.pack("<I", (0x05 << 24) | 2)
        # UNPACK V3-16 x3: deltas (0,0,0), (16,0,0), (0,0,16)
        pkt += struct.pack("<I", (0x69 << 24) | (3 << 16) | 10)
        pkt += struct.pack("<9h2x", 0, 0, 0, 16, 0, 0, 0, 0, 16)
        qwc = (len(pkt) + 15) // 16
        struct.pack_into("<h", pkt, 0x0E, qwc)

        struct.pack_into("<iIII", cid_buf, 0x58, 1, 0, 0, 0x0E4)
        struct.pack_into("<I", cid_buf, 0x0E4, 0x200)
        struct.pack_into("<II", cid_buf, 0x200, 2, 1)
        struct.pack_into("<I", cid_buf, 0x240, 0x260)
        cid_buf[0x260:0x260 + len(pkt)] = pkt

        # EIB chunk with 1 box (chunks 2, 3)
        eib_buf = bytearray(0x80)
        struct.pack_into("<iII", eib_buf, 0, 1, 0, 0x10)
        struct.pack_into("<16f", eib_buf, 0x10, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 0, 0, 1)
        struct.pack_into("<II", eib_buf, 0x50, 0, 0)
        eib_buf[0x60], eib_buf[0x61] = 2, 3

        rfd = _make_rfd("mapid", [("z", "cid", bytes(cid_buf)), ("z", "eib", bytes(eib_buf))])
        cid, eib = collision.load(rfd)
        self.assertEqual(cid.surf_table, [(1, 2, 3, 4)])
        self.assertEqual(len(cid.walk_polys), 1)
        self.assertEqual((cid.walk_polys[0].flags, cid.walk_polys[0].material), (0x10, 3))
        ray = cid.subtree == 1
        self.assertEqual(int(ray.sum()), 1)
        self.assertEqual(int(cid.surf_index[ray][0]), 0)
        # First vertex = 160 / 16 = 10.0, second = 176 / 16 = 11.0
        v0 = cid.vertices[cid.triangles[ray][0][0]]
        v1 = cid.vertices[cid.triangles[ray][0][1]]
        np.testing.assert_allclose(v0, [10.0, 0.0, 0.0])
        np.testing.assert_allclose(v1, [11.0, 0.0, 0.0])
        self.assertEqual(len(eib), 1)
        self.assertEqual(eib[0].chunks, (2, 3))

    def test_light_grid_tag3(self):
        # v19 CID with payload+0x98 light grid: 1 cell referencing 2 lights (point + spot)
        buf = bytearray(0x300)
        struct.pack_into("<I", buf, 4, 19)
        struct.pack_into("<i", buf, 0x98, 2)
        struct.pack_into("<I", buf, 0xA8, 0x100)  # grid offset
        # Grid header @0x100: cell_size=10, x0=-5, z0=-5, nx=1, nz=1, cell[0]=0x120
        struct.pack_into("<3f2hI", buf, 0x100, 10.0, -5.0, -5.0, 1, 1, 0x120)
        # Cell list @0x120: count=2, 12B pad, recs @0x180 and @0x1F0 (duplicate ref test)
        struct.pack_into("<i12x3I", buf, 0x120, 3, 0x180, 0x1F0, 0x180)
        # Point light @0x180
        struct.pack_into("<I", buf, 0x180, 3)
        struct.pack_into("<3fi4f3ff", buf, 0x180 + 0x40,
                         1.0, -2.0, 3.0, 1, 0.0, 0.0, 1.0, 1.0, 0.5, 0.6, 0.7, 4.0)
        # Spot light @0x1F0
        struct.pack_into("<I", buf, 0x1F0, 3)
        struct.pack_into("<3fi4f3ff", buf, 0x1F0 + 0x40,
                         4.0, -5.0, 6.0, 2, 0.0, 1.0, 0.0, 0.7, 1.0, 0.2, 0.1, 9.0)
        rfd = _make_rfd("mapid", [("z", "cid", bytes(buf))])
        cid, _eib = collision.load(rfd)
        self.assertEqual(len(cid.triangles), 0)
        self.assertIsNotNone(cid.light_grid)
        self.assertEqual(len(cid.light_grid.lights), 2)
        self.assertEqual(cid.light_grid.cells, [[0, 1, 0]])
        l0, l1 = cid.light_grid.lights
        self.assertFalse(l0.is_spot)
        self.assertEqual(l0.position, (1.0, -2.0, 3.0))
        self.assertAlmostEqual(l0.intensity, 4.0)
        self.assertTrue(l1.is_spot)
        self.assertAlmostEqual(l1.spot_cos, 0.7, places=5)
        self.assertEqual(l1.spot_dir, (0.0, 1.0, 0.0))


class TestStage(unittest.TestCase):
    def test_bzd_sections(self):
        # Build minimal bzd048 with sections 0, 1, 8, 14, 15, 22
        buf = bytearray(0x2000)
        buf[:6] = b"bzd048"
        def set_sec(n, off, cnt, stride):
            struct.pack_into("<III", buf, 0x24 + 16 * n, off, cnt, stride)

        s0, s1, s8, s14, s15, s22 = 0x300, 0x600, 0x700, 0x800, 0x900, 0xA00
        set_sec(0, s0, 1, stage.SEC0_STRIDE)
        set_sec(1, s1, 1, stage.SEC1_STRIDE)
        set_sec(8, s8, 1, stage.SEC8_STRIDE)
        set_sec(14, s14, 1, stage.SEC14_STRIDE)
        set_sec(15, s15, 1, stage.SEC15_STRIDE)
        set_sec(22, s22, 1, stage.SEC22_STRIDE)

        buf[s0 + 0x20:s0 + 0x24] = b"e027"
        struct.pack_into("<IHI", buf, s1, 0, 5, 2)
        struct.pack_into("<3f", buf, s1 + 0x0C, 1.0, 2.0, 3.0)
        struct.pack_into("<3f", buf, s1 + 0x1C, 0.0, 0.0, 1.0)
        struct.pack_into("<3f", buf, s1 + 0x2C, 0.0, -1.0, 0.0)
        struct.pack_into("<I", buf, s1 + 0x40, 8)
        buf[s1 + 0x44:s1 + 0x48] = b"eSol"

        struct.pack_into("<16f", buf, s8, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        struct.pack_into("<3f", buf, s8 + 0x80, -1, -2, -3)
        struct.pack_into("<3f", buf, s8 + 0x90, 1, 2, 3)
        struct.pack_into("<H", buf, s8 + 0xA6, 12)
        buf[s8 + 0xAA] = 1  # ladder bottom

        buf[s14:s14 + 4] = b"e057"
        buf[s14 + 0x15] = 2  # cylinder
        struct.pack_into("<i", buf, s15 + 0x40, 0)
        struct.pack_into("<h", buf, s15 + 0x44, 42)

        buf[s22 + 0xAA] = 7
        buf[s22 + 0xB0:s22 + 0xB7] = b"asj_033"
        buf[s22 + 0xB8] = 1
        buf[s22 + 0xBB] = 127
        buf[s22 + 0xBD] = 1

        st = stage.load(bytes(buf))
        self.assertEqual(st.magic, "bzd048")
        self.assertEqual(len(st.placements), 1)
        p = st.placements[0]
        self.assertEqual((p.model, p.tag, p.flags), ("e027", "eSol", 8))
        # up=(0,-1,0), face=(0,0,1) -> up x face = (-1, 0, 0)
        np.testing.assert_allclose(p.matrix[:3, 0], [-1.0, 0.0, 0.0])
        np.testing.assert_allclose(p.matrix[:3, 3], [1.0, 2.0, 3.0])
        self.assertTrue(st.triggers[0].is_ladder)
        self.assertEqual(st.gimmicks[0].model, "e057")
        self.assertEqual((st.sounds[0].name, st.sounds[0].is_area), ("asj_033", True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
