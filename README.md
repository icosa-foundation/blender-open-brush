# Open Brush for Blender

Import [Open Brush](https://openbrush.app/) and Tilt Brush sketches (`.tilt`) into Blender, as Grease Pencil, meshes or curves.
Sketches exported as glTF get their real brush materials too.
Or [paint in Open Brush and watch the strokes appear in Blender](live_painting/README.md).

## Install

Needs Blender 4.5 or later.

1. Build the add-on: `blender --command extension build --source-dir .`
2. In Blender, go to **Edit > Preferences > Get Extensions**, choose **Install from Disk** in the
   menu at the top right, and select the `.zip` file.

If you have the separate Open Brush Blender Connector add-on, disable it and restart Blender. Live painting is
part of this add-on now, and its connection settings need entering again.

## Use

**File > Import > Open Brush (.tilt)**

Choose **Import As** (Grease Pencil, Mesh or Curves) and **Render Engine** independently.
Your choices are remembered the next time you start Blender.
**Keep Current** leaves the scene unchanged. Choosing **EEVEE**, **Cycles** or **Open Brush**
changes the engine for the whole scene after a successful import.

| Import As | EEVEE or Cycles | Open Brush |
| --- | --- | --- |
| Grease Pencil | Editable colored lines | Editable strokes replayed with brush geometry and WGSL shaders |
| Mesh | Blender meshes with node materials and motion modifiers | Indexed brush meshes with WGSL shaders and GPU particle animation |
| Curves | Editable 3D poly splines with bevels | Brush shaders on the editable paths |

[Live painting](live_painting/README.md) makes strokes in the same way. They are added to the scene
without loading a sketch environment.

For Mesh or Open Brush rendering, enable the [Open Brush Render Engine add-on with shared stroke replay](https://github.com/andybak/open_brush_blender/tree/stroke-normals).
Only Open Brush rendering needs **Install GPU Support (wgpu)** in its preferences.
Reimport older sketches to get the recorded stroke attributes and mesh shader data.

Sketches are imported at life size. Hidden layers stay hidden. All modes offer **Thumbnail Camera**.
Turn it on to add a camera at the saved thumbnail viewpoint and make it active. The importer keeps the
render dimensions. For a square thumbnail, use a square render to compare framing. Open Brush doesn't
save the lens here, so the camera uses its default 80° vertical field of view. Adjust the camera lens
if the sketch was saved with a different setting.

**Stroke Playback** is off by default. Select **Fit Frame Range** to draw over the current timeline,
or **Recorded Timing** to preserve pauses at the scene frame rate. Playback starts with the earliest
timestamp across all layers. Scrub the timeline or press Space. Disable the Open Brush Playback
modifier to see the full sketch. Points without timing appear immediately. Mesh vertices use the
nearest stroke point's time, so wide or intersecting strokes can reveal out of order.

**Camera Paths** adds an animated camera for each recorded path in either mode. The first path
becomes active, even if you also import the thumbnail. Play from the scene start, or select a
different camera and make it active. Position, rotation and lens are sampled into keyframes.
Timing approximates Open Brush's speed controls using the scene frame rate. Each path plays once.

**Models** loads GLB, glTF, OBJ, FBX, STL and PLY files with Blender's importers. Repeated placements
share a collection. Missing or unsupported assets appear as named empties. Set **Media Library**
to the folder containing Models and Images, or leave it blank to look next to Sketches and then
under Documents/Open Brush. Only import external assets from sketches and libraries you trust.

**Images** creates textured planes with the saved aspect ratio, size, orientation and opacity.
Placements with the same settings share their mesh and material.

**Text** creates editable text with the saved fill color and extrusion. Font matching uses loaded
fonts, the Fonts directory in or next to Media Library, and common system font directories.
Unmatched names are kept on the object as `open_brush_font` and use Blender's default font.
Text layout is approximate. Outlines and image extrusion aren't reproduced.

With **Open Brush** rendering, lit strokes use the imported ambient color and only the two
directional lights named **Shadow** and **NoShadow**. You can rename or rotate these Suns
and edit their color and energy. Only **Shadow** can cast shadows. Other lights, including
placed lights, have no effect on the Open Brush shaders. Edit **Ambient** in Render Properties
under **Open Brush**. A later lighting import replaces the scene's two brush light assignments.

### Grease Pencil

One Grease Pencil object holds a layer for each Open Brush layer. Recorded pressure, timing,
size, scale and seed let the engine use the same brush generator as Mesh. Editing a radius or
converting to a fitted curve switches that stroke to Blender's evaluated widths.

### Curves

One 3D poly spline per stroke with pressure-dependent radius and the first point's color.
Curves use Blender's path orientation and do not include recorded stroke playback.
Choose Grease Pencil or Mesh to preserve pointer orientation and per-point colors.

### Mesh

For Open Brush rendering, the importer keeps both sides of brush ribbons and disables the
Blender brush motion modifiers. The WGSL shaders handle that motion. Playback stays enabled
if selected. If you change between native and Open Brush rendering later, reimport the mesh
with the target engine selected to get the corresponding faces and modifiers.

You get a collection for each layer, holding one mesh and material for each brush. Move the whole sketch with
the empty they are parented to.

For EEVEE and Cycles, materials are Open Brush's own shaders, turned into Blender nodes by
[open_brush_materials](open_brush_materials/README.md).

**Additive ribbons in EEVEE** can draw the same colour twice in Open Brush, once per face.
When the importer merges those faces on a quad strip, it combines the two matching contributions
in sRGB before converting to linear light. Particles and tubes skip this step.

**Additive Boost** adjusts how bright separate strokes look when they overlap. EEVEE adds
them in linear light, so the result can still be too dark. Try 1 for overlapping strokes or
0 (the default) for single strokes on black. Both settings keep the ribbon face correction.
Select the sketch's parent empty and adjust **Object Properties → Custom Properties →
Additive Boost** from 0 to 4. Up to 1, it lifts low and middle values. Above 1 it also multiplies
emission by the slider value. Strong boosts can wash out strokes on black. These changes are
independent of Glow and stay on the imported materials if you switch renderers.

**Transparent Bounces** appears for meshes when you choose **Cycles**. It sets how many see-through surfaces
Cycles looks through before showing black, for the whole scene. Blender's default of 8 hides parts of
sketches with a lot of smoke or soft brushes, so the importer uses 128. Lower it to render faster.
**Keep Current** doesn't change it. You can also adjust it later in **Render Properties > Light Paths**.

**Import Lights** and **Import Sky** are on by default. Lights adds Sun lights, placed lights and a new
World with the ambient color. Sky adds the background gradient to that World. Saved lighting and environment
settings override the bundled preset defaults. The visible sky and ambient lighting are separate. Existing
lights still contribute, so remove the startup light for a closer match. Turn both options off to keep the
current lighting and World.

For Grease Pencil and Curves, these are off by default unless you use the Open Brush renderer, so importing
leaves your lighting and World alone. They have their own settings, separate from the ones for meshes.
In EEVEE and Cycles, Grease Pencil strokes keep their own flat colors whatever the lighting. To let lights
affect them, set `use_grease_pencil_lights` to `True` on the object with Python.

**Fog** adds the environment's exponential fog using the depth pass in the scene compositor.
It's off by default and affects the entire frame. Depth can be inaccurate on transparent surfaces.
Use Rendered shading with compositing enabled or render the scene to see it.

For the closest match:

- Set the view transform to **Standard** (Render Properties > Color Management).
- Use Rendered shading in EEVEE. Particles face the current view as you orbit. Solid shading shows the flat quads.
- Play the timeline to see brushes move.
- Turn on **Glow** in the import options, so bright brushes spread light. It adds a Glare node to the scene's
  compositing, which affects everything in the scene. To see it in the viewport, turn on Compositor in the
  viewport's shading options.

Big sketches are slow: one with 99,000 strokes took two minutes and made 20 million vertices.

For writing your own shaders, meshes have these attributes. Positions, distances and directions in them are in Blender's
axes and in meters.

| Attribute | Contents |
|---|---|
| `Col` | Stroke color and opacity |
| `UVMap` | Texture coordinates |
| `texcoord0`, `texcoord1`, `texcoord2` | Other values the brush gives its shader in Open Brush, where it has any |
| `normal_data` | The same, for brushes that keep something else in place of normals |
| `tangent` | Tangents, where the brush has them |

## glTF

Import `.glb` and `.gltf` files as usual, with **File > Import > glTF 2.0**. Brushes are recognized and get the same
materials as in Mesh, above. The Open Brush Render Engine add-on isn't needed. The import options have an Open Brush
section where you can turn this off, or turn on Glow.

Import the `.tilt` file instead if you have it, or export with Open Brush's older `glb` format rather than `newglb`.
Newer exports leave out some of what brushes need:

- Electricity and WaveformParticles don't move, and Electricity is drawn once instead of three times.
- Particles aren't turned as they were painted, because their angles are missing.

glTF 1 files, which Tilt Brush and Poly also made, can't be imported because Blender doesn't support them.

## What isn't imported

This is about `.tilt` files.

- Videos and environment geometry
- Skybox images and reflection cubemaps. Mesh uses the gradient colors and approximates reflection
  intensity and light falloff. Grease Pencil doesn't import lighting or fog.
- Mirrors. Strokes drawn with a mirror are imported as ordinary strokes.
- Layer positions as editable settings. They are applied to the strokes.
- The look of brushes the render engine add-on doesn't have. Meshes use a flat ribbon for these, except
  for the Quill brushes, which this add-on makes itself.
- In meshes, the back of double-sided strokes, as Blender shows both sides of the front. DoubleFlat's back
  is a different color in Open Brush.

## Development

| Folder | What's in it |
|---|---|
| `live_painting/` | Receives strokes from Open Brush |
| `open_brush_materials/` | The brushes as Blender materials. It doesn't depend on the rest of the add-on |
| `shared/` | A copy of `tilt.py` from [open-brush-python-tools](https://github.com/icosa-foundation/open-brush-python-tools) |

Edit `tilt.py` in open-brush-python-tools, commit, then run `python tools/sync_shared.py`. Use `--check` to see if
the copy is out of date.

To refresh the bundled preset values in `environments.json`, run
`python tools/sync_environments.py /path/to/open-brush`. The script extracts colors, rotations,
intensities and fog from Open Brush's `Assets/Resources/Environments` Unity assets.

Run the tests with these. The mesh and live painting ones need a copy of `open_brush_blender` next to this repo.

```
blender -b --factory-startup --python-exit-code 1 -P tests/test_import.py
blender -b --factory-startup --python-exit-code 1 -P tests/test_gltf.py
blender -b --factory-startup --python-exit-code 1 -P tests/test_stream.py
blender -b --factory-startup --python-exit-code 1 -P tests/test_materials_build.py
python tests/test_materials_compile.py
```

## License

MIT, except `environments.json` (adapted from [Open Brush](https://github.com/icosa-foundation/open-brush)),
`shared/tilt.py` and `open_brush_materials/`, which are Apache 2.0 (see `shared/LICENSE-tilt.txt`
and `open_brush_materials/LICENSE`).
