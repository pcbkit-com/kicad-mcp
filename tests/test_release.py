"""Fail closed on incomplete or stale registry records, even when a name resolves."""

import json
import runpy
from pathlib import Path

import pytest

smoke = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/smoke.py"))


def test_install_channel():
    assert smoke["CLIENTS"]["channel"] in {"wheel", "registry"}
    (package,) = smoke["MANIFEST"]["packages"]
    assert package["runtimeHint"] == "uvx"
    assert package["transport"] == {"type": "stdio"}
    assert package["identifier"] == smoke["NAME"]
    assert package["packageArguments"][0]["name"] == "--root"


@pytest.mark.parametrize("problem", ["none", "yanked", "hash", "pypi", "mcp", "disabled", "transport"])
def test_registry_records(monkeypatch, problem):
    version = smoke["VERSION"]
    project = {
        "info": {"version": "0" if problem == "pypi" else version},
        "urls": [
            {
                "filename": smoke["WHEEL"],
                "yanked": problem == "yanked",
                "digests": {"sha256": "different" if problem == "hash" else "expected"},
            }
        ],
    }
    server = json.loads(json.dumps(smoke["MANIFEST"]))
    if problem == "mcp":
        server["version"] = "0"
    if problem == "transport":
        server["packages"][0]["transport"] = {"type": "streamable-http"}
    record = {
        "server": server,
        "_meta": {
            "io.modelcontextprotocol.registry/official": {
                "status": "deleted" if problem == "disabled" else "active",
            }
        },
    }
    responses = {
        "https://pypi.org/pypi/pcbkit-kicad/json": project,
        "https://registry.modelcontextprotocol.io/v0.1/servers/com.pcbkit%2Fkicad/versions/latest": record,
    }
    check = smoke["check_registry"]
    monkeypatch.setitem(check.__globals__, "fetch", lambda url: json.dumps(responses[url]))
    if problem == "none":
        check("expected")
    else:
        with pytest.raises(AssertionError):
            check("expected")


def test_bad_download(tmp_path):
    names = [smoke["WHEEL"], "examples.zip", "source.zip", "README.md", "evidence.json"]
    for name in names:
        (tmp_path / name).write_bytes(b"wrong bytes")
    (tmp_path / "SHA256SUMS.txt").write_text("".join(f"wrong_hash  {name}\n" for name in names))
    with pytest.raises(AssertionError, match="pcbkit_kicad"):
        smoke["check_files"](tmp_path, False, False)
