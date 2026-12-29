# SPDX-License-Identifier: GPL-3.0-or-later
"""Character texture animations (``texanm.tad`` chunks, FourCC ``0x646174``).

The game plays these flipbooks on faces (eyes, mouths) by issuing GS local-to-local
copies from a source texture entry into a target texture entry inside the character's
TXD container (``FUN_005a8850`` setup, ``FUN_00414290`` / ``FUN_00414568`` copy,
``FUN_005aa838`` advance). Because the copy moves palette indices, the source patch
is coloured by the target entry's CLUT.
"""
import re
import struct

import numpy as np

from . import container, gs, texture

EXT = "tad"
ALIKE = 0.2            # pictures that differ less look the same; 1 is the largest change of an animation


class TadError(Exception):
    pass


class TexAnimKey:
    """One flipbook frame rectangle in the source raster."""
    __slots__ = ("sx", "sy", "end_frame")

    def __init__(self, sx, sy, end_frame):
        self.sx, self.sy, self.end_frame = int(sx), int(sy), int(end_frame)

    def __repr__(self):
        return "<TexAnimKey (%d,%d) -> %d>" % (self.sx, self.sy, self.end_frame)


class TexAnim:
    """One animation entry inside a ``texanm.tad`` chunk."""
    __slots__ = ("name", "src_entry", "dst_entry", "dx", "dy", "width", "height",
                 "frames", "wait_min", "wait_max", "keys")

    def __init__(self, name, src_entry, dst_entry, dx, dy, width, height,
                 frames, wait_min, wait_max, keys):
        self.name = name
        self.src_entry = int(src_entry)
        self.dst_entry = int(dst_entry)
        self.dx, self.dy = int(dx), int(dy)
        self.width, self.height = int(width), int(height)
        self.frames = int(frames)
        self.wait_min, self.wait_max = int(wait_min), int(wait_max)
        self.keys = keys

    @property
    def autoplay(self):
        """Animations whose name starts with ``@`` run automatically from spawn (e.g. blinks)."""
        return self.name.startswith("@")

    def key_at(self, frame):
        """Active key index for an integer frame, matching ``FUN_00414290``."""
        if not self.keys:
            return 0
        f = int(frame)
        prev = 0
        for i, key in enumerate(self.keys):
            if prev <= f < key.end_frame:
                return i
            prev = key.end_frame
        return 0


def parse_payload(buf, base, end=None):
    """Parse a raw ``tad`` payload starting at ``base`` into a list of :class:`TexAnim`."""
    limit = len(buf) if end is None else min(end, len(buf))
    if base + 0x10 > limit:
        raise TadError("tad payload too short")
    count, table_off = struct.unpack_from("<II", buf, base + 8)
    table = base + table_off
    if count > 1024 or table + 4 * count > limit:
        raise TadError("bad tad entry table (%d entries at %#x)" % (count, table_off))
    out = []
    for i in range(count):
        rel = struct.unpack_from("<I", buf, table + 4 * i)[0]
        at = base + rel
        if at + 0x20 > limit:
            raise TadError("tad entry %d runs past chunk end" % i)
        src, dst = buf[at], buf[at + 1]
        dx, dy, w, h = struct.unpack_from("<4h", buf, at + 4)
        frames, nkeys = struct.unpack_from("<Hh", buf, at + 0x0C)
        name = buf[at + 0x10:at + 0x18].split(b"\0")[0].decode("latin-1").strip()
        wait_min, wait_max = struct.unpack_from("<2h", buf, at + 0x18)
        keys = []
        if nkeys < 0 or at + 0x20 + 8 * nkeys > limit:
            raise TadError("tad entry %d has invalid key count %d" % (i, nkeys))
        for k in range(nkeys):
            sx, sy, end_frame = struct.unpack_from("<3h", buf, at + 0x20 + 8 * k)
            keys.append(TexAnimKey(sx, sy, end_frame))
        out.append(TexAnim(name, src, dst, dx, dy, w, h, frames, wait_min, wait_max, keys))
    return out


def load(buf):
    """Return all :class:`TexAnim` entries from a model RFD container (``[]`` if none)."""
    for c in container.parse(buf):
        if c.ext == EXT:
            return parse_payload(buf, c.payload, c.end)
    return []


def decode_source_for_target(tex_buf, src_entry, dst_entry):
    """Decode ``src_entry`` raster using ``dst_entry``'s palette (GS local->local copy).

    Returns a :class:`texture.Image` or ``None`` if either entry is missing/incompatible.
    """
    if not tex_buf:
        return None
    by_index = {}
    for c in container.parse(tex_buf):
        if c.ext == "rst":
            try:
                by_index[c.index] = texture.Raster(tex_buf, c)
            except (texture.TextureError, struct.error, IndexError):
                pass
    src = by_index.get(src_entry)
    dst = by_index.get(dst_entry)
    if src is None or dst is None or src.image is None:
        return None
    if gs.BITS[src.image.psm] <= 8:
        if dst.palette is None:
            return None
        im = src.decode((dst.buf, dst.palette))
    else:
        im = src.decode()
    im.name = "%s_to_%s" % (src.name, dst.name)
    return im


def compose_state(anims, dst_rgba, src_images, active_keys):
    """Composite multiple active ``texanm.tad`` animations onto ``dst_rgba`` in animation order.

    Matches ``FUN_005aa9e8`` / ``DirgePC event_actors.js``: starts from the base target image
    and applies each active ``(anim_index, key_index)`` rect in order.
    ``src_images`` maps ``(src_entry, dst_entry)`` to decoded uint8 RGBA arrays.
    """
    dh, dw = dst_rgba.shape[:2]
    canvas = dst_rgba.copy()
    for anim_idx, key_idx in active_keys:
        anim = anims[anim_idx]
        if not (0 <= key_idx < len(anim.keys)):
            continue
        src_rgba = src_images.get((anim.src_entry, anim.dst_entry))
        if src_rgba is None:
            continue
        sh, sw = src_rgba.shape[:2]
        key = anim.keys[key_idx]
        w = min(anim.width, max(0, dw - anim.dx), max(0, sw - key.sx))
        h = min(anim.height, max(0, dh - anim.dy), max(0, sh - key.sy))
        if anim.dx >= 0 and anim.dy >= 0 and key.sx >= 0 and key.sy >= 0 and w > 0 and h > 0:
            canvas[anim.dy:anim.dy + h, anim.dx:anim.dx + w] = (
                src_rgba[key.sy:key.sy + h, key.sx:key.sx + w])
    return canvas


def build_multi_atlas(anims, dst_rgba, src_images):
    """Build ``(frames, tile_maps)`` for all ``anims`` sharing one target texture entry.

    ``frames[0]`` is the untouched base texture; subsequent tiles hold every key of each
    animation in order. ``tile_maps`` maps each animation index (position in ``anims``) to
    its list of tile indices matching ``anim.keys``.
    """
    frames = [dst_rgba]
    tile_maps = []
    for ai, anim in enumerate(anims):
        tmap = []
        for ki in range(len(anim.keys)):
            tmap.append(len(frames))
            frames.append(compose_state(anims, dst_rgba, src_images, ((ai, ki),)))
        tile_maps.append(tmap)
    return frames, tile_maps


def compose_frames(anim, dst_rgba, src_rgba):
    """Build full composited RGBA frames (uint8 [H, W, 4]) for each key of ``anim``.

    ``dst_rgba`` is the target raster image; ``src_rgba`` is ``src_entry`` decoded with
    ``dst_entry``'s CLUT. Returns a list of arrays matching ``anim.keys``.
    """
    if not anim.keys:
        return []
    return [compose_state([anim], dst_rgba, {(anim.src_entry, anim.dst_entry): src_rgba}, ((0, k),))
            for k in range(len(anim.keys))]


# -- expressions ---------------------------------------------------------------

def steps(anim):
    """[(tick, key index)]: when the pictures of one run start, in 60ths of a second."""
    ends = [k.end_frame for k in anim.keys]
    out = {0: 0}
    out.update((end, i + 1) for i, end in enumerate(ends[:-1]))
    out.setdefault(ends[-1], 0)                            # past the last key, key 0 shows again
    return sorted((tick, k) for tick, k in out.items() if tick < max(anim.frames, 1))


def _family(name):
    number = re.match(r"\d+(?=_)", name)
    return number.group() if number else name.rstrip("0123456789")


def together(anims):
    """Groups of animations that run as one, such as ``@_eye`` and ``@_eye2`` for the two eyes.

    A script starts every animation whose name begins with what it asks for (``FUN_00414210``).
    Those that also keep the same time and change different places of a texture are one."""
    def time(a):
        return a.dst_entry, a.frames, a.wait_min, a.wait_max, [k.end_frame for k in a.keys]

    def apart(a, b):
        return (a.dx + a.width <= b.dx or b.dx + b.width <= a.dx
                or a.dy + a.height <= b.dy or b.dy + b.height <= a.dy)

    groups = []
    for a in anims:
        for g in groups:
            if _family(a.name) == _family(g[0].name) and time(a) == time(g[0]) and all(apart(a, b) for b in g):
                g.append(a)
                break
        else:
            groups.append([a])
    return groups


class Run:
    """Animations that run together. ``steps`` lists (tick, tile of the face)."""
    __slots__ = ("name", "anims", "autoplay", "frames", "wait_min", "wait_max", "steps")

    def __init__(self, group, tiles):
        first, self.anims = group[0], group
        self.name, self.autoplay = first.name.lstrip("@_"), first.autoplay
        self.frames, self.wait_min, self.wait_max = first.frames, first.wait_min, first.wait_max
        self.steps = [(tick, tiles[k]) for tick, k in steps(first)]


class Picture:
    """A picture worth choosing: key number ``key`` of a run. ``farthest``: no other picture of
    that run differs more from the untouched one, which means closed eyes in a blink."""
    __slots__ = ("run", "key", "tile", "farthest")

    def __init__(self, run, key, tile, farthest):
        self.run, self.key, self.tile, self.farthest = run, key, tile, farthest


class Face:
    """Everything the animations of a model do to its texture ``entry``.

    ``tiles`` are whole pictures (uint8 [H, W, 4]), the first one untouched. ``pictures`` leaves
    out those that look like another one; ``stands_for`` maps every tile to the one listed."""
    __slots__ = ("entry", "tiles", "runs", "pictures", "stands_for")


def load_face(anims, tex_buf, table):
    """:class:`Face` for the animations of a model, or None. All models of the game animate a
    single texture; animations of any other one are left out."""
    anims = [a for a in anims if a.keys and table.slot_of_entry(a.dst_entry) is not None]
    if not anims:
        return None
    face = Face()
    face.entry = anims[0].dst_entry
    base = table.image(table.slot_of_entry(face.entry))
    sources = {}
    for entry in {a.src_entry for a in anims}:
        image = decode_source_for_target(tex_buf, entry, face.entry)
        if image is not None:
            sources[entry, face.entry] = image.rgba
    anims = [a for a in anims if (a.src_entry, a.dst_entry) in sources]
    if base is None or not anims:
        return None
    face.tiles, face.runs, found = [base.rgba], [], []
    known = {base.rgba.tobytes(): 0}
    for group in together(anims):
        tiles = []
        for i in range(len(group[0].keys)):
            picture = compose_state(group, base.rgba, sources, [(member, i) for member in range(len(group))])
            tiles.append(known.setdefault(picture.tobytes(), len(face.tiles)))
            if tiles[-1] == len(face.tiles):
                face.tiles.append(picture)
        face.runs.append(Run(group, tiles))
        found.append((face.runs[-1], tiles))

    def difference(a, b):
        return int(np.abs(face.tiles[a].astype(int) - face.tiles[b]).sum())

    # Single pictures have telling names, so they come first, and closed eyes before the rest.
    found.sort(key=lambda f: (len(f[1]) > 1, "clo" not in f[0].name))
    face.pictures, face.stands_for = [], {0: 0}
    for run, tiles in found:
        far = max(tiles, key=lambda t: difference(t, 0))
        for i, tile in enumerate(tiles):
            if tile in face.stands_for:
                continue
            change = difference(tile, 0) / difference(far, 0)
            near = min(face.stands_for.values(), key=lambda t: difference(tile, t))
            if i == 0 and len(tiles) > 1 and change < 0.5:
                near = 0                                   # a blink begins with open eyes in other shades
            elif difference(tile, near) >= ALIKE * difference(far, 0):
                near = tile
                face.pictures.append(Picture(run, i, tile, tile == far))
            face.stands_for[tile] = near
    return face
