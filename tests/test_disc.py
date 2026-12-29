# SPDX-License-Identifier: GPL-3.0-or-later
"""Decodes everything on a disc image and checks it against what the format promises.
Needs Python 3.11+ and numpy, not Blender. Takes some 20 seconds.

    python tests/test_disc.py <game.iso>
"""
import importlib
import os
import struct
import sys
import types
import unittest
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_package = types.ModuleType("dirge_cerberus")              # skips __init__.py, which needs Blender
_package.__path__ = [os.path.join(ROOT, "dirge_cerberus")]
sys.modules.setdefault("dirge_cerberus", _package)
archive, container, gs, level, motion, skeleton, smd, texture = (
    importlib.import_module("dirge_cerberus.core." + n)
    for n in ("archive", "container", "gs", "level", "motion", "skeleton", "smd", "texture"))
catalog = importlib.import_module("dirge_cerberus.catalog")

ISO = sys.argv.pop() if len(sys.argv) > 1 and os.path.exists(sys.argv[-1]) else os.environ.get("DIRGE_ISO", "")
os.environ["DIRGE_ISO"] = ISO                              # for the worker processes
_disc = None


def disc():
    global _disc
    if _disc is None:
        _disc = archive.Archive(ISO)
    return _disc


def check_model(code):
    """Weights add up, and all bones of a vertex agree on where it is at rest."""
    buf, st = disc().read(code), Counter()
    bones = skeleton.load(buf)
    for c in container.parse(buf):
        if c.ext == "smd":
            mesh = smd.load_mesh(buf, c, bones.world)
            st["meshes"] += 1
            st["triangles"] += mesh.triangle_count
            st["problems"] += len(mesh.problems)
            st["bones disagree"] += mesh.spread > 0.1
            st["not finite"] += not np.isfinite(mesh.positions).all()
    return st


def check_clips(code):
    buf, st = disc().read(code), Counter()
    for c in motion.clips(buf):
        clip = motion.Clip(buf, c)
        st["clips"] += 1
        for tracks in (clip.translation, clip.scale, clip.rotation):
            for times, values in tracks:
                st["bad keys"] += bool(len(times) and (
                    times[0] < 0 or times[-1] > clip.frames or (np.diff(times) <= 0).any()
                    or not np.isfinite(values).all()))
    return st


def check_level(code):
    """Every draw object must fill the bounding box stored with it."""
    buf, st = disc().read(code), Counter()
    part = level.load(buf)
    animations = level.load_animations(disc().read(code & ~0xFF | 0x10))
    st["parts"] += 1
    st["problems"] += len(part.problems)
    st["animations"] += len(animations)
    st["tracks of no node"] += sum(t.node >= len(part.nodes) for a in animations for t in a.tracks)
    for c in part.static + [c for n in part.nodes for c in n.chains]:
        st["chains"] += 1
        st["triangles"] += len(c.triangles) + 2 * len(c.quads)
        lo, hi, box = c.positions.min(0), c.positions.max(0), c.box[:8]
        st["shared map"] += c.extra_pass == level.SHARED_MAP
        st["own map"] += c.extra_pass == level.OWN_MAP
        st["normals"] += c.normal is not None
        if c.crossfade:
            st["fade"] += 1
            st["fade colours"] += not np.array_equal(c.colour, c.second_colour)
            st["fade shape"] += not np.array_equal(c.positions, c.second_positions)
        if c.normal is not None:
            st["bad normals"] += bool((np.abs(np.linalg.norm(c.normal, axis=1) - 1) > 0.02).any()) or not c.extra_pass
        st["box fits"] += bool((np.abs(lo - box.min(0)) < 1).all() and (np.abs(hi - box.max(0)) < 1).all())
        if 0 <= c.slot < len(part.textures):
            st["no texture file"] += (code & 0xFFFF0000 | 0xFF00 | part.textures[c.slot]) not in disc()
    return st


def check_textures(code):
    buf, st = disc().read(code), Counter()
    for c in container.parse(buf):
        if c.ext == "rst":
            raster = texture.Raster(buf, c)                # raises on a bad one
            st["rasters"] += 1
            if raster.image is not None and (raster.palette or gs.BITS[raster.image.psm] > 8):
                st["images"] += 1
                w, h = raster.decode().size
                st["bad size"] += (w, h) != (raster.image.width, raster.image.height)
    return st


def over(check, codes):
    total = Counter()
    with ProcessPoolExecutor(min(8, max(1, (os.cpu_count() or 2) // 2))) as pool:
        for st in pool.map(check, codes, chunksize=8):
            total += st
    return total


class Disc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.codes = list(disc().entries)

    def test_models(self):
        st = over(check_model, [c for c in self.codes if c >> 24 == 7 and c & 0x3F == 1])
        self.assertGreater(st["meshes"], 1500)
        self.assertEqual((st["problems"], st["bones disagree"], st["not finite"]), (0, 0, 0), st)
        print(dict(st))

    def test_reflections(self):
        """Every reflection names one of the maps of its model, or 0 for the one that all models share."""
        st, masked = Counter(), set()
        for code in (c for c in self.codes if c >> 24 == 7 and c & 0x3F == 1 and c + 1 in disc()):
            data = disc().read(code)
            table = texture.MaterialTable(disc().read(code + 1))
            for part in smd.load(data, skeleton.load(data)):
                for d in part.draws:
                    if d.is_reflection:
                        st["shared" if d.environment == 0 else "own"] += 1
                        st["no such map"] += d.environment > 0 and table.environment_slot(d.environment) is None
                        st["no strength"] += d.shine == 0
                        if d.flags & smd.NOT_ON_OPAQUE:
                            masked.add(code)
        self.assertGreater(st["own"], 700)
        self.assertEqual((st["no such map"], st["no strength"], len(masked)), (0, 0, 8), st)
        shared = catalog.Catalog(disc()).highlight().rgba[..., :3].astype(int)
        self.assertEqual(shared.shape, (16, 16, 3))
        self.assertLess(np.ptp(shared, axis=2).max(), 9)                          # white
        self.assertGreater(shared[9:12, 6:10].min(), shared[[0, 0, -1, -1], [0, -1, 0, -1]].max() + 20)
        print(dict(st))

    def test_clips(self):
        codes = [c for c in self.codes if c >> 24 in (7, 0x0C) and container.is_container(disc().head(c, 0x20))
                 and disc().head(c, 0x20)[8:11] == b"rfd"]
        st = over(check_clips, codes)
        self.assertGreater(st["clips"], 10000)
        self.assertEqual(st["bad keys"], 0, st)
        print(dict(st))

    def test_levels(self):
        st = over(check_level, [c for c in self.codes if c >> 24 == 6 and c & 0xFF == 0x12 and c >> 8 & 0xFF < 0x80])
        self.assertGreater(st["parts"], 400)
        self.assertEqual((st["shared map"], st["own map"], st["normals"], st["bad normals"]), (7, 25, 32, 0), st)
        self.assertEqual((st["fade"], st["fade colours"], st["fade shape"]), (1432, 1123, 354), st)
        self.assertEqual((st["problems"], st["no texture file"], st["tracks of no node"]), (0, 0, 0), st)
        self.assertEqual(st["box fits"], st["chains"])
        print(dict(st))

    def test_textures(self):
        st = over(check_textures, [c for c in self.codes if c >> 24 in (6, 7)
                                   and disc().head(c, 0x20)[8:11] == b"txd"])
        self.assertGreater(st["rasters"], 6000)
        self.assertEqual(st["bad size"], 0)
        print(dict(st))


class Rules(unittest.TestCase):
    """Small facts that need no disc."""

    def test_swizzle_moves_every_pixel_once(self):
        rng = np.random.default_rng(1)
        for unpack, bits in ((gs.indices8, 8), (gs.indices4, 4)):
            raw = rng.integers(0, 256, 256 * 128 * bits // 8, np.uint8).tobytes()
            a, b = unpack(raw, 256, 128, False), unpack(raw, 256, 128, True)
            self.assertTrue((np.bincount(a.ravel(), minlength=256) == np.bincount(b.ravel(), minlength=256)).all())
            self.assertFalse((a == b).all())

    def test_rotation_keys(self):
        key = struct.pack("<HBBHH", 1, 0, 0, 2048 << 3, 0)   # 45 degrees half angle about +X
        times, quats, end = motion._rotations(key, 0)
        self.assertEqual((times.tolist(), end), ([0], 8))
        np.testing.assert_allclose(quats[0], [2 ** -0.5, 0, 0, 2 ** -0.5], atol=1e-9)

    def test_neighbouring_keys_take_the_short_way(self):
        q = np.array([[0, 0, 0, 1.0], [0, 0, 0.1, -0.995]])
        self.assertGreater(float(np.prod(motion.continuous(np.arange(2), q)[1][:, 3])), 0)


if __name__ == "__main__":
    if not ISO:
        print("No disc image given: running the small tests only")
        del Disc
    unittest.main(verbosity=2)
