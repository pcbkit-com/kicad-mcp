"""Read the small subset we need. Edits replace only quoted token spans."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[()]|[^\s()"]+')
Edit = Literal["value", "footprint", "label"]


@dataclass
class Node:
    kind: str
    args: list[re.Match] = field(default_factory=list)
    children: list[Node] = field(default_factory=list)

    def arg(self, n: int) -> str:
        if n >= len(self.args):
            raise ValueError(f"Missing argument in {self.kind}")
        raw = self.args[n].group()
        if raw.startswith('"'):
            return re.sub(r'\\(["\\])', r"\1", raw[1:-1])
        return raw

    def properties(self):
        return {p.arg(0): p for p in self.children if p.kind == "property"}


def items(text: str, units: dict[str, int] | None = None):
    """Keep only top-level placed symbols, sheet links and labels, never library definitions."""
    depth = 0
    section = None
    opened = False
    ended = False
    stack = []
    pos = 0
    for token in TOKEN.finditer(text):
        word = token.group()
        if text[pos : token.start()].strip() or ended:
            raise ValueError("Invalid KiCad schematic")
        pos = token.end()
        if word == "(":
            if opened:
                raise ValueError("Missing node name")
            opened = True
            depth += 1
        elif word == ")":
            if opened or depth < 1:
                raise ValueError("Unexpected closing parenthesis")
            if stack:
                item = stack.pop()
                if not stack:
                    if depth == 3 and units is not None:
                        # Library unit 0 contains graphics shared by all units.
                        counts = [
                            int(m[1])
                            for part in item.children
                            if part.kind == "symbol"
                            if (m := re.search(r"_(\d+)_\d+$", part.arg(0)))
                        ]
                        units[item.arg(0)] = max([1, *counts])
                    else:
                        yield item
            depth -= 1
            ended = depth == 0
        elif opened:
            if depth == 1 and word != "kicad_sch":
                raise ValueError("Expected kicad_sch document")
            if depth == 2:
                section = word
            definition = units is not None and depth == 3 and section == "lib_symbols" and word == "symbol"
            if stack or definition or (depth == 2 and word in ("sheet", "symbol", "label", "bus_alias")):
                node = Node(word)
                if stack:
                    stack[-1].children.append(node)
                stack.append(node)
            opened = False
        elif not depth:
            raise ValueError("Invalid KiCad schematic")
        elif stack:
            stack[-1].args.append(token)
    if not ended or text[pos:].strip():
        raise ValueError("Incomplete KiCad schematic")


def sheet_names(text: str, aliases: dict[str, list[str]]):
    for item in items(text):
        if item.kind == "bus_alias":
            for child in item.children:
                if child.kind == "members":
                    aliases[item.arg(0)] = [child.arg(i) for i in range(len(child.args))]
        if item.kind == "sheet":
            props = item.properties()
            link = props.get("Sheetfile") or props.get("Sheet file")
            if not link:
                raise ValueError("Cannot resolve child sheet")
            yield link.arg(1)


def patch(raw: bytes, kind: Edit, target: str, replacement: str) -> tuple[bytes, int]:
    if kind not in ("label", "value", "footprint"):
        raise ValueError("Unknown edit")
    if not replacement.strip() or len(replacement) > 250 or any(ord(c) < 32 for c in replacement):
        raise ValueError("Use a nonempty, single-line value of up to 250 characters")
    if any(c in replacement for c in ('"', "\\", "${")):
        raise ValueError("Escapes and variable expressions are unsupported")
    if kind == "label" and not all(re.fullmatch(r"[\w.+-]+", v) for v in (target, replacement)):
        raise ValueError("Only simple local labels are editable")
    text = raw.decode("utf-8")
    spans = []
    for item in items(text):
        if item.kind == "label" and kind == "label" and item.arg(0) == target:
            spans.append(item.args[0])
        elif item.kind == "symbol" and kind != "label":
            props = item.properties()
            if "Reference" in props and props["Reference"].arg(1) == target:
                prop = props.get(kind.title())
                if prop is None or len(prop.args) < 2 or target.startswith("#"):
                    raise ValueError("Can only edit existing fields on regular components")
                spans.append(prop.args[1])
    if not spans:
        raise ValueError(f"No matching {kind} on the root sheet for {target!r}")
    for token in reversed(spans):
        if not token.group().startswith('"'):
            raise ValueError("Unsupported unquoted field")
        text = text[: token.start()] + '"' + replacement + '"' + text[token.end() :]
    result = text.encode("utf-8")
    if result == raw:
        raise ValueError("This edit would change nothing")
    return result, len(spans)


def annotation_findings(text: str) -> list[dict]:
    """Check placed references on the root sheet before KiCad can collapse duplicate netlist keys."""
    units = {}
    parts = {}
    issues = []
    for item in items(text, units):
        if item.kind != "symbol":
            continue
        props = item.properties()
        fields = {c.kind: c.arg(0) for c in item.children if c.kind in ("unit", "lib_id", "lib_name")}
        ref = props["Reference"].arg(1) if "Reference" in props else ""
        if ref.startswith("#"):
            continue
        if not ref or ref.endswith("?"):
            issues.append({"type": "unannotated", "ref": ref})
            continue
        unit = int(fields.get("unit", 1))
        lib = fields.get("lib_name", fields.get("lib_id", ""))
        value = props["Value"].arg(1) if "Value" in props else ""
        if lib in units and unit > units[lib]:
            issues.append({"type": "extra_units", "ref": ref, "unit": unit, "available": units[lib]})
        seen = parts.setdefault(ref, {})
        if unit in seen or any(library != lib for library, _ in seen.values()):
            issues.append({"type": "duplicate_reference", "ref": ref, "unit": unit})
        elif seen and any(v != value for _, v in seen.values()):
            issues.append(
                {
                    "type": "unit_value_mismatch",
                    "ref": ref,
                    "values": sorted({value, *[v for _, v in seen.values()]}),
                }
            )
        seen[unit] = (lib, value)
    return issues
