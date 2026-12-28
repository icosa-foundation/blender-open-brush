"""Update shared/tilt.py from open-brush-python-tools, or check that it matches.

    python tools/sync_shared.py            copy it
    python tools/sync_shared.py --check    fail if it's different

Expects open-brush-python-tools to be next to this repo. Uses what is committed there, so
unfinished edits are never copied.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "shared" / "tilt.py"


def main() -> int:
    source = subprocess.run(["git", "-C", str(ROOT.parent / "open-brush-python-tools"), "show", "HEAD:openbrush/tilt.py"],
                            check=True, capture_output=True).stdout.replace(b"\r\n", b"\n")
    if TARGET.read_bytes().replace(b"\r\n", b"\n") == source:
        print("shared/tilt.py matches open-brush-python-tools")
        return 0
    if "--check" in sys.argv[1:]:
        print("shared/tilt.py is different from open-brush-python-tools")
        return 1
    TARGET.write_bytes(source)
    print("Updated shared/tilt.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
