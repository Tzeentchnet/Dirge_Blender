# SPDX-License-Identifier: GPL-3.0-or-later
"""Facial expressions of an imported model: one number on the armature data picks the picture.

The number is a custom property with named choices, so it can be keyed and edited like any other, also
without the add-on. It sits on the armature data and not on the object: face keys get an action
of their own and stay when the body plays another clip."""
import json
import math

from .. import names
from . import common

EXPRESSION, RUNS = "dirge_expression", "dirge_expression_runs"
PATH = '["%s"]' % EXPRESSION
AUTOMATIC, NEUTRAL = 0, 1              # any other picture is its tile in the atlas + 1
TICKS_PER_SECOND = 60


def install(armature, key, face):
    """Add the property for a ``tad.Face`` to the armature data."""
    items, runs, used = [], [], set()

    def unique(text):
        found, number = text, 1
        while found in used:
            number += 1
            found = "%s %d" % (text, number)
        used.add(found)
        return found

    if any(r.autoplay for r in face.runs):
        items.append(("auto", unique("Automatic"), "Play the idle animation of the game, such as blinking", 0, AUTOMATIC))
    items.append(("neutral", unique("Neutral"), "The face without any animation", 0, NEUTRAL))
    for picture in face.pictures:
        label = names.expression(key, picture.run.name)
        if label == names.BLINK:
            label = "Eyes Closed" if picture.farthest else "Eyes Half Closed"
        elif label == names.ANIMATION:
            label = "Picture"
        name = picture.run.name
        if len(picture.run.steps) > 1:
            name += "_%d" % (picture.key + 1)
        items.append((name, unique(label), "Picture %d of the animation %s" % (picture.key + 1, picture.run.name),
                      0, picture.tile + 1))
    used.clear()
    for run in face.runs:
        steps = [(tick, face.stands_for[tile] + 1) for tick, tile in run.steps]
        if len({number for _tick, number in steps}) > 1:
            runs.append({"name": run.name, "label": unique(names.expression(key, run.name)),
                         "frames": run.frames, "steps": steps})
    data = armature.data
    data[EXPRESSION] = items[0][4]
    data.id_properties_ui(EXPRESSION).update(
        items=items, default=items[0][4], description="Expression of the face. Hover and press I to key it")
    data[RUNS] = json.dumps(runs)


def drive(tree, armature):
    """Let the property of an armature control the "Expression" node of a material."""
    driver = tree.driver_add('nodes["Expression"].outputs[0].default_value').driver
    driver.type = "SUM"
    target = driver.variables.new().targets[0]
    target.id_type, target.id, target.data_path = "ARMATURE", armature.data, PATH


# -- reading -------------------------------------------------------------------

def choices(armature):
    """[(name, label, description, number)] of the expressions."""
    return [(i[0], i[1], i[2], i[4]) for i in armature.data.id_properties_ui(EXPRESSION).as_dict()["items"]]


def runs(armature):
    """Animations of several pictures: dicts of name, label, frames and steps, in 60ths of a second."""
    return json.loads(armature.data.get(RUNS, "[]"))


def find(entries, name):
    """Entry of ``choices`` or ``runs`` with this name or label."""
    pairs = [((e["name"], e["label"]) if isinstance(e, dict) else e[:2], e) for e in entries]
    for known, entry in pairs:
        if name.lower() in (k.lower() for k in known):
            return entry
    raise ValueError("No expression %r. There are: %s" % (name, "; ".join(label for (_n, label), _e in pairs)))


def current(armature):
    return armature.data[EXPRESSION]


def channel_bag(data, make=False):
    """Where the keys of the face are, or None. ``make`` adds an action for them if there is none."""
    animation = data.animation_data
    if animation is None or animation.action is None or animation.action_slot is None:
        if not make:
            return None
        action, slot, bag = common.new_action(data.name + "_face", "ARMATURE", data.name)
        action.use_fake_user = True
        common.assign_action(data, action, slot)
        return bag
    for layer in animation.action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(animation.action_slot, ensure=make)
            if bag:
                return bag
    return None


def _curve(data):
    """(channel bag, curve) of the property; the curve is None when nothing is keyed."""
    bag = channel_bag(data)
    return bag, bag.fcurves.find(PATH) if bag else None


def number_at(armature, frame):
    curve = _curve(armature.data)[1]
    if curve is None or not len(curve.keyframe_points):
        return armature.data[EXPRESSION]
    return int(round(curve.evaluate(frame)))


# -- keys ----------------------------------------------------------------------

def show(armature, number):
    armature.data[EXPRESSION] = number
    armature.data.update_tag()


def refresh(armature, frame):
    """Show what is keyed at a frame."""
    show(armature, number_at(armature, frame))


def key(armature, numbers):
    """Key expressions, given as {frame: number}. Each holds until the next key.
    Call ``refresh`` afterwards."""
    data = armature.data
    channel_bag(data, make=True)
    for frame, number in sorted(numbers.items()):
        data[EXPRESSION] = number
        data.keyframe_insert(PATH, frame=frame, group="Expression")


def choose(armature, number, frame, _blend):
    """Key one expression. Pictures change at once, so there is nothing to blend."""
    key(armature, {frame: number})


def play(armature, run, frame, fps, repeat=1):
    """Key a whole animation, such as a blink, from ``frame`` on. Returns the frame it ends at.

    Where the animation shows the neutral face, the expression from before stays, so an angry
    face can blink. A neutral beginning is left out. At the end comes back what was keyed there."""
    before = number_at(armature, frame)
    if before == next(number for _tick, number in run["steps"] if number != NEUTRAL):
        before = number_at(armature, frame - 1)            # it was played here already
    line = [(tick + turn * run["frames"], before if number == NEUTRAL else number)
            for turn in range(repeat) for tick, number in run["steps"]]
    line.append((repeat * run["frames"], before))
    while len(line) > 1 and line[0][1] == before:
        line.pop(0)
    begin, numbers, last = line[0][0], {}, None
    for tick, number in line:
        if number != last:                                 # on whole frames, a picture starts late or on time
            numbers[frame + math.ceil((tick - begin) * fps / TICKS_PER_SECOND - 1e-6)] = number
        last = number
    end = max(numbers)
    numbers[end] = number_at(armature, end)
    curve = _curve(armature.data)[1]
    if curve is not None:
        for at in [p.co.x for p in curve.keyframe_points if frame <= p.co.x <= end]:
            curve.keyframe_points.remove(next(p for p in curve.keyframe_points if p.co.x == at))
    if curve is None or not any(p.co.x < frame for p in curve.keyframe_points):
        numbers[frame - 1] = before                        # the first key also counts for all frames before it
    key(armature, numbers)
    return end


def clear(armature, frame=None):
    """Remove the key at a frame, or all keys. Returns whether there was one."""
    data = armature.data
    bag, curve = _curve(data)
    if curve is None:
        return False
    if frame is not None:
        point = next((p for p in curve.keyframe_points if abs(p.co.x - frame) < 0.5), None)
        if point is None:
            return False
        curve.keyframe_points.remove(point)
        if len(curve.keyframe_points):
            return True
    bag.fcurves.remove(curve)
    show(armature, choices(armature)[0][3])
    return True
