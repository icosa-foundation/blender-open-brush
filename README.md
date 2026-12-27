# Open Brush Blender Connector

Stream your Open Brush drawings directly into Blender in real-time! Choose Grease Pencil, Mesh or Curves as you paint.

![Open Brush to Blender](https://img.shields.io/badge/Open%20Brush-Blender-orange)
![Blender 5.0+](https://img.shields.io/badge/Blender-5.0%2B-blue)

## Features

 **Real-time Streaming** - See your Open Brush strokes appear in Blender instantly  
 **100+ Brush Support** - All Open Brush brushes mapped with appropriate properties  
️ **Output Modes** - Choose Grease Pencil, Mesh or Curves
 **Brush-Specific Properties** - Each brush has unique corner types, caps, and emission settings  
 **Pressure Sensitivity** - Pressure data preserved for compatible brushes  
 **Color Matching** - Stroke colors automatically match your Open Brush palette  

## Requirements

- **Blender 5.0 or later**
- **Open Brush** running locally or on a reachable device
- Windows, macOS, or Linux

## Installation

### Method 1: Blender Extensions (Recommended)

1. Download the latest release as a `.zip` file
2. In Blender, go to **Edit → Preferences → Extensions**
3. Click **Install from Disk** and select the downloaded `.zip` file
4. Enable the "HTTP Listener" extension

### Method 2: Manual Installation

1. Clone or download this repository
2. Copy the entire folder to your Blender extensions directory:
   - **Windows**: `%APPDATA%\Blender Foundation\Blender\5.0\extensions\user_default\`
   - **macOS**: `~/Library/Application Support/Blender/5.0/extensions/user_default/`
   - **Linux**: `~/.config/blender/5.0/extensions/user_default/`
3. Restart Blender
4. Enable the addon in **Edit → Preferences → Extensions**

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

Enable the [Open Brush Importer](https://github.com/icosa-foundation/blender-tilt-importer)
for the shared pipeline. Mesh also requires the
[Open Brush Render Engine](https://github.com/andybak/open_brush_blender/tree/stroke-normals)
add-on. Only rendering with Open Brush requires its wgpu installation.
With no importer, Grease Pencil and Curves still work with **Keep Current**.

For **Mesh + EEVEE**, use Rendered shading to see camera-facing particles. Set **Additive Boost**
before starting a stream. Later, adjust it on the stream root. The connector uses your existing
lights, world and compositor. Use a lit scene for shaded brushes.

Live batches append to a dedicated stream object. Grease Pencil uses the current frame.
Mesh adds one object per brush in each batch without regenerating earlier meshes.
Curves use a single color per stroke and Blender's path orientation.

### Stroke data

Use an Open Brush build with [PR 1262](https://github.com/icosa-foundation/open-brush/pull/1262)
for absolute widths on scaled canvases. The connector keeps pointer orientation, pressure, RGB,
positions and width. It estimates canvas scale from the slider and absolute width.
During playback the transmitted slider is itself scaled, so the original scale can be ambiguous.
The protocol omits seeds and timestamps. The connector derives a stable seed from the path
and assigns 16 ms per point. Random particles and timing can differ from a saved sketch.

## Troubleshooting

### "Failed to connect to Open Brush"
- Make sure Open Brush is running
- Check the host and callback addresses in the connector preferences
- Try clicking **Register with Open Brush** again

### Strokes not appearing
- Verify the listener is started (button should say "Stop Listener")
- Check the Blender console for error messages
- Check the Open Brush panel for missing add-ons or renderer dependencies

### Strokes are too small/large
- Brush size is controlled by Open Brush's brush size setting
- Each brush has its own size range (see `brush_sizes.py`)
- Sketches arrive at life size: 10 Open Brush units = 1 Blender meter

### Coordinate mismatch
- Strokes are automatically converted from Unity coordinates (Z-forward) to Blender coordinates (Z-up)
- If strokes appear rotated, check the coordinate conversion in the stroke consumer

## Advanced Configuration

### Customizing Brush Mappings

Edit `brush_mappings.py` to customize how Open Brush brushes map to Blender properties:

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

Set the listener port (default 8080) and callback host in the connector preferences.
For Quest, enable Flags.EnableApiRemoteCalls in Open Brush and set the callback host to
the Blender computer's LAN address on your trusted network.

## Technical Details

### Data Flow

1. Open Brush sends stroke data via HTTP POST/GET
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
