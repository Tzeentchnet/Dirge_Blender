# To do

Open questions about the file formats are in [docs/FORMATS.md](docs/FORMATS.md#14-open-questions).

## Reflections in levels

The game draws 32 level objects twice: the second time adds a reflection. The importer does not show it yet. It only marks the materials
with `dirge_extra_pass` and `dirge_second_texture`, and loads the second texture as the *Crossfade* picture, which stays invisible.

| `+0xA9` | Reflection map | Objects |
|---|---|---|
| 1 | The highlight that all models share (`Catalog.highlight()`) | 7, in zone 200 (online test map), parts 3, 5 and 7 |
| 2 | The object's second texture (`+0xAB`) | 25, in zone 131 (Edge), parts 1, 3, 4 and 5 |

The ones in Edge are puddles (`z131mizutamari1`) that reflect a cloudy sky (`z131nsky1`).

**Known**, from the US program at 0x265AAC: the second pass is blended like the reflections of characters, `ALPHA` 0x58 = Cs × Ad + Cd.
The alpha of the first drawing is the mask, and display values are added. `materials.build(reflection=...)` already does this sum.

**Not known:** where on the map each point looks. Characters use their normals, but level objects have none in the file. The second pass
gets a matrix made from the one at 0x4FB290 (0x26546C) and seems to start another part of the VU1 program (entry 6).

- [ ] Decode how that part of the VU1 program computes the texture coordinates, and whether it scales the colour.
- [ ] Give `materials.build` these coordinates as an alternative to `_matcap_group()`.
- [ ] Use them in `_material` of `dirge_cerberus/build/level.py` for `extra_pass` 1 and 2, in place of the *Crossfade* picture.
- [ ] Add a test, and compare the puddles in Edge with the game.
- [ ] Remove "The second drawing pass of 32 level objects is ignored" and the `+0xa9` question from `docs/FORMATS.md`.
