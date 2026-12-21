"""Generate the launch evidence from the packaged designs. Fail on an unexpected result."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from pcbkit_kicad.review import summarize
from pcbkit_kicad.tools import EXAMPLES, Tools

folder = Path(__file__).resolve().parents[1]
tools = Tools(EXAMPLES)
data = tools.demo()
r = tools.preview("split.kicad_sch", "label", "+3.3V", "+3V3")
value = tools.preview("restored.kicad_sch", "value", "R1", "470")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--drc", type=Path, help="Reuse a KiCad JSON report saved next to copies of the exact clearance fixtures"
)
existing = parser.parse_args().drc
if existing:
    for f in EXAMPLES.glob("clearance.kicad_*"):
        assert (existing.parent / f.name).read_bytes() == f.read_bytes()
    board = summarize(json.loads(existing.read_text()), "drc", 0, 25)
else:
    board = tools.review("clearance.kicad_pro")["drc"]
assert board["version"] == data["kicad"]
assert [case["connected"] for case in data["cases"].values()] == [False, False, True]
assert data["cases"]["flagged"]["erc"] == {} and data["cases"]["flagged"]["advisories"]
assert r["erc"]["resolved"] == 1 and r.get("approval")
assert value["changes"]["pins"] == [] and value.get("approval")
assert board["by_type"] == {"clearance": 1}
data.update(
    label_change={"changes": r["changes"], "erc": r["erc"], "destination": r["merging_into"]},
    value_change=value["changes"],
    clearance=board["violations"]["items"][0],
    sha256={
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in sorted(EXAMPLES.glob("*.kicad_*"))
        if p.suffix in (".kicad_sch", ".kicad_pcb", ".kicad_pro")
    },
)
(folder / "evidence.json").write_text(json.dumps(data, indent=2) + "\n")
