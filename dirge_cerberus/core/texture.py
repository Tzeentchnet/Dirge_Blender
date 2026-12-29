# SPDX-License-Identifier: GPL-3.0-or-later
"""RST rasters (models and levels) and TIM2-family images (menus, effects)."""
import struct

import numpy as np

from . import container, gs

RST_SIGNATURE = 0x0012FA38


class TextureError(Exception):
    pass


class Image:
    """A decoded picture. ``rgba`` is uint8 [height, width, 4], top row first.

    Alpha keeps the GS scale: 0x80 is fully opaque and larger values are legal."""
    __slots__ = ("name", "rgba", "psm")

    def __init__(self, name, rgba, psm):
        self.name, self.rgba, self.psm = name, rgba, psm

    @property
    def size(self):
        return self.rgba.shape[1], self.rgba.shape[0]

    def alpha_range(self):
        a = self.rgba[..., 3]
        return int(a.min()), int(a.max())

    def rgba_float(self):
        """float32 RGBA with alpha 1.0 = GS 0x80, bottom row first (Blender order)."""
        out = self.rgba[::-1].astype(np.float32)
        out[..., :3] /= 255.0
        out[..., 3] = np.minimum(out[..., 3] / 128.0, 1.0)
        return out

    def rgba_float_raw(self):
        """float32 RGBA keeping PS2 alpha > 0x80 as values in [0, 255/128] (bottom row first)."""
        out = self.rgba[::-1].astype(np.float32)
        out[..., :3] /= 255.0
        out[..., 3] /= 128.0
        return out

    def rgba_float_packed(self):
        """float32 RGBA with alpha stored verbatim as byte/255 (bottom row first).

        Pair with a shader multiply by ``255/128`` to reproduce PS2 additive alpha > 1.0
        inside standard 8-bit packed PNGs without clamping."""
        out = self.rgba[::-1].astype(np.float32)
        out[..., :3] /= 255.0
        out[..., 3] /= 255.0
        return out


class _Block:
    __slots__ = ("psm", "width", "height", "swizzled", "data", "size")

    def __init__(self, buf, off):
        self.psm, self.width, self.height = struct.unpack_from("<3H", buf, off + 0x12)
        if self.psm not in gs.BITS or not (0 < self.width <= 4096 and 0 < self.height <= 4096):
            raise TextureError("bad raster descriptor at %#x" % off)
        self.swizzled = buf[off + 0x11] != 0
        self.data = off + 0x40
        self.size = self.width * self.height * gs.BITS[self.psm] // 8
        if self.data + self.size > len(buf):
            raise TextureError("raster data runs past the end of the file")


class Raster:
    """One ``rst`` chunk: optional palette, zero or more images (mip levels)."""

    def __init__(self, buf, chunk):
        self.buf = buf
        self.name = chunk.name
        self.index = chunk.index
        top = chunk.payload
        if top + 0x18 <= len(buf) and struct.unpack_from("<I", buf, top + 0x14)[0] == RST_SIGNATURE:
            full = buf[top:top + 16].split(b"\0")[0].decode("latin-1").strip()   # long name
            self.name = full or self.name
            top += 0x10
        elif struct.unpack_from("<I", buf, top + 4)[0] != RST_SIGNATURE:
            # The oldest files have no signature, but their long name repeats the short one.
            if buf[top:top + 16].split(b"\0")[0].decode("latin-1").strip() != chunk.name:
                raise TextureError("%s: no raster signature" % chunk.name)
            top += 0x10
        self.kind, self.variant_mask = struct.unpack_from("<HH", buf, top)
        has_palette, self.levels = buf[top + 0x0D] != 0, buf[top + 0x0E]
        self.parent = struct.unpack_from("<b", buf, top + 0x0F)[0]
        off = top + 0x30
        self.palette = self.image = None
        self.images = []
        if has_palette:
            self.palette = _Block(buf, off)
            # The header names the image, because a palette can be cut short.
            off = top + struct.unpack_from("<I", buf, top + 0x18)[0] - 0x10
        if self.levels:
            self.image = _Block(buf, off)
            self.images.append(self.image)
            # Additional mip levels follow sequentially (room mipmaps also carry descriptor offsets).
            cursor = self.image.data + self.image.size
            for _ in range(max(0, self.levels - 1)):
                if cursor + 0x40 > len(buf):
                    break
                try:
                    mip = _Block(buf, cursor)
                except TextureError:
                    break
                self.images.append(mip)
                cursor = mip.data + mip.size

    @property
    def is_environment(self):
        return self.kind > 0xF

    def mip_levels(self):
        """Number of readable image blocks (base image + mip levels)."""
        return len(self.images)

    def decode(self, palette=None, level=0):
        """Image of ``level`` (0 = base), coloured with ``palette`` (another raster's block) or its own."""
        if not 0 <= level < len(self.images):
            raise TextureError("%s has no mip level %d" % (self.name, level))
        b, buf = self.images[level], self.buf
        if b is None:
            raise TextureError("%s holds a palette only" % self.name)
        raw = buf[b.data:b.data + b.size]
        if gs.BITS[b.psm] <= 8:
            pal_buf, pal = palette if palette else (buf, self.palette)
            if pal is None:
                raise TextureError("%s has no palette" % self.name)
            colours = pal.width * pal.height
            if pal.psm == gs.PSMCT32:
                table = gs.palette32(pal_buf[pal.data:pal.data + pal.size], colours)
            else:
                table = gs.expand16(pal_buf[pal.data:pal.data + pal.size])
            unpack = gs.indices8 if gs.BITS[b.psm] == 8 else gs.indices4
            index = unpack(raw, b.width, b.height, b.swizzled)
            rgba = table[np.minimum(index, len(table) - 1)]
        elif b.psm == gs.PSMCT32:
            rgba = np.frombuffer(raw, np.uint8).reshape(b.height, b.width, 4).copy()
        elif b.psm == gs.PSMCT24:
            rgb = np.frombuffer(raw, np.uint8).reshape(b.height, b.width, 3)
            rgba = np.dstack([rgb, np.full(rgb.shape[:2], 0x80, np.uint8)])
        else:
            rgba = gs.expand16(raw).reshape(b.height, b.width, 4)
        return Image(self.name, rgba, b.psm)


def rasters(buf):
    """Every readable raster of a TXD/RFD container."""
    out = []
    for c in container.parse(buf):
        if c.ext == "rst":
            try:
                out.append(Raster(buf, c))
            except (TextureError, struct.error, IndexError):
                pass
    return out


def level_texture(buf):
    """First image of a level texture file."""
    for r in rasters(buf):
        if r.image is not None:
            return r.decode()
    raise TextureError("no image in this texture file")


class MaterialTable:
    """Texture slots of a character, as the game builds them when it uploads the TXD.

    Every ``rst`` or ``ipu`` chunk takes the next slot, except rasters whose mask has
    the bit of the current variant (detail level) set. A raster without an image reuses
    the picture of its ``parent`` chunk with its own palette."""

    def __init__(self, buf, variant=0):
        self.slots = []
        by_index = {}
        for c in container.parse(buf):
            if c.ext == "ipu":
                self.slots.append(None)
                continue
            if c.ext != "rst":
                continue
            try:
                r = Raster(buf, c)
            except (TextureError, struct.error, IndexError):
                self.slots.append(None)
                continue
            by_index[c.index] = r
            if not (r.variant_mask >> variant) & 1:
                self.slots.append(r)
        self._by_index = by_index
        self._images = {}

    def __len__(self):
        return len(self.slots)

    def image(self, slot):
        """Decoded image of a slot, or None when it has none."""
        if not 0 <= slot < len(self.slots) or self.slots[slot] is None:
            return None
        if slot not in self._images:
            r = self.slots[slot]
            try:
                if r.image is not None:
                    im = r.decode()
                else:
                    source = self._by_index.get(r.parent)
                    if source is None or source.image is None or r.palette is None:
                        return None
                    im = source.decode((r.buf, r.palette))
                    im.name = r.name
            except (TextureError, ValueError, IndexError):
                im = None
            self._images[slot] = im
        return self._images[slot]

    def environment_slot(self, number=1):
        """Slot of the ``number``-th reflection map (1-based), or None."""
        first = next((i for i, r in enumerate(self.slots) if r is not None and r.is_environment), None)
        if first is None or number < 1 or first + number - 1 >= len(self.slots):
            return None
        return first + number - 1

    def entry_index(self, slot):
        """Container chunk index of the raster occupying ``slot``, or None."""
        if not 0 <= slot < len(self.slots) or self.slots[slot] is None:
            return None
        return self.slots[slot].index

    def slot_of_entry(self, entry_index):
        """First material slot referencing container chunk ``entry_index``, or None."""
        for i, r in enumerate(self.slots):
            if r is not None and r.index == entry_index:
                return i
        return None


# -- TIM2 family --------------------------------------------------------------

def tim2(buf, offset=0, name="tim"):
    """First picture of a TIM2/TIM3/TIM4 blob."""
    if buf[offset:offset + 3] != b"TIM" or buf[offset + 3:offset + 4] not in b"234":
        raise TextureError("not a TIM2 image")
    head = offset + (0x80 if buf[offset + 5] else 0x10)
    _total, clut_size, image_size, header, colours = struct.unpack_from("<IIIHH", buf, head)
    clut_type, kind = buf[head + 0x12], buf[head + 0x13]
    width, height = struct.unpack_from("<HH", buf, head + 0x14)
    psm = {1: gs.PSMCT16, 2: gs.PSMCT24, 3: gs.PSMCT32, 4: gs.PSMT4, 5: gs.PSMT8}.get(kind)
    if psm is None or not width or not height:
        raise TextureError("unsupported TIM2 picture type %d" % kind)
    start = head + header
    raw = buf[start:start + width * height * gs.BITS[psm] // 8]
    if gs.BITS[psm] > 8:
        if psm == gs.PSMCT32:
            rgba = np.frombuffer(raw, np.uint8).reshape(height, width, 4).copy()
        elif psm == gs.PSMCT24:
            rgb = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
            rgba = np.dstack([rgb, np.full((height, width), 0x80, np.uint8)])
        else:
            rgba = gs.expand16(raw).reshape(height, width, 4)
        return Image(name, rgba, psm)
    clut = start + image_size
    if colours == 16 and clut_size > 64 and not any(buf[clut:clut + 64]):
        clut += clut_size - 64                          # 16-colour palettes sit at the end
    if clut_type & 0x3F == 3:
        table = gs.palette32(buf[clut:clut + colours * 4], colours)
    else:
        table = gs.expand16(buf[clut:clut + colours * 2])
    if psm == gs.PSMT8:
        index = gs.indices8(raw, width, height, width >= 128 and height >= 64)
    else:
        index = gs.indices4(raw, width, height, False)
    return Image(name, table[np.minimum(index, len(table) - 1)], psm)
