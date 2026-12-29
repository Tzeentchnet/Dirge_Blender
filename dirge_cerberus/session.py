# SPDX-License-Identifier: GPL-3.0-or-later
"""The disc that is open right now. One catalogue is kept while its path stays the same."""
import os

import bpy

from .catalog import Catalog
from .core.archive import Archive, ArchiveError

_catalog = None
_stamp = None


def preferences():
    addon = bpy.context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def default_source():
    prefs = preferences()
    return prefs.source if prefs else ""


def open_disc(path):
    """Catalogue of a disc image or folder. Raises ArchiveError with a readable message."""
    global _catalog, _stamp
    path = os.path.normpath(bpy.path.abspath(path)) if path else ""
    if not path:
        raise ArchiveError("Choose the disc image of the game first")
    if not os.path.exists(path):
        raise ArchiveError("Not found: %s" % path)
    stamp = path, os.path.getmtime(path)
    if _catalog is None or stamp != _stamp:
        _catalog, _stamp = Catalog(Archive(path)), stamp
    return _catalog


def current():
    """The open catalogue, or None."""
    return _catalog


def close():
    global _catalog, _stamp
    _catalog = _stamp = None
