import json

import pytest

from pcbkit_kicad import edits, kicad
from pcbkit_kicad.graph import Graph, delta
from pcbkit_kicad.review import summarize
from pcbkit_kicad.schematic import patch, sheet_names
from pcbkit_kicad.tools import EXAMPLES, Tools

RAW = b'(kicad_sch\r\n(lib_symbols (symbol "R" (property "Value" "100"))) (symbol (property "Reference" "R1") (property "Value" "100")) (label "A") (label "A") (global_label "A"))\r\n'


def test_patch_has_no_format_churn():
    changed, n = patch(RAW, "value", "R1", "200")
    assert n == 1 and changed == RAW.replace(
        b'"R1") (property "Value" "100"', b'"R1") (property "Value" "200"'
    )
    changed, n = patch(RAW, "label", "A", "B")
    assert n == 2 and changed == RAW.replace(b'(label "A")', b'(label "B")')


@pytest.mark.parametrize("s", ["", "\n", '"bad"', r"\b", "${NET}"])
def test_bad_values(s):
    with pytest.raises(ValueError):
        patch(RAW, "value", "R1", s)


@pytest.mark.parametrize(
    "s", ["", "(kicad_sch", "(kicad_sch))", "(kicad_sch (sheet))", "(kicad_pcb)", '(kicad_sch (symbol "']
)
def test_bad_inputs(s):
    with pytest.raises(ValueError):
        list(sheet_names(s, {}))


def test_graph():
    xml = b'<export><components><comp ref="U1"><value>sensor</value></comp></components><nets><net name="/SDA"><node ref="U1" pin="5" pinfunction="GPIO8_5"/><node ref="J1" pin="3"/></net></nets></export>'
    g = Graph.parse(xml)
    assert g.verify({"U1.5": "/SDA", "J1.3": "@U1.5"})["passed"]
    for want in ("SDA", "/SCL", "@Z.2"):
        assert not g.verify({"U1.5": want})["passed"]
    assert g.inspect("U1", 0, 1)["pins"]["items"][0]["function"] == "GPIO8"
    assert g.inspect("SDA", 0, 1)["matching_nets"]["items"] == ["/SDA"]
    assert g.inspect("U1.5", 1, 1)["endpoints"]["total"] == 2
    assert len(delta(g, Graph.parse(xml.replace(b"SDA", b"SCL")))["pins"]) == 2
    with pytest.raises(ValueError):
        Graph.parse(xml.replace(b"</nets>", b'<net name="X"><node ref="U1" pin="5"/></net></nets>'))
    with pytest.raises(ValueError):
        edits.validate(g, Graph.parse(xml.replace(b"SDA", b"SCL")), "value", "U1", "sensor2")


def test_report():
    data = {"kicad_version": "10.0", "ignored_checks": [{"key": "example"}]}
    for key in ("violations", "unconnected_items", "schematic_parity"):
        data[key] = [{"type": "clearance", "severity": "error", "items": []}]
    out = summarize(data, "drc", 1, 1)
    assert out["counts"] == {"error": 3}
    assert out["ignored"] == ["example"]
    assert out["violations"]["items"][0]["section"] == "unconnected_items"
    assert out["reference"]["clearance"]["url"].endswith("/clearance/")


def test_hierarchy_and_traversal(tmp_path):
    root = tmp_path.resolve()
    top = root / "top.kicad_sch"

    def point(link):
        top.write_text(f'(kicad_sch (sheet (property "Sheetfile" "{link}")))')

    (root / "sheet.kicad_sch").write_bytes(RAW)
    (root / "top.kicad_pro").write_text("{}")
    point("sheet.kicad_sch")
    snap = kicad.snapshot(root, top.name)
    assert len(snap.files) == 3
    with snap.stage() as path:
        assert path != top and (path.parent / "sheet.kicad_sch").read_bytes() == RAW
    (root / "linked.kicad_sch").symlink_to(top)
    for link in ("../outside.kicad_sch", "linked.kicad_sch", "top.kicad_sch", "missing.kicad_sch", str(top)):
        point(link)
        with pytest.raises(ValueError):
            kicad.snapshot(root, top.name)
    with pytest.raises(ValueError):
        kicad.snapshot(root, "../top.kicad_sch")


def test_write_guards(tmp_path):
    root = tmp_path.resolve()
    file = root / "x.kicad_sch"
    file.write_bytes(RAW)
    with pytest.raises(ValueError, match="Read-only"):
        Tools(root).undo(file.name, "bad")
    snap = kicad.snapshot(root, file.name)
    lock = root / "~x.kicad_pro.lck"
    lock.touch()
    with pytest.raises(ValueError, match="lock"):
        edits.commit(root, snap, RAW + b" ")
    lock.unlink()
    file.write_bytes(RAW + b"\n")
    with pytest.raises(ValueError, match="changed"):
        edits.commit(root, snap, RAW + b" ")
    snap = kicad.snapshot(root, file.name)
    save = edits.commit(root, snap, RAW)
    file.write_bytes(RAW + b" ")
    with pytest.raises(ValueError, match="changed"):
        Tools(root, True).undo(file.name, save["undo_id"])
    assert file.read_bytes() == RAW + b" "


def test_bad_report(monkeypatch):
    monkeypatch.setattr(kicad, "export", lambda *a: json.dumps({"kicad_version": "10"}))
    with pytest.raises(ValueError, match="Unsupported"):
        kicad.report(kicad.Path("x.kicad_sch"))


def test_no_kicad(monkeypatch):
    monkeypatch.setenv("KICAD_CLI", "missing")
    with pytest.raises(ValueError, match="KICAD_CLI"):
        kicad.run("version")


def test_product_names_and_evidence():
    import tomllib
    from hashlib import sha256
    from pathlib import Path

    from pcbkit_kicad.tools import EXAMPLES

    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    registry = json.loads((root / "server.json").read_text())
    package = registry["packages"][0]
    assert project["name"] == package["identifier"] == "pcbkit-kicad"
    assert list(project["scripts"]) == ["pcbkit-kicad"]
    assert project["version"] == package["version"] == registry["version"]
    assert f"mcp-name: {registry['name']}" in (root / "README.md").read_text()
    for name, expected in json.loads((root / "evidence.json").read_text())["sha256"].items():
        assert sha256((EXAMPLES / name).read_bytes()).hexdigest() == expected


def test_footprint_filter_alias():
    data = {
        "kicad_version": "10.0.3",
        "sheets": [
            {
                "path": "/",
                "violations": [
                    {
                        "type": "footprint_link_issues",
                        "description": "Assigned footprint (x) doesn't match footprint filters (y)",
                        "severity": "warning",
                    },
                    {
                        "type": "footprint_link_issues",
                        "description": "Library missing",
                        "severity": "warning",
                    },
                ],
            }
        ],
    }
    output = summarize(data, "erc", 0, 10)
    assert set(output["reference"]) == {"footprint_filter", "footprint_link_issues"}
    assert output["violations"]["items"][0]["reported_type"] == "footprint_link_issues"


def test_unrelated_edits(tmp_path):
    root = tmp_path.resolve()
    text = '(kicad_sch (bus_alias "DATA" (members "MOSI" "SCLK")) (sheet (property "Sheetfile" "child.kicad_sch")))'
    (root / "root.kicad_sch").write_text(text)
    child = root / "child.kicad_sch"
    child.write_text('(kicad_sch (bus_alias "DATA" (members "MOSI" "SCLK")))')
    assert kicad.snapshot(root, "root.kicad_sch").bus_conflicts == []
    child.write_text('(kicad_sch (bus_alias "DATA" (members "MISO" "SCLK")))')
    with pytest.raises(ValueError, match="bus"):
        Tools(root).verify("root.kicad_sch", {"U1.2": "@U2.8"})


def test_demo_uses_kicad_9_power_syntax():
    for case in ("split", "flagged", "restored"):
        design = (EXAMPLES / f"{case}.kicad_sch").read_text()
        assert "(power global)" not in design
        assert "(power)" in design


def test_cli_health_and_errors(tmp_path, monkeypatch, capsys):
    import sys

    from pcbkit_kicad import __version__, cli

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["pcbkit-kicad", "--root", str(tmp_path), *args])
        return cli.main()

    with pytest.raises(SystemExit) as exit_code:
        run("--version")
    assert exit_code.value.code == 0 and capsys.readouterr().out.strip() == f"pcbkit-kicad {__version__}"
    monkeypatch.setattr(kicad, "run", lambda *_: "8.0.9")
    monkeypatch.setattr(kicad, "executable", lambda: "example")
    assert run("doctor") == 2
    report = json.loads(capsys.readouterr().out)
    assert report["pcbkit_kicad"] == __version__ and report["target_version"] is False
    monkeypatch.setattr(kicad, "run", lambda *_: "10.0.3")
    assert run("doctor") == 0
    assert json.loads(capsys.readouterr().out)["target_version"]
    for invalid in ["U1.2=", "=SDA", "U1.2=@", "missing"]:
        assert run("verify", "top.kicad_sch", invalid) == 2
        assert "REF.PIN" in json.loads(capsys.readouterr().err)["error"]


def test_interactive_help(monkeypatch, capsys):
    import sys

    from pcbkit_kicad import cli

    monkeypatch.setattr(sys, "argv", ["pcbkit-kicad"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    assert cli.main() == 0
    assert "doctor" in capsys.readouterr().out


@pytest.mark.parametrize("refill", [False, True])
def test_board_review_uses_supported_zone_flags(tmp_path, monkeypatch, refill):
    from pcbkit_kicad.review import review

    board = tmp_path / "test.kicad_pcb"
    board.touch()
    help_text = "pcb drc [--format FORMAT]" + (" [--refill-zones]" if refill else "")

    def help_command(*args):
        assert args == ("pcb", "drc", "--help")
        return help_text

    def export(path, *args):
        assert path == board and args[:2] == ("pcb", "drc")
        assert ("--refill-zones" in args) == refill
        return b'{"kicad_version":"test","violations":[],"unconnected_items":[]}'

    monkeypatch.setattr(kicad, "run", help_command)
    monkeypatch.setattr(kicad, "export", export)
    drc = review(board, 0, 10)["drc"]
    assert drc["zones_refilled"] is refill
    assert ("zone_warning" in drc) != refill


def test_relative_launcher_without_path(tmp_path, monkeypatch, capsys):
    import sys

    from pcbkit_kicad import cli

    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "tool bin"
    folder.mkdir()
    exe = folder / ("pcbkit-kicad.exe" if sys.platform == "win32" else "pcbkit-kicad")
    exe.touch()
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(sys, "argv", [str(exe.relative_to(tmp_path)), "config"])
    assert cli.main() == 0
    launch = json.loads(capsys.readouterr().out)["mcpServers"]["pcbkit-kicad"]
    assert kicad.Path(launch["command"]).samefile(exe)
    assert kicad.Path(launch["command"]).is_absolute()
