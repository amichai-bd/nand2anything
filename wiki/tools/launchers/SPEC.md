# Launcher contract

Implementation: [dispatch/setup](../../../tools/launchers/launch.py),
[keyboard UI](../../../tools/launchers/menu.py),
[guided recipes](../../../tools/launchers/guided.py),
[public inventory](../../../tools/launchers/catalog.py).

Run `./bin/n2l_tui`, `./bin/n2l_app`, `./bin/dashbord`, `./bin/dashboard` or `./bin/tools` from
a terminal, without required flags. An absolute entrypoint works from another
directory, including a linked worktree or checkout containing spaces. Each
executable resolves its own checkout, not the caller's working directory.
`bin/tools --list` prints the catalog; `bin/tools NAME [ARGS...]` selects one
tool. Every named entrypoint accepts the original CLI arguments unchanged.

Explicit arguments execute the actual absolute Python script with the current
Python interpreter, no shell expansion and unchanged caller working directory.
Consequently relative explicit arguments retain the underlying tool's path
contract (some are repository-relative, some caller-relative). Guided paths
are resolved against the launcher's checkout and passed as absolute paths.
The launchers do not import downstream implementations for discovery. Missing
dependencies remain clear failures of the owning tool; nothing is installed.
The dashboard retains its own existing local-venv fallback.

## Interactive choices and safety

Up/Down (or j/k) navigate; Enter accepts; Space toggles selections only in
multiple-project/profile menus. A multiple choice requires at least one item.
Escape anywhere cancels with exit 130; cancellation never dispatches a tool.
Text entry supports Backspace and Ctrl-U. No-argument non-TTY use exits 2 with
an explanation; explicit `--help`, `--plan`, and script arguments do not enter
setup. Invalid settings/paths fail closed or return to path entry.

TUI setup offers configure-later, direct serial or explicit native Windows
Python. It collects a port without probing/opening it, an executable native
interpreter when selected and an optional SDK manifest; the host directory is
the fixed drop box (`src/nand2linux/sw/dropbox`, read-only in the form; the
console's `--host-directory` overrides it for scripts). SDK
selection checks regular-file/size/schema and the manifest's existing canonical
absolute root; this is NOT SDK qualification. The existing workbench performs
full exact hash/ABI/role validation before a build. No relocation or rewrite of
the manifest/root is permitted.

The console has no launcher recipe: `bin/n2l_app` (and its alias `bin/n2l_tui`)
with no arguments dispatches `--interactive` at once and the Textual app shows
its own prefilled setup form (see the [console spec](../n2l-console/SPEC.md#textual-console-app-dashboard-styling)).
The launcher keeps owning the settings file the form reads and writes
(`workdir/launchers/n2l_tui.json`, schema `port`, `transport`, `windows_python`,
`host_directory`, `sdk_manifest`, `prompt`, `helper`, all strings). The curses
`Menu` (choices with wrapped explanations, optional wizard frame) remains for
the other recipes.

The settings keep their contracts: the initial Linux prompt is exactly 1..79
printable ASCII characters with spaces preserved (a caller declaration, never
inferred identity); an optional deployed helper must match
`/tmp/NAME/vga_text_read` (NAME of ASCII letters, digits, underscore or hyphen)
and is a guest path — no host existence check, deployment or probe; blank
means `/readtext` is unavailable. The SDK manifest selection checks
regular-file/size/schema and the manifest's existing canonical absolute root
only; the workbench performs the full qualification before a build.

Preferences are written by the app's form (Connect & sync, Open disconnected,
Settings Save) to `workdir/launchers/n2l_tui.json` (mode 0600 on creation);
symlink settings paths are rejected, values are validated whenever the form is
submitted (a stale saved manifest is shown for correction; a saved host directory,
a legacy key, is ignored and dropped by the next save) and malformed local settings give a repair/remove message, not a
silent fallback.
The app names a fresh `workdir/console/app-UUID` session parent when it
connects; naming creates no directory and the console's own fresh-output check
applies on the explicit Connect, so a prior process's session-0000 evidence is
never reused. Session and transport lifecycle contracts remain unchanged.

All output-producing guided actions show the selected command and default to
Cancel before execution. Confirmation does not replace external resource or
physical authorization. Physical UART/program/reset operations are intentionally
not executed by guided recipes; use the owning explicit CLI and approval
contract. Unsupported operations are never invented.

## Public inventory and exact guided coverage

| Entry | Guided actions | Owning contract |
|---|---|---|
| n2l_app | Same guided setup; dashboard-styled Textual console | [console app](../n2l-console/SPEC.md#textual-console-app-dashboard-styling) |
| dashbord / dashboard | Read-only dashboard, checkout-derived project | [dashboard](../dashboard/SPEC.md) |
| build | list, plan, confirmed compile/test; composed target selection | [build](../build/SPEC.md) |
| rtl_style | inventory, check selected projects | [style](../style/SPEC.md) |
| rtl_diagram | list/plan/check, confirmed build/publish; selected profiles | [diagrams](../rtl-diagram/SPEC.md) |
| n2l_console | offline plan or decode saved words; physical ops explicit CLI only | [console](../n2l-console/SPEC.md) |
| n2l_workbench | browse, source/SDK/output plan, confirmed build | [workbench](../n2l-console/SPEC.md) |
| n2l_linux | canonical recipe plan, confirmed prepare-inputs/import-cache/offline build | [software](../n2l-linux/SPEC.md) |
| n2l_vendor | verify, confirmed output stage | [vendor](../n2l-vendor/SPEC.md) |
| n2l_boot | read-only ROM/DT preparation plan | [boot](../n2l-boot/SPEC.md) |
| n2l_quartus | boot/output plan, confirmed stage, staged-snapshot verify | [Quartus prep](../n2l-quartus/SPEC.md) |
| n2d_control | disconnected controls, optional port | [controls](../n2d-control/SPEC.md) |
| n2d_uart | plans for ping/caps/peek/load/reset-pc/poke/input/halt/resume; physical operations explicit CLI only | [UART](../n2d-uart/SPEC.md) |
| n2d_capture | manifest/SOF/output plan only, no fabricated clock attestation | [capture](../n2d-capture/SPEC.md) |
| n2d_frame_decode | frame/palette/duration/output plan, confirmed decode; up to 16 frames | [decode](../n2d-frame-decode/SPEC.md) |
| n2d_image | plan, confirmed validation image build | [image](../build/SPEC.md) |
| n2d_doom | confirmed prepare/build with output and picolibc prefix | [Doom software](../build/SPEC.md) |
| n2d_quartus | plan, confirmed compile with explicit Quartus executable | [Quartus](../build/SPEC.md) |
| n2m_cpu_sw | sources/layout/entry/output plan, confirmed assembly | [Mario software](../n2m-sw/SPEC.md) |
| n2l_layout | confirmed read-only historical migration audit | [layout](../history/n2l-layout/SPEC.md) (historical record) |

The inventory covers the tools index and documented CLI recipes, not every
Python file. Models, codecs, fixture generators used only by verification,
test runners and internal build adapters are not additional user tools.
Historical implementation selectors are not silently reinterpreted as canonical
product selection. New public tools must add an inventory entry and recipe.

## Verification

Focused tests under `tools/launchers/tests/` exercise actual menu reducers,
Escape/text behavior, required-input recipes, confirmation cancellation,
non-TTY refusal, explicit argument forwarding, checkout/space/CWD resolution,
missing implementations/dependencies and stale/invalid preference paths.
`n2l_app` has no recipe: its no-argument launch dispatches `--interactive` and
the app's own form takes over; `n2l_tui` is an alias of `n2l_app` (the curses
console is retired) and keeps its settings file name. Tests exercise that
dispatch directly and through the tools menu, validate the generated arguments against
both real parsers before any tool action, and verify cancellation never
dispatches or saves preferences.
Rendered disconnected console and dashboard checks use their existing test
interfaces; neither constitutes device evidence. Existing consumer tests remain
required alongside launcher tests. No test launches real compilers or devices.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools/launchers/tests -p 'test_*.py'
```

The test directory is not a package: do not pass a top-level directory
(`-t`), which makes discovery fail as not importable. The pattern is stated
explicitly; the default `test*.py` pattern also matches these modules.
