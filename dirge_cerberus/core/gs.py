# SPDX-License-Identifier: GPL-3.0-or-later
"""PlayStation 2 GS pixel storage: deswizzling and palettes.

Large paletted textures are uploaded to video memory as if they were 32-bit
images (four or eight texels per word) and then sampled as 8- or 4-bit ones. The
file therefore holds the *transfer* order. Undoing it means: find the word a texel
is read from, then find which word of the file was written there.

Block and column orders are the documented GS memory layout.
"""
from functools import lru_cache

import numpy as np

PSMCT32, PSMCT24, PSMCT16, PSMCT16S = 0x00, 0x01, 0x02, 0x0A
PSMT8, PSMT4, PSMT8H, PSMT4HL, PSMT4HH = 0x13, 0x14, 0x1B, 0x24, 0x2C

BITS = {PSMCT32: 32, PSMCT24: 24, PSMCT16: 16, PSMCT16S: 16,
        PSMT8: 8, PSMT8H: 8, PSMT4: 4, PSMT4HL: 4, PSMT4HH: 4}


def _interleave(value, bits, step, first):
    out = np.zeros_like(value)
    for b in range(bits):
        out |= ((value >> b) & 1) << (first + b * step)
    return out


def _words32(x, y, width):
    """Word address of 32-bit pixel (x, y) in a buffer ``width`` pixels wide."""
    page = (x // 64) + (y // 32) * max(1, width // 64)
    bx, by = (x % 64) // 8, (y % 32) // 8
    block = _interleave(bx, 3, 2, 0) | _interleave(by, 2, 2, 1)
    cx, cy = x % 8, y % 8
    column = (cy // 2) * 16 + (cx & 1) + (cx >> 1) * 4 + (cy & 1) * 2
    return page * 2048 + block * 64 + column


def _nibbles4(x, y, width):
    """Nibble address of 4-bit pixel (x, y) in a buffer ``width`` pixels wide."""
    page = (x // 128) + (y // 128) * max(1, (width + 127) // 128)
    bx, by = (x % 128) // 32, (y % 128) // 16
    block = _interleave(bx, 2, 2, 1) | _interleave(by, 3, 2, 0)
    cx, cy = x % 32, y % 16
    column = cy // 4
    row = cy % 4
    # Rows 2 and 3 of even columns (0 and 1 of odd ones) are shifted by half a tile.
    swapped = ((row >= 2) ^ ((column & 1) == 1)).astype(np.int64)
    tile = ((cx % 8) + 4 * swapped) % 8
    word = (tile >> 1) * 4 + (tile & 1) + (row & 1) * 2          # 32-bit word inside the column
    nibble = (cx // 8) * 2 + (row >> 1)                          # which nibble of that word
    return page * 16384 + block * 512 + column * 128 + word * 8 + nibble


@lru_cache(maxsize=64)
def _map8(width, height):
    y, x = np.mgrid[0:height, 0:width]
    block = (y & ~0xF) * width + (x & ~0xF) * 2
    swap = (((y + 2) >> 2) & 1) * 4
    row = (((y & ~3) >> 1) + (y & 1)) & 7
    column = row * width * 2 + ((x + swap) & 7) * 4
    byte = ((y >> 1) & 1) + ((x >> 2) & 2)
    return (block + column + byte).ravel()


@lru_cache(maxsize=64)
def _map4(width, height):
    """Source nibble of every texel, or None when the size does not tile."""
    words = width * height // 8
    wc = width // 2 if height >= 128 else height // 2
    if wc < 1 or words % wc:
        return None
    hc = words // wc
    ty, tx = np.mgrid[0:hc, 0:wc]
    pages = ((width + 127) // 128) * ((height + 127) // 128)
    inverse = np.full(pages * 2048, -1, np.int64)
    address = _words32(tx.ravel(), ty.ravel(), wc)
    if address.max() >= inverse.size:
        return None
    inverse[address] = np.arange(wc * hc)
    y, x = np.mgrid[0:height, 0:width]
    nibble = _nibbles4(x.ravel(), y.ravel(), width)
    if (nibble >> 3).max() >= inverse.size:
        return None
    source = inverse[nibble >> 3]
    if source.min() < 0:
        return None
    return source * 8 + (nibble & 7)


def unpack_nibbles(raw):
    raw = np.frombuffer(raw, np.uint8)
    out = np.empty(raw.size * 2, np.uint8)
    out[0::2], out[1::2] = raw & 15, raw >> 4
    return out


def indices8(raw, width, height, swizzled):
    data = np.frombuffer(raw, np.uint8, width * height)
    if swizzled and width % 16 == 0 and height % 4 == 0:
        data = data[_map8(width, height)]
    return data.reshape(height, width)


def indices4(raw, width, height, swizzled):
    data = unpack_nibbles(raw[:width * height // 2])
    if swizzled:
        order = _map4(width, height)
        if order is not None:
            data = data[order]
    return data.reshape(height, width)


def expand16(raw):
    """RGBA5551 -> RGBA8. Alpha is reported in GS units (0x80 = opaque)."""
    v = np.frombuffer(raw, "<u2").astype(np.uint16)
    out = np.empty((v.size, 4), np.uint8)
    for i in range(3):
        c = (v >> (5 * i)) & 31
        out[:, i] = (c << 3) | (c >> 2)
    out[:, 3] = 0x80
    return out


def palette32(raw, colours):
    """32-bit palette, with the CSM1 reorder that 256-colour palettes need."""
    pal = np.frombuffer(raw, np.uint8, colours * 4).reshape(colours, 4)
    if colours == 256:
        order = np.arange(256)
        middle = order & 0x18
        order = np.where(middle == 0x08, order + 8, np.where(middle == 0x10, order - 8, order))
        pal = pal[order]
    return pal
