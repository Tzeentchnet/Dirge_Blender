# SPDX-License-Identifier: GPL-3.0-or-later
"""Ready-made expressions for models whose faces are moved by bones.

The game has no list of expressions for them, only cutscene clips. These moments were picked by
looking at the clips; the poses themselves are read from the disc when the model is imported."""


class Pose:
    """A frame of the clip ``clip`` in the file ``code``. ``bones`` limits it to a part of the face."""

    def __init__(self, name, label, code, clip, frame, bones=None):
        self.name, self.label, self.code, self.clip, self.frame, self.bones = name, label, code, clip, frame, bones


class Face:
    """``bones``: what an expression poses. ``blink``: a pose of the lids alone, for blinking."""

    def __init__(self, bones, poses, blink):
        self.bones, self.poses, self.blink = tuple(bones), tuple(poses), blink


FACES = {
    # Shelke. Bone 11 carries the face; 31 and 32 are the eyes, which stay free to look around.
    "n013": Face([b for b in range(12, 40) if b not in (31, 32)], [
        Pose("neutral", "Neutral", 0x0C28A43B, "cr803sk", 498),
        Pose("smile", "Smile", 0x0C48840A, "md503sk", 12),
        Pose("grin", "Grin", 0x0C44C401, "md204sk", 180),
        Pose("smile_closed", "Smile, Eyes Closed", 0x0C48840F, "md502sk", 498),
        Pose("sad", "Sad", 0x0C28A448, "cr805sk", 750),
        Pose("angry", "Angry", 0x0C06447A, "km404sk", 78),
        Pose("glare", "Glare", 0x0C1CC420, "wrc13sk", 0),
        Pose("shout", "Shout", 0x0C334408, "bl210sk", 228),
        Pose("cry_out", "Cry Out", 0x0C28A41B, "cr612sk", 378),
        Pose("pained", "Pained", 0x0C334408, "bl210sk", 162),
        Pose("surprised", "Surprised", 0x0C28A420, "cr619sk", 936),
        Pose("eyes_closed", "Eyes Closed", 0x0C28A441, "cra03sk", 234),
    ], Pose("blink", "Blink", 0x0C28A441, "cra03sk", 234, (34, 35, 38, 39))),
}
