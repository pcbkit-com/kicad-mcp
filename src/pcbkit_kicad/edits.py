"""One explicit change, re-exported and checked before any replacement."""

from __future__ import annotations

import difflib
import json
import os
import stat
import tempfile
from collections import Counter
from pathlib import Path

from .graph import Graph, delta
from .kicad import PRO, Snapshot, digest, export, report, snapshot
from .review import violations
from .schematic import Edit, annotation_findings, patch


def issue_ids(data):
    return Counter(
        (
            v["severity"],
            v["type"],
            v["sheet"],
            v["description"],
            tuple(sorted(i.get("uuid", "") for i in v.get("items", []))),
        )
        for v in violations(data)
    )


def validate(before: Graph, after: Graph, kind: Edit, target: str, replacement: str):
    changes = delta(before, after)
    if kind == "label":
        old, new = "/" + target, "/" + replacement
        if changes["parts"] or old not in before.nets:
            raise ValueError("Only root local nets with an unambiguous name can be renamed")
        expected = {
            pin: {**info, "net": new if info["net"] == old else info["net"]}
            for pin, info in before.pins.items()
        }
        if after.pins != expected or not changes["pins"]:
            raise ValueError("The requested label change did not move exactly the source net's pins")
    else:
        if target not in before.parts:
            raise ValueError("Target was not in KiCad's netlist")
        expected = {**before.parts, target: {**before.parts[target], kind: replacement}}
        if after.parts != expected or changes["pins"]:
            raise ValueError("KiCad did not confirm only the requested field change")
    if len(changes["pins"]) > 200:
        raise ValueError("Too many affected pins to approve. Use KiCad for this edit.")
    return changes


def prepare(source: Snapshot, kind: Edit, target: str, replacement: str, pdfs=False):
    raw = source.files[source.name]
    if source.bus_conflicts:
        raise ValueError("Resolve bus definition conflicts before editing.")
    if annotation_findings(raw.decode("utf-8")):
        raise ValueError("Resolve the root-sheet annotation findings in review before editing.")
    modified, count = patch(raw, kind, target, replacement)
    renders = {}
    with source.stage() as path:
        before = Graph.read(path)
        first = report(path)
        if pdfs:
            renders["before.pdf"] = export(path, "sch", "export", "pdf")
        path.write_bytes(modified)
        after = Graph.read(path)
        last = report(path)
        if pdfs:
            renders["after.pdf"] = export(path, "sch", "export", "pdf")
    changes = validate(before, after, kind, target, replacement)
    old, new = issue_ids(first), issue_ids(last)
    added = new - old
    preview = {
        "file": str(source.name),
        "kind": kind,
        "target": target,
        "replacement": replacement,
        "occurrences": count,
        "version": last["kicad_version"],
        "changes": changes,
        "merging_into": before.nets.get("/" + replacement, []) if kind == "label" else [],
        "erc": {
            "before": old.total(),
            "after": new.total(),
            "introduced": added.total(),
            "resolved": (old - new).total(),
            "new_issues": [
                {"severity": k[0], "code": k[1], "sheet": k[2], "message": k[3], "count": v}
                for k, v in added.items()
            ],
        },
        "advisories_after": after.rail_findings(),
        "diff": "\n".join(
            difflib.unified_diff(
                raw.decode().splitlines(),
                modified.decode().splitlines(),
                fromfile="before",
                tofile="after",
                n=1,
                lineterm="",
            )
        )[:5000],
        "scope": "Schematic only. Check engineering intent and update the PCB separately.",
    }
    if not added:
        preview["approval"] = digest(
            json.dumps([source.fingerprint, digest(modified), preview], sort_keys=True).encode()
        )
    return preview, modified, renders


def storage(root: Path):
    folder = root / ".pcbkit-kicad"
    if folder.is_symlink() or folder.resolve() != folder:
        raise ValueError("Unsafe .pcbkit-kicad directory")
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder


def save_pdfs(root: Path, renders):
    folder = Path(tempfile.mkdtemp(prefix="proof-", dir=storage(root)))
    for name, content in renders.items():
        (folder / name).write_bytes(content)
    return str(folder.relative_to(root))


def unlocked(path: Path):
    if any((path.parent / f"~{p.name}.lck").exists() for p in (path, path.with_suffix(PRO))):
        raise ValueError("Close KiCad and save changes first. Editor lock detected.")


def replace(path: Path, expected: bytes, data: bytes):
    # Keep the temp file on the target filesystem for atomic rename.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.chmod(stat.S_IMODE(path.stat().st_mode))
        unlocked(path)
        if path.resolve() != path or path.read_bytes() != expected:
            raise ValueError("File changed during review. Preview again.")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def undo_id(name: Path, old: bytes, new: bytes):
    return digest(json.dumps([str(name), digest(old), digest(new)]).encode())


def commit(root: Path, source: Snapshot, modified: bytes):
    path = root / source.name
    unlocked(path)
    if snapshot(root, str(source.name), schematic=True).fingerprint != source.fingerprint:
        raise ValueError("Project changed since validation. Preview again.")
    original = source.files[source.name]
    token = undo_id(source.name, original, modified)
    backup = storage(root) / (token + ".bak")
    try:
        with backup.open("xb") as handle:
            handle.write(original)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError:
        if backup.is_symlink() or backup.read_bytes() != original:
            raise ValueError("Conflicting backup. Inspect .pcbkit-kicad.")
    replace(path, original, modified)
    return {"file": str(source.name), "backup": str(backup.relative_to(root)), "undo_id": token}


def restore(root: Path, source: Snapshot, token: str):
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("Expected undo_id returned by apply")
    backup = storage(root) / (token + ".bak")
    if backup.is_symlink() or not backup.is_file():
        raise ValueError("Missing or unsafe backup")
    old = backup.read_bytes()
    current = source.files[source.name]
    if undo_id(source.name, old, current) != token:
        raise ValueError("File or backup changed since apply. Refusing to overwrite.")
    replace(root / source.name, current, old)
    return {"restored": str(source.name), "sha256": digest(old)}
