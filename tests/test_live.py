import shutil
from pathlib import Path

import pytest

from pcbkit_kicad.kicad import executable, export
from pcbkit_kicad.tools import EXAMPLES, Tools

try:
    executable()
except ValueError:
    pytest.skip("KiCad not installed", allow_module_level=True)


def test_demo():
    out = Tools(EXAMPLES).demo()
    cases = out["cases"]
    expected = {"split": {"power_pin_not_driven": 1}, "flagged": {}, "restored": {}}
    if out["kicad"].startswith("9.") and "lib_symbol_mismatch" in cases["flagged"]["erc"]:
        for name, count in (("split", 6), ("flagged", 7), ("restored", 6)):
            expected[name]["lib_symbol_mismatch"] = count
    for name, report in expected.items():
        assert cases[name]["erc"] == report
    for name, row in cases.items():
        assert row["connected"] == (name == "restored")
        assert bool(row["advisories"]) == (name != "restored")


def test_live_edits(tmp_path):
    tools = Tools(tmp_path, True)
    file = "split.kicad_sch"
    path = tmp_path / file
    shutil.copyfile(EXAMPLES / file, path)
    original = path.read_bytes()
    args = (file, "label", "+3.3V", "+3V3")
    result = tools.proof(*args)
    assert all(
        (tmp_path / result["pdf_directory"] / name).read_bytes().startswith(b"%PDF")
        for name in ("before.pdf", "after.pdf")
    )
    assert result["erc"]["resolved"] == 1
    assert result["merging_into"] == ["R1.1", "U1.2"]
    assert [v["id"] for v in result["changes"]["pins"]] == ["C1.1", "U2.8"]
    path.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="stale"):
        tools.apply(*args, result["approval"])
    path.write_bytes(original)
    saved = tools.apply(*args, result["approval"])
    assert tools.verify(file, {"U2.8": "@U1.2"})["passed"]
    tools.undo(file, saved["undo_id"])
    assert path.read_bytes() == original


def test_live_component_and_compare():
    tools = Tools(EXAMPLES)
    r = tools.preview("restored.kicad_sch", "value", "R1", "470")
    assert r["approval"] and not r["changes"]["pins"]
    assert r["changes"]["parts"][0]["after"]["value"] == "470"
    assert tools.compare("split.kicad_sch", "restored.kicad_sch")["pins"]["total"] == 2


def test_live_board():
    r = Tools(EXAMPLES).review("clearance.kicad_pro")["drc"]
    assert r["by_type"] == {"clearance": 1}
    assert "0.1000" in r["violations"]["items"][0]["description"]


def test_parity():
    path = Path(__file__).resolve().parents[2] / "landing-page/data/drc/samples/sample"
    if not path.exists():
        pytest.skip("monorepo sample unavailable")
    r = Tools(path).review("sample.kicad_pcb")["drc"]
    assert r["schematic_parity"] and r["by_type"]["extra_footprint"] == 5
    assert r["by_type"]["unconnected_items"] == 1


def test_independent_xml_check(tmp_path):
    import runpy

    script = Path(__file__).resolve().parents[1] / "scripts/check_rail.py"
    check = runpy.run_path(str(script))["connection"]
    for name in ("split", "flagged", "restored"):
        file = tmp_path / (name + ".kicad_sch")
        shutil.copyfile(EXAMPLES / file.name, file)
        xml = tmp_path / (name + ".xml")
        xml.write_bytes(export(file, "sch", "export", "netlist", "--format", "kicadxml"))
        assert check(xml) is (name == "restored")
