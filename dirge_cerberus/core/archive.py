# SPDX-License-Identifier: GPL-3.0-or-later
"""Disc image and KEL archive access.

The game keeps every asset in one blob, ``KEL.DAT``, indexed by ``FILELIST.BIN``.
Both are read straight out of the ISO, so nothing has to be extracted first.
A folder that holds loose ``FILELIST.BIN`` + ``KEL.DAT`` copies works as well.
"""
import os
import re
import struct
import zlib
from collections import OrderedDict

SECTOR = 0x800
PROGRAM = re.compile(r"(SLUS|SLES|SLPM|SLPS|SCES|SCUS|SLKA)_\d{3}\.\d{2}")     # name of the game's program


class ArchiveError(Exception):
    """The source is not a readable Dirge of Cerberus disc or archive."""


class _Slice:
    """A byte range of a file on disk (one file inside the ISO)."""

    def __init__(self, path, start, size):
        self.path, self.start, self.size = path, start, size

    def read(self, offset, length):
        if offset < 0 or length < 0 or offset + length > self.size:
            raise ArchiveError("read past the end of %s" % os.path.basename(self.path))
        with open(self.path, "rb") as f:
            f.seek(self.start + offset)
            data = f.read(length)
        if len(data) != length:
            raise ArchiveError("%s is truncated" % os.path.basename(self.path))
        return data


def iso_files(path):
    """{upper-case path without version suffix: (byte offset, size)} of an ISO 9660 image."""
    out = {}
    with open(path, "rb") as f:
        f.seek(16 * SECTOR)
        pvd = f.read(SECTOR)
        if len(pvd) < SECTOR or pvd[1:6] != b"CD001":
            raise ArchiveError("not an ISO 9660 image: %s" % path)

        def walk(lba, size, prefix, depth):
            if depth > 8 or size > 1 << 24:
                return
            f.seek(lba * SECTOR)
            data = f.read((size + SECTOR - 1) // SECTOR * SECTOR)
            pos = 0
            while pos < min(size, len(data)):
                length = data[pos]
                if length == 0:                       # records never cross a sector
                    pos = (pos // SECTOR + 1) * SECTOR
                    continue
                extent = struct.unpack_from("<I", data, pos + 2)[0]
                fsize = struct.unpack_from("<I", data, pos + 10)[0]
                flags = data[pos + 25]
                nlen = data[pos + 32]
                name = data[pos + 33:pos + 33 + nlen]
                if name not in (b"\0", b"\1"):
                    text = prefix + name.decode("latin-1").split(";")[0].upper()
                    if flags & 2:
                        walk(extent, fsize, text + "/", depth + 1)
                    else:
                        out[text] = (extent * SECTOR, fsize)
                pos += length

        walk(struct.unpack_from("<I", pvd, 158)[0], struct.unpack_from("<I", pvd, 166)[0], "", 0)
    return out


class Entry:
    """One archive member. ``code`` is the 32-bit file code, ``path`` its virtual path or ''."""
    __slots__ = ("code", "sector", "size", "packed", "path")

    def __init__(self, code, sector, size, packed, path):
        self.code, self.sector, self.size, self.packed, self.path = code, sector, size, packed, path

    def __repr__(self):
        return "<Entry %08x %s %d>" % (self.code, self.path or "-", self.size)


class Archive:
    """Random access to KEL.DAT by file code."""

    CACHE_BYTES = 64 << 20

    def __init__(self, source):
        self.source = source
        self.serial = ""
        self._program = None
        if os.path.isdir(source):
            flist, kel = self._open_folder(source)
        else:
            flist, kel = self._open_iso(source)
        self._kel = kel
        self.entries = self._parse_filelist(flist.read(0, flist.size), kel.size)
        self._cache = OrderedDict()
        self._cached = 0

    # -- opening -------------------------------------------------------------
    def _open_iso(self, path):
        files = iso_files(path)
        flist = kel = None
        for name, (off, size) in files.items():
            base = name.rsplit("/", 1)[-1]
            if base == "FILELIST.BIN":
                flist = _Slice(path, off, size)
            elif base == "KEL.DAT":
                kel = _Slice(path, off, size)
            elif PROGRAM.fullmatch(base):
                self.serial = base.replace("_", "-").replace(".", "")
                self._program = _Slice(path, off, size)
        if flist is None or kel is None:
            raise ArchiveError("FILELIST.BIN / KEL.DAT not found: not a Dirge of Cerberus disc")
        return flist, kel

    def _open_folder(self, path):
        found = {}
        for root, _dirs, names in os.walk(path):
            for n in names:
                if n.upper() in ("FILELIST.BIN", "KEL.DAT"):
                    found.setdefault(n.upper(), os.path.join(root, n))
                elif PROGRAM.fullmatch(n.upper()) and self._program is None:
                    file = os.path.join(root, n)
                    self._program = _Slice(file, 0, os.path.getsize(file))
        if len(found) != 2:
            raise ArchiveError("folder needs both FILELIST.BIN and KEL.DAT: %s" % path)
        return tuple(_Slice(p, 0, os.path.getsize(p)) for p in (found["FILELIST.BIN"], found["KEL.DAT"]))

    # -- index ---------------------------------------------------------------
    @staticmethod
    def _parse_filelist(data, kel_size):
        try:
            info_off, text_off, count = struct.unpack_from("<III", data, 0)
            chunks = []
            for i in range((text_off - info_off) // 12):
                usize, csize, pos = struct.unpack_from("<III", data, info_off + 12 * i)
                text = zlib.decompress(data[text_off + pos:text_off + pos + csize])
                if len(text) != usize:
                    raise ArchiveError("FILELIST.BIN chunk %d has the wrong size" % i)
                chunks.append(text)
            entries = OrderedDict()
            for i in range(count):
                code, chunk, pos = struct.unpack_from("<IHH", data, 12 + 8 * i)
                text = chunks[chunk]
                end = pos
                while end < len(text) and text[end] not in (0, 10):
                    end += 1
                parts = text[pos:end].decode("latin-1").split(":")
                sector, size, packed = (int(p, 16) for p in parts[:3])
                if sector * SECTOR + packed > kel_size:
                    raise ArchiveError("entry %08x lies outside KEL.DAT" % code)
                entries[code] = Entry(code, sector, size, packed, parts[3].strip() if len(parts) > 3 else "")
        except (struct.error, zlib.error, IndexError, ValueError) as e:
            raise ArchiveError("FILELIST.BIN is not in the expected format (%s)" % e)
        return entries

    # -- data ----------------------------------------------------------------
    def __contains__(self, code):
        return code in self.entries

    def read(self, code):
        """Decompressed bytes of a member."""
        if code in self._cache:
            self._cache.move_to_end(code)
            return self._cache[code]
        e = self.entries.get(code)
        if e is None:
            raise ArchiveError("file %08x is not in the archive" % code)
        data = self._kel.read(e.sector * SECTOR, e.packed)
        if e.packed != e.size:
            try:
                data = zlib.decompress(data)
            except zlib.error as x:
                raise ArchiveError("file %08x does not decompress (%s)" % (code, x))
        self._cache[code] = data
        self._cached += len(data)
        while self._cached > self.CACHE_BYTES and len(self._cache) > 1:
            _c, old = self._cache.popitem(last=False)
            self._cached -= len(old)
        return data

    def program(self):
        """The game's program, or nothing if the source is a folder without it."""
        return self._program.read(0, self._program.size) if self._program else b""

    def head(self, code, length=0x400):
        """The first bytes of a member, without unpacking all of it."""
        if code in self._cache:
            return self._cache[code][:length]
        e = self.entries[code]
        if e.packed == e.size:
            return self._kel.read(e.sector * SECTOR, min(length, e.size))
        raw = self._kel.read(e.sector * SECTOR, min(e.packed, length + 1024))
        try:
            return zlib.decompressobj().decompress(raw, length)
        except zlib.error:
            return b""
