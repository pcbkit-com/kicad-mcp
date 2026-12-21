"""Check the built downloads, isolated tool installation and actual client launch configurations."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = json.loads((ROOT / "clients.json").read_text())
MANIFEST = json.loads((ROOT / "server.json").read_text())
VERSION = MANIFEST["version"]
NAME = "pcbkit-kicad"
WHEEL = f"pcbkit_kicad-{VERSION}-py3-none-any.whl"
URL = MANIFEST["websiteUrl"] + "downloads/"
TOOLS = {
    "kicad_" + cmd
    for cmd in ["doctor", "projects", "review", "inspect", "verify", "compare", "explain", "preview", "demo"]
}


async def test_session(exe, args, live):
    params = StdioServerParameters(command=str(exe), args=args)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        hello = await session.initialize()
        assert hello.serverInfo.name == NAME and hello.serverInfo.version == VERSION, hello.serverInfo
        listed = (await session.list_tools()).tools
        assert {t.name for t in listed} == TOOLS and all(t.annotations.readOnlyHint for t in listed)
        projects = await session.call_tool("kicad_projects", {})
        assert "flagged.kicad_sch" in projects.structuredContent["files"]
        guide = await session.call_tool("kicad_explain", {"kind": "erc", "code": "power_pin_not_driven"})
        assert "PWR_FLAG" in guide.structuredContent["summary"]
        if not live:
            return
        review = await session.call_tool("kicad_review", {"file": "flagged.kicad_sch"})
        assert not review.isError, review.content
        erc = review.structuredContent["erc"]
        # Debian KiCad 9 ships older library definitions than the embedded KiCad 10 symbols.
        if erc["version"].startswith("9.") and erc["by_type"]:
            assert erc["by_type"] == {"lib_symbol_mismatch": 7}, erc
            assert erc["counts"] == {"warning": 7}, erc
        else:
            assert erc["counts"] == {}, erc
        warning = review.structuredContent["connectivity"]["advisories"][0]
        assert warning["outputs"] == ["U1.2"] and warning["inputs"] == ["U2.8"]
        result = await session.call_tool(
            "kicad_verify", {"file": "restored.kicad_sch", "expected": {"U2.8": "@U1.2"}}
        )
        assert result.structuredContent["passed"]


def check_clients(folder, exe, native, live):
    home = folder.parent / "home"
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "PATH": str(exe.parent) + os.pathsep + os.environ["PATH"],
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "NO_COLOR": "1",
    }
    for key, directory in [
        ("CODEX_HOME", ".codex"),
        ("CLAUDE_CONFIG_DIR", ".claude"),
        ("CURSOR_CONFIG_DIR", ".cursor"),
        ("XDG_CONFIG_HOME", ".config"),
    ]:
        (home / directory).mkdir(parents=True)
        env[key] = str(home / directory)

    def client(*args):
        result = subprocess.run(
            [shutil.which(args[0], path=env["PATH"]) or args[0], *args[1:]],
            env=env,
            check=False,
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            timeout=90,
        )
        assert result.returncode == 0, (args[0], result.stderr, result.stdout)
        return result.stdout

    config = json.loads(subprocess.check_output([str(exe), "config"], cwd=folder))
    generated = config["mcpServers"][NAME]
    assert Path(generated["command"]).is_absolute() and Path(generated["command"]).samefile(exe)
    assert generated["args"] == ["--root", str(folder)]
    asyncio.run(test_session(generated["command"], generated["args"], False))
    config = json.loads(
        json.dumps(CLIENTS["cursor"]).replace("/absolute/path/to/hardware", folder.as_posix())
    )
    (home / ".cursor/mcp.json").write_text(json.dumps(config))
    cursor = config["mcpServers"][NAME]
    assert cursor["command"] == NAME and cursor["args"] == ["--root", folder.as_posix()]
    asyncio.run(test_session(exe, cursor["args"], live))
    for vendor in ("codex", "claude"):
        add = [str(folder) if arg == "$PWD" else arg for arg in CLIENTS[vendor]]
        assert add[add.index("--") - 1 :] == [NAME, "--", NAME, "--root", str(folder)]
        if native:
            client(*add)
            if vendor == "codex":
                saved = json.loads(client("codex", "mcp", "get", NAME, "--json"))
                spec = saved["transport"]
                assert saved["enabled"] and spec["type"] == "stdio" and spec["command"] == NAME
                assert spec["args"] == add[-2:]
                asyncio.run(test_session(exe, spec["args"], False))
            else:
                status = client("claude", "mcp", "get", NAME)
                assert "Connected" in status and NAME in status and str(folder) in status, status
        print(vendor, "registration verified" if native else "launch arguments verified")
    if native:
        listing = client("cursor-agent", "mcp", "list-tools", NAME)
        assert all(tool in listing for tool in TOOLS) and "kicad_apply" not in listing, listing
        print("Cursor CLI discovered all nine read-only tools")


def fetch(url):
    agent = f"pcbkit-kicad-install-check/{VERSION} (+{MANIFEST['websiteUrl']})"
    with urlopen(Request(url, headers={"User-Agent": agent}), timeout=45) as response:
        return response.read()


def check_registry(digest):
    project = json.loads(fetch(f"https://pypi.org/pypi/{NAME}/json"))
    assert project["info"]["version"] == VERSION, "Unexpected latest version on PyPI"
    (wheel,) = [file for file in project["urls"] if file["filename"] == WHEEL]
    assert not wheel["yanked"] and wheel["digests"]["sha256"] == digest, "PyPI wheel mismatch"
    name = quote(MANIFEST["name"], safe="")
    data = json.loads(fetch(f"https://registry.modelcontextprotocol.io/v0.1/servers/{name}/versions/latest"))
    assert data["_meta"]["io.modelcontextprotocol.registry/official"]["status"] == "active"
    remote = data["server"]
    assert remote["name"] == MANIFEST["name"] and remote["version"] == VERSION
    (package,) = remote["packages"]
    for key, value in MANIFEST["packages"][0].items():
        assert package.get(key) == value, f"Registry mismatch in {key}"


def check_files(dist, public, registry):
    checks = (dist / "SHA256SUMS.txt").read_bytes()
    hashes = {line.split()[1]: line.split()[0] for line in checks.decode().splitlines()}
    assert set(hashes) == {WHEEL, "examples.zip", "source.zip", "README.md", "evidence.json"}
    for name, digest in hashes.items():
        assert hashlib.sha256((dist / name).read_bytes()).hexdigest() == digest, name
    if public:
        assert fetch(URL + "SHA256SUMS.txt") == checks, "Site has different checksums"
        for name, digest in hashes.items():
            assert hashlib.sha256(fetch(URL + name)).hexdigest() == digest, f"Site mismatch for {name}"
    if registry:
        check_registry(hashes[WHEEL])
    with ZipFile(dist / "examples.zip") as examples, ZipFile(dist / WHEEL) as wheel:
        for name, expected in json.loads((ROOT / "evidence.json").read_text())["sha256"].items():
            assert hashlib.sha256(examples.read(name)).hexdigest() == expected
            assert examples.read(name) == wheel.read("pcbkit_kicad/examples/" + name)


def install(dist, source, native, live, *, candidate=False):
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d).resolve() / "KiCad examples"
        with ZipFile(dist / "examples.zip") as archive:
            archive.extractall(folder)
        env = {
            **os.environ,
            "UV_TOOL_DIR": str(folder.parent / "tools"),
            "UV_TOOL_BIN_DIR": str(folder.parent / "bin"),
            "UV_NO_CACHE": "1",
        }

        def tool(*args):
            subprocess.run(["uv", "tool", *args], cwd=d, env=env, check=True)

        if source == NAME:
            # Migrate the original pinned PyPI installation with the exact website command.
            tool("install", "--python", sys.executable, f"{NAME}==0.1.1")
            assert b"0.1.1" in subprocess.check_output(["uv", "tool", "list"], env=env, cwd=d)
            if candidate:
                # Before publication only, also let uv resolve the new local wheel.
                env["UV_FIND_LINKS"] = dist.as_uri()
            tool("install", "--upgrade", NAME)
            print("Upgraded the pinned 0.1.1 installation to", VERSION)
        else:
            tool("install", "--python", sys.executable, source)
        exe = folder.parent / "bin" / (NAME + ".exe" if sys.platform == "win32" else NAME)
        assert {f.stem for f in exe.parent.iterdir()} == {NAME}
        version = subprocess.check_output([str(exe), "--version"], cwd=d, text=True)
        assert version.strip() == f"{NAME} {VERSION}", version
        cases = [
            (["projects"], 0),
            (["explain", "erc", "power_pin_not_driven"], 0),
            (["inspect", "absent.kicad_sch"], 2),
        ]
        if live:
            cases.extend(
                [
                    (["doctor"], 0),
                    (["verify", "flagged.kicad_sch", "U2.8=@U1.2"], 1),
                    (["verify", "restored.kicad_sch", "U2.8=@U1.2"], 0),
                ]
            )
        for cmd, code in cases:
            p = subprocess.run([str(exe), *cmd], check=False, cwd=folder, capture_output=True, timeout=180)
            assert p.returncode == code, (cmd, p.stderr)
            result = json.loads(p.stderr if code == 2 else p.stdout)
            assert isinstance(result, dict)
            if cmd == ["doctor"]:
                assert result["pcbkit_kicad"] == VERSION and result["target_version"]
        check_clients(folder, exe, native, live)
        if source == f"{NAME}=={VERSION}":
            # Check the registry's uvx launch path in addition to uv tool install.
            asyncio.run(
                test_session(shutil.which("uvx") or "uvx", [f"{NAME}@{VERSION}", "--root", str(folder)], live)
            )
        print("Verified CLI and MCP session for", source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    downloads = ROOT / "dist/downloads"
    if (ROOT.parent / "landing-page/app/kicad-mcp").is_dir():
        downloads = ROOT.parent / "landing-page/out/kicad-mcp/downloads"
    parser.add_argument("--dist", type=Path, default=downloads)
    parser.add_argument("--without-kicad", action="store_true", help="Check install and offline tools only")
    parser.add_argument("--native", action="store_true", help="Require Codex, Claude Code and Cursor CLIs")
    parser.add_argument("--public", action="store_true", help="Verify live site and install via HTTPS")
    parser.add_argument("--registry", action="store_true", help="Require published PyPI and MCP records")
    args = parser.parse_args()
    registry = args.registry or CLIENTS["channel"] == "registry"
    dist = args.dist.resolve()
    if not __debug__:
        raise RuntimeError("Run smoke checks without Python optimization")
    check_files(dist, args.public, registry)
    install(dist, URL + WHEEL if args.public else str(dist / WHEEL), args.native, not args.without_kicad)
    if registry:
        install(dist, f"{NAME}=={VERSION}", args.native, not args.without_kicad)
    if registry or args.native:
        install(dist, NAME, args.native, not args.without_kicad, candidate=not registry)
