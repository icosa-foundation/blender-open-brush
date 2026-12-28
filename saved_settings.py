"""Remembers import options between Blender sessions, in the extension's own user folder."""

import json
from pathlib import Path

import bpy

_remembered = {}  # {name on the window manager: settings class}
_restoring = False


def _file():
    try:
        return Path(bpy.utils.extension_path_user(__package__, create=True)) / "import_settings.json"
    except ValueError:
        return None  # Not installed as an extension


def _read():
    file = _file()
    try:
        data = json.loads(file.read_text(encoding="utf-8")) if file else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def option_names(cls):
    """Properties declared by a class and the classes it's based on."""
    return dict.fromkeys(name for base in reversed(cls.__mro__) for name in getattr(base, "__annotations__", {}))


def save(key, settings, names):
    """Save the options that aren't at their defaults, so the rest can follow future defaults."""
    values = {name: getattr(settings, name) for name in names
              if getattr(settings, name) != settings.bl_rna.properties[name].default}
    file, data = _file(), _read()
    if file is None or data.get(key, {}) == values:
        return
    data[key] = values
    try:
        file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as e:
        print(f"Open Brush Importer: couldn't save the import settings: {e}")


def restore(key, settings, names):
    values = _read().get(key)
    if not isinstance(values, dict):
        return
    for name in names:
        if name in values:
            try:
                setattr(settings, name, values[name])
            except TypeError:
                pass  # No longer a valid choice


def remember(key):
    """Class decorator for settings that are kept on the window manager as key. Saves each change."""
    def decorate(cls):
        def update(self, context):
            if not _restoring:
                save(key, self, option_names(cls))
        properties = {name: prop for base in reversed(cls.__mro__)
                      for name, prop in getattr(base, "__annotations__", {}).items()}
        cls.__annotations__ = {name: prop.function(**{**prop.keywords, "update": update})
                               for name, prop in properties.items()}
        _remembered[key] = cls
        return cls
    return decorate


@bpy.app.handlers.persistent
def _restore_all(*_):
    # Opening a file can replace the window manager, and these belong to the user rather than the file
    global _restoring
    _restoring = True
    try:
        for key, cls in _remembered.items():
            settings = getattr(bpy.context.window_manager, key)
            for name in option_names(cls):
                settings.property_unset(name)
            restore(key, settings, option_names(cls))
    finally:
        _restoring = False


def register():
    _restore_all()
    bpy.app.handlers.load_post.append(_restore_all)


def unregister():
    bpy.app.handlers.load_post.remove(_restore_all)
