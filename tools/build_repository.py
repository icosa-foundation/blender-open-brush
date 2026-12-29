"""Build all three add-ons and the list Blender installs them from.

    python tools/build_repository.py --blender /path/to/blender --output-dir dist

Needs open_brush_blender and icosa-blender-plugin next to this repo. Packages the last commit of each,
so uncommitted files are left out. The list expects the zips beside it unless you give --download-url.
"""

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def build_addon(blender: str, repo: Path, output_dir: Path) -> None:
    archive = subprocess.run(["git", "archive", "HEAD"], cwd=repo, check=True, capture_output=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        subprocess.run([blender, "--factory-startup", "--command", "extension", "build",
                        "--source-dir", tmp, "--output-dir", str(output_dir)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--blender", default="blender", help="Blender 4.5 or later")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--engine", type=Path, default=ROOT.parent / "open_brush_blender")
    parser.add_argument("--gallery", type=Path, default=ROOT.parent / "icosa-blender-plugin")
    parser.add_argument("--wheel-dir", type=Path, help="Where to keep the render engine's libraries")
    parser.add_argument("--download-url", help="Where the zips will be, if not beside the list")
    args = parser.parse_args()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    old = sorted(p.name for p in output_dir.glob("*.zip"))
    if old:
        raise SystemExit(f"{output_dir} already has {', '.join(old)}. Use an empty folder")

    for repo in (ROOT, args.gallery):
        build_addon(args.blender, repo, output_dir)
    engine = [sys.executable, str(args.engine / "tools" / "build_extension.py"),
              "--blender", args.blender, "--output-dir", str(output_dir)]
    if args.wheel_dir:
        engine += ["--wheel-dir", str(args.wheel_dir.resolve())]
    subprocess.run(engine, check=True)
    subprocess.run([args.blender, "--factory-startup", "--command", "extension", "server-generate",
                    "--repo-dir", str(output_dir)], check=True)

    index = output_dir / "index.json"
    listing = json.loads(index.read_text(encoding="utf-8"))
    if args.download_url:
        for item in listing["data"]:
            item["archive_url"] = args.download_url.rstrip("/") + "/" + item["archive_url"].rpartition("/")[2]
        index.write_text(json.dumps(listing, indent=2) + "\n", encoding="utf-8")
    for item in listing["data"]:
        print(item["id"], item["version"], ", ".join(item.get("platforms", ["all platforms"])), item["archive_url"])


if __name__ == "__main__":
    main()