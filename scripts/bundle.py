"""Build the MCPB from the tested distribution and run its configured stdio command."""

import argparse
import asyncio
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import smoke

ROOT = smoke.ROOT
DIST = ROOT / "dist"
DOWNLOADS = DIST / "downloads"


def build():
    smoke.check_files(DOWNLOADS, False, False)
    desktop = ROOT / "desktop"
    manifest = json.loads((desktop / "manifest.json").read_text())
    version = manifest["version"]
    assert version.startswith(smoke.VERSION + "-mcpb.")
    bundle = DIST / f"pcbkit-kicad-{version}.mcpb"
    files = {name: (desktop / name).read_bytes() for name in ["launch.py", "manifest.json"]}
    with ZipFile(DOWNLOADS / "source.zip") as src, ZipFile(DOWNLOADS / smoke.WHEEL) as wheel:
        for name in ["pyproject.toml", "uv.lock", "README.md", "LICENSE", "NOTICE.md"]:
            files[name] = src.read(name)
        for name in wheel.namelist():
            if name.startswith("pcbkit_kicad/"):
                data = wheel.read(name)
                assert src.read("src/" + name) == data
                files["src/" + name] = data
    # Store uncompressed entries with a fixed timestamp so all platforms calculate the same hash.
    with ZipFile(bundle, "w") as z:
        for name in sorted(files):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, files[name])
    url = smoke.MANIFEST["repository"]["url"] + f"/releases/download/v{version}/{bundle.name}"
    package = {
        "registryType": "mcpb",
        "identifier": url,
        "fileSha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
        "transport": {"type": "stdio"},
    }
    listing = dict(smoke.MANIFEST, version=version, packages=[package])
    (DIST / "server.json").write_text(json.dumps(listing, indent=2) + "\n")
    print(package["fileSha256"], bundle.name)
    return bundle


def test_launch(bundle, live):
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        work, projects = folder / "installed bundle", folder / "KiCad files"
        with ZipFile(bundle) as z:
            z.extractall(work)
        with ZipFile(DOWNLOADS / "examples.zip") as examples:
            examples.extractall(projects)
        manifest = json.loads((work / "manifest.json").read_text())
        config = manifest["server"]["mcp_config"]
        assert manifest["user_config"]["root"]["required"] and config["command"] == "uv"
        args = [a.replace("${__dirname}", str(work)) for a in config["args"]]
        assert args[-2:] == ["--root", "${user_config.root}"]
        exe = shutil.which(config["command"]) or "uv"
        bad = subprocess.run([exe, *args], check=False, timeout=120, capture_output=True)
        assert bad.returncode and b"absolute path" in bad.stderr, bad.stderr
        args[-1] = str(projects)
        asyncio.run(smoke.test_session(exe, args, live))
        print("Verified desktop stdio session and required project selection.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--live", action="store_true", help="Include KiCad review and pin verification")
    args = parser.parse_args()
    path = build()
    if args.test or args.live:
        test_launch(path, args.live)
