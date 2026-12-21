"""Keep raw KiCad evidence alongside separate, explicitly heuristic findings."""

import json
from collections import Counter
from pathlib import Path

from .graph import Graph, page
from .kicad import PCB, SCH, report
from .schematic import annotation_findings

GUIDES = json.loads(Path(__file__).with_name("reference.json").read_text(encoding="utf-8"))


def violations(data: dict):
    for sheet in data.get("sheets", []):
        for row in sheet["violations"]:
            yield dict(row, sheet=sheet["path"])
    for section in ("violations", "unconnected_items", "schematic_parity"):
        for row in data.get(section, []):
            yield dict(row, section=section)


def summarize(data, kind, offset, limit):
    rows = list(violations(data))
    # KiCad 9 and 10.0.0–10.0.4 report filter mismatches as library lookup problems.
    for row in rows:
        if (
            kind == "erc"
            and row["type"] == "footprint_link_issues"
            and "doesn't match footprint filters" in row["description"]
        ):
            row["reported_type"] = row["type"]
            row["type"] = "footprint_filter"
    rows.sort(key=lambda r: ({"error": 0, "warning": 1, "exclusion": 2}.get(r["severity"], 3), r["type"]))
    findings = page(rows, offset, limit)
    guides = {}
    for entry in findings["items"]:
        code = entry["type"]
        if guide := GUIDES.get(kind + "/" + code):
            guides[code] = {k: guide[k] for k in ("summary", "url")}
    return {
        "version": data["kicad_version"],
        "units": data.get("coordinate_units"),
        "counts": dict(Counter(v["severity"] for v in rows)),
        "by_type": dict(Counter(v["type"] for v in rows)),
        "ignored": [x["key"] for x in data.get("ignored_checks", [])],
        "violations": findings,
        "reference": guides,
    }


def review(path: Path, offset: int, limit: int):
    sch, board = path.with_suffix(SCH), path.with_suffix(PCB)
    output = {}
    if sch.exists() and path.suffix != PCB:
        erc = report(sch)
        output["erc"] = summarize(erc, "erc", offset, limit)
        annotations = annotation_findings(sch.read_text(encoding="utf-8"))
        output["root_annotations"] = page(
            [{**f, "url": GUIDES["erc/" + f["type"]]["url"]} for f in annotations], offset, limit
        )
        try:
            if annotations:
                raise ValueError("Resolve the root-sheet annotation findings before tracing pins.")
            graph = Graph.read(sch)
        except ValueError as exc:
            output["connectivity"] = {"status": "unavailable", "reason": str(exc)}
        else:
            output["connectivity"] = {
                "status": "checked",
                "components": len(graph.parts),
                "nets": len(graph.nets),
                "pins": len(graph.pins),
                "advisories": graph.rail_findings(),
            }
    if board.exists():
        data = report(board)
        drc = summarize(data, "drc", offset, limit)
        drc.update(schematic_parity=sch.exists(), zones_refilled=data["zones_refilled"])
        if not drc["zones_refilled"]:
            drc["zone_warning"] = (
                "DRC used saved zone fills. Refill zones in KiCad, save the board and rerun the check."
            )
        output["drc"] = drc
    return output
