# File formats of Dirge of Cerberus: Final Fantasy VII

How the PlayStation 2 disc stores models, animations, textures and levels, as far as this
importer needs it. Everything here refers to the US release (SLUS-21419).

Each section says how sure we are:

- **Checked**: tested on every matching file of the US disc. `tests/test_disc.py` repeats most of these checks.
- **From notes**: described by the projects under [Sources](#sources) and consistent with the data, but not tested further.
- **Unknown**: open questions.

Conventions: little endian. `P` is the start of a chunk's payload, and offsets are relative to `P`
unless stated otherwise. Types are `u8 s8 u16 s16 u32 s32 f32`. GS and VIF are the console's graphics
chip and the unit that feeds geometry to it.

Contents:
[Disc](#1-disc-and-archive) ·
[File codes](#2-file-codes) ·
[Containers](#3-containers-rfd-and-txd) ·
[Textures](#4-textures-rst) ·
[Skeletons](#5-skeletons-skd) ·
[Markers](#6-attachment-points-mkd) ·
[Character meshes](#7-character-meshes-smd) ·
[Animations](#8-animations-mod) ·
[Levels](#9-levels-bmd) ·
[Level animation](#10-level-animation-anmkfd) ·
[In Blender](#11-how-the-importer-maps-this-to-blender) ·
[Corrections](#12-where-this-differs-from-published-notes) ·
[Open questions](#13-open-questions)

## 1. Disc and archive

**Checked.** The disc is plain ISO 9660. All assets live in two files in the folder `/E419C51B`:

| File | Content |
|---|---|
| `KEL.DAT` | All data, back to back, aligned to 2048-byte sectors |
| `FILELIST.BIN` | Index: 18,464 members |

`FILELIST.BIN`:

| Offset | Type | Meaning |
|---|---|---|
| 0x00 | u32 | Offset of the chunk table |
| 0x04 | u32 | Offset of the text data |
| 0x08 | u32 | Number of members |
| 0x0C | 8 bytes each | Per member: u32 file code, u16 text chunk, u16 position in that chunk |

The chunk table has 12 bytes per chunk: u32 unpacked size, u32 packed size, u32 position in the text data. Each
chunk is a zlib stream. A member's line in it is text, with the numbers in hexadecimal:

```
sector:size:packed size:virtual path
```

When the two sizes differ, the member is a zlib stream. 4,130 members have a virtual path; the others are
only known by their code.

## 2. File codes

**Checked** by listing the types of all members.

### Levels: `0x06ZZCCKK`

`ZZ` is the zone (0x80 = zone 128 = Kalm), `CC` a part of the zone, `KK` the kind.

| Code | Content |
|---|---|
| `CC 12` | Geometry: a container with one `model.bmd` |
| `CC 10` | Animation of that part: `anm.kfd` |
| `CC 11` | Collision (`cid`) and area boxes (`eib`) |
| `CC 14` | Effects |
| `00 01` | Stage file: placement of characters and gimmicks |
| `FF NN` | Texture number `NN` of the zone |

78 zones have geometry, in 452 parts. All parts of a zone share one coordinate system. The game always
keeps part 0 loaded and streams the others.

The zone names come from the developers' list `data/zone/zonelist.txt` (code `0x03100080`, Japanese, cp932).

### Characters: `0x07LLnnnn`

`LL` is an ASCII letter and the low 16 bits are `number << 6 | kind`. So `p000` is `0x0770xxxx` and its
model is `0x07700001`.

| Letter | Models | Content |
|---|---|---|
| `p` | 16 | Vincent and his other forms |
| `n` | 49 | Allies, soldiers, townspeople |
| `e` | 101 | Enemies and destructible objects |
| `w` | 30 | Weapons that characters hold |
| `m` | 35 | Frames, barrels and scopes of Vincent's guns |
| `g` | 84 | Items and props |
| `o` | 1 | `o099`, a suit of armour |

| Kind | Content |
|---|---|
| 0x01 | Model: `skd`, `mkd`, `tad` and several `smd` chunks |
| 0x02 | Textures |
| 0x03 | Effects |
| 0x0A to 0x11 | Motion sets `m000` to `m007` |
| 0x00 | The same clips as 0x0A |

Models that never move on their own carry a placeholder clip with 5 bones.

### Cutscenes: `0x0C000000 | event << 12 | 0x400 + n`

Motion sets for the scenes, `ev####`. Nothing in the files links a clip to a model. In practice the clip's name
ends in a code for the character (`vn` Vincent, `yf` Yuffie, `rv` Reeve, `rs` Rosso and so on), and its bone
count must match. The bone count alone is ambiguous: Yuffie and Hojo both have 129.

## 3. Containers (RFD and TXD)

**Checked.** 6,114 `txd` and 3,898 `rfd` files. Offsets are relative to the start of the file.

| Offset | Type | Meaning |
|---|---|---|
| 0x00 | char[8] | Name |
| 0x08 | char[4] | `rfd` or `txd` |
| 0x10 | u16 | Number of chunks |
| 0x14 | u32[] | Offsets of the chunks |

A chunk starts with name[8], extension[4], size[4]; its payload `P` follows at +0x10. The size field is not
reliable. A chunk ends where the next one begins.

## 4. Textures (`rst`)

**Checked**: all 6,771 chunks decode.
*(Updated with DirgePC findings: multi-level mipmap headers and raw PS2 additive alpha `> 0x80`.)*

The payload starts with a 16-byte long name, followed by the header `T`. (A few files leave out the name;
in the usual case the signature is at `P + 0x14`.)

| Offset | Type | Meaning |
|---|---|---|
| T+0x00 | u16 | Kind; above 0x0F the picture is a reflection map |
| T+0x02 | u16 | Bit mask of the detail levels that do **not** use this texture |
| T+0x04 | u32 | Signature 0x0012FA38. Missing in the test zones 1, 126 and 127 |
| T+0x0D | u8 | Has a palette |
| T+0x0E | u8 | Number of images: the picture and its mip levels. 0 = palette only |
| T+0x0F | s8 | Chunk whose picture a palette-only entry recolours |
| T+0x18 | u32 | Position of the image block + 0x10 |
| T+0x30 | | Palette block, if there is one, else the image block |

A block is 0x40 bytes followed by its data:

| Offset | Type | Meaning |
|---|---|---|
| +0x11 | u8 | **Swizzled**: the pixels are in the GS's memory order |
| +0x12 | u8 | Pixel format: 0x00 32-bit, 0x01 24-bit, 0x02 16-bit, 0x13 8-bit, 0x14 4-bit |
| +0x14, +0x16 | u16 | Width, height |

- **Swizzle.** The flag at +0x11 decides for 8-bit *and* 4-bit pictures. Swizzled pictures were written to video memory as 32-bit
  data and are read back as 8-bit or 4-bit, so the page layouts of both formats have to be applied. We compared the smoothness of
  both readings for all pictures: 2,681 of 2,689 flagged 4-bit pictures and 1,952 of 1,956 flagged 8-bit ones are swizzled; of the wide
  unflagged 4-bit pictures, none is. The few exceptions are nearly flat pictures.
- **Palettes** with 256 colours are stored in the GS order: within every 32 entries, entries 8–15 and 16–23 trade places.
- **Alpha** runs from 0 to 0x80 = opaque. Values above 0x80 occur (up to 0xFF, `As ≈ 1.99`) and make additive surfaces brighter than their colour. The importer stores raw PS2 alpha bytes for `ADD` level materials and multiplies by `255 / 128` in the shader without clamping. `TEXA` for CT24/CT16/16-bit-CLUT textures is `0x8000000080` (`0x80`, not `0xFF`).
- **Mipmaps**: `self.levels > 1` stores additional `0x40`-byte image descriptor blocks after the base image (room mip offsets are relative to `descriptor - 0x90`). `Raster.decode(level=k)` decodes individual mip levels.
- The image position at T+0x18 matters for one file, zone 151's texture 0x2C, whose palette is cut to 192 colours.

### Texture slots of a character

Meshes name a slot, not a chunk. Slots are counted over the `rst` (and `ipu`) chunks, leaving out those whose mask has the bit
of the current detail level. A palette-only entry takes its own slot and shows its parent's picture in other colours.

## 5. Skeletons (`skd`)

**Checked** on 316 skeletons, through the meshes that hang on them (section 7).

| Offset | Type | Meaning |
|---|---|---|
| 0x00 | char[4] | `SK2\0` |
| 0x14 | s32 | Number of bones |
| 0x18 | u32 | Table of offsets to the bones |

| Bone offset | Type | Meaning |
|---|---|---|
| +0x20 | f32[3] | Translation relative to the parent |
| +0x30 | f32[4] | Rotation relative to the parent, quaternion x y z w |
| +0xC0 | s16 | Parent, −1 for the root |

Space is right-handed with X right, **Y down** and Z backwards from the character, which faces −Z. Limbs extend along their
bone's own +X axis. One unit is about 10 cm: a soldier is 18.8 units tall. Bones have no names. Bone 0 is the root, bone 1 carries the
movement over the ground and bone 2 is the hip.

## 6. Attachment points (`mkd`)

**Checked** for layout; the meaning of markers 15 and 16 is **from notes**; footfall fields from DirgePC (`FUN_005ae828`).

`mk2\0` or `mkd\0`, u16 count at +4 (always 64), u32 table offset at +8. Each entry is 16 bytes: position f32[3] in the space of the
bone, s32 bone (−1 = unused). Markers 15 and 16 hold the weapons. On `mk2\0` files with `table >= 0x2C`, `+0x20` (`s32`) stores the extra
leg count and `+0x24/+0x28` (`f32[2]`) store the footfall Y thresholds (default `-3.0`; Vincent uses `-2.2`, markers 7 and 8).

## 7. Character meshes (`smd`)

**Checked** on all 1,835 meshes, 563,195 triangles:

- The bones that share a vertex agree on its rest position to within 0.1 units, and to 0.002 on a typical mesh. That can only happen if skeleton, scale, weights and vertex slots are all read correctly.
- All weights of a vertex add up to 1, and no triangle uses a vertex that was never written.

| Offset | Type | Meaning |
|---|---|---|
| 0x00 | char[4] | `SM2\0` |
| 0x04 | u8 | Version, 3 or 4 |
| 0x0A | u16 | Number of groups |
| 0x0C | s16 | Cloth: number of skin records |
| 0x0E | s16 | Cloth: number of vertices |
| 0x10 | s16 | Cloth: number of simulated pieces |
| 0x12 | s16 | Detail level, 0 = finest |
| 0x18 | u32 | Cloth: skin records |
| 0x20 | u32 | Table of offsets to the groups |
| 0x2C | f32 | Cloth scale |

Group:

| Offset | Type | Meaning |
|---|---|---|
| +0x00 | u16 | Bit 0: drawn late, for blended parts |
| +0x02 | u8 | Number of draw descriptors |
| +0x08 | u32 | Table of offsets to the descriptors |
| +0x0C | u32 | Skin header |
| +0x10 | u32 | Cloth: number of list entries |
| +0x14 | u32 | Cloth: list of {u16 slot, u16 cloth vertex}; slot 0xFF = not used here |

### Vertices

A group fills a pool of up to 256 vertices and then draws triangles from it. The skin header is: s32 batch count,
f32 scale, u32 control records, u32 stream (both relative to the header).

Every batch belongs to one bone. Its control record is 8 bytes:

| Type | Meaning |
|---|---|
| s16 | Bone |
| u8 | *a*: vertices that start a pool slot |
| u8 | *b*: vertices that add to a slot |
| s16 | Length of the stream in 16-byte units |
| s16 | Distance to the next batch's stream |

The stream is VIF code with three arrays:

| Unpack | Content |
|---|---|
| V1-32 | Weight, f32 |
| V4-8 | Normal, s8[3] / 128, and the pool slot + 0x80 |
| V3-16 | Position in bone space, s16[3] × scale / 4096 |

The first *a* vertices write `weight × (bone matrix × position)` to their slot, the next *b* add to it. Vertices use up to 8 bones.

### Triangles

A descriptor:

| Offset | Type | Meaning |
|---|---|---|
| +0x00 | u8 | Texture slot, 0xFF = none |
| +0x02 | u8 | Reflection map, counted from 1; 0 = the map that all models share |
| +0x03 | u8 | Strength of the reflection / 255 |
| +0x04 | u16 | Flags: 0x02 uses alpha, 0x40 has a reflection, 0x100 leaves the reflection out where the texture is opaque |
| +0x14 | u32 | Draw stream |

The stream consists of packets that each end with `MSCNT`:

| Unpack | Content |
|---|---|
| V4-32 × 2 | GIF tag; primitive 3 = triangle list, otherwise strip |
| V4-8 | Colour, 128 = neutral. Sometimes a constant |
| V2-16 | Texture coordinates / 4096 |
| V1-8 | Pool slots |

A stream ends at the next descriptor's stream, the next group, or the end of the chunk. It may contain DMA tags
that have to be skipped.

### Reflections

Triangles with a reflection are drawn twice. The second time adds the reflection map to the picture:

```
u, v   = normal.xy / 2 + 0.5                               normal in camera space: x right, y down
colour = texture × light + map × light × strength × alpha
```

*Light* includes the vertex colour. *Alpha* is what the first drawing left behind: the texture's alpha times that of the vertex, 1.0 = 0x80.
So the texture's alpha is a mask that says where the surface shines. Vincent's headband has a strength of 48 and an alpha of about a third to a
half, his metal parts have 128 and 172.

The map is picture `first map + number − 1` of the model. The shared map is not in the archive but in the program: a 16 × 16 white
highlight named `spec` (US release: 0x4619c0), which the importer finds by that name. About a quarter of the triangle groups with a
reflection use it, mostly those of weapons.

In the program (US release) the setup is at 0x5af998, the matrix at 0x5b10f0, and the VU1 code at 0x467a94. The second drawing uses
`ALPHA` 0x58 = Cs × Ad + Cd. Flag 0x20 would fade to the map (0x54), but nothing on the disc uses it.

32 objects of the levels have a reflection too: 25 puddles in Edge (zone 131), which show a cloudy sky, and 7 objects in the online test
map (zone 200). The formula is the same, but the strength is always 0.5 (colour 64 of 128) and neither light nor vertex colour tints the map.
The second drawing is set up at 0x265AAC and uses entry 6 (instruction 799) of the VU1 code at 0x461EC4.

### Front and back

**The visible side is clockwise**, as in levels, and the back is never drawn. No flag says so, but the data does:

- Coats, capes, hair and wings are stored twice, once for each side, on the very same points and often with another texture. In the finest
  detail level of all models there are some 34,600 such pairs, in 248 of 316 models. 90% of all triangles with cut-out textures have such a
  twin, which would be pointless if both sides were drawn.
- 99.3% of the triangles have normals on their clockwise side. Of the other 3,127, 2,857 fit their neighbours as they are and only 20 would
  fit better if turned round. So the winding decides, not the normals.

### Cloth & Draw Order

Vincent's cape and Galian Beast's fur (`p000`, `p001`, `p012`, `p200`, `p201`) are simulated by the game. Their
vertices are in the skin records at +0x18: s16 bone, u8 count, padding to 8 bytes, then per
vertex 16 bytes {s16[3] position, s16 vertex, s8[3] normal, padding, f32 weight}, scaled by `P+0x2C` / 4096.

Cloth group blocks are referenced by `u32[]` at `P+0x24` (`s16` count at `P+0x10`): `f32` gravity (`+0x00`, `0.2`),
blend (`+0x04`, `0.1`), damping (`+0x08`, `0.1`), `s16` constraint count (`+0x12`), `s16` vertex count (`+0x14`),
8-byte constraints at `+0x20` `{u8 a, u8 b, pad[2], f32 rest}`, followed by `u16` vertex indices (bit 15 = pinned).
`FUN_005b0d30` runs 4 stretch-only Gauss-Seidel passes (gain `0.8`), then pulls vertices toward the skinned pose by
`max(k, blend)` where `k = (1 - remaining / total)^2`. The settle window is armed when `mod` header byte `+0x19 == 2`
(`total = 2 * u16(+0x1a)` ticks) or on turns past ~7°. The importer creates a `dirge_cloth_pin` vertex group, stores
cloth parameters, and offers an optional **Bake Cloth Simulation** shape-key baker (`core/cloth.py`). The solver runs once per
60 Hz tick, twice per clip frame, in world space; the importer turns the offsets back into the rest pose, because Blender applies shape
keys before the bones.

Draw order (`FUN_005b2ef8` / `FUN_005b2550`): parts draw last-to-first; deferred groups (`group_flags & 1`) go into
32 LIFO buckets `(group_flags & 0x3e) >> 1` drawn after all opaque groups. Descriptor flag `0x02` uses
`TEST ATE GEQUAL AREF 100 AFAIL RGB_ONLY` (`0x5364d`), `ALPHA 0x44`.

## 8. Animations (`mod`)

**Checked** on all 14,632 clips: every key stream is used up to its last byte, and in 14,415 clips the last key falls exactly on
the last frame. The others hold their last key.

| Offset | Type | Meaning |
|---|---|---|
| 0x00 | char[4] | `MOD\0` |
| 0x04 | u32 | Version 0x10 to 0x13; the layout is the same |
| 0x08 | u32 | Number of bones |
| 0x0C | u32 | Number of frames |
| 0x10 | u32 | Number of segments = frames / 255, rounded up |
| 0x14 | u32 | Table of offsets to the segments |
| 0x19 | u8 | Cloth settle flag: `2` arms cloth window, `0` clears it (`FUN_005a95f0`) |
| 0x1A | u16 | Cloth settle duration (runtime ticks = `2 * value`) |

A segment covers 255 frames. For each bone in turn it holds three tracks: translation, scale and rotation. A track is a u16 key count
followed by the keys, whose time is relative to the segment.

| Track | Key | Value | Without keys |
|---|---|---|---|
| Translation, scale | s16 time, s16[3] | / 256 | Rest translation; scale 1 |
| The same, bit 15 of the count set | s16 time, s32[3] | / 256 | |
| Rotation | u8 time, u8 *y*, u16 *a*, u16 *b* | see below | No rotation, *not* the rest rotation |

Rotation keys hold three angles in units of π/8192, and signs:

```
ax = b >> 4          sx = -1 if a & 1
ay = y << 4 | b & 15 sy = -1 if a & 2
az = a >> 3          sz = -1 if a & 4

q = (sx cos ax cos ay sin az,  sy sin ax cos ay sin az,  sz sin ay sin az,  cos az)     as x y z w
```

Between keys the game interpolates linearly, quaternions included, taking the short way round and normalising.

Bones are combined like this. Scale multiplies down the chain, axis by axis, and never shears:

```
position = parent position + parent rotation × (parent scale ∘ translation)
rotation = parent rotation × rotation
scale    = parent scale ∘ scale
```

Clips normally advance half a frame per 60 Hz tick, which makes **30 frames per second** (**from notes**).

## 9. Levels (`bmd`)

**Checked** on all 452 parts: 197,580 draw objects with some 4.5 million triangles. All of them match the bounding box
stored with them to within one unit, and every texture they name is on the disc.

| Offset | Type | Meaning |
|---|---|---|
| 0x00 | char[4] | `BMD\0` |
| 0x04 | u32 | Version: 16, a few test levels 3, 4 or 7 |
| 0x08 | u16 | Number of nodes |
| 0x0C | u16 | Number of textures |
| 0x0E | u16 | Number of meshes |
| 0x10 | u32 | Texture table: u32 each, the `NN` of the zone's file `FF NN` |
| 0x14 | u32 | Mesh table |
| 0x18 | u32 | Occluder quad list (`+0` count, `+0x10` entries of `0xe0` B; first 4 `vec4` = world-space corners) |
| 0x1C | u32 | Node table |
| 0x20 | u32 | Root of the box tree |
| 0x24 | | 32 environments of `0xC4` bytes (read when version `> 3`, `FUN_0026afe8`): `+0x04` light col A, `+0x08` light col B (ambient), `+0x0c` light dir 1 (negated), `+0x1c/+0x20` clip near/far (`×10`), `+0x24` fog col, `+0x28/+0x2c` fog near/far (`×10`), `+0x30` fog floor (`0..255`), `+0x84` light dir 2, `+0x90` i90 |

### Two kinds of geometry

Every draw object is reached in exactly one of two ways; none is in both and none is left over:

- **Static** (178,209 on the disc): through the box tree. Its coordinates are world space.
- **Movable** (19,371): through a node; several nodes can share one object. Its coordinates are in the node's space, so the node's matrix must be applied. Doors and lifts are nodes, and so
  are many scaled decorations and background pieces. Kalm's sky dome is one: node 0 of part 0, scaled by 904.

Box tree node: 8 corners (f32[4] each), u32[8] children at +0x80, u32 object count at +0xA0, list at +0xB0 with 16
bytes per object, the first u32 being the offset of the draw object.

Node: 4×4 matrix with the translation in the last row, u16 mesh number at +0xC4, u8 visibility group at +0xC7, u32 object count
at +0xC8. The mesh's u32 at +8 points to the list of draw objects.

### Draw objects

| Offset | Type | Meaning |
|---|---|---|
| +0x00 | f32[4] × 9 | Centre and 8 corners of the bounding box |
| +0x94 | u16 | Flags: 0x01 two-sided, 0x02 blended, 0x0C blend mode, 0x100 fades between two versions of its corners |
| +0x96 | u8 | Environment |
| +0x97 | u8 | Sorting bucket |
| +0x98 | s16 | Texture slot, −1 = none |
| +0xA4 | u32 | Its own offset; a handy check |
| +0xA8 | u8 | Alpha reference |
| +0xA9 | u8 | Reflection: 0 none, 1 the map that all models share, 2 the second texture |
| +0xAA | u8 | Visibility group; scripts can hide groups below 0x80 |
| +0xAB | u8 | Second texture slot, read only for reflection 2 |
| +0xB0 | | Packets |

Blend modes: 0 normal transparency (`ALPHA 0x44`, `TEST 0x5300b | (aref << 4)`), 1 additive (`ALPHA 0x48`, `TEST 0x51001`),
2 subtractive (`ALPHA 0x42`). Sort bucket `+0x97`: runtime maps `0` to `0x17`, draining `0..0x17` then `0x18..0x1f`.
Non-planar quads are culled by VU1 program A using `IAND` on both triangles' crosses (dropped only if both face away,
except in the clipper).

A packet starts with the word `0x01000404` and ends with `MSCNT`. If another packet follows directly, it belongs to the same object.

| Unpack | Content |
|---|---|
| V4-32 × 2 | The u16 at +0x0C has bit 0x20 = two-sided. The u32 at +0x14 has bit 0x8000 = triangle list |
| V3-16, address 2 | Positions / 16. With `STMOD 2` each value adds to the previous one, starting from `STROW` |
| V3-32 | Positions / 16 as 32-bit integers, for pieces too large for 16 bits |
| V4-8, address 3 | Colour, 128 = neutral. The lighting is baked into it |
| V2-16 | Texture coordinates / 4096 |
| V4-8, address 5 | Normal, s8[3] / 127. Only in objects with a reflection |
| V3-16, address 6 and V4-8, address 7 | Position and colour of the second version. Only in objects that fade (flag 0x100) |

The game draws `first × (1 − fade) + second × fade`, for the position and for the colour with its alpha; the texture and its coordinates
stay the same. The fade belongs to the node: 0 when the level is loaded, then set by the animation (+0x2A in section 10). 1,432 objects have
the flag, all of them in nodes. The colours differ in 1,123 and the positions in 354, by up to 240 units
(US program: 0x265330, and instruction 359 of the VU1 code at 0x461EC4).

Without the list bit, every 4 vertices form a quad of the triangles (0,1,2) and (2,1,3). It is not a continuous strip. In the oldest
version, packets with V2-32 coordinates hold plain floats for both positions and texture coordinates.

**The visible side is clockwise**, the opposite of Blender. We tested this by looking for the floor under the characters in the stage
files: 742 of 760 floors face up this way.

## 10. Level animation (`anm.kfd`)

**Checked**: 2,264 animations with 6,431 tracks, all of which name an existing node. This file has no container; offsets are
relative to its start.

u32 count, then offsets of the animations:

| Offset | Type | Meaning |
|---|---|---|
| +0x00 | s16 | Number of tracks |
| +0x02 | s16 | Flags: 1 plays by itself, 2 plays once |
| +0x06 | s16 | Not 0: held back (**from notes**) |
| +0x08 | u32 | Track table |
| +0x0C | u32 | Curve table |

A track names a node (s16 at +0x10, −1 = none) and its curves (s16 each, −1 = none):

| Offset | Curves |
|---|---|
| +0x14 | Position x, y, z: tenths of a unit, **y and z negated** |
| +0x1A | Rotation x, y, z: degrees, **y and z negated**, applied in the order x, y, z |
| +0x26, +0x28 | Texture offset u, v; v negated |
| +0x2A | Fade to the second version of the corners, percent |

A curve is a u16 key count, u16, then f32[4] keys: time, value, incoming and outgoing slope (cubic Hermite). Times are in frames at
30 per second. Animations that do not play by themselves are started by scripts, for example when a door opens.

## 11. How the importer maps this to Blender

| Game | Blender |
|---|---|
| (x, y, z), Y down | (x, z, −y) × 0.1. This is a rotation, nothing is mirrored; characters face −Y |
| Bone +X axis | Bone +Y axis. The axes are only swapped, so scale stays per axis |
| Scale along the bone chain | `Inherit Scale: None`; each bone's curve holds the accumulated scale |
| Linear keys | Linear F-curves on quaternions, which Blender normalises like the game |
| Hermite keys | Bézier handles, an exact match |
| Colour × texture / 128 | Multiply node on a float colour attribute. The factor is converted to linear light, because the console multiplies display values |
| Reflection | The formula above, with the normal in camera space. The sum is made of display values, so both parts are converted there and back |
| One-sided character meshes | Materials with *Backface Culling*. Cycles ignores it, and there the two sides of cloth would mix, so they are moved 0.01 units (1 mm) apart |
| Level quads | Quads that start on the game's own diagonal |
| Level objects that fade | The first version is what you see at rest. Colours: a second colour attribute, *Color 2*, which the material mixes in by its *Crossfade* value. Positions: a shape key, *Crossfade*. The level animation drives both |
| Visibility groups | Separate objects named `..._group` + number |

Compared with the formulas above, bones in Blender 5.2 differ by less than 0.001 relative to the size of the model over
8,112 clips, each tested at a random frame.

Simplified on purpose:

- Texture alpha above 0x80 is cut off at opaque.

## 12. Where this differs from published notes

The format notes of the port project under [Sources](#sources) were the starting point and proved right in most places. Points where the
disc says otherwise, compared with the project's state of 19 November 2026:

| Published | Found |
|---|---|
| `mod` files of version 0x13 are meshes | They are motion clips like the other versions. All 14,090 parse as such to the last byte. (Other scripts of the same project already read them so) |
| Large 4-bit textures are always swizzled | The flag at +0x11 decides. Without it, 339 textures come out scrambled |
| Kalm's sky dome is not in the level files | It is node 0 of part 0, with the sky texture 0x35 and a scrolling animation |
| Level positions are 16-bit | Large background pieces use 32-bit integers, in 68 of the 452 level parts |

## 13. Newly decoded formats (from DirgePC)

Implemented in `dirge_cerberus/core/`:

- **Character texture animations (`texanm.tad`, `core/tad.py`)**: payload `+8` count, `+0xc` offset table; per entry:
  `+0` src/`+1` dst texture entry index, `+4` dst `(x, y)`, `+8` `(w, h)`, `+0xc` frames, `+0xe` key count, `+0x10` name
  (`@` prefix = autoplay), `+0x18/+0x1a` random wait range, `+0x20` keys `{s16 sx, sy, end_frame, pad}`. GS local→local
  index copy uses the target entry's CLUT. Frames and waits count 60 Hz ticks. The texture is uploaded afresh for every draw and nothing
  is copied during a wait, so the untouched picture shows then (`FUN_005aa9e8`, `FUN_005aa838`).
  The game starts every animation whose name begins with the requested one (`FUN_00414210`), which is how Cid (`n003`) blinks with two
  separate eyes, `@_eye` and `@_eye2`. All 60 models with animations change one texture only. It is imported as an atlas of all its pictures;
  the property `dirge_expression` of the armature data picks one (its place in the atlas + 1), or 0 for the autoplay animation.
- **Collision (`cid`) and streaming boxes (`eib`) (`06ZZCC11`, `core/collision.py`)**: CID v2 inline quad-soup and v9–v19
  four sub-trees (`+0x38` walk mesh + primitives, `+0x58` raycast/vis, `+0x78` prop primitives, `+0x98` nearest/light-2).
  Tag-0 faces carry walk-mesh flags (`+0x04`), footstep material (`+0x06`), and 4 edge neighbour pointers (`+0x10`).
  Tag-1 nodes store oriented sphere/box/cylinder primitives. Tag-2 VIF packets carry `[Ntri, nquad, mask, surf_index, 0, QWC]`
  and `V3-16` (`STROW`/`STMOD 2`) or `V3-32` vertices (`/16`). `surf_index` indexes the 16-byte visibility bitmask table at
  `+0x20/+0x24`. `eib` stores `0x70`-byte area-streaming trigger volumes (4×4 matrix + `+0x50/+0x51` chunk pair).
- **Stage files (`06ZZ0001`, `bzd*`, `core/stage.py`)**: section table at `+0x24` (`{off, count, stride}`). Parses section 0
  (param sets, `0x20c`), 1 (actor placements, `0x74`, matrix `FUN_0055a168`), 8 (triggers/ladders, `0xc0`), 9 (paths, `0x20`),
  14 (gimmick types, `0x48`), 15 (gimmick instances, `0x90`), 22 (placed sounds, `0xc0`, `+0xaa == 7`), 24 (enemy weapons, `0x104`).
- **Audio note**: upstream `DirgePC` verified `.at3` BGM files are XOR-scrambled plain ATRAC3 at 48 kHz (not ATRAC3plus),
  with descramble keys read from the game ELF.

## 14. Open questions

- `mod` v0x12+ / v0x13 clip trailer event payload layout (`FUN_005aed98` / `FUN_005ae738`; `z128` clips are `v0x10`).
- Which model a cutscene clip belongs to without parsing encrypted `ev####` bytecode (`load_l`/`loadmotion_l`/`setmotion`).
- Character names: encrypted in disc text-bins/scripts. The names in the add-on were given by looking at the models.
- `cid` sub-tree 3 (tag-3 nodes), full surface-mask bit meanings, and `eib` type-1 boxes.

## Sources

- [dirge-of-cerberus-pc-port](https://github.com/HandsomeStrife/dirge-of-cerberus-pc-port) by Dan (MIT): by far the most detailed notes on
  containers, textures, meshes, clips and levels, drawn from the game's code
- [dirge-of-cerberus-pc](https://github.com/otavix010/dirge-of-cerberus-pc) (MIT) and [ff7-doc-decomp](https://github.com/YEperik/ff7-doc-decomp): further work on the game's code
- Forum threads on the archive and early model rips: [Qhimm 8446](https://forums.qhimm.com/index.php?topic=8446.0),
  [Qhimm 16298](https://forums.qhimm.com/index.php?topic=16298.0), [ZenHAX 8697](https://zenhax.com/viewtopic.php@t=8697.html),
  [FF7 Catalog](https://www.ff7catalog.com/threads/ripping-dirge-of-cerberus.5553/page-2)
