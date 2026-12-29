# Development

| Folder | What's in it |
|---|---|
| `live_painting/` | Receives strokes from Open Brush |
| `open_brush_materials/` | The brushes as Blender materials. It doesn't depend on the rest of the add-on |
| `parallel_strokes.py`, `stroke_worker.py` | Build a big sketch's strokes in several background copies of Blender's Python |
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

## Releases

Everything pushed or merged to `main` goes to users. [The release workflow](../.github/workflows/release.yml) runs the
tests in Blender 4.5 and 5.2, builds all three add-ons, makes a GitHub release and updates the list Blender installs them
from. If a test fails, nothing is released.

Changes to the other two add-ons are picked up by a check that runs about every 15 minutes:

| Add-on | Branch that's released |
|---|---|
| Open Brush | `main` of this repo |
| [Open Brush Render Engine](https://github.com/andybak/open_brush_blender/tree/stroke-normals) | `stroke-normals` |
| [Icosa Gallery Add-on](https://github.com/icosa-foundation/icosa-blender-plugin) | `main` |

- To release those straight away, or to retry, open **Actions > Release** on GitHub and click **Run workflow**.
- Pull requests to this repo run the tests without releasing anything.
- The last part of the version goes up by itself. To go from 0.6.x to 0.7.0, change `version` in
  `blender_manifest.toml`. Never lower it.
- Changes to only documentation, tests or examples aren't released.
- To undo a bad release, revert the commit and push. Users get the old code as a new version.
- GitHub turns off the 15-minute check if this repo has no activity for 60 days. The **Actions** tab has a button to
  turn it back on.

## Build it yourself

`tools/build_repository.py` builds the last commit of all three add-ons, and `index.json`, the list Blender installs them
from. It needs full copies of the other two repos next to this one.

```
python tools/build_repository.py --blender /path/to/blender --output-dir dist
```

To install from that, run `python -m http.server` in `dist` and add `http://localhost:8000/index.json` to Blender as a
remote repository.
