"""Place widgets on their saved layers and share source data within an import."""

import math
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from .scene_objects import components, transform
from .shared.grease_pencil_strokes import srgb_to_linear
from .shared.brush_sizes import UNITS_TO_METERS

_SWAP = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


def _find(folder, name):
    """Resolve only files inside the selected library, including after symlinks."""
    if not isinstance(name, str) or not name:
        return None
    try:
        path = Path(name.replace('\\', '/'))
        if path.is_absolute() or '..' in path.parts:
            return None
        if path.parts[:1] == ('Media Library',):
            path = Path(*path.parts[1:])
        if path.parts[:1] == (folder.name,):
            path = Path(*path.parts[1:])
        source = (folder / path).resolve()
        if source.is_relative_to(folder.resolve()) and source.is_file():
            return source
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _model(context, path):
    """Run Blender's native import once, keeping the source collection out of the scene."""
    operators = {
        '.glb': bpy.ops.import_scene.gltf, '.gltf': bpy.ops.import_scene.gltf,
        '.obj': bpy.ops.wm.obj_import, '.fbx': bpy.ops.import_scene.fbx,
        '.stl': bpy.ops.wm.stl_import, '.ply': bpy.ops.wm.ply_import,
    }
    op = operators.get(path.suffix.lower())
    if op is None:
        return None
    scene = context.scene
    camera, active = scene.camera, context.view_layer.objects.active
    frame, start, end = scene.frame_current, scene.frame_start, scene.frame_end
    existing = set(bpy.data.objects)
    collections = set(bpy.data.collections)
    source = None
    try:
        status = op(filepath=str(path))
        objects = set(bpy.data.objects) - existing
        if 'FINISHED' in status and objects:
            source = bpy.data.collections.new(path.stem)
            for ob in objects:
                source.objects.link(ob)
                for collection in ob.users_collection:
                    if collection != source:
                        collection.objects.unlink(ob)
    except (RuntimeError, ValueError, OSError, AttributeError) as exc:
        print(f"Open Brush: couldn't import {path}: {exc}")
    finally:
        if source is None:
            for ob in set(bpy.data.objects) - existing:
                bpy.data.objects.remove(ob, do_unlink=True)
        for collection in set(bpy.data.collections) - collections:
            if collection != source and not collection.objects:
                bpy.data.collections.remove(collection)
        scene.camera = camera
        scene.frame_start, scene.frame_end = start, end
        if scene.frame_current != frame:
            scene.frame_set(frame)
        context.view_layer.objects.active = active
    return source


def _item(entry, key, i, default=None):
    values = entry.get(key)
    return values[i] if isinstance(values, list) and i < len(values) else default


class Widgets:
    def __init__(self, context, root, layers, filepath, directory):
        self.context, self.root, self.layers = context, root, layers
        self.cache, self.missing = {}, set()
        adjacent = Path(filepath).parent.parent / 'Media Library'
        if directory:
            self.library = Path(bpy.path.abspath(directory)).expanduser()
        elif adjacent.is_dir():
            self.library = adjacent
        else:
            self.library = Path.home() / 'Documents/Open Brush/Media Library'

    def place(self, name, data, xf, layer_id):
        if not isinstance(xf, list) or len(xf) != 3 or not isinstance(xf[2], (int, float)):
            return None
        pose = transform([xf[0], xf[1], abs(xf[2])])
        if pose is None:
            return None
        if xf[2] < 0:
            pose = pose @ Matrix.Scale(-1, 4)
        collection = self.root.users_collection[0]
        hidden = False
        if isinstance(layer_id, int) and 0 <= layer_id < len(self.layers):
            layer = self.layers[layer_id]
            pose = Matrix.LocRotScale(layer.position, Matrix(layer.rotation), (layer.scale,) * 3) @ pose
            if self.root.type == 'EMPTY':
                collection = collection.children[layer_id]
            else:
                hidden = not layer.visible
        pose = _SWAP @ pose @ _SWAP
        pose.translation *= UNITS_TO_METERS
        ob = bpy.data.objects.new(name, data)
        ob.parent = self.root
        ob.matrix_basis = pose
        ob.hide_render = ob.hide_viewport = hidden
        collection.objects.link(ob)
        return ob

    def placeholder(self, name, xf, layer):
        ob = self.place("Missing " + name, None, xf, layer)
        if ob:
            ob.empty_display_type = 'CUBE'
            ob.empty_display_size = 0.1
            ob['open_brush_missing'] = name
            self.missing.add(name)

    def models(self, entries):
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get('FilePath') or entry.get('AssetId') or "Model"
            path = _find(self.library / 'Models', entry.get('FilePath'))
            transforms = entry.get('RawTransforms') or entry.get('Transforms') or []
            if path and path not in self.cache:
                self.cache[path] = _model(self.context, path)
            source = self.cache.get(path)
            for i, xf in enumerate(transforms):
                layer = _item(entry, 'LayerIds', i, 0)
                if source is None:
                    self.placeholder(str(name), xf, layer)
                    continue
                ob = self.place(path.stem, None, xf, layer)
                if ob:
                    ob.instance_type = 'COLLECTION'
                    ob.instance_collection = source
                    ob.empty_display_size = 0.1
                    if not entry.get('RawTransforms'):
                        # Pre-M13 models use a centered, normalized 25 cm box.
                        corners = [o.matrix_world @ Vector(c) for o in source.objects
                                   if o.type == 'MESH' for c in o.bound_box]
                        if corners:
                            low, high = (Vector(list(map(fn, zip(*corners)))) for fn in (min, max))
                            size = max(high - low)
                            if size:
                                ob.matrix_basis = (ob.matrix_basis @ Matrix.Scale(0.25 / size, 4)
                                                   @ Matrix.Translation(-(high + low) / 2))

    def images(self, entries):
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get('FilePath') or entry.get('FileName') or "Image"
            folder = self.library / 'Images'
            path = _find(folder, name) or _find(folder, entry.get('FileName'))
            image = None
            if path:
                try:
                    image = bpy.data.images.load(str(path), check_existing=True)
                except RuntimeError:
                    pass
            for i, xf in enumerate(entry.get('Transforms') or []):
                layer = _item(entry, 'LayerIds', i, 0)
                if not image or not image.size[1]:
                    self.placeholder(str(name), xf, layer)
                    continue
                aspect = entry.get('AspectRatio')
                if not isinstance(aspect, (float, int)) or not 0 < aspect < 1e6:
                    aspect = image.size[0] / image.size[1]
                opacity = _item(entry, 'Opacities', i, 1)
                opacity = max(0, min(1, opacity)) if isinstance(opacity, (int, float)) else 1
                two_sided = bool(_item(entry, 'TwoSidedFlags', i, True))
                key = (path, aspect, opacity, two_sided)
                if key not in self.cache:
                    self.cache[key] = _plane(image, aspect, opacity, two_sided)
                self.place(path.stem, self.cache[key], xf, layer)

    def text(self, entries):
        for entry in entries or []:
            if not isinstance(entry, dict) or not isinstance(entry.get('Text'), str):
                continue
            body = entry['Text']
            name = body[:40].strip() or "Text"
            font = bpy.data.curves.new(name, 'FONT')
            ob = self.place(name, font, entry.get('Transform'), entry.get('LayerId', 0))
            if ob is None:
                bpy.data.curves.remove(font)
                continue
            # TextMeshPro's 12 point world-space prefab is 1.2 Unity units per em.
            font.size = 1.2 * UNITS_TO_METERS
            font.body = body
            font.align_x, font.align_y = 'CENTER', 'CENTER'
            ob.matrix_basis = ob.matrix_basis @ Matrix.Rotation(math.pi / 2, 4, 'X')
            requested = entry.get('Font')
            if isinstance(requested, str) and requested:
                ob['open_brush_font'] = requested
                key = ('font', requested)
                if key not in self.cache:
                    self.cache[key] = _font(requested, self.library)
                if self.cache[key]:
                    font.font = self.cache[key]
            depth = entry.get('ExtrudeDepth')
            if isinstance(depth, (int, float)) and 0 < depth < 1e6:
                font.extrude = depth * UNITS_TO_METERS / 2
            fill = components(entry.get('FillColor'), 4) or [1, 1, 1, 1]
            rgba = (*(srgb_to_linear(max(0, c)) for c in fill[:3]), fill[3])
            key = ('text', rgba)
            if key not in self.cache:
                material = bpy.data.materials.new("Open Brush Text")
                material.diffuse_color = rgba
                if bpy.app.version < (5, 0, 0):
                    material.use_nodes = True
                shader = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
                shader.inputs['Base Color'].default_value = rgba
                shader.inputs['Alpha'].default_value = rgba[3]
                self.cache[key] = material
            font.materials.append(self.cache[key])


def _font(name, library):
    def normalized(s):
        return ''.join(c for c in s.casefold() if c.isalnum()).removesuffix('regular')

    wanted = normalized(Path(name).stem)
    for font in bpy.data.fonts:
        if normalized(font.name) == wanted:
            return font
    for folder in (library / 'Fonts', library.parent / 'Fonts', Path.home() / 'Library/Fonts',
                   Path('/Library/Fonts'), Path('/System/Library/Fonts/Supplemental'),
                   Path('/System/Library/Fonts'), Path('C:/Windows/Fonts'),
                   Path.home() / '.local/share/fonts', Path('/usr/share/fonts')):
        if folder.is_dir():
            for path in folder.rglob('*'):
                if path.suffix.lower() in ('.ttf', '.otf') and normalized(path.stem.removesuffix('_0')) == wanted:
                    try:
                        return bpy.data.fonts.load(str(path), check_existing=True)
                    except RuntimeError:
                        continue
    return None


def _plane(image, aspect, opacity, two_sided):
    # Media2dWidget stores the height in decimetres. Local front is Unity -Z.
    mesh = bpy.data.meshes.new(image.name)
    h = UNITS_TO_METERS * 0.5
    w = h * aspect
    mesh.from_pydata([(-w, 0, -h), (w, 0, -h), (w, 0, h), (-w, 0, h)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new()
    for loop, coord in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop.uv = coord
    mat = bpy.data.materials.new(image.name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    mat.use_backface_culling = not two_sided
    mesh.materials.append(mat)
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
    shader.inputs['Base Color'].default_value = (0, 0, 0, 1)
    shader.inputs['Specular IOR Level'].default_value = 0
    shader.inputs['Emission Strength'].default_value = 1
    texture = tree.nodes.new('ShaderNodeTexImage')
    texture.image = image
    texture.location = (-700, 150)
    alpha = tree.nodes.new('ShaderNodeMath')
    alpha.location = (-370, 0)
    alpha.operation = 'MULTIPLY'
    alpha.inputs[1].default_value = opacity
    tree.links.new(texture.outputs['Color'], shader.inputs['Emission Color'])
    tree.links.new(texture.outputs['Alpha'], alpha.inputs[0])
    tree.links.new(alpha.outputs[0], shader.inputs['Alpha'])
    return mesh
