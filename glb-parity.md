# glb parity

27 December 2026

The goal is for every brush in an Open Brush `newglb` export to look the same in Blender as it does from a `.tilt`
file. Of 105 brushes with shaders, three need fixes: Electricity, Smoke and WaveformParticles. All three can be fixed
in Blender, without changing Open Brush. Another ten need checking with a current export.

## Where each brush stands

Only the 20 brushes whose shape is baked at export are at risk. The other 85 use nothing beyond standard glTF data.

| Group | Brushes | In Blender today | What's needed |
| --- | --- | --- | --- |
| Strands | Electricity | One still strand, should be three moving ones | Fix |
| Puffs | Smoke | Every puff at the same angle | Fix |
| Waveform | WaveformParticles | Doesn't move | Fix |
| Baked, moves by radius | BubbleWand, DanceFloor, Disco, KeijiroTube | Importer reads the values from the second UV set | Check with a current export |
| Particles | Bubbles, Dots, Embers, Rising Bubbles, Snow, Stars | Move, and never use a rotation | Check with a current export |
| Baked, never moves | DoubleTaperedFlat, DoubleTaperedMarker, HyperGrid, LightWire, MylarTube, Rain, Sparks | Shape is already final | Nothing |
| Not baked | 85 others | Get everything their shaders use | Nothing |

## Why newglb loses data

Open Brush packs extra numbers into texture coordinates, with up to four per point. Standard glTF texture coordinates
hold two, so `newglb` drops the rest.

- **Older `glb` export:** also writes the full values as `_TB_UNITY_TEXCOORD_0` and `_1`, so nothing is lost.
- **`newglb` export:** bakes the shape at one moment for 20 brushes, using the shaders in Open Brush's
  `Assets/Shaders/BrushBaker Compute`. For six of them it also copies some lost numbers into spare UV sets.

| Brush | What its shader needs | Where it is in the file |
| --- | --- | --- |
| Electricity | Centre of the strand, and its width | Centre x and y in `TEXCOORD_1`, centre z and width in `TEXCOORD_2`, since 14 April 2026 |
| Smoke | Rotation of each puff | First value of `TEXCOORD_1`, since 3 August 2025 |
| WaveformParticles | Offset of each corner from its particle's centre | Only x and y are in the file. All of it can be worked out, because the centre is the average of the four corners |

## The work

Start with a current export, because the sample used so far is older and has neither Electricity nor Smoke. Shader
changes go in `blender-open-brush-materials` first, then get copied into this repo with `tools/sync_shared.py`.

1. **Make a test sketch.** Put all 20 baked brushes in one sketch, then export it from current Open Brush as `newglb`
   and older `glb`. Keep the `.tilt` too.
2. **Smoke.** Use the first value of `TEXCOORD_1` as the rotation in the baked version of the shader.
3. **WaveformParticles.** In `gltf.py`, average each group of four corners to get the centre, and store each corner's
   offset as `texcoord1`. Let the brush move again in baked files.
4. **Electricity.** Read `TEXCOORD_2` in `gltf.py`, make it available to the brush's movement, and let the brush draw
   its three strands again. The shader already has a branch that removes the baked movement.
5. **Older Electricity files.** Where `TEXCOORD_2` is missing, work out the centre and width from pairs of edge points.
   three-icosa does this in `ElectricityGeometry.js`.
6. **Check the other ten.** Compare BubbleWand, DanceFloor, Disco, KeijiroTube and the six particle brushes. Fix any
   that differ.
7. **Update the README.** It says Electricity and WaveformParticles can't move, and that particles lose their angles.

## Testing

A brush is done when its `newglb` import matches the `.tilt` import of the same sketch at the same frame.

- **Pictures:** render each of the 20 brushes from `.tilt`, `glb` and `newglb` side by side, at two different times so
  movement shows.
- **Automated tests:** add a small case to `tests/test_gltf.py` for each fix, including an older file with no
  `TEXCOORD_2`.
- **Blender versions:** 4.5, 5.0, 5.1 and 5.2.

## Open questions

- **Is WaveformParticles baked with movement already in it?** The bake uses each particle's creation time. If that time
  is negative, which may happen in a loaded sketch, the movement would be applied twice.
- **Is the Smoke bake slightly wrong?** `bakeSmoke.compute` centres each puff on the stroke, but the brush offsets puffs
  by about 10% of their size. Most of the other particle shaders use the offset centre. If it's visible, it's a small
  fix in Open Brush.
- **How much do older `newglb` files matter?** Smoke exported before 3 August 2025 has no rotation, so its puffs would
  get arbitrary angles.
- **Should `newglb` also write the `_TB_UNITY_TEXCOORD_` values?** Blender doesn't need them, but a brush added later
  could lose data in the same way.
