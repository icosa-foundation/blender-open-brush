"""Builds strokes in a separate copy of Python. Started by parallel_strokes.py, not imported.

Argument: the folder with the render engine's openbrush package.
Reads batches of strokes from stdin and writes their meshes to stdout, until stdin closes.
"""

import gc
import pickle
import sys

sys.path.insert(0, sys.argv[1])

from openbrush.catalog import BrushCatalog  # noqa: E402
from openbrush.replay import replay_stroke  # noqa: E402

EXPECTED_ERRORS = (ArithmeticError, AssertionError, LookupError, ValueError)


def build(guid, args, options):
    """The stroke's mesh, None if there's nothing to see, or a description of what went wrong."""
    gc.disable()  # See BrushLibrary.build
    try:
        return replay_stroke(BrushCatalog.get_brush(guid), *args, **options)
    except EXPECTED_ERRORS as e:
        return repr(e)
    finally:
        gc.enable()


def main():
    source, output = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # So that nothing printed can end up among the meshes
    while True:
        try:
            batch = pickle.load(source)
        except EOFError:
            return
        pickle.dump([build(*job) for job in batch], output, protocol=5)
        output.flush()


if __name__ == "__main__":
    main()
