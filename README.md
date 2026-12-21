# KiCad MCP by pcbkit

<!-- mcp-name: com.pcbkit/kicad -->

Review saved KiCad files from an MCP client or the terminal. Trace power and signal pins, compare two schematic revisions, check explicit pin assignments and test small edits on a temporary copy. No pcbkit account, hosted service, API key or running editor required.

[GitHub](https://github.com/pcbkit-com/kicad-mcp) · [Browse the source](https://pcbkit.com/kicad-mcp/source/) · [Compare seven KiCad MCP servers](https://pcbkit.com/notes/kicad-mcp-comparison/) · [Download examples](https://pcbkit.com/kicad-mcp/downloads/examples.zip)

## Start locally

Install KiCad with its standard libraries, Python 3.11+ and [uv](https://docs.astral.sh/uv/). The target is KiCad 9 and 10. The bundled examples were recorded on 10.0.3. KiCad 9.0.2 with the Debian 9.0.2 libraries also reports `lib_symbol_mismatch` warnings for the embedded KiCad 10 symbols. The split and flagged examples fail the pin check on both versions. The restored example passes. Set `KICAD_CLI` to the absolute binary path if the executable is outside PATH and the usual Windows or macOS folders.

Install the release and try the three supply rail examples.

```sh
uv tool install --upgrade pcbkit-kicad
pcbkit-kicad --version
pcbkit-kicad doctor
pcbkit-kicad demo
```

The first command also upgrades a previous pinned or direct wheel install. Close running MCP clients before updating, then reopen them. Existing registrations that use `pcbkit-kicad` keep working. For reproducible CI, use `uv tool install pcbkit-kicad==0.1.3`. For a one-off trial, use `uvx pcbkit-kicad@0.1.3 demo`. A Git commit does not update a local installation.

From this source directory, run `uv sync --frozen`, then `uv run pcbkit-kicad doctor` and `uv run pcbkit-kicad demo`. To use the CLI anywhere, run `uv tool install .` or `uv tool install /path/to/pcbkit_kicad-0.1.3-py3-none-any.whl` with the downloaded wheel. If the command is missing, run `uv tool update-shell`, reopen the terminal and restart your client. GUI clients can use the absolute executable path from `uv tool dir --bin`. On Windows use `pcbkit-kicad.exe` and forward slashes in JSON paths.

The `pcbkit` command is reserved for the separate ESP32 firmware runner.

Set the root to a trusted directory containing your saved project. For Codex or Claude Code, use one of these commands after installing the tool. Replace the example path, including in the Cursor configuration.

```sh
codex mcp add pcbkit-kicad -- pcbkit-kicad --root "/absolute/path/to/hardware"
claude mcp add --transport stdio pcbkit-kicad -- pcbkit-kicad --root "/absolute/path/to/hardware"
```

For Cursor, run `pcbkit-kicad config` in your trusted project folder. Merge the generated entry into `.cursor/mcp.json`. This prints absolute paths and leaves your files alone. It also works when the GUI does not inherit your shell PATH. Alternatively, adapt this example for a JSON client.

```json
{"mcpServers":{"pcbkit-kicad":{"command":"pcbkit-kicad","args":["--root","/absolute/path/to/hardware"]}}}
```

The command without a subcommand starts a local stdio server. It never listens on a network port. By default the CLI uses the current directory. The server sends results to the client, which may forward project details to a model provider. The root limits file selection, not KiCad's own access to local libraries. Use trusted designs and library settings. Package installation requires access to dependencies.

## Try a design review

Ask your agent to “run the pcbkit-kicad demo and explain why the flagged circuit fails even though ERC is clean.” Or run these commands from the unzipped example directory.

```sh
pcbkit-kicad demo
pcbkit-kicad projects
pcbkit-kicad review split.kicad_sch
pcbkit-kicad explain erc power_pin_not_driven
pcbkit-kicad inspect flagged.kicad_sch U2.8
pcbkit-kicad verify flagged.kicad_sch U2.8=@U1.2
pcbkit-kicad compare split.kicad_sch restored.kicad_sch
pcbkit-kicad preview split.kicad_sch label +3.3V +3V3
pcbkit-kicad preview restored.kicad_sch value R1 470
pcbkit-kicad review clearance.kicad_pro
```

Each review command above also has an MCP tool with the prefix `kicad_`. Inspect without a query to list components, with a reference to list its exported pins, or with a net name or pin to see its endpoints. Review, inspect and compare accept `--offset` and `--limit` (1–200). Review counts include every page. Warnings, excluded violations, ignored rules and heuristic advisories are separate. Review the project file for both ERC and DRC, the board for DRC and parity with a same-name schematic, or the schematic for ERC and connectivity. Zones are refilled on a copy. Existing project rules are preserved.

When supported, board review refills zones on a temporary copy. KiCad 9 uses the saved fills and reports `zones_refilled: false` with a warning. Refill zones and save the board in KiCad before relying on that DRC report.

Use `verify` with physical pin numbers and exact KiCad net names, including sheet prefixes. For example, pass `{"expected":{"U1.5":"/SDA","U2.8":"@U1.2"}}` along with the file to test a firmware assumption and a same-net constraint. Unknown and unconnected pins fail. The tool does not parse source code or infer what a circuit should do. Compare two saved checkouts by reference and pin number. Annotations and net renames count as changes. Geometry is outside the comparison.

CLI output is JSON. Exit 1 means a failed expectation, a KiCad error, ambiguous root annotations, conflicting bus definitions across sheets or a blocked preview. These annotation and bus checks also block tracing and edits, including when KiCad reports no error. Individual KiCad diagnostics vary by version. Exit 2 means an invocation or evaluation failure, including an unsupported KiCad version reported by `doctor`. Explicitly run verify in CI for connections you require. A clean review alone cannot establish that a device will work.

## Controlled edits

By default only preview is available. For optional writes, pass `--allow-write` before the command or append it to the server's launch arguments. Keep your client's confirmation prompts enabled. A preview token binds the input and results. It is a stale-change check, not proof of human consent. Only enable writes for an agent you trust.

1. Save and close KiCad. Run `pcbkit-kicad --allow-write proof split.kicad_sch label +3.3V +3V3` for the diff and before/after PDFs. Plain preview also returns the token.
2. Check the target, destination pins, schematic diff and changes in ERC. A label change affects all matching simple local labels on the root sheet and can join separate nets. Confirm the electrical intent. No token is issued for new violations.
3. Use `pcbkit-kicad --allow-write apply split.kicad_sch label +3.3V +3V3 APPROVAL` with the returned token. The tool repeats the checks, backs up the source, and atomically replaces one file.
4. To restore, use `pcbkit-kicad --allow-write undo split.kicad_sch UNDO_ID` with the returned ID. Subsequent changes block undo. Keep the local `.pcbkit-kicad/` directory private. It holds original designs and PDF exports.

Only existing value and footprint properties of root-sheet components and simple local label names are editable. Verify footprint compatibility independently. No board edits or automatic addition of power flags, exclusions or no-connect markers. Reconcile board changes in KiCad. Use the top-level schematic. Relative subsheets are supported within the root. Symbol and footprint libraries should be installed locally. The tool copies direct `${KIPRJMOD}` references to local `.pretty` and `.kicad_sym` libraries inside the root. Other custom library paths, external sheets, variants and live unsaved changes are outside the tested scope. Projects with symlinked design files, over 512 staged files or over 256 MiB of inputs are unsupported.

## License

The server and CLI use the [MIT License](https://github.com/pcbkit-com/kicad-mcp/blob/main/LICENSE). The bundled teaching circuits use symbols from the [KiCad libraries](https://www.kicad.org/libraries/license/). These are test cases for specific checks and are not production designs.
