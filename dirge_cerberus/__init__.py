# SPDX-License-Identifier: GPL-3.0-or-later
"""Dirge of Cerberus: Final Fantasy VII importer for Blender."""
from . import operators, panels, properties

_modules = properties, operators, panels


def register():
    for module in _modules:
        module.register()


def unregister():
    for module in reversed(_modules):
        module.unregister()
