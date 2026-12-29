# Open Brush for Blender

Bring [Open Brush](https://openbrush.app/) and Tilt Brush sketches into Blender, looking like they do in Open Brush.

- **Import sketches** (`.tilt`) from your computer, as meshes, Grease Pencil or curves
- **Browse the [Icosa Gallery](https://icosa.gallery)** and import sketches from it
- **Paint live**: strokes appear in Blender as you paint them in Open Brush
- **Render** with EEVEE, Cycles, or Open Brush's own brush shaders

## Install

You need Blender 4.5 or later. There are three add-ons, and they're made to work together:

| Add-on | What it's for |
| --- | --- |
| **Open Brush** | Importing sketches and live painting |
| **Open Brush Render Engine** | The real brush shapes. Needed for meshes, and to render with Open Brush's shaders |
| **Icosa Gallery Add-on** | Finding and importing sketches from the gallery. Optional |

1. In Blender, open **Edit > Preferences > Get Extensions**. If Blender asks, allow online access.
2. Open the **Repositories** menu at the top right, click **+** and choose **Add Remote Repository**.
3. Paste this address, turn on **Check for Updates on Startup** if you want to hear about new versions, and click **Create**:

   ```
   https://icosa-foundation.github.io/blender-open-brush/index.json
   ```

4. Search for **Open Brush** and click **Install** on **Open Brush** and **Open Brush Render Engine**.
5. Search for **Icosa** and install **Icosa Gallery Add-on** if you want it.

<details>
<summary>Install from zip files instead</summary>

Download the zips from the [latest release](https://github.com/icosa-foundation/blender-open-brush/releases/latest).
The render engine has one for each type of computer: `windows_x64`, `windows_arm64`, `macos_arm64` (Apple silicon),
`macos_x64` (Intel) and `linux_x64`. In **Get Extensions**, open the menu at the top right, choose
**Install from Disk** and pick each zip. Blender won't tell you about updates.

</details>

### If you've used earlier versions

Remove these before you install, then restart Blender:

- **Open Brush Blender Connector**. Live painting is now part of the Open Brush add-on. Enter your connection settings again.
- Any copy of the add-ons that you installed by hand, including an `open_brush_blender` folder in Blender's `scripts/addons`.

## Import a sketch

1. Choose **File > Import > Open Brush (.tilt)** and select a sketch. Open Brush saves them in `Documents/Open Brush/Sketches`.
2. On the right, choose what to make and how to render it. These are good places to start:

   | You want | Import As | Render Engine |
   | --- | --- | --- |
   | The real brushes, in a normal Blender scene | Mesh | EEVEE |
   | The closest match to Open Brush | Mesh | Open Brush |
   | Strokes you can edit, with the real brushes | Grease Pencil | Open Brush |
   | Strokes you can edit, as flat colored lines | Grease Pencil | EEVEE or Cycles |

3. Click **Import Open Brush**.
4. Switch the viewport to **Rendered** shading, at the far right of the 3D view's header.
5. In **Render Properties > Color Management**, set **View Transform** to **Standard**. Blender's default changes the colors.

Choose the render engine when you import. Meshes are made differently for Open Brush, so to change to or from it later,
import the sketch again.

Big sketches can take a few minutes as meshes. [Import options](docs/import-options.md) explains everything else, including
playback, lights, cameras, glow and glTF files.

## Import from the Icosa Gallery

1. In the 3D view, press **N** and open the **Icosa Gallery** tab. You only need to log in for your own models and likes, or to upload.
2. Under **Search filters**, tick **Open Brush Sketches**, then search.
3. Click the preview to choose a sketch, set the **Sketch import options**, and click **Import sketch (.tilt)**.

## Paint live

> **This doesn't work with Open Brush 2.35.0 or earlier.** They can't send strokes to Blender. You need a build that
> includes [this change](https://github.com/icosa-foundation/open-brush/pull/1262), which isn't in a release yet.

1. Start Open Brush.
2. In Blender's 3D view, press **N** and open the **Open Brush** tab.
3. Choose the **Geometry** and **Render Engine**.
4. Click **Start Listener**, then **Register with Open Brush**.
5. Switch the viewport to **Rendered** shading and paint. Each stroke appears when you finish it.

Register again each time you restart Open Brush.

**If Open Brush is on another device**, such as a Quest:

1. Put both on the same network. Only use one you trust, as anyone on it can send strokes to Blender while it's listening.
2. In Open Brush's `Open Brush.cfg`, set `EnableApiRemoteCalls` to `true` under `Flags`, and restart it.
3. In the Open Brush add-on's preferences in Blender, set **Host** to the device's IP address, and click **Detect LAN IP**.
4. If your firewall asks, let Blender receive connections.

[More about live painting](live_painting/README.md), including how to send strokes from your own programs.

## Fix problems

| Problem | Try this |
| --- | --- |
| **Needs the Open Brush Render Engine add-on** | Install and enable it, as [above](#install). |
| **Open Brush Render Engine is missing GPU support** | Restart Blender. If it's still missing, uninstall the add-on and install it from the address above. |
| Strokes are flat, plain colors | Grease Pencil looks like this in EEVEE and Cycles. Import as **Mesh**, or render with **Open Brush**. |
| Colors look washed out | Set **View Transform** to **Standard** in **Render Properties > Color Management**. |
| Everything is dark | Turn on **Import Lights**, or add a light. Many brushes react to light. |
| Parts are black or missing in Cycles | Raise **Transparent Bounces** in **Render Properties > Light Paths**. |
| Open Brush is in the render engine list twice, or the add-on won't enable | Remove [older copies](#if-youve-used-earlier-versions) and restart Blender. |
| **Failed to connect to Open Brush** | Check that Open Brush is running, and the **Host** in the add-on's preferences. |
| Registered, but no strokes appear | Check that your [Open Brush version](#paint-live) can send them, and your firewall. |
| **Couldn't use port 8080** | Another program is using it. Choose another **Listener Port** in the add-on's preferences, then register again. |

Still stuck? [Open an issue](https://github.com/icosa-foundation/blender-open-brush/issues) with your Blender version and
what you see in **Window > Toggle System Console** (on a Mac or Linux, start Blender from a terminal).

## More

- [Import options](docs/import-options.md)
- [Live painting](live_painting/README.md)
- [Development](docs/development.md)

The Open Brush Render Engine is by Nick Fox-Gieg. This uses
[a version with extra features](https://github.com/andybak/open_brush_blender/tree/stroke-normals) of
[the original](https://github.com/n1ckfg/open_brush_blender).
## License

MIT, except `environments.json` (adapted from [Open Brush](https://github.com/icosa-foundation/open-brush)),
`shared/tilt.py` and `open_brush_materials/`, which are Apache 2.0 (see `shared/LICENSE-tilt.txt`
and `open_brush_materials/LICENSE`).
