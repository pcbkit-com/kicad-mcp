"""Build the public downloads from an explicit set of release inputs."""

import json
import re
import shutil
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root = Path(__file__).resolve().parents[1]
target = root / "dist/downloads"
if (root.parent / "landing-page/app/kicad-mcp").is_dir():
    target = root.parent / "landing-page/public/kicad-mcp/downloads"
version = json.loads((root / "server.json").read_text())["version"]
wheel = f"pcbkit_kicad-{version}-py3-none-any.whl"
evidence = json.loads((root / "evidence.json").read_text())
files = json.loads((root / "source.json").read_text())
if not all(re.fullmatch("[a-z_]+", key) for key in files):
    raise ValueError("Invalid public source name")
package = root / "src/pcbkit_kicad"
modules = [name + ".py" for name in files if not name.startswith("test_")]
examples = {}
for name, expected in evidence["sha256"].items():
    f = package / "examples" / name
    if f.name != name or f.suffix not in (".kicad_sch", ".kicad_pcb", ".kicad_pro"):
        raise ValueError(f"Unexpected example {name}")
    examples[name] = f.read_bytes()
    if sha256(examples[name]).hexdigest() != expected:
        raise ValueError(f"Refresh evidence for {name} before building")

runtime = {
    "pcbkit_kicad/" + name: (package / name).read_bytes()
    for name in [*modules, "__init__.py", "reference.json"]
}
runtime.update({"pcbkit_kicad/examples/" + name: data for name, data in examples.items()})
guide = {name: (root / name).read_bytes() for name in ["README.md", "evidence.json"]}
source = {
    **{"src/" + name: data for name, data in runtime.items()},
    **guide,
    **{
        f"tests/{key}.py": (root / f"tests/{key}.py").read_bytes() for key in files if key.startswith("test_")
    },
    **{
        name: (root / name).read_bytes()
        for name in [
            "LICENSE",
            "NOTICE.md",
            "pyproject.toml",
            "uv.lock",
            "server.json",
            "source.json",
            "clients.json",
            "scripts/record.py",
            "scripts/check_rail.py",
            "scripts/smoke.py",
        ]
    },
}

# The standalone source ZIP defaults to testing the bundled wheel. Promoting the
# website to PyPI must not change a release archive or its published checksum.
source["clients.json"] = re.sub(
    rb'("channel"\s*:\s*)"registry"', rb'\1"wheel"', source["clients.json"], count=1
)


def archive(path, contents):
    with ZipFile(path, "w") as z:
        for name, data in sorted(contents.items()):
            z.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


with tempfile.TemporaryDirectory() as tmp:
    build = Path(tmp)
    # The source ZIP includes uv.lock, so a stale lock invalidates a release.
    subprocess.run(["uv", "lock", "--check"], cwd=root, check=True)
    subprocess.run(["uv", "build", "--wheel", "--out-dir", tmp], cwd=root, check=True)
    with ZipFile(build / wheel) as z:
        metadata = f"pcbkit_kicad-{version}.dist-info/"
        installed = {name: z.read(name) for name in z.namelist() if not name.startswith(metadata)}
        if installed != runtime:
            raise ValueError(
                "Wheel differs from the published source. Inspect extra files or update source.json."
            )
    archive(build / "examples.zip", {**examples, **guide, "check_rail.py": source["scripts/check_rail.py"]})
    archive(build / "source.zip", source)
    for name, data in guide.items():
        (build / name).write_bytes(data)
    public = [wheel, "examples.zip", "source.zip", *guide]
    (build / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256((build / name).read_bytes()).hexdigest()}  {name}\n" for name in public),
        encoding="ascii",
        newline="\n",
    )
    target.mkdir(parents=True, exist_ok=True)
    # Remove only obsolete wheels generated here. Keep old install URLs via site redirects.
    for old in target.glob("pcbkit_kicad-*-py3-none-any.whl"):
        if old.name != wheel:
            old.unlink()
    for name in [*public, "SHA256SUMS.txt"]:
        shutil.copyfile(build / name, target / name)
