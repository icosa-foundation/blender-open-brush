"""Build all three add-ons and the list Blender installs them from.

    python tools/build_repository.py --blender /path/to/blender --output-dir dist

Needs open_brush_blender and icosa-blender-plugin next to this repo. Packages the last commit of each,
so uncommitted files are left out. The list expects the zips beside it unless you give --download-url.

The last part of each version goes up by one for every commit since the version in blender_manifest.toml
was last changed, not counting commits that only change things users don't need an update for.
"""

import argparse
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


NO_UPDATE_NEEDED = ("*.md", ".github", ".gitignore", "docs", "examples", "tests")
VERSION_LINE = re.compile(r'(?m)^version = "(\d+)\.(\d+)\.(\d+)"')


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def addon_version(repo: Path) -> tuple[str, str]:
    """The add-on's id, and the version to release its last commit as."""
    if git(repo, "rev-parse", "--is-shallow-repository") == "true":
        raise SystemExit(f"{repo} needs its full history to work out the version")
    manifest = git(repo, "show", "HEAD:blender_manifest.toml")
    major, minor, patch = map(int, VERSION_LINE.search(manifest).groups())
    since = git(repo, "log", "-1", "--format=%H", "-G", "^version = ", "--", "blender_manifest.toml")
    # tools/ is only part of the build in the render engine, where it lists the libraries to include
    ignored = NO_UPDATE_NEEDED + (("tools",) if repo == ROOT else ())
    commits = git(repo, "rev-list", "--count", "--full-history", f"{since}..HEAD", "--", ".",
                  *(f":(exclude){path}" for path in ignored))
    return re.search(r'(?m)^id = "(.+)"', manifest)[1], f"{major}.{minor}.{patch + int(commits)}"


def needs_release(versions: dict[str, str], url: str) -> bool:
    """Whether any of the versions are newer than the ones in the list at url."""
    with urllib.request.urlopen(url, timeout=60) as response:
        published = {item["id"]: item["version"] for item in json.load(response)["data"]}

    def key(version):
        return tuple(map(int, version.split(".")))

    for addon, version in versions.items():
        if addon in published and key(version) < key(published[addon]):
            raise SystemExit(f"{addon} would go down from {published[addon]} to {version}, so nobody would get it. "
                             "Raise the version in its blender_manifest.toml")
    return any(published.get(addon) != version for addon, version in versions.items())


def build_addon(blender: str, repo: Path, output_dir: Path, version: str) -> None:
    archive = subprocess.run(["git", "archive", "HEAD"], cwd=repo, check=True, capture_output=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        manifest = Path(tmp) / "blender_manifest.toml"
        text, count = VERSION_LINE.subn(f'version = "{version}"', manifest.read_text(encoding="utf-8"))
        assert count == 1
        manifest.write_text(text, encoding="utf-8")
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
    parser.add_argument("--check", metavar="URL", help="Don't build. Only say if anything is newer than this list")
    args = parser.parse_args()

    versions = {repo: addon_version(repo) for repo in (ROOT, args.engine.resolve(), args.gallery.resolve())}
    if args.check:
        named = dict(versions.values())
        print(f"changed={str(needs_release(named, args.check)).lower()}")
        print("versions=" + " / ".join(f"{addon} {version}" for addon, version in named.items()))
        return

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    old = sorted(p.name for p in output_dir.glob("*.zip"))
    if old:
        raise SystemExit(f"{output_dir} already has {', '.join(old)}. Use an empty folder")

    for repo in (ROOT, args.gallery.resolve()):
        build_addon(args.blender, repo, output_dir, versions[repo][1])
    engine = [sys.executable, str(args.engine / "tools" / "build_extension.py"),
              "--blender", args.blender, "--output-dir", str(output_dir),
              "--version", versions[args.engine.resolve()][1]]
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