"""Default to stdio. All explicit commands return machine-readable JSON."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import __version__
from .tools import READ, WRITE, Tools, server


def main():
    parser = argparse.ArgumentParser(
        prog="pcbkit-kicad", description="KiCad review tools. Defaults to the MCP stdio server."
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Trusted KiCad project directory (default current directory)",
    )
    parser.add_argument("--allow-write", action="store_true", help="Expose apply, undo and PDF proof")
    cmds = parser.add_subparsers(dest="cmd")
    cmds.add_parser("config", help="Print read-only MCP JSON for this folder with absolute paths")
    for name in READ + WRITE:
        fn = getattr(Tools, name)
        sub = cmds.add_parser(name, help=fn.__doc__, description=fn.__doc__)
        if name not in ("doctor", "projects", "explain", "compare", "demo"):
            sub.add_argument("file")
        if name in ("review", "inspect", "compare"):
            sub.add_argument("--limit", type=int, default=25)
            sub.add_argument("--offset", type=int, default=0)
        if name == "compare":
            sub.add_argument("before")
            sub.add_argument("after")
        if name == "inspect":
            sub.add_argument("query", nargs="?", default="")
        if name == "verify":
            sub.add_argument("expected", nargs="+", metavar="REF.PIN=NET")
        if name == "explain":
            sub.add_argument("kind", choices=("erc", "drc"))
            sub.add_argument("code")
        if name in ("apply", "preview", "proof"):
            sub.add_argument("kind", choices=("value", "footprint", "label"))
            sub.add_argument("target")
            sub.add_argument("replacement")
        if name == "apply":
            sub.add_argument("approval")
        if name == "undo":
            sub.add_argument("undo_id")
    args = vars(parser.parse_args())
    try:
        tools = Tools(args.pop("root"), args.pop("allow_write"))
        cmd = args.pop("cmd")
        if cmd is None:
            if sys.stdin.isatty():
                parser.print_help()
                return 0
            server(tools).run(transport="stdio")
            return 0
        if cmd == "config":
            # Keep uv's stable launcher path, including spaces, across upgrades.
            exe = Path(sys.argv[0])
            if os.name == "nt":
                exe = exe.with_suffix(".exe")
            if os.path.dirname(sys.argv[0]):
                exe = Path(os.path.abspath(exe))
            if not exe.is_absolute() or not exe.is_file():
                found = shutil.which("pcbkit-kicad")
                if not found:
                    raise ValueError("Install pcbkit-kicad before generating the client configuration")
                exe = Path(found).absolute()
            launch = {"command": str(exe), "args": ["--root", str(tools.root)]}
            print(json.dumps({"mcpServers": {"pcbkit-kicad": launch}}, indent=2))
            return 0
        if cmd == "verify":
            pairs = args.pop("expected")
            expected = dict(p.split("=", 1) for p in pairs if "=" in p)
            if len(expected) != len(pairs) or any(
                not pin.strip() or not net.strip() or net == "@" for pin, net in expected.items()
            ):
                raise ValueError("Supply distinct REF.PIN=NET or REF.PIN=@REF.PIN pairs")
            args["expected"] = expected
        result = getattr(tools, cmd)(**args)
        print(json.dumps(result, indent=2))
        if cmd == "doctor" and not result["target_version"]:
            return 2
        if cmd == "verify" and not result["passed"]:
            return 1
        if cmd == "review":
            if any(result.get(key, {}).get("total") for key in ("root_annotations", "bus_conflicts")):
                return 1
            if result.get("connectivity", {}).get("status") == "unavailable":
                return 2
            if any(result.get(kind, {}).get("counts", {}).get("error") for kind in ("erc", "drc")):
                return 1
        if cmd in ("preview", "proof") and not result.get("approval"):
            return 1
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
