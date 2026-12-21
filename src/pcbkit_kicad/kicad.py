"""Isolate KiCad's filesystem side effects and preserve project settings and hierarchy."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .schematic import sheet_names

SCH = ".kicad_sch"
PCB = ".kicad_pcb"
PRO = ".kicad_pro"


def executable() -> str:
    override = os.getenv("KICAD_CLI")
    if override:
        if not Path(override).is_absolute() or not Path(override).is_file():
            raise ValueError("KICAD_CLI must point to an absolute kicad-cli executable")
        return override
    found = shutil.which("kicad-cli")
    if found:
        return found
    candidates = [
        Path(f"/Applications/{prefix}KiCad.app/Contents/MacOS/kicad-cli") for prefix in ("KiCad/", "")
    ]
    for version in ("10.0", "9.0"):
        candidates.append(
            Path(os.getenv("ProgramFiles", "C:/Program Files")) / "KiCad" / version / "bin/kicad-cli.exe"
        )
    for candidate in candidates:
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    raise ValueError("Install KiCad 9 or 10, or set KICAD_CLI to its absolute executable path")


def run(*args, cwd: Path | None = None) -> str:
    try:
        proc = subprocess.run(
            [executable(), *args],
            cwd=cwd,
            check=False,
            capture_output=True,
            timeout=150,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("KiCad timed out after 150 seconds") from exc
    if proc.returncode:
        raise ValueError(f"KiCad exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:1000]}")
    return proc.stdout.strip()


def resolve(root: Path, name: str) -> Path:
    path = Path(os.path.abspath(root / name))
    if (
        not path.is_relative_to(root)
        or path.resolve() != path
        or ".pcbkit-kicad" in path.relative_to(root).parts
    ):
        raise ValueError("Use a path under --root without symlinks or backup directories")
    return path


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Snapshot:
    name: Path
    files: dict[Path, bytes]
    bus_conflicts: list[dict]

    @property
    def fingerprint(self):
        return digest(json.dumps({str(p): digest(b) for p, b in self.files.items()}, sort_keys=True).encode())

    @contextmanager
    def stage(self):
        with tempfile.TemporaryDirectory(prefix="pcbkit-") as d:
            for name, data in self.files.items():
                path = Path(d) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            yield Path(d) / self.name


def snapshot(root: Path, name: str, *, schematic=False) -> Snapshot:
    path = resolve(root, name)
    if path.suffix not in (SCH, PCB, PRO) or not path.is_file():
        raise ValueError("Select an existing .kicad_pro, .kicad_sch or .kicad_pcb under --root")
    if schematic:
        if path.suffix == PCB:
            raise ValueError("Select the root schematic or its .kicad_pro file")
        path = path.with_suffix(SCH)
    files = {}
    aliases = {}
    total = 0

    def add(p: Path, ancestors=()):
        nonlocal total
        p = resolve(root, str(p))
        key = p.relative_to(root)
        if p in ancestors or len(ancestors) > 48:
            raise ValueError("Cyclic or excessively deep sheet hierarchy")
        if key in files:
            return
        if not p.is_file():
            raise ValueError(f"Missing project file: {key}")
        total += p.stat().st_size
        if total > 256 * 1024 * 1024 or len(files) >= 512:
            raise ValueError("Project exceeds 256 MiB or 512 files")
        files[key] = p.read_bytes()
        if p.suffix == SCH:
            local = {}
            for link in sheet_names(files[key].decode("utf-8"), local):
                if Path(link).is_absolute() or "$" in link or "\\" in link or Path(link).suffix != SCH:
                    raise ValueError("Use relative .kicad_sch sheet paths with forward slashes")
                add(p.parent / link, (*ancestors, p))
            for alias, members in local.items():
                aliases.setdefault(alias, {})[str(key)] = members

    add(path)
    for ext in (PRO, ".kicad_dru", SCH, PCB):
        p = path.with_suffix(ext)
        if ext == PCB and path.suffix == SCH:
            continue
        if p.exists():
            add(p)
    for table in ("sym-lib-table", "fp-lib-table"):
        if (path.parent / table).exists():
            add(path.parent / table)
            raw = files[(path.parent / table).relative_to(root)].decode("utf-8")
            for relative in re.findall(r'\(uri\s+"\$\{KIPRJMOD\}/([^"]+)"', raw):
                library = resolve(root, str(path.parent / relative))
                if library.suffix == ".pretty" and library.is_dir():
                    for footprint in library.glob("*.kicad_mod"):
                        add(footprint)
                elif library.suffix == ".kicad_sym" and library.is_file():
                    add(library)
    if path.suffix == PRO and not any(p.suffix in (SCH, PCB) for p in files):
        raise ValueError("No same-name root schematic or board for this project")
    # KiCad 10 may silently choose one of multiple project-wide definitions.
    conflicts = [
        {"type": "bus_definition_conflict", "alias": alias, "definitions": definitions}
        for alias, definitions in aliases.items()
        if len({tuple(m) for m in definitions.values()}) > 1
    ]
    return Snapshot(path.relative_to(root), files, conflicts)


def export(path: Path, *args) -> bytes:
    with tempfile.TemporaryDirectory(prefix="pcbkit-export-") as d:
        out = Path(d) / "result"
        run(*args, "--output", str(out), str(path), cwd=path.parent)
        if not out.is_file():
            raise ValueError("KiCad did not produce an output file")
        return out.read_bytes()


def report(path: Path) -> dict:
    if path.suffix == SCH:
        args = ["sch", "erc"]
    else:
        args = ["pcb", "drc"]
        # KiCad 9 only checks the zone fills saved in the board file.
        # Its DRC subcommand also returns an error for --help without a board.
        major = run("version").split(".", 1)[0]
        if major.isdigit() and int(major) >= 10:
            args.append("--refill-zones")
        if path.with_suffix(SCH).exists():
            args.append("--schematic-parity")
    data = json.loads(export(path, *args, "--format", "json", "--severity-all"))
    expected = ["sheets"] if path.suffix == SCH else ["violations", "unconnected_items"]
    if not data.get("kicad_version") or not all(isinstance(data.get(k), list) for k in expected):
        raise ValueError("Unsupported KiCad check report")
    if path.suffix == PCB:
        data["zones_refilled"] = "--refill-zones" in args
    return data
