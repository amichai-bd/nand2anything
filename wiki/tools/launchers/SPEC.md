# Repository launchers

Executable `bin/` front doors so developers need not remember Python paths or
flags. `bin/n2l_app` (alias `bin/n2l_tui`) opens the Linux console,
`bin/dashbord` (owner spelling) and `bin/dashboard` the read-only dashboard,
`bin/tools` the public-tool inventory. Tools keep their own validation,
planning, approval, protocol and dependency contracts. Implementation:
[dispatch/setup](../../../tools/launchers/launch.py),
[keyboard UI](../../../tools/launchers/menu.py),
[guided recipes](../../../tools/launchers/guided.py),
[inventory](../../../tools/launchers/catalog.py).
`bin/bench` is outside this catalog: with no arguments it starts the
[bench daemon](../bench/SPEC.md#daemon), on a terminal or not.

## Command line

| Invocation | Behavior |
| --- | --- |
| `./bin/<name>` with no arguments, on a TTY | Guided setup or the tool's own form. |
| `./bin/<name>` with no arguments, non-TTY | Exit 2 with an explanation (never hangs). |
| `./bin/<name> ARGS...` | Runs the absolute Python script with the current interpreter, no shell expansion, caller's working directory unchanged; relative arguments keep the tool's own path contract. `--help`, `--plan` and script arguments never enter setup. |
| `bin/tools --list` | Prints the catalog. |
| `bin/tools NAME [ARGS...]` | Selects one tool. |

Each executable resolves its own checkout (absolute invocation from another
directory, linked worktree or path with spaces works). Guided paths resolve
against that checkout and pass as absolute. Launchers never import downstream
implementations for discovery and install nothing; missing dependencies are
the owning tool's clear failure. The dashboard keeps its own local-venv
fallback.

## Interaction and safety

| Rule | |
| --- | --- |
| Keys | Up/Down or j/k navigate; Enter accepts; Space toggles only in multiple-project/profile menus (at least one item required); text entry has Backspace and Ctrl-U. |
| Cancel | Escape anywhere exits 130 and never dispatches. |
| Invalid input | Settings and paths fail closed or return to path entry. |
| Output actions | Show the command and default to Cancel; confirmation does not replace resource or physical authorization. |
| Physical | UART, program and reset are never run by guided recipes, and never promoted from a plan; use the owning CLI and approval. |
| Opening | Never compiles, installs or opens UART. Unsupported operations and implementation selectors are refused, not reinterpreted. |

## Console setup and settings

`bin/n2l_app` with no arguments dispatches `--interactive` at once; the
Textual app shows its own prefilled setup form
([console app](../n2l-console/SPEC.md#textual-console-app-dashboard-styling)).
The launcher owns the settings file the form reads and writes,
`workdir/launchers/n2l_tui.json` (mode 0600 on creation; symlinks rejected),
schema `port`, `transport`, `windows_python`, `host_directory`,
`sdk_manifest`, `prompt`, `helper`, all strings.

| Setting | Contract |
| --- | --- |
| Transport | Configure-later, direct serial, or explicit native Windows Python (an executable interpreter). The port is collected without probing or opening it. |
| Host directory | Fixed drop box `src/nand2linux/sw/dropbox`, read-only in the form; console `--host-directory` overrides for scripts. A saved host-directory key is ignored and dropped on the next save. |
| SDK manifest | Optional; checks regular file, size, schema and the manifest's existing canonical absolute root only. This is not SDK qualification: the workbench does full hash/ABI/role validation before a build. No relocation or rewrite. |
| Prompt | Exactly 1..79 printable ASCII, spaces preserved; a caller declaration, never inferred. |
| Helper | Optional guest path `/tmp/NAME/vga_text_read` (NAME of ASCII letters, digits, underscore, hyphen); no host check, deployment or probe; blank means `/readtext` is unavailable. |

The form writes on Connect & sync, Open disconnected and Settings Save,
validating every submit; a stale manifest is shown for correction, and
malformed settings give a repair/remove message, not a silent fallback. On
connect the app names a fresh `workdir/console/app-UUID` session parent
(naming creates nothing; the console's fresh-output check applies on Connect),
so a prior session-0000 is never reused. The curses `Menu` (choices with
wrapped explanations, optional wizard frame) serves the other recipes.

## Inventory

| Entry | Guided actions | Owner |
|---|---|---|
| n2l_app | Dashboard-styled Textual console with its own setup | [console app](../n2l-console/SPEC.md#textual-console-app-dashboard-styling) |
| dashbord / dashboard | Read-only dashboard, checkout-derived project | [dashboard](../dashboard/SPEC.md) |
| build | list, plan, confirmed compile/test; composed target selection | [build](../build/SPEC.md) |
| rtl_style | inventory, check selected projects | [style](../style/SPEC.md) |
| rtl_diagram | list/plan/check, confirmed build/publish; selected profiles | [diagrams](../rtl-diagram/SPEC.md) |
| n2l_console | offline plan or decode saved words; physical ops CLI only | [console](../n2l-console/SPEC.md) |
| n2l_workbench | browse, source/SDK/output plan, confirmed build | [workbench](../n2l-console/SPEC.md) |
| n2l_linux | recipe plan, confirmed prepare-inputs/import-cache/offline build | [software](../n2l-linux/SPEC.md) |
| n2l_vendor | verify, confirmed output stage | [vendor](../n2l-vendor/SPEC.md) |
| n2l_boot | read-only ROM/DT preparation plan | [boot](../n2l-boot/SPEC.md) |
| n2l_quartus | boot/output plan, confirmed stage, staged-snapshot verify | [Quartus prep](../n2l-quartus/SPEC.md) |
| n2d_control | disconnected controls, optional port | [controls](../n2d-control/SPEC.md) |
| n2d_play | plan for a given port; programming, loading, play CLI only | [play](../n2d-play/SPEC.md) |
| n2d_uart | plans for ping/caps/peek/load/reset-pc/poke/input/halt/resume; physical CLI only | [UART](../n2d-uart/SPEC.md) |
| n2d_capture | manifest/SOF/output plan only, no fabricated clock attestation | [capture](../n2d-capture/SPEC.md) |
| n2d_frame_decode | frame/palette/duration/output plan, confirmed decode; up to 16 frames | [decode](../n2d-frame-decode/SPEC.md) |
| n2d_image | plan, confirmed validation image build | [build](../build/SPEC.md) |
| n2d_doom | confirmed prepare/build with output and picolibc prefix | [build](../build/SPEC.md) |
| n2d_quartus | plan, confirmed compile with explicit Quartus executable | [build](../build/SPEC.md) |
| n2m_cpu_sw | sources/layout/entry/output plan, confirmed assembly | [Mario software](../n2m-sw/SPEC.md) |

The inventory covers the tools index and documented CLI recipes; models,
codecs, verification-only generators, test runners and internal build adapters
are not user tools. A new public tool adds an entry and a recipe.

## Tests

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools/launchers/tests -p 'test_*.py'
```

The test directory is not a package: never pass `-t`. Tests cover the real
menu reducers, Escape and text editing, required-input recipes, confirmation
cancellation, non-TTY refusal, argument forwarding, checkout/space/CWD
resolution, missing implementations and dependencies, stale or invalid
preference paths, and the `n2l_app`/`n2l_tui` dispatch directly and through
the tools menu, validating generated arguments against both real parsers and
proving cancellation never dispatches or saves. Rendered disconnected console
and dashboard checks use their own test interfaces and are not device
evidence; consumer tests stay required. No test launches compilers or devices.
