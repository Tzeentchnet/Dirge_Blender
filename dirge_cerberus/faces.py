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
    # Vincent. Bone 16 carries the face; 17 and 18 are the eyes, which stay free to look around.
    "p005": Face(range(19, 45), [
        Pose("neutral", "Neutral", 0x0C19A400, "wr401vn", 438),
        Pose("smile", "Smile", 0x0C064482, "km0509vn", 840),
        Pose("smile_closed", "Smile, Eyes Closed", 0x0C064482, "km0509vn", 750),
        Pose("sad", "Sad", 0x0C064422, "km0102vn", 126),
        Pose("angry", "Angry", 0x0C28A422, "cr621vn", 54),
        Pose("glare", "Glare", 0x0C1F4473, "sr0509vn", 288),
        Pose("shout", "Shout", 0x0C38E497, "dg210vn", 282),
        Pose("cry_out", "Cry Out", 0x0C064422, "km0102vn", 420),
        Pose("pained", "Pained", 0x0C1F446A, "sr0614vn", 108),
        Pose("surprised", "Surprised", 0x0C3F2411, "zm602vn", 708),
        Pose("eyes_closed", "Eyes Closed", 0x0C514400, "km0001vn", 534),
    ], Pose("blink", "Blink", 0x0C514400, "km0001vn", 534, (24, 25, 30, 31))),
    # Vincent as a Turk. Bone 42 carries the face; 43 and 44 are the eyes.
    "p009": Face(range(45, 73), [
        Pose("neutral", "Neutral", 0x0C226400, "sr202vn", 390),
        Pose("smile", "Smile", 0x0C578400, "cr902vn", 162),
        Pose("sad", "Sad", 0x0C190405, "zm204vn", 618),
        Pose("angry", "Angry", 0x0C578400, "cr902vn", 0),
        Pose("glare", "Glare", 0x0C190433, "wr301vn", 600),
        Pose("shout", "Shout", 0x0C578400, "cr902vn", 114),
        Pose("cry_out", "Cry Out", 0x0C190401, "zm203vn", 234),
        Pose("pained", "Pained", 0x0C19040E, "zm205vn", 408),
        Pose("surprised", "Surprised", 0x0C226400, "sr202vn", 108),
        Pose("eyes_closed", "Eyes Closed", 0x0C190433, "wr301vn", 444),
    ], Pose("blink", "Blink", 0x0C190433, "wr301vn", 444, (50, 51, 56, 57))),
    # Yuffie. Bone 27 carries the face; 49 and 50 are the eyes.
    "n002": Face([b for b in range(28, 63) if b not in (49, 50)], [
        Pose("neutral", "Neutral", 0x0C25840C, "w20207yf", 18),
        Pose("smile", "Smile", 0x0C3DE438, "zm103yf", 384),
        Pose("grin", "Grin", 0x0C2DA419, "tr601yf", 798),
        Pose("smile_closed", "Smile, Eyes Closed", 0x0C28A4C8, "crb01yf", 264),
        Pose("wink", "Wink", 0x0C25840C, "w20205yf", 174),
        Pose("sad", "Sad", 0x0C3F2483, "zm801yf", 6),
        Pose("worried", "Worried", 0x0C3F2407, "zm620yf", 168),
        Pose("angry", "Angry", 0x0C25840C, "w20206yf", 750),
        Pose("pout", "Pout", 0x0C25840C, "w20206yf", 732),
        Pose("shout", "Shout", 0x0C28A446, "cr802yf", 366),
        Pose("cry_out", "Cry Out", 0x0C25840C, "cr220yf", 12),
        Pose("pained", "Pained", 0x0C25840D, "cr402yf", 6),
        Pose("surprised", "Surprised", 0x0C25840D, "cr402yf", 18),
        Pose("shocked", "Shocked", 0x0C25840D, "w20401yf", 252),
        Pose("eyes_closed", "Eyes Closed", 0x0C3E8479, "zm502yf", 228),
    ], Pose("blink", "Blink", 0x0C3E8479, "zm502yf", 228, (33, 34, 37, 38))),
    # Shelke. Bone 11 carries the face; 31 and 32 are the eyes.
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
FACES["p014"] = FACES["p005"]          # Vincent in magenta, with the same skeleton
