# KiCad MCP release evidence

[Setup](https://pcbkit.com/kicad-mcp/) · [Browse source](https://pcbkit.com/kicad-mcp/source/) · [Comparison](https://pcbkit.com/notes/kicad-mcp-comparison/)

## Install from PyPI

With KiCad, its standard libraries and uv installed, install or update the latest stable version
or try it without a permanent installation.

```sh
uv tool install --upgrade pcbkit-kicad
pcbkit-kicad --version
pcbkit-kicad doctor
uvx pcbkit-kicad@0.1.2 demo
```

[Python package](https://pypi.org/project/pcbkit-kicad/0.1.2/) · [Official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/com.pcbkit%2Fkicad/versions/latest) · [Glama tool schema](https://glama.ai/mcp/servers/pcbkit-com/kicad-mcp/schema)

## Claims we can demonstrate

Recordings use macOS, KiCad 10.0.3, saved files and the standard libraries. The [measurements and SHA-256 values](evidence.json) travel with the examples. Run the following with `pcbkit-kicad` in the extracted example folder.

| Question to ask | Command arguments | Observed result |
|---|---|---|
| Which version passes ERC while the load is disconnected? | `demo` | Split reports one undriven power input. Flagged and restored report zero. Only restored connects U1.2 and U2.8. |
| Where does the supply pin go? | `inspect flagged.kicad_sch U2.8` | U2.8 and C1.1 share /+3.3V. U1.2 is on /+3V3. |
| Can I keep that requirement in CI? | `verify flagged.kicad_sch U2.8=@U1.2` | Exit 1. Substitute restored.kicad_sch for exit 0. A tool failure returns 2. |
| What else would reconnect? | `preview split.kicad_sch label +3.3V +3V3` | C1.1 and U2.8 move to the net containing R1.1 and U1.2. One ERC finding clears, no component changes. |
| Does changing R1 alter the wiring? | `preview restored.kicad_sch value R1 470` | R1 changes from 330 to 470 Ω. Zero pin changes. |
| Which copper features violate the rule? | `review clearance.kicad_pro` | TP3 pad 1 on B and track A on F.Cu are 0.1000 mm apart. Minimum 0.2000 mm. |

These are synthetic teaching circuits. No hardware performance, routing quality, model success rate or comparative speed is measured. The other servers were assessed by reading pinned code. Review the linked revisions and date when updating the article. The separate `check_rail.py` in examples.zip reads KiCad XML using the standard library. See the [guide](README.md) for setup, edit boundaries and the model provider disclosure.

## Rebuild and verify

Install KiCad and its standard libraries for live checks. The offline suite
also runs without KiCad. Additional guide and board parity fixtures live with
the site and are skipped in this standalone repository.

```sh
uv sync --locked --python 3.12
uv run ruff check
uv run ruff format --check
uv run pytest -q -rs
python3 scripts/assets.py
uv run python scripts/smoke.py
```

Run `uv run python scripts/record.py` to regenerate the evidence with KiCad.
Review changes against the recorded version. The teaching designs in
`src/pcbkit_kicad/examples` are the complete inputs.

The [installation workflow](.github/workflows/kicad-install.yml) builds one wheel
on Linux and tests it on Ubuntu x64, Windows x64 and macOS arm64. It registers
Codex, checks the saved command through a real MCP session, connects Claude Code
and verifies tool discovery in Cursor CLI. It uses temporary client profiles. Published checks also upgrade an actual pinned 0.1.1 installation and verify the new CLI version and MCP handshake. Existing users choose when to upgrade and restart their client. Git pushes only run tests. Tagged releases and the package registries are promoted separately after the release checks pass.

Use `--native` with the smoke script when all three CLIs are installed. Use
`--without-kicad` to limit the checks to installation and offline functionality.
When the channel in clients.json is `registry`, CI also checks the live PyPI
wheel and the official MCP Registry record, installs from PyPI and starts a
session with uvx. The source ZIP defaults to a local wheel check so its checksum
stays the same after publication. Pass `--registry` to check both paths.

A push to main runs tests. The site, PyPI and the MCP Registry have separate
publication steps. For development use the `wheel` channel and bump the
version for changed release contents. When all three destinations are live,
attach the six files from `dist/downloads/` to the matching stable GitHub
release and mark it latest. Keep the desktop bundle on a separate prerelease.

Stable releases, scheduled runs, manual **published** checks and pushes to
main on the `registry` channel compare all six downloads byte for byte with
the latest stable GitHub release. They also test the website and PyPI
installations on all three operating systems.

With KiCad installed, run `uv run python scripts/live_session.py` after
building the downloads. [Live KiCad checks](.github/workflows/live-kicad.yml)
run this on Windows and Linux. It launches the built wheel through uvx and
exercises all nine read-only tools. A separate session enables edits only
inside a temporary example directory, checks the proof PDFs, rejects a
stale approval, verifies the repaired connection and checks that undo
restores every byte.

## Desktop extension

The UV-runtime MCPB is a prerelease built from the same Python files as the wheel.
Use a client supporting MCPB 0.4 with UV. Install KiCad and its libraries first,
then open the bundle and select one trusted project directory. The extension
always starts read-only. Its first launch downloads locked Python dependencies.

To reproduce it, run `python3 scripts/assets.py`, then `uv run python scripts/bundle.py --test`.
Use `--live` to exercise KiCad as well. Compare the SHA-256 with the corresponding
release's server.json before installation. The extension is unsigned.

## Container

Build the Glama image with `docker build -t pcbkit-kicad .`. Run the built-in
examples with `docker run --rm --network none pcbkit-kicad demo`. To serve
saved files, use `docker run --rm -i --network none -v "$PWD:/home/reviewer/projects:ro" pcbkit-kicad`.
The container runs as a non-root user and includes the Debian KiCad libraries.
