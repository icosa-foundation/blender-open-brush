# Live painting

Part of the [Open Brush add-on](../README.md).

Stream your Open Brush drawings directly into Blender in real-time! Choose Grease Pencil, Mesh or Curves as you paint.

## Features

 **Real-time Streaming** - See your Open Brush strokes appear in Blender instantly  
 **100+ Brush Support** - All Open Brush brushes mapped with appropriate properties  
️ **Output Modes** - Choose Grease Pencil, Mesh or Curves
 **Brush-Specific Properties** - Each brush has unique corner types, caps, and emission settings  
 **Pressure Sensitivity** - Pressure data preserved for compatible brushes  
 **Color Matching** - Stroke colors automatically match your Open Brush palette  

## Requirements

- The [Open Brush add-on](../README.md) installed in Blender 4.5 or later
- **Open Brush** running locally or on a reachable device, or your own sender. Releases up to 2.35.0 can't send
  strokes to Blender. You need a build that includes [PR 1262](https://github.com/icosa-foundation/open-brush/pull/1262)
- Windows, macOS, or Linux

## Quick Start

### 1. Start the Listener

1. Open Blender and press **N** to show the sidebar
2. Click the **Open Brush** tab
3. Click **Start Listener**

### 2. Connect Open Brush

4. Click **Register with Open Brush** (Open Brush must be running)
5. You should see a confirmation message

### 3. Start Drawing!

6. Draw in Open Brush - your strokes will appear in Blender in real-time!

## Usage

## Geometry and renderer

In the 3D Viewport, open **N → Open Brush**. Select **Geometry** and **Render Engine** independently.
**Keep Current** respects the scene setting. An explicit engine takes effect for the entire scene
when the next batch arrives. Existing geometry stays in its original form.

| Geometry | EEVEE or Cycles | Open Brush |
| --- | --- | --- |
| Grease Pencil | Editable colored strokes | Brush geometry and WGSL shaders |
| Mesh | Brush meshes, node materials and animation | Indexed brush meshes and GPU animation |
| Curves | Editable 3D poly splines with bevels | Brush shaders on the paths |

Mesh and the Open Brush renderer need the
Open Brush Render Engine add-on. See [how to install it](../README.md#install).

For **Mesh + EEVEE**, use Rendered shading to see camera-facing particles. Set **Additive Boost**
before starting a stream. Later, adjust it on the stream root. Live painting uses your existing
lights, world and compositor. Use a lit scene for shaded brushes.

Live batches append to a dedicated stream object. Grease Pencil uses the current frame.
Mesh adds one object per brush in each batch without regenerating earlier meshes.
Curves use a single color per stroke and Blender's path orientation.

### Stroke format

With **HTTP Listener** selected, choose **Stroke Format** in the add-on's preferences,
then register again. **Auto** asks Open Brush once whether it supports OBS1. It requests
binary if the Open Brush build supports it, otherwise legacy text.
Choose JSON for easy inspection. Gzip is negotiated separately and applies to new POSTs
of at least 4096 bytes. Polling remains text-only.

**Legacy Text** retains the original commands.
[PR 1262](https://github.com/icosa-foundation/open-brush/pull/1262) added absolute widths.
Older builds without absolute widths cannot reliably reproduce scaled strokes.
Text omits the seed and clock, so the add-on estimates scale, derives a seed from the path
and uses 16 ms per point. The new formats preserve these values directly.

### Send a stroke

Start the Blender listener. A sender needs no registration.
This example draws a red Ink stroke in Blender.

```sh
curl http://127.0.0.1:8080/ -H 'Content-Type: application/json' \
  -d '{"brush":"Ink","color":[1,0,0],"size":0.5,"points":[[0,0,0],[1,0,0],[2,1,0]]}'
```

To draw in an updated Open Brush build, send the same POST to
`http://127.0.0.1:40074/api/v1/strokes`. A successful response means queued for the main
thread. A brush name must resolve in the receiving app. Use the brush GUID for portability.
For example, from Python, `stroke_wire.post_stroke(url, stroke, binary=True, compress=True)`
sends one `SketchStroke` in its own coordinate space. Apply layer transforms first
when sending a drawing in scene space. Both formats use a single color per stroke.

| JSON field | Meaning |
| --- | --- |
| `brush` | Name or GUID |
| `color` | sRGB [r,g,b] or [r,g,b,a] in 0–1. Alpha defaults to 1 |
| `size` | Positive pointer width in Open Brush units. One unit is 0.1 m |
| `scale` | Optional positive multiplier, default 1. Canvas width equals size × scale |
| `seed` | Optional signed 32-bit integer, default 0 |
| `points` | At least two points in left-handed, Y-up canvas space |
| `sequence` | Optional diagnostic counter, without deduplication or reordering |

A point can be `[x,y,z]`, `[x,y,z,pressure]` or `[x,y,z,qx,qy,qz,qw,pressure,time_ms]`.
The quaternion form can omit the last one or two entries. Defaults are identity rotation,
pressure 1 and 16 ms per point from zero. Timestamps are unsigned 32-bit sketch milliseconds.

### Receive strokes

The [standalone Python receiver](../examples/receive_strokes.py) prints the brush and point
count for each JSON stroke. It uses only the Python 3 standard library. From the repository
root, run `python3 examples/receive_strokes.py`. It listens on this computer on port 8081,
so it can run alongside Blender.

To test without Open Brush, run this in a second terminal.

```sh
curl -i http://127.0.0.1:8081/ -H 'Content-Type: application/json' \
  -d '{"brush":"Ink","color":[1,0,0],"size":0.5,"points":[[0,0,0],[1,0,0],[2,1,0]]}'
```

Expect HTTP 204 and `Ink 3 points` in the receiver terminal. To receive actual strokes,
start Open Brush on the same computer, register the callback below, then finish a stroke.
Press Ctrl+C in the receiver terminal to stop it.

```sh
curl 'http://127.0.0.1:40074/api/v1?listenfor.strokes.json=http://127.0.0.1:8081/'
```

For your own client, `GET /api/v1?query.strokes.format` returns `OBS1` when the build
supports both JSON and binary. Use legacy text if the query is unknown.

Register a callback with one GET to Open Brush. Replace the callback address with one
reachable from the device. A new registration for the same URL replaces the previous format.

```text
/api/v1?listenfor.strokes.json=http://localhost:8080/
/api/v1?listenfor.strokes.binary=http://localhost:8080/,true
/api/v1?listenfor.strokes=http://localhost:8080/
```

The optional trailing `,true` enables gzip for JSON or binary. Decode gzip only when
`Content-Encoding: gzip` is present. JSON sends one object per POST. Binary can concatenate
records in a single POST for playback. Both receivers limit decoded bodies to 16 MiB and
binary batches to 4096 records. Delivery is best effort. A slow callback can lose strokes
when its 16 MiB queue fills. There is no automatic retry.

### OBS1 binary layout

Use `Content-Type: application/vnd.openbrush.strokes`. All fields are little-endian with
no padding. Python's `struct` layouts are `<4sI16s6fiI` for the 56-byte header and
`<8fI` for each 36-byte point.

| Offset | Field |
| --- | --- |
| 0 | Four ASCII bytes `OBS1` |
| 4 | Sequence, uint32. Use 0 if unused |
| 8 | Brush GUID, 16 bytes in .NET Guid.ToByteArray order (Python UUID.bytes_le) |
| 24 | R, G, B, A, size, scale as six float32 values |
| 48 | Seed, int32 |
| 52 | Point count, uint32 |
| 56 | Points in full JSON order, eight float32 values and a uint32 timestamp each |

## Troubleshooting

### "Failed to connect to Open Brush"
- Make sure Open Brush is running
- Check the host and callback addresses in the add-on's preferences
- Try clicking **Register with Open Brush** again

### Strokes not appearing
- Verify the listener is started (button should say "Stop Listener")
- Check the Blender console for error messages
- Check the Open Brush panel for missing add-ons or renderer dependencies

### Strokes are too small/large
- Brush size is controlled by Open Brush's brush size setting
- Each brush has its own size range (see `../brush_sizes.py`)
- Sketches arrive at life size: 10 Open Brush units = 1 Blender meter

### Coordinate mismatch
- Strokes are automatically converted from Unity coordinates (Z-forward) to Blender coordinates (Z-up)
- If strokes appear rotated, check the coordinate conversion in the stroke consumer

## Advanced Configuration

### Customizing Brush Mappings

Edit `../brush_mappings.py` to customize how Open Brush brushes map to Blender properties:

```python
"brush-guid-here": BrushMapping(
    name="MyBrush",
    corner_type='ROUND',      # 'ROUND', 'SHARP', 'FLAT'
    cap_mode='ROUND',         # 'ROUND', 'FLAT'
    use_emission=True,        # Make material glow
    emission_strength=2.0,    # Glow intensity
)
```

### Port Configuration

Set the listener port (default 8080) and callback host in the add-on's preferences.
For Quest, enable Flags.EnableApiRemoteCalls in Open Brush and set the callback host to
the Blender computer's LAN address on your trusted network.

## Technical Details

### Data Flow

1. Open Brush sends JSON or binary via POST, or legacy commands via GET or POST
2. HTTP server queues the data
3. Blender timer processes queue every 0.1 seconds
4. Stroke consumer creates Blender objects with appropriate properties
5. Viewport updates to show new strokes

### Coordinate Conversion

Open Brush uses Unity's left-handed coordinate system (Z-forward), while Blender uses a right-handed system (Z-up). The conversion is:

- Unity `(X, Y, Z)` → Blender `(X, Z, Y) × 0.1` (decimeters to meters)

## Contributing

Contributions are welcome! Areas for improvement:

- Additional brush property mappings
- Material/shader enhancements for emissive brushes
- Animation support for audio-reactive brushes
- Performance optimizations for large stroke counts

## License

This project is licensed under the MIT License

## Credits

- **Open Brush** - [icosa-foundation/open-brush](https://github.com/icosa-foundation/open-brush)
- **Brush Metadata** - Extracted from [three-icosa](https://github.com/icosa-foundation/three-icosa)

## Support

For issues, questions, or feature requests, please open an issue on GitHub.

---
