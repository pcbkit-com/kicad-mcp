import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from pcbkit_kicad import __version__
from pcbkit_kicad.tools import EXAMPLES, READ, WRITE


def test_stdio():
    async def run(write):
        exe = Path(sys.executable).parent / (
            "pcbkit-kicad.exe" if sys.platform == "win32" else "pcbkit-kicad"
        )
        args = ["--root", str(EXAMPLES)] + (["--allow-write"] if write else [])
        async with (
            stdio_client(StdioServerParameters(command=str(exe), args=args)) as (r, w),
            ClientSession(r, w) as session,
        ):
            hello = await session.initialize()
            assert hello.serverInfo.version == __version__
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {"kicad_" + n for n in READ + (WRITE if write else ())}
            assert all(t.annotations.readOnlyHint == (t.name[6:] in READ) for t in tools)
            result = await session.call_tool("kicad_projects", {})
            assert not result.isError and "split.kicad_sch" in result.structuredContent["files"]
            result = await session.call_tool("kicad_explain", {"kind": "erc", "code": "power_pin_not_driven"})
            assert "PWR_FLAG" in result.structuredContent["summary"]
            failure = await session.call_tool("kicad_review", {"file": "../outside.kicad_sch"})
            assert failure.isError

    for write in (False, True):
        asyncio.run(run(write))
