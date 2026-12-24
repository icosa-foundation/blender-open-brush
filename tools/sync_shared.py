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
# A whole folder, which keeps its name
FOLDERS = {"blender-open-brush-materials": "open_brush_materials"}


def git(repo, *args) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT.parent / repo), *args], check=True, capture_output=True).stdout


def read(path) -> bytes:
    """Contents, ignoring how lines end."""
    data = path.read_bytes()
    return data if path.suffix == ".png" else data.replace(b"\r\n", b"\n")


def wanted() -> dict:
    """Files that should be in shared/, as {path: (repo, path there)}."""
    files = {Path(path).name: (repo, path) for repo, paths in FILES.items() for path in paths}
    for repo, folder in FOLDERS.items():
        names = git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD", folder).decode().split("\0")
        files.update({name: (repo, name) for name in names if name})
        files[f"{folder}/LICENSE"] = (repo, "LICENSE")
    return files


def main() -> int:
    check = "--check" in sys.argv[1:]
    different = 0
    files = wanted()
    for name, (repo, path) in files.items():
        source = git(repo, "show", f"HEAD:{path}")
        target = ROOT / "shared" / name
        if target.suffix != ".png":
            source = source.replace(b"\r\n", b"\n")
        if target.exists() and read(target) == source:
            continue
        different += 1
        print(f"{'Different' if check else 'Updated'}: shared/{name} (from {repo})")
        if not check:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source)
    for folder in FOLDERS.values():
        for path in (ROOT / "shared" / folder).rglob("*"):
            name = path.relative_to(ROOT / "shared").as_posix()
            if path.is_file() and "__pycache__" not in path.parts and name not in files:
                different += 1
                print(f"{'Not wanted' if check else 'Removed'}: shared/{name}")
                if not check:
                    path.unlink()
    if not different:
        print("shared/ matches the other repos")
    return 1 if check and different else 0


if __name__ == "__main__":
    sys.exit(main())
