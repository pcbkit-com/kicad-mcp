"""Regression checks on the same minimized projects used for the public error guides."""

from pathlib import Path

import pytest

from pcbkit_kicad.kicad import executable, run
from pcbkit_kicad.review import GUIDES
from pcbkit_kicad.schematic import annotation_findings
from pcbkit_kicad.tools import Tools

DATA = Path(__file__).resolve().parents[2] / "landing-page/data"
if not DATA.is_dir():
    pytest.skip("Reference data is part of the monorepo", allow_module_level=True)

ANNOTATIONS = {"duplicate_reference", "extra_units", "unannotated", "unit_value_mismatch"}


@pytest.mark.parametrize("key", sorted(ANNOTATIONS))
def test_annotation(key):
    sample = DATA / "erc/samples" / (key + ".kicad_sch")
    assert [v["type"] for v in annotation_findings(sample.read_text())] == [key]


@pytest.fixture(scope="module")
def version():
    try:
        executable()
    except ValueError:
        pytest.skip("KiCad not installed")
    return ".".join(run("version").split(".")[:2])


@pytest.mark.parametrize("guide", sorted(GUIDES))
def test_reference(guide, version):
    section, key = guide.split("/")
    if version not in GUIDES[guide]["versions"]:
        pytest.skip("Different KiCad version")
    if key == "bus_entry_needed":
        pytest.skip("Eagle importer only")
    suffix = ".kicad_sch" if section == "erc" else ".kicad_pcb"
    sample = next((DATA / section / "samples").rglob(key + suffix))
    result = Tools(sample.parent).review(sample.name)
    if key == "bus_definition_conflict":
        assert result["bus_conflicts"]["items"][0]["alias"] == "CTRL"
        assert len(result["bus_conflicts"]["items"][0]["definitions"]) == 2
    elif key in ANNOTATIONS:
        assert any(v["type"] == key for v in result["root_annotations"]["items"])
    else:
        assert key in result[section]["by_type"]
