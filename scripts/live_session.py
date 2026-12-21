"""Exercise the wheel through MCP with KiCad and disposable copies of the release examples."""

import asyncio
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from smoke import NAME, ROOT, TOOLS, VERSION, WHEEL

DOWNLOADS = ROOT / "dist/downloads"
EDIT = {"file": "split.kicad_sch", "kind": "label", "target": "+3.3V", "replacement": "+3V3"}
EXPECTED = {"U2.8": "@U1.2"}


async def check(root: Path, writes: bool):
    args = ["--python", sys.executable, "--from", str(DOWNLOADS / WHEEL), NAME, "--root", str(root)]
    if writes:
        args.append("--allow-write")
    params = StdioServerParameters(command=shutil.which("uvx") or "uvx", args=args)
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        hello = await client.initialize()
        assert hello.serverInfo.name == NAME and hello.serverInfo.version == VERSION
        tools = (await client.list_tools()).tools
        extra = {"kicad_proof", "kicad_apply", "kicad_undo"} if writes else set()
        assert {t.name for t in tools} == TOOLS | extra

        async def call(tool, **kwargs):
            result = await client.call_tool("kicad_" + tool, kwargs)
            assert not result.isError, result.content
            return result.structuredContent

        assert (await call("doctor"))["writes"] == writes
        schematic = root / EDIT["file"]
        original = schematic.read_bytes()
        if not writes:
            assert "flagged.kicad_sch" in (await call("projects"))["files"]
            assert "PWR_FLAG" in (await call("explain", kind="erc", code="power_pin_not_driven"))["summary"]
            cases = (await call("demo"))["cases"]
            assert {name for name, case in cases.items() if case["connected"]} == {"restored"}
            flagged = "flagged.kicad_sch"
            assert (await call("inspect", file=flagged, query="U2.8"))["net"] == "/+3.3V"
            assert not (await call("verify", file=flagged, expected=EXPECTED))["passed"]
            board = await call("review", file="clearance.kicad_pro")
            drc = board["drc"]
            assert drc["by_type"]["clearance"] == 1
            assert drc["zones_refilled"] == drc["version"].startswith("10.")
            assert ("zone_warning" in drc) != drc["zones_refilled"]
            diff = await call("compare", before=EDIT["file"], after="restored.kicad_sch")
            assert diff["pins"]["total"] == 2
            assert (await call("preview", **EDIT))["approval"]
            assert schematic.read_bytes() == original
            print("All nine read-only tools passed")
            return

        proof = await call("proof", **EDIT)
        for filename in ("before.pdf", "after.pdf"):
            assert (root / proof["pdf_directory"] / filename).read_bytes().startswith(b"%PDF")
        approved = dict(EDIT, approval=proof["approval"])
        schematic.write_bytes(original + b"\n")
        stale = await client.call_tool("kicad_apply", approved)
        assert stale.isError and "stale" in str(stale.content)
        assert schematic.read_bytes() == original + b"\n"
        schematic.write_bytes(original)
        saved = await call("apply", **approved)
        assert (await call("verify", file=EDIT["file"], expected=EXPECTED))["passed"]
        await call("undo", file=EDIT["file"], undo_id=saved["undo_id"])
        assert schematic.read_bytes() == original
        print("Proof, stale approval rejection, apply, verification and byte-exact undo passed")


async def main():
    if not __debug__:
        raise RuntimeError("Run live checks without Python optimization")
    with TemporaryDirectory(prefix="KiCad example ") as folder:
        with ZipFile(DOWNLOADS / "examples.zip") as archive:
            archive.extractall(folder)
        for writes in (False, True):
            await check(Path(folder), writes)


if __name__ == "__main__":
    asyncio.run(main())
