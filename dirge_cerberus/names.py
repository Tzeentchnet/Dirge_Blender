# SPDX-License-Identifier: GPL-3.0-or-later
"""Readable labels for the numbered files of the game.

Zone names translate the developers' own zone list (``data/zone/zonelist.txt``)."""

ZONES = {
    1: "Test zone", 8: "Test zone 2",
    121: "Test 121", 126: "Test 126", 127: "Test 127",
    128: "Kalm", 129: "Tutorial", 130: "Wasteland", 131: "Edge",
    133: "Mountain path", 134: "W.R.O. Headquarters", 135: "Scenic overlook",
    136: "Shinra Mansion", 137: "Airship", 138: "Midgar, before the final battle",
    139: "Midgar, train graveyard", 140: "Midgar, central tower", 141: "Shinra Building ruins",
    142: "Deepground 1", 143: "Mako Reactor 0 (1)", 144: "Midgar, final battle",
    145: "Inside Omega", 146: "Throne room and Nero's darkness", 147: "Lucrecia's shrine",
    148: "Shinra Mansion (flashback)", 149: "Airship, medical room", 150: "W.R.O. Headquarters 2",
    151: "Shinra Mansion, basement", 152: "Mako Reactor 0 (2)", 153: "Shinra Building, deepest level",
    154: "Deepground 2", 155: "Mako Reactor 0, exterior", 156: "Omega, summit",
    157: "Omega Weiss", 159: "Deepground 2, second half", 160: "Omega Weiss 2",
    200: "Online test map", 201: "Online: Jungle", 202: "Online: Lobby", 203: "Online: Kalm",
    204: "Online: Wasteland", 205: "Online: Sewer", 206: "Online: W.R.O.", 207: "Online: Survival",
    208: "Online: Kalm church", 209: "Online: Warehouse", 210: "Online: Bridge",
    211: "Online: Shinra Mansion", 212: "Online: Train graveyard", 213: "Online: Shinra Building ruins",
    214: "Online: In front of the reactor", 215: "Online: Azul", 216: "Online: Deepground 2",
    217: "Online: Visual lobby 2", 218: "Online: Unused 218", 219: "Online: Unused 219",
    220: "Online: Processing plant", 221: "Online: Old admin block", 222: "Online: Temple",
    223: "Online: Fort", 224: "Online: Snow mountain", 225: "Online: City",
    226: "Online: Unused 226", 227: "Online: Unused 227", 228: "Online: Unused 228",
    229: "Online: Unused 229", 230: "Online: Huge facility", 231: "Online: Battlefield ruins",
    232: "Online: Canyon", 233: "Online: Great fault", 234: "Online: Desert", 235: "Online: Plateau",
    236: "Online: Wreckage", 237: "Online: Rooftop", 238: "Online: Throne room",
    239: "Online: Train graveyard (Vincent)", 253: "Wasteland (test)", 255: "Map swap test",
}

CATEGORIES = {
    "p": ("Player", "Vincent and his other forms"),
    "n": ("Characters", "Allies, soldiers and townspeople"),
    "e": ("Enemies", "Enemies, bosses and objects that can be destroyed"),
    "w": ("Weapons", "Weapons that characters hold"),
    "m": ("Gun parts", "Frames, barrels, scopes and other parts of Vincent's guns"),
    "g": ("Props", "Items and props"),
    "o": ("Other", "Other models"),
}

# The files only hold numbers. These labels were given by looking at the models: a name where
# the character is unmistakable, otherwise a plain description.
CHARACTERS = {
    "p000": "Vincent", "p001": "Galian Beast", "p002": "Chaos (wings spread)", "p005": "Vincent (scenes)",
    "p007": "Chaos", "p009": "Vincent, Turk (scenes)", "p010": "Vincent, Turk (scenes)",
    "p012": "Vincent, narrow cape", "p013": "Vincent, Turk", "p014": "Vincent, magenta",
    "p015": "Vincent, magenta", "p100": "Vincent", "p200": "Vincent (in game)",
    "p201": "Galian Beast (in game)", "p207": "Chaos (in game)", "p213": "Vincent, Turk (in game)",
    "n000": "Reeve", "n001": "Yuffie, cloaked", "n002": "Yuffie", "n003": "Cid", "n004": "Cait Sith",
    "n005": "Reeve", "n012": "Shelke", "n013": "Shelke", "n014": "Shalua", "n015": "Lucrecia, crystal",
    "n016": "Lucrecia", "n017": "W.R.O. soldier", "n018": "W.R.O. soldier", "n020": "W.R.O. soldier",
    "n021": "W.R.O. soldier", "n022": "W.R.O. soldier", "n023": "Townsperson", "n024": "Townsperson",
    "n025": "Townsperson", "n026": "Townsperson", "n027": "Townsperson", "n028": "Townsperson",
    "n029": "Townsperson", "n030": "Townsperson", "n031": "Townsperson", "n032": "Townsperson",
    "n033": "Townsperson", "n034": "Townsperson", "n035": "W.R.O. soldier", "n036": "Reeve",
    "n037": "Yuffie", "n038": "Shalua", "n039": "Lucrecia", "n040": "Grimoire",
    "n041": "Shelke, child", "n042": "W.R.O. soldier", "n043": "W.R.O. soldier", "n044": "W.R.O. soldier",
    "n045": "W.R.O. soldier", "n051": "Shalua, no coat", "n055": "Shalua, no coat",
    "n056": "W.R.O. soldier", "n057": "W.R.O. soldier", "n058": "Boy", "n059": "Townsperson, red",
    "n060": "Townsperson, green", "n112": "Shelke",
    "e000": "Weiss", "e001": "Azul", "e002": "Azul, beast", "e003": "Rosso", "e006": "Nero",
    "e007": "Nero", "e008": "Hojo", "e009": "Hojo", "e012": "Omega", "e014": "Heavy trooper", "e015": "Deepground soldier",
    "e017": "Deepground soldier, caped", "e019": "Hound, red", "e020": "Behemoth", "e023": "Helicopter",
    "e024": "Helicopter", "e026": "Gun turret", "e027": "Deepground soldier", "e028": "Deepground soldier",
    "e030": "Crawling beast", "e036": "Deepground soldier, caped", "e037": "Swordsman", "e038": "Beetle",
    "e039": "Hound, blue", "e040": "Giant bird", "e042": "Mine", "e043": "Winged demon",
    "e048": "Deepground soldier, female", "e049": "Weiss (scenes)", "e050": "Azul (scenes)",
    "e052": "Rosso (scenes)", "e054": "Nero, arms crossed", "e055": "Nero (scenes)", "e056": "Cargo crate",
    "e057": "Explosive barrel", "e060": "Heavy trooper, camouflage", "e061": "Heavy trooper, camouflage",
    "e062": "Helicopter", "e063": "Deepground soldier (scenes)", "e066": "Weiss", "e067": "Man in a suit",
    "e069": "Cactuar", "e070": "Man in a suit, masked", "e071": "Swordsman", "e073": "Weiss, armoured",
    "e074": "Weiss, armoured (scenes)", "e075": "Wooden crate", "e076": "Barrel", "e081": "Hojo, dark",
    "e082": "Hojo, dark", "e084": "Cloaked figure", "e086": "Cloaked figure (scenes)",
    "e095": "Silhouette", "e102": "Deepground soldier, red", "e103": "Jukebox",
    "e105": "Deepground soldier, red", "e106": "Deepground soldier, red", "e107": "Crawling beast, red",
    "e108": "Deepground soldier, red", "e109": "Deepground soldier, female, red", "e112": "Tracked gun",
    "e113": "Mine", "e114": "Mine", "e121": "Red container", "e127": "Deepground soldier",
    "e130": "Crawling beast",
    "g002": "Pistol", "g003": "Revolver", "g011": "Picnic basket", "g012": "Truck", "g013": "Cerberus",
    "g019": "Suitcase", "g020": "Ammunition box", "g021": "Gold bars", "g022": "Backpack",
    "g024": "Jukebox", "g028": "Cabinet", "g032": "Ship's wheel", "g037": "Mine", "g038": "Suitcase",
    "g039": "Ammunition box", "g040": "Gold bars", "g041": "Backpack", "g044": "Tanker truck",
    "g054": "Item tube", "g060": "Disc", "g061": "Disc", "g062": "Keys", "g063": "Disc", "g066": "Sword",
    "g067": "Ammunition box", "g068": "Ammunition box", "g071": "Cerberus, magenta",
    "g072": "Toy cat, green", "g073": "Ammunition box", "g074": "Grenade", "g080": "Cerberus",
    "g081": "Item tube", "g087": "Throne", "g089": "Silver medal", "g090": "Gold medal",
    "g092": "Item tube", "g093": "Item tube", "g094": "Item tube",
    "m000": "Cerberus frame", "m001": "Rifle frame", "m002": "Machine gun frame", "m003": "Short barrel",
    "m004": "Barrel", "m005": "Long barrel", "m006": "Scope", "m013": "Scope", "m100": "Cerberus",
    "w003": "Rifle", "w004": "Assault rifle", "w005": "Sniper rifle", "w007": "Rifle", "w009": "Lance",
    "w014": "Poleaxe", "w015": "Double-bladed staff", "w016": "Gunblade", "w017": "Gunblade",
    "w021": "Death Penalty", "w022": "Rifle with scope", "w031": "Short sword", "w032": "Short sword",
}


# Cutscene clips are named after who plays them: "km0103vn" is for Vincent.
SCENE_SUFFIXES = {
    "vn": "p000 p005 p009 p010 p012 p013 p014 p015 p100 p200 p213", "ch": "p002 p007 p207",
    "gb": "p001 p201", "rv": "n000 n005 n036", "yf": "n001 n002 n037", "cd": "n003", "ct": "n004",
    "sk": "n012 n013 n041 n112", "sa": "n014 n038 n051 n055", "lc": "n015 n016 n039", "gm": "n040",
    "ws": "e000 e049 e066 e073 e074", "az": "e001 e002 e050", "rs": "e003 e052",
    "nr": "e006 e007 e054 e055", "hj": "e008 e009 e081 e082", "og": "e012",
}


# Texture animations, by what their pictures show.
BLINK, ANIMATION = "Blink", "Animation"
EXPRESSIONS = {
    "eye": BLINK, "re_eye": BLINK, "eye_clo": "Eyes Closed", "e_close": "Eyes Closed", "1_clo": "Eyes Closed",
    "ang": "Angry", "ikari_c": "Angry, Eyes Closed", "ang2_clo": "Angry, Eyes Closed", "anim1": "Frown",
    "event01": "Alarmed", "ugu": "Pained", "smile": "Smile", "0_right": "Look Right",
}
FACELESS = "e063 g000 n051"            # lights and machinery that change


def expression(key, name):
    """Label of a texture animation, or of its picture when it has only one."""
    if key in FACELESS.split():
        return ANIMATION
    return EXPRESSIONS.get(name) or name.replace("_", " ").strip().capitalize()


def scene_suffix(key):
    return next((s for s, keys in SCENE_SUFFIXES.items() if key in keys.split()), "")


def zone(number):
    return ZONES.get(number, "Zone %d" % number)


def character(key):
    return CHARACTERS.get(key, "")
