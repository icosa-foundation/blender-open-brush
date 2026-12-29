# Development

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

## Build and publish

`tools/build_repository.py` builds all three add-ons and `index.json`, the list Blender installs them from.
It needs copies of [open_brush_blender](https://github.com/andybak/open_brush_blender/tree/stroke-normals) and
[icosa-blender-plugin](https://github.com/icosa-foundation/icosa-blender-plugin) next to this repo, and packages the
last commit of each.

1. Raise `version` in the `blender_manifest.toml` of each add-on that changed. Blender only offers an update when
   the version goes up.
2. Commit, then build with the address the release will have. This example is for a release tagged `v0.6.0`:

   ```
   python tools/build_repository.py --blender /path/to/blender --output-dir dist --download-url https://github.com/icosa-foundation/blender-open-brush/releases/download/v0.6.0
   ```

3. Make the GitHub release and upload every zip.
4. Copy `dist/index.json` to `docs/index.json`, commit and push. GitHub Pages serves it from there. Do this last, so
   that the list never points to files that aren't there yet.

To try a build first, leave out `--download-url`, run `python -m http.server` in `dist` and add
`http://localhost:8000/index.json` to Blender as a remote repository.
