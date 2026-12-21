"""Use KiCad's resolved netlist, never proximity or guessed pin coordinates."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .kicad import export


@dataclass
class Graph:
    parts: dict[str, dict]
    pins: dict[str, dict]
    nets: dict[str, list[str]]

    @classmethod
    def read(cls, path: Path):
        return cls.parse(export(path, "sch", "export", "netlist", "--format", "kicadxml"))

    @classmethod
    def parse(cls, raw: bytes):
        try:
            root = ElementTree.fromstring(raw)
        except ElementTree.ParseError as exc:
            raise ValueError("Malformed netlist from KiCad") from exc
        if root.tag != "export" or root.find("nets") is None or root.find("components") is None:
            raise ValueError("No complete netlist in export. Check the root schematic and annotation.")
        parts, pins, nets = {}, {}, {}
        for comp in root.findall("components/comp"):
            ref = comp.get("ref")
            if not ref or ref in parts or ref.endswith("?"):
                raise ValueError(f"Annotate unique component references before tracing ({ref})")
            sheet = comp.find("sheetpath")
            lib = comp.find("libsource")
            parts[ref] = {
                "value": comp.findtext("value", ""),
                "footprint": comp.findtext("footprint", ""),
                "sheet": sheet.get("names") if sheet is not None else "/",
                "symbol": (lib.get("lib", "") + ":" + lib.get("part", "")) if lib is not None else "",
                "dnp": any(p.get("name") == "dnp" for p in comp.findall("property")),
            }
        for net in root.findall("nets/net"):
            name = net.get("name")
            if not name or name in nets:
                raise ValueError("Ambiguous net name in KiCad export")
            endpoints = set()
            for node in net.findall("node"):
                ref, num = node.get("ref"), node.get("pin")
                if not ref or not num:
                    raise ValueError("Incomplete netlist endpoint")
                key = f"{ref}.{num}"
                if key in pins and pins[key]["net"] != name:
                    raise ValueError(f"{key} belongs to multiple nets, check annotation")
                function = node.get("pinfunction", "").removesuffix("_" + num)
                pins[key] = {"net": name, "function": function, "type": node.get("pintype", "")}
                endpoints.add(key)
            nets[name] = sorted(endpoints)
        return cls(parts, pins, nets)

    def rail_findings(self):
        # Similar spelling is a lead only. Never infer that two domains should be joined.
        by_spelling = defaultdict(list)
        for name in self.nets:
            scope, _, leaf = name.rpartition("/")
            key = re.sub(r"^(\d+)[.](\d+)V$", r"\1V\2", leaf.upper().lstrip("+"))
            by_spelling[(scope, key)].append(name)
        findings = []
        for group in by_spelling.values():
            if len(group) < 2:
                continue
            sources = {
                net: [p for p in self.nets[net] if self.pins[p]["type"] == "power_out"] for net in group
            }
            for net in group:
                loads = [p for p in self.nets[net] if self.pins[p]["type"] == "power_in"]
                if sources[net] or not loads:
                    continue
                for other, drivers in sources.items():
                    if drivers:
                        findings.append(
                            {
                                "kind": "possible_split_rail",
                                "net": net,
                                "inputs": loads,
                                "other_net": other,
                                "outputs": drivers,
                                "advice": "No component power output on this net. Verify the intended source or external feed before joining rails or adding PWR_FLAG.",
                            }
                        )
        return findings

    def inspect(self, query: str, offset: int, limit: int):
        if not query:
            rows = [dict(ref=r, **v) for r, v in sorted(self.parts.items())]
            return {"parts": page(rows, offset, limit), "net_count": len(self.nets)}
        if query in self.parts:
            rows = [dict(pin=k, **v) for k, v in self.pins.items() if k.rsplit(".", 1)[0] == query]
            return {"ref": query, **self.parts[query], "pins": page(rows, offset, limit)}
        name = self.pins[query]["net"] if query in self.pins else query
        if name not in self.nets:
            names = [n for n in self.nets if query.lower() in n.lower()]
            if names:
                return {
                    "matching_nets": page(names, offset, limit),
                    "hint": "Repeat with an exact net name, including sheet path.",
                }
            raise ValueError(
                "Unknown reference, REF.PIN or net name. Inspect without query to list components."
            )
        rows = [
            dict(pin=k, **self.pins[k], part=self.parts.get(k.rsplit(".", 1)[0], {}).get("value"))
            for k in self.nets[name]
        ]
        return {"net": name, "endpoints": page(rows, offset, limit)}

    def verify(self, expected: dict[str, str]):
        if not expected or len(expected) > 200:
            raise ValueError("Supply 1–200 REF.PIN expectations")
        checks = []
        for pin, want in expected.items():
            actual = self.pins.get(pin, {}).get("net")
            target = want[1:] if want.startswith("@") else None
            if target is not None:
                if target == pin:
                    raise ValueError("Specify two different pins")
                net = self.pins.get(target, {}).get("net")
            else:
                net = want
            ok = bool(actual and net and actual == net and not actual.startswith("unconnected-"))
            checks.append(
                {"pin": pin, "expected": want, "expected_net": net, "actual_net": actual, "passed": ok}
            )
        return {"passed": all(c["passed"] for c in checks), "checks": checks}


def page(rows: list, offset: int, limit: int):
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError("Use offset >= 0 and limit 1–200")
    return {"total": len(rows), "offset": offset, "items": rows[offset : offset + limit]}


def delta(before: Graph, after: Graph):
    def changes(a, b):
        return [
            {"id": key, "before": a.get(key), "after": b.get(key)}
            for key in sorted(a.keys() | b.keys())
            if a.get(key) != b.get(key)
        ]

    return {"parts": changes(before.parts, after.parts), "pins": changes(before.pins, after.pins)}
