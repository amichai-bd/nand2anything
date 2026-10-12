# nand2tetris RTL instance diagram

[`nand2tetris-rtl-diagram.html`](nand2tetris-rtl-diagram.html) (offline) draws
every module instance Verilator elaborates below each top, box area following
definition LOC, with details, search and an inventory of unreached project
modules. The [shared specification](../../../tools/rtl-diagram/SPEC.md) owns
mechanics and viewer behavior.

| Profile | Kind | Top | Source owner | View |
| --- | --- | --- | --- | --- |
| `hack-smoke` | simulation (DV top) | `hack_computer_smoke` | target `hack_program_smoke` | CPU and ALU with the common synchronous RAM. |
| `hack-computer` | simulation | `hack_computer` | target `hack_system_smoke` | CPU, common ROM/RAM/screen RAM, VGA, PS/2, UART_TX, debug bridge. |

Profiles live under `projects.nand2tetris` in
[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json) with source lists from
the [registry](../../../../src/nand2tetris/cfg/targets.json). Files:
[`nand2tetris-rtl-diagram.json`](nand2tetris-rtl-diagram.json) (model and
provenance: head, Verilator version and command, per-source SHA-256, LOC metric,
area constants) and [`summaries.json`](summaries.json) (reviewed TL;DRs; common
modules use the [common summaries](../../common/rtl-diagram/summaries.json)).

```sh
python3 tools/rtl_diagram/rtl_diagram.py build nand2tetris
python3 tools/rtl_diagram/rtl_diagram.py publish nand2tetris
python3 tools/rtl_diagram/rtl_diagram.py check nand2tetris
```

`check` returns status `3` when a recorded hash or the profile set no longer
matches; regenerate and republish in the issue that changed the RTL.
