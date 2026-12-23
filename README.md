# Open Brush Importer for Blender

Import [Open Brush](https://openbrush.app/) and Tilt Brush sketches (`.tilt`) into Blender as Grease Pencil.

## Install

Needs Blender 4.5 or later.

1. Build the add-on: `blender --command extension build --source-dir .`
2. In Blender, go to **Edit > Preferences > Get Extensions**, choose **Install from Disk** in the
   menu at the top right, and select the `.zip` file.

## Use

**File > Import > Open Brush (.tilt)**

Each sketch becomes one Grease Pencil object, at life size, with a Grease Pencil layer for each Open Brush
layer. Hidden layers stay hidden.

Strokes look like plain colored lines unless you render with the
[Open Brush Render Engine](https://github.com/n1ckfg/open_brush_blender) add-on, which draws them with the
real brushes. If it's enabled, the import options can switch the scene to it.

## What isn't imported

- Models, images, videos, text, lights, cameras and environments
- Mirrors. Strokes drawn with a mirror are imported as ordinary strokes.
- Layer positions as editable settings. They are applied to the strokes.
- The look of brushes the render engine add-on doesn't have. They use its default brush.

## Development

`shared/` holds copies of files from
[openbrush-blender-connector](https://github.com/icosa-foundation/openbrush-blender-connector) and
[open-brush-python-tools](https://github.com/icosa-foundation/open-brush-python-tools). Edit them there, commit,
then run `python tools/sync_shared.py`. Use `--check` to see if they are out of date.

Run the tests with:

```
blender -b --factory-startup --python-exit-code 1 -P tests/test_import.py
```

## License

MIT, except `shared/tilt.py`, which is Apache 2.0 (see `shared/LICENSE-tilt.txt`).
