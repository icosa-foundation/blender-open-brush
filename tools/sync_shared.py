"""Update the files in shared/ from the repos they belong to, or check that they match.

    python tools/sync_shared.py            copy them
    python tools/sync_shared.py --check    fail if any are different

Expects the other repos to be next to this one. Uses what is committed there, so
unfinished edits are never copied.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = {
    "openbrush-blender-connector": ["grease_pencil_strokes.py", "brush_mappings.py", "brush_sizes.py"],
    "open-brush-python-tools": ["openbrush/tilt.py"],
}


def main() -> int:
    check = "--check" in sys.argv[1:]
    different = 0
    for repo, paths in FILES.items():
        for path in paths:
            source = subprocess.run(
                ["git", "-C", str(ROOT.parent / repo), "show", f"HEAD:{path}"],
                check=True, capture_output=True).stdout.replace(b"\r\n", b"\n")
            target = ROOT / "shared" / Path(path).name
            current = target.read_bytes().replace(b"\r\n", b"\n") if target.exists() else None
            if source == current:
                continue
            different += 1
            print(f"{'Different' if check else 'Updated'}: shared/{target.name} (from {repo})")
            if not check:
                target.write_bytes(source)
    if not different:
        print("shared/ matches the other repos")
    return 1 if check and different else 0


if __name__ == "__main__":
    sys.exit(main())
