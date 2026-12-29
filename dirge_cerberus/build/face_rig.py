# SPDX-License-Identifier: GPL-3.0-or-later
"""Ready-made expressions of models whose faces have bones, as sliders from 0 to 1.

Every expression is a pose in one action. Constraints on the bones of the face put it over
whatever clip the body plays, as far as its slider says. The sliders are custom properties of the
armature data, so face keys have an action of their own and work without the add-on.

The helpers have the names of those in ``expression``, which does the same for pictures of eyes."""
import json

import numpy as np

from .. import faces
from . import common, expression

FACE = "dirge_face"
AUTOMATIC = ""                         # no expression: the face of the clip
HOLD = "MOVING_HOLD"                   # keys that only keep an expression until the next one fades in
BLINK = [[0, 0.0], [4, 1.0], [8, 1.0], [14, 0.0]]          # in 60ths of a second, as in the cutscenes
BLINK_LENGTH = 24


class _Poses:
    """Single poses, one per frame, that ``character.build_action`` takes for a clip."""
    cloth_flag = 0

    def __init__(self, name, poses):
        self.name, self.bones, self.frames = name, len(poses[0][0]), len(poses)
        times = np.arange(self.frames)
        self.translation, self.rotation, self.scale = (
            [(times, np.array([p[part][b] for p in poses], float)) for b in range(self.bones)] for part in range(3))


def install(armature, catalog, key, skeleton, build_action):
    """Add the expressions of a model to its armature, where there are some and the disc has their clips."""
    face = faces.FACES.get(key)
    clips, found, poses = {}, [], []
    for pose in (*face.poses, face.blink) if face else ():
        source = pose.code, pose.clip
        if source not in clips:
            clips[source] = catalog.clip(*source)
        clip = clips[source]
        if clip is not None and clip.bones == skeleton.count and pose.frame < clip.frames:
            found.append(pose)
            poses.append(clip.pose(pose.frame, skeleton))
    if not found:
        return
    action, slot = build_action(armature, skeleton, _Poses(key, poses), key + "_expressions", bones=face.bones)
    data = armature.data
    for number, pose in enumerate(found, 1):
        name = "face_" + pose.name
        data[name] = 0.0
        data.id_properties_ui(name).update(min=0.0, max=1.0, default=0.0, subtype="FACTOR", description=(
            "%s, from frame %d of the cutscene clip %s" % (pose.label, pose.frame + 1, pose.clip)))
        for bone in pose.bones or face.bones:
            constraint = armature.pose.bones["bone_%03d" % bone].constraints.new("ACTION")
            constraint.name = pose.label
            constraint.show_expanded = False
            constraint.mix_mode = "REPLACE"
            constraint.use_eval_time = True
            constraint.action, constraint.action_slot = action, slot
            constraint.frame_start = constraint.frame_end = number
            driver = constraint.driver_add("influence").driver
            driver.type = "SUM"
            target = driver.variables.new().targets[0]
            target.id_type, target.id, target.data_path = "ARMATURE", data, _path(name)
    data[FACE] = json.dumps({
        "poses": [[p.name, p.label, "From the cutscene clip " + p.clip, "face_" + p.name] for p in found if p is not face.blink],
        "runs": [{"name": p.name, "label": p.label, "property": "face_" + p.name, "frames": BLINK_LENGTH, "keys": BLINK}
                 for p in found if p is face.blink]})


def _path(name):
    return '["%s"]' % name


# -- reading -------------------------------------------------------------------

def choices(armature):
    """[(name, label, description, property)] of the expressions."""
    first = "auto", "Automatic", "The face moves as in the animation that the body plays", AUTOMATIC
    return [first] + [tuple(p) for p in json.loads(armature.data[FACE])["poses"]]


def runs(armature):
    return json.loads(armature.data[FACE])["runs"]


def sliders(armature):
    """[(label, data path)] of all sliders, for the panel."""
    return ([(label, _path(name)) for _n, label, _d, name in choices(armature)[1:]]
            + [(r["label"], _path(r["property"])) for r in runs(armature)])


def _names(armature):
    return [c[3] for c in choices(armature)[1:]]


def current(armature):
    """Property of the expression that shows most, or AUTOMATIC."""
    best = max(_names(armature), key=lambda n: armature.data[n], default=AUTOMATIC)
    return best if best and armature.data[best] > 0.5 else AUTOMATIC


def _curves(armature):
    """{property: curve} of what is keyed."""
    bag = expression.channel_bag(armature.data)
    found = {n: bag.fcurves.find(_path(n)) for n in _names(armature) + [r["property"] for r in runs(armature)]} if bag else {}
    return {n: c for n, c in found.items() if c is not None and len(c.keyframe_points)}


# -- keys ----------------------------------------------------------------------

def show(armature, chosen):
    for name in _names(armature):
        armature.data[name] = float(name == chosen)
    armature.data.update_tag()


def refresh(armature, frame):
    """Show what is keyed at a frame."""
    for name, curve in _curves(armature).items():
        armature.data[name] = curve.evaluate(frame)
    armature.data.update_tag()


def _insert(curve, frame, value, kind="KEYFRAME"):
    point = curve.keyframe_points.insert(frame, value, options={"FAST"}, keyframe_type=kind)
    point.type, point.interpolation = kind, "BEZIER"
    point.handle_left_type = point.handle_right_type = "AUTO_CLAMPED"


def _remove(curve, unwanted):
    points = curve.keyframe_points
    for at in [p.co.x for p in points if unwanted(p)]:
        points.remove(next(p for p in points if p.co.x == at), fast=True)


def _finish(curve):
    """Let the keys that only hold follow the expression before them, or the first one if there is none."""
    curve.update()
    value = curve.keyframe_points[0].co.y
    for point in curve.keyframe_points:
        if point.type == HOLD:
            point.co.y = value
        value = point.co.y
    curve.update()


def _before(curve, frame):
    """(frame, value) of the expression that a new one at ``frame`` replaces."""
    earlier = [p for p in curve.keyframe_points if p.type != HOLD and p.co.x < frame]
    return tuple(earlier[-1].co) if earlier else (-np.inf, curve.keyframe_points[0].co.y)


def choose(armature, chosen, frame, blend):
    """Key an expression so that it is complete at ``frame``. It holds until the next one, and
    fades in over the last ``blend`` frames before it."""
    bag = expression.channel_bag(armature.data, make=True)
    for name in _names(armature):
        curve = bag.fcurves.find(_path(name)) or bag.fcurves.new(_path(name), group_name="Expression")
        points = curve.keyframe_points
        last, before = _before(curve, frame) if len(points) else (-np.inf, armature.data[name])
        _remove(curve, lambda p: last < p.co.x <= frame)
        if frame - max(blend, 1) > last:
            _insert(curve, frame - max(blend, 1), before, HOLD)
        _insert(curve, frame, float(name == chosen))
        _finish(curve)


def play(armature, run, frame, fps, repeat=1):
    """Key a blink over whatever the face does, from ``frame`` on. Returns the frame it ends at."""
    bag, path = expression.channel_bag(armature.data, make=True), _path(run["property"])
    curve = bag.fcurves.find(path) or bag.fcurves.new(path, group_name="Expression")
    keys = {}
    for turn in range(repeat):
        for tick, value in run["keys"]:
            at = frame + round((tick + turn * run["frames"]) * fps / expression.TICKS_PER_SECOND)
            keys[max(at, max(keys, default=at - 1) + 1)] = value
    end = max(keys)
    for blink in _blinks(curve):
        if blink[0] < end and blink[-1] > frame:
            _remove(curve, lambda p: p.co.x in blink)
    for at, value in keys.items():
        _insert(curve, at, value)
    _finish(curve)
    return end


def _blinks(curve):
    """Frames of the keys of each blink. Between two of them the slider stays at 0."""
    out, value = [], 0.0
    for point in curve.keyframe_points:
        if not out or point.co.y == value == 0:
            out.append([])
        out[-1].append(point.co.x)
        value = point.co.y
    return out


def clear(armature, frame=None):
    """Remove the expression and the blink at a frame, or all keys. Returns whether there were any."""
    bag, found = expression.channel_bag(armature.data), False
    blinking = {r["property"] for r in runs(armature)}
    for name, curve in _curves(armature).items():
        points = curve.keyframe_points
        if frame is None:
            _remove(curve, lambda p: True)
            found = True
        elif name in blinking:
            for blink in [b for b in _blinks(curve) if b[0] <= frame <= b[-1]]:
                _remove(curve, lambda p: p.co.x in blink)
                found = True
        else:
            here = next((p.co.x for p in points if p.type != HOLD and abs(p.co.x - frame) < 0.5), None)
            if here is not None:                           # the one before now holds until the next fades in
                last, before = _before(curve, here)
                _remove(curve, lambda p: last < p.co.x <= here)
                _insert(curve, here, before, HOLD)
                _finish(curve)
                if any(p.co.x > here for p in points) and next(p for p in points if p.co.x > here).type == HOLD:
                    _remove(curve, lambda p: p.co.x == here)
                found = True
        if any(p.type != HOLD for p in points):
            _finish(curve)
        else:
            bag.fcurves.remove(curve)
            armature.data[name] = 0.0
    armature.data.update_tag()
    return found
