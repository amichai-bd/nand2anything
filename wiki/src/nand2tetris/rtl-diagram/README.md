# nand2tetris RTL instance diagram

Open [`nand2tetris-rtl-diagram.html`](nand2tetris-rtl-diagram.html) in a
browser (offline; no network asset). It draws every module instance that the
Verilator front end elaborates below each documented top, with box area
following definition LOC, click/keyboard details, search and an explicit
inventory of unreached project modules. The
[shared specification](../../../tools/rtl-diagram/SPEC.md) owns the mechanics,
metrics and viewer behavior; this page owns only the nand2tetris entry.

## Profiles

Profiles are declared under `projects.nand2tetris` in
[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json) and take their
source lists from the project [registry](../../../../src/nand2tetris/cfg/targets.json).

| Profile | Kind | Top | Source owner | View |
| --- | --- | --- | --- | --- |
| `hack-smoke` | simulation | `hack_computer_smoke` | target `hack_program_smoke` | Hack CPU and ALU under the bounded program-smoke composition with the common synchronous RAM. |
| `hack-computer` | simulation | `hack_computer` | target `hack_system_smoke` | The complete Hack computer: CPU, common ROM/RAM/screen RAM, VGA scanout, PS/2 decoder, UART_TX register and UART debug bridge. |

The retained Hack contracts are owned by the [core HAS](../core/HAS.md) and
the [system HAS](../system/HAS.md); the smoke top is simulation-only DV,
which the diagram marks as such.

## Files and regeneration

- [`nand2tetris-rtl-diagram.html`](nand2tetris-rtl-diagram.html): the viewer.
- [`nand2tetris-rtl-diagram.json`](nand2tetris-rtl-diagram.json): the model
  and provenance (repository head, Verilator version and command, per-source
  SHA-256, LOC metric and area constants).
- [`summaries.json`](summaries.json): reviewed module summaries shown as the
  TL;DR; common modules use the [common summaries](../../common/rtl-diagram/summaries.json).

```sh
python3 tools/rtl_diagram/rtl_diagram.py build nand2tetris
python3 tools/rtl_diagram/rtl_diagram.py publish nand2tetris
python3 tools/rtl_diagram/rtl_diagram.py check nand2tetris
```

`check` returns status `3` when any recorded source hash or the profile set
no longer matches the repository; regenerate and republish in the issue that
changed the RTL.
