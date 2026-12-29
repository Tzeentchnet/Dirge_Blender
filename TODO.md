# To do

Open questions about the file formats are in [docs/FORMATS.md](docs/FORMATS.md#14-open-questions).

## Level objects that fade between two versions

1,432 movable level objects have the flag 0x100 at `+0x94`. Their packets hold every corner twice: position and colour at the addresses 2
and 3, and once more at 6 and 7. The game mixes the two, `first × (1 − fade) + second × fade`. The fade comes from the animation track
(`+0x2A`) and is 0 without one (US program: 0x265330 and entry 4 of the VU1 code at 0x461EC4, instruction 359).

`_chain` in `dirge_cerberus/core/level.py` keeps the last array of each kind, so the importer always shows the second version. The colours
differ in 1,123 of these objects and the positions in 354, by up to 240 units. Kalm has 140 of these objects.

- [ ] Keep both versions in `Chain`, told apart by the address of the array, and show the first.
- [ ] Fade the colours together with the textures, by the *Crossfade* value of the material.
- [ ] Import the positions of the second version as a shape key with the same fade.
- [ ] Add a test, and render the level pictures of the README again.
