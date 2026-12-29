# SPDX-License-Identifier: GPL-3.0-or-later
"""What a disc holds: characters with their clips, and levels with their parts. No Blender here."""
import struct

from . import names
from .core import collision, container, level, motion, skeleton, smd, stage, texture

MODEL, TEXTURES = 0x01, 0x02
MOTIONS = (0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11)     # 0x00 repeats 0x0A
LEVEL_MODEL, LEVEL_ANIMATION, LEVEL_COLLISION, LEVEL_TEXTURE = 0x12, 0x10, 0x11, 0xFF
LEVEL_STAGE = 0x01
HIGHLIGHT = b"spec\0\0\0\0rfd\0"                          # start of a container inside the program


class Character:
    """``code`` is the file code of the model; its siblings only differ in the low bits."""
    __slots__ = ("key", "code", "label", "letter")

    def __init__(self, key, code):
        self.key, self.code, self.letter = key, code, key[0]
        self.label = names.character(key)

    @property
    def base(self):
        return self.code & ~0x3F

    @property
    def title(self):
        return "%s  %s" % (self.key, self.label) if self.label else self.key


class ClipRef:
    __slots__ = ("code", "index", "name", "frames", "bones", "source")

    def __init__(self, code, index, name, frames, bones, source):
        self.code, self.index, self.name, self.frames = code, index, name, frames
        self.bones, self.source = bones, source


class Zone:
    __slots__ = ("number", "name", "chunks", "textures")

    def __init__(self, number):
        self.number, self.name, self.chunks, self.textures = number, names.zone(number), [], 0


class Catalog:
    def __init__(self, archive):
        self.archive = archive
        self.characters, self.zones, self.events = [], [], []
        zones = {}
        for code in archive.entries:
            top = code >> 24
            if top == 7 and code & 0x3F == MODEL:
                key = "%c%03d" % (code >> 16 & 0xFF, (code & 0xFFFF) >> 6)
                self.characters.append(Character(key, code))
            elif top == 6:
                zone, kind = code >> 16 & 0xFF, code & 0xFF
                chunk = code >> 8 & 0xFF
                if kind == LEVEL_MODEL and chunk < 0x80:
                    zones.setdefault(zone, Zone(zone)).chunks.append(chunk)
                elif chunk == LEVEL_TEXTURE:
                    zones.setdefault(zone, Zone(zone)).textures += 1
            elif top == 0x0C and code & 0xC00 == 0x400:
                self.events.append(code)
        self.characters.sort(key=lambda c: ("pnewmgo".find(c.letter), c.key))
        self.zones = sorted((z for z in zones.values() if z.chunks), key=lambda z: z.number)
        for z in self.zones:
            z.chunks.sort()
        self.events.sort()
        self._event_clips = None
        self._families = None
        self._highlight = ()

    # -- characters --------------------------------------------------------

    def character(self, key):
        """Find a character by key ("p000") or file code."""
        for c in self.characters:
            if key == c.key or key == c.code:
                return c
        raise KeyError("no character %r on this disc" % (key,))

    def model(self, character):
        return self.archive.read(character.code)

    def textures(self, character):
        code = character.base | TEXTURES
        return self.archive.read(code) if code in self.archive else b""

    def highlight(self):
        """Reflection map that all models share, or None if the source lacks the game's program."""
        if self._highlight == ():
            self._highlight = None
            program = self.archive.program()
            at = program.find(HIGHLIGHT)
            if at >= 0:
                size = struct.unpack_from("<I", program, at + 0x0C)[0]
                buf = program[at:at + size]
                chunk = next((c for c in container.parse(buf) if c.ext == "tm2"), None)
                if chunk is not None:
                    self._highlight = texture.tim2(buf, chunk.payload, "highlight")
        return self._highlight

    def bones(self, character):
        """Number of bones of a character's skeleton."""
        buf = self.model(character)
        return next(struct.unpack_from("<i", buf, c.payload + 0x14)[0]
                    for c in container.parse(buf) if c.ext == "skd")

    def clips(self, character):
        """The character's own clips, all motion sets. Models that never move on their own
        come with a placeholder clip for another skeleton, which is left out."""
        out, bones = [], self.bones(character)
        for number, kind in enumerate(MOTIONS):
            code = character.base | kind
            if code in self.archive:
                out += [c for c in self._clips_of(code, "m%03d" % number) if c.bones == bones]
        return out

    def related_clips(self, character):
        """Clips of the other models whose bones hang together in the same way."""
        if self._families is None:
            self._families = {}
            for c in self.characters:
                shape = tuple(skeleton.load(self.model(c)).parent)
                self._families.setdefault(shape, []).append(c)
        family = next(f for f in self._families.values() if character in f)
        out, seen = [], set()
        for c in family:
            if c is character:
                continue
            for ref in self.clips(c):
                ref.source = c.key
                if (ref.name, ref.frames, c.key) not in seen:
                    seen.add((ref.name, ref.frames, c.key))
                    out.append(ref)
        return out

    def event_clips(self, character):
        """Cutscene clips for a skeleton with as many bones, those named after the character
        first. The files do not say which model a clip is for."""
        if self._event_clips is None:
            found = []
            for code in self.events:
                scene = "ev%04d" % (code >> 12 & 0xFFF)
                found += self._clips_of(code, scene)
            self._event_clips = found
        bones, suffix = self.bones(character), names.scene_suffix(character.key)
        fits = [c for c in self._event_clips if c.bones == bones]
        if suffix:
            fits.sort(key=lambda c: not c.name.rstrip("0123456789").endswith(suffix))
        return fits

    def _clips_of(self, code, source):
        buf = self.archive.read(code)
        out = []
        for c in motion.clips(buf):
            bones, frames = struct.unpack_from("<2I", buf, c.payload + 8)
            out.append(ClipRef(code, c.index, c.name, frames, bones, source))
        return out

    def load_clip(self, ref):
        buf = self.archive.read(ref.code)
        chunk = next(c for c in container.parse(buf) if c.index == ref.index)
        return motion.Clip(buf, chunk)

    def clip(self, code, name):
        """Clip of a file by its name, or None if this disc does not have it."""
        if code not in self.archive:
            return None
        ref = next((r for r in self._clips_of(code, "") if r.name == name), None)
        return self.load_clip(ref) if ref else None

    # -- levels ------------------------------------------------------------

    def zone(self, number):
        for z in self.zones:
            if z.number == number:
                return z
        raise KeyError("no geometry for zone %d on this disc" % number)

    def level(self, zone, chunk):
        """(Level, [LevelAnimation]) of one part of a zone."""
        code = 6 << 24 | zone << 16 | chunk << 8
        geometry = level.load(self.archive.read(code | LEVEL_MODEL))
        animations = []
        if code | LEVEL_ANIMATION in self.archive:
            animations = level.load_animations(self.archive.read(code | LEVEL_ANIMATION))
        return geometry, animations

    def level_texture(self, zone, number):
        """Decoded image of a zone's texture, or None when the disc has none."""
        code = 6 << 24 | zone << 16 | LEVEL_TEXTURE << 8 | number
        if code not in self.archive:
            return None
        try:
            return texture.level_texture(self.archive.read(code))
        except texture.TextureError:
            return None

    def has_collision(self, zone, chunk):
        code = 6 << 24 | zone << 16 | chunk << 8 | LEVEL_COLLISION
        return code in self.archive

    def collision(self, zone, chunk):
        """(CollisionData | None, [EibBox]) of one part of a zone."""
        code = 6 << 24 | zone << 16 | chunk << 8 | LEVEL_COLLISION
        if code not in self.archive:
            return None, []
        return collision.load(self.archive.read(code))

    def has_stage(self, zone):
        code = 6 << 24 | zone << 16 | LEVEL_STAGE
        return code in self.archive

    def stage(self, zone):
        """Parsed Stage (06ZZ0001) of a zone, or None when missing."""
        code = 6 << 24 | zone << 16 | LEVEL_STAGE
        if code not in self.archive:
            return None
        return stage.load(self.archive.read(code))


def rig(buf):
    """(Skeleton, markers, detail levels) of a model container."""
    bones = skeleton.load(buf)
    if bones is None:
        raise skeleton.SkeletonError("the model has no skeleton")
    return bones, skeleton.markers(buf), smd.variants(buf)
