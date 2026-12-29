# SPDX-License-Identifier: GPL-3.0-or-later
"""RFD / TXD containers: a small directory of named, typed chunks."""
import struct


class Chunk:
    __slots__ = ("index", "name", "ext", "offset", "end")

    def __init__(self, index, name, ext, offset, end):
        self.index, self.name, self.ext, self.offset, self.end = index, name, ext, offset, end

    @property
    def payload(self):
        """Offset of the chunk data. Every chunk starts with name[8], ext[4], size[4]."""
        return self.offset + 0x10

    def __repr__(self):
        return "<%s.%s @%#x>" % (self.name, self.ext, self.offset)


def _text(raw):
    return raw.split(b"\0")[0].decode("latin-1").strip()


def is_container(data):
    return len(data) >= 0x14 and data[8:12] in (b"rfd\0", b"txd\0")


def parse(data):
    """Chunks of an RFD/TXD container, in file order; [] when ``data`` is not one."""
    if not is_container(data):
        return []
    count = struct.unpack_from("<H", data, 0x10)[0]
    if 0x14 + 4 * count > len(data):
        return []
    offsets = struct.unpack_from("<%dI" % count, data, 0x14)
    # The size field at +0x0c is not reliable: a chunk ends where the next one starts.
    bounds = sorted({o for o in offsets if o + 0x10 <= len(data)} | {len(data)})
    following = dict(zip(bounds, bounds[1:]))
    chunks = []
    for i, off in enumerate(offsets):
        if off + 0x10 > len(data):
            continue
        chunks.append(Chunk(i, _text(data[off:off + 8]), _text(data[off + 8:off + 12]),
                            off, following.get(off, len(data))))
    return chunks
