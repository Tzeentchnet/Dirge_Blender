# Dirge of Cerberus importer for Blender

![Vincent standing in the market street of Kalm](docs/images/vincent_in_kalm.jpg)

A Blender 5.2 extension that imports models, animations, materials and levels of *Dirge of Cerberus: Final Fantasy VII*
(PlayStation 2) straight from your own disc image. Nothing has to be extracted first, and no game data is included here.

| | |
|---|---|
| **Models** | 316 characters, weapons and props with armature, weights, normals, vertex colours and all detail levels |
| **Animations** | 14,632 clips: a model's own, those of the cutscenes, and those of models with the same skeleton |
| **Materials** | Textures packed into the blend file, transparency, additive and subtractive blending, reflections |
| **Levels** | 78 zones in 452 parts with baked lighting, moving doors and lifts, scrolling textures |

## Gallery

Everything below was imported with this add-on and rendered in Blender. Only the studio floor, the lamps and the cameras were added.

**Characters**, each posed by one of its animations: Cait Sith, Yuffie, Reeve, Shelke, Vincent, Rosso, Weiss, Nero and Azul

![Nine characters in a row, from Cait Sith on the left to Azul on the right](docs/images/characters.jpg)

**Creatures and machines**: Galian Beast, a hound, Chaos, Behemoth, Cactuar, a giant bird and a walking machine

![Creatures and a walking machine, with Behemoth in the middle](docs/images/creatures.jpg)

**Animations**: seven moments of Vincent's run, `h_rn`

![Vincent running, seen from the side in seven steps](docs/images/run_animation.jpg)

![Close-ups of Yuffie, Vincent, Shelke and Rosso, blinking one after another](docs/images/face_animation.webp)

**Expressions** of Shelke in four cutscenes, with the body held still

![Four close-ups of Shelke with the faces of cutscenes: crying out, angry, sad and with a slight smile](docs/images/shelke_expressions.webp)

The same for Vincent and Yuffie

![Vincent shouting and in pain, above Yuffie laughing and pouting, as close-ups with the faces of cutscenes](docs/images/vincent_yuffie_expressions.webp)

**Weapons and props**, not to scale

![Twelve models, among them Cerberus, Death Penalty, a jukebox and a tanker truck](docs/images/weapons_and_props.jpg)

**Levels**, with the light that is baked into them

| | |
|---|---|
| ![Town square at night](docs/images/level_kalm.jpg)<br>Kalm | ![Entrance hall with a long stair](docs/images/level_wro_headquarters.jpg)<br>W.R.O. Headquarters |
| ![Bridge with five crew members](docs/images/level_airship.jpg)<br>Airship | ![Reactor vessel above green mako](docs/images/level_mako_reactor.jpg)<br>Mako Reactor 0 |
| ![Walkway towards a tower underground](docs/images/level_deepground.jpg)<br>Deepground | ![Glowing crystal in a cave](docs/images/level_lucrecias_shrine.jpg)<br>Lucrecia's shrine |

## Install

1. Download the zip from the [latest release](https://github.com/Tzeentchnet/Dirge_Blender/releases/latest). Don't unzip it.
2. In Blender: *Edit > Preferences > Get Extensions*, the arrow menu at the top right, *Install from Disk...*, and choose the zip.

To build the zip from the source instead:

```
blender --command extension build --source-dir dirge_cerberus --output-dir dist
```

## Use

1. Open the sidebar of the 3D viewport (**N**) and its **Dirge** tab.
2. *Choose Disc Image...* and pick the ISO. A folder with `FILELIST.BIN` and `KEL.DAT` works too; add the game's program (`SLUS_214.19`)
   to get the small highlight on weapons. The path is remembered.
   *File > Import > Dirge of Cerberus disc* does the same.

**Models.** Pick one and press *Import*. The list can be searched with the arrow below it. Models called "(scenes)" are the
more detailed versions for cutscenes; they have few or no animations of their own.

**Animations.** Tick some, then import them with the model or add them to the active one. Every clip becomes an action, so you can switch
between them in the Action Editor. The buttons above the list choose where clips come from:

- *Own*: stored with the model.
- *Cutscenes*: any scene clip for a skeleton with as many bones. The disc does not say who a clip is for, so clips named after the
  character come first, and others may look wrong. The first use reads all scenes, which takes a few seconds.
- *Same Skeleton*: clips of other models, for example of one soldier for another.

**Expressions.** Most characters whose faces move blink by themselves. While one is active, the *Expressions* panel of the Dirge tab
offers the other pictures of its eyes too, such as closed, angry or smiling ones:

- A button shows an expression and keys it at the current frame. It holds until the next key. The first key also counts for all frames
  before it. Turn *Insert Keys* off to look without keying.
- *Blink* and the other buttons with a play symbol key a whole animation from the current frame on. The expression from before returns at its end.
- *Automatic* is the blinking from the game, *Neutral* the face without any.
- *Remove Key* takes away the key at the current frame.

The expression is one number on the armature data, `dirge_expression`, with an action of its own. The face therefore keeps its keys when you
switch the body to another clip, and the keys can be moved in the Dope Sheet and work without the add-on. Which expressions there are
depends on the character: many can only close their eyes.

Some cutscene models have bones in their faces instead of pictures. For three characters there are ready-made expressions, which are poses taken
from cutscenes. All have neutral, smile, sad, angry, shout, cry out, pained, surprised and eyes closed, and some have more:

| Model | Also |
|---|---|
| Shelke, `n013` | grin, smile with eyes closed, glare |
| Vincent, `p005` and `p014` | smile with eyes closed, glare |
| Vincent as a Turk, `p009` | glare |
| Yuffie, `n002` | grin, smile with eyes closed, wink, worried, pout, shocked |

The panel works the same way, with these differences:

- An expression fades in and is complete at its key. *Blend* sets how many frames that takes.
- *Automatic* is the face of the clip that the body plays. The eyes always follow the clip, so they keep looking where they should.
- *Blink* moves only the lids, over any expression. *Remove Key* takes away the whole blink at the current frame.
- *Sliders* has one slider for each expression, for half a smile or a mixture. They are custom properties of the armature data, such as
  `face_smile`, and can be keyed like any other.

For the faces of whole scenes, choose *Cutscenes* above the list of animations and import clips whose names contain `sk` for Shelke,
`vn` for Vincent or `yf` for Yuffie. The pictures in the gallery are from `cr612sk`, `wrc12sk`, `dg602sk` and `md502sk`,
and from `md416vn`, `sr0614vn`, `crb01yf` and `w20206yf`, the last four imported without *Reflections*.

**Levels.** Choose a zone and its parts. Moving pieces that a script starts in the game, such as doors, get a muted NLA track: unmute it to
play the movement. Objects named `..._group` + number are pieces that the game shows only at certain times.

The game never shows all parts of a zone at once, and some parts bring a coarse copy of their neighbours. If a floor or wall looks wrong or
flickers, two such copies lie in the same place: hide one, or import fewer parts. For the market street above, parts 01, 0A and 0C of Kalm were
left out.

**Colours.** The console did not use Blender's film look. *Use Game Colours* sets the scene's view transform to *Standard*.
Levels are imported *Unlit*, because their light is baked into the vertex colours; models are imported *Lit*.

### Options

| Option | Meaning |
|---|---|
| Scale | Metres per game unit. The default 0.1 makes Vincent 1.8 m tall |
| Detail Level | 0 is the finest |
| Join Parts | One mesh, or one for every part in the file |
| Merge Seams | Weld points that coincide and move alike |
| Attachment Points | Empties where the game attaches weapons |
| Root Motion | Off: animate in place |

### Scripts

```python
import bpy
bpy.ops.dirge.import_character(source="C:/games/dirge.iso", key="p000", names="h_wk,h_rn")
bpy.ops.dirge.import_animation(clip_source="SCENES", clips="ALL")   # for the active model
bpy.ops.dirge.key_expression(name="Angry", frame=20)                # for the active model
bpy.ops.dirge.play_expression(name="Blink", frame=40, repeat=2)
bpy.ops.dirge.key_expression(name="Smile", frame=60, blend=10)      # blend: only for faces with bones, like n013
bpy.ops.dirge.import_level(zone=128, parts="0,3")                   # empty parts = all
```

## Limits

- Tested with the US release (SLUS-21419). Other releases may work, but have not been tried.
- Names were given by looking at the models, because the game keeps them encrypted. Unclear ones only have a number.
- Capes and fur follow the animated bones. *Bake Cloth Simulation* adds the game's short cloth movement at the start of a clip as shape keys, which follow whichever action the armature plays. With *Merge Seams*, both sides of a cape move as one. The movement that starts when the character turns is not baked. The vertex group `dirge_cloth_pin` marks the fixed points, for use with Blender's own cloth.
- *Texture Animations* (`texanm.tad`) bring blinks and expressions, which are pictures of the eyes. The game waits for a random time between blinks; the import always waits for the average. Which expression a cutscene shows at what time is not imported. The names of the expressions were given by looking at them.
- Other cutscene models have faces with bones too, but only those of Shelke, Vincent and Yuffie have ready-made expressions so far. The others move their faces with the clips of their scenes.
- Collision/walk meshes (`cid`), area-streaming boxes (`eib`), BMD occluder quads, environment light/fog metadata, and stage placements (`06ZZ0001`) can be imported via the Levels panel or `bpy.ops.dirge.import_collision` / `bpy.ops.dirge.import_stage`.
- Effects, sound playback, and `mod` v0x12+ trailer events are not imported.

## How it works

[docs/FORMATS.md](docs/FORMATS.md) describes the file formats, how each part was checked, and what is still unknown.

| Folder | Content |
|---|---|
| `dirge_cerberus/core` | Readers for the game's formats. Plain Python and numpy, no Blender |
| `dirge_cerberus/build` | Turns the result into Blender data |
| `dirge_cerberus/*.py` | Catalogue of the disc, operators and sidebar |
| `tests` | Tests against your disc image |

```
python tests/test_disc.py game.iso
blender -b --factory-startup --python-exit-code 1 -P tests/test_blender.py -- game.iso
```

## Credits

The format notes of [dirge-of-cerberus-pc-port](https://github.com/HandsomeStrife/dirge-of-cerberus-pc-port) by Dan (MIT license) made this
possible. Further sources are listed in [docs/FORMATS.md](docs/FORMATS.md#sources).

License: GPL-3.0-or-later. *Dirge of Cerberus: Final Fantasy VII* belongs to Square Enix, and so do the models and levels shown in
`docs/images`; the GPL does not cover those pictures. This is an unofficial fan project; use it with a copy that you own.
