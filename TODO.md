# To do

Open questions about the file formats are in [docs/FORMATS.md](docs/FORMATS.md#14-open-questions).

## Dark baked lighting comes out too dark

The console multiplies the texture by the vertex colour as display values: 100 × 0.2 = 20. `linear` in `dirge_cerberus/build/common.py`
converts the vertex colour to linear light with the sRGB curve, and the material multiplies there. That is exact only for a pure power
curve, and the sRGB curve has a straight part near black. Blender shows 12 to 14 instead of 20.

The error is small but common: up to 7 of 255 too dark. With a texture of medium brightness (0.4), 81% of the vertex colour values in the
levels come out more than 3 too dark. Factors above 1 come out slightly too bright. Characters use the same function.

- [ ] Multiply display values in the material and convert the result back. This needs the exact sRGB curve: a *Gamma* node with 2.2 has the
  same error near black. The fade and the reflection in `dirge_cerberus/build/materials.py` use such nodes too.
- [ ] Check that exports and the *Lit* shading still work, and that large levels do not draw noticeably slower.
- [ ] Lower the tolerance of 7 in `Reflections.test_colours`, add a dark case, and render the README pictures again.
