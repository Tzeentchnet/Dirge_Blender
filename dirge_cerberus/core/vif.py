# SPDX-License-Identifier: GPL-3.0-or-later
"""Reader for the PlayStation 2 VIF command streams that wrap all geometry."""
import struct

import numpy as np

STCYCL, STMOD, MSCNT = 0x01, 0x05, 0x17
STMASK, STROW, STCOL = 0x20, 0x30, 0x31
_ONE_WORD = {0x00, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x10, 0x11, 0x13, 0x14, 0x15}
_DTYPE = {0: ("<f4", 4), 1: ("<i2", 2), 2: ("i1", 1)}


class Unpack:
    """One UNPACK: ``data`` is an array [stored vectors, components]."""
    __slots__ = ("components", "bits", "address", "count", "cycle", "data", "offset")


def walk(buf, start, end, dma_tags=True):
    """Yield (command, argument) from ``start``; the argument is an Unpack for UNPACKs,
    the immediate for one-word commands. Stops at the first word that is not VIF code.

    ``dma_tags``: the stream may hold DMA chain tags. Without it an aligned 0x2000xxxx
    word is always STMASK (skinning batches start with one)."""
    p, cl, wl = start, 1, 1
    end = min(end, len(buf))
    while p + 4 <= end:
        word = struct.unpack_from("<I", buf, p)[0]
        cmd, num, imm = (word >> 24) & 0x7F, (word >> 16) & 0xFF, word & 0xFFFF
        if cmd >= 0x60:
            u = Unpack()
            u.components, u.bits = ((cmd >> 2) & 3) + 1, (32, 16, 8, 16)[cmd & 3]
            u.address, u.cycle, u.offset = imm & 0x3FF, (cl, wl), p
            u.count = num or 256
            stored = u.count
            if cl < wl:                                   # fill mode reads fewer vectors
                stored = (u.count // wl) * cl + min(u.count % wl, cl)
            size = stored * u.components * u.bits // 8
            if p + 4 + size > len(buf):
                return
            if cmd & 3 == 3:                              # V4-5: 16-bit packed colour
                u.data = np.frombuffer(buf, "<u2", stored, p + 4)
            else:
                dtype, _ = _DTYPE[cmd & 3]
                u.data = np.frombuffer(buf, dtype, stored * u.components, p + 4)
                u.data = u.data.reshape(stored, u.components)
            yield cmd, u
            p = (p + 4 + size + 3) & ~3
        elif cmd == STCYCL:
            cl, wl = imm & 0xFF, imm >> 8
            p += 4
        elif cmd in _ONE_WORD or cmd == MSCNT:
            yield cmd, imm
            p += 4
        elif dma_tags and p & 15 == 0 and (word >> 28) & 7 in (1, 2) and imm < 64:
            p += 16 + 16 * imm                            # a DMA tag and the data it sends
        elif cmd == STMASK:
            p += 8
        elif cmd in (STROW, STCOL):
            yield cmd, np.frombuffer(buf, "<i4", 4, p + 4)
            p += 20
        else:
            return
