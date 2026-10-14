# Hack ASIC chip verification

The [chip HAS](HAS.md) is verified in Verilator through the chip pins, with
DV-only models of the IHP SRAM macros ([memory DV](../../common/memory/DV.md#ihp-macro-models))
and pads. Physical design is not simulated: the ORFS runs and their reports
are the [estimates](HAS.md#estimates) evidence, and gate-level timing-annotated
simulation is out of scope.

| Target | Top | Checks |
| --- | --- | --- |
| `hack_chip_smoke` | `hack_chip_fixture` | The ASIC chip top [`hack_chip`](HAS.md) with the IHP SRAM backends over the DV macro models and the pad models of `src/common/dv/pads/`; an asynchronous program memory on the program pads holds the smoke ROM. All at the pins: bridge peeks of the program's RAM (A- and M-sourced) and screen words, pokes and a three-word block of the screen CPU copy, KBD, FRAME and reserved words; one complete VGA frame after the last screen write whose white-pixel count, first and last pixel and coordinate sums equal the written words (the 2P scan replica); FRAME wait and KBD poll followed on the program-address pads; PS/2 `a` makes the program print `Hi` and halt; KBD tracks press and release. `write_edge_word_reaches_cpu`/`_bridge` assertions active (a CPU stepping after a write edge fails at once). About 0.9 million clocks. |

**Gate level.** `asic.py gatesim` reruns this same target, fixture, test and
seed on the ORFS netlists of the reference chip run instead of the RTL: the
synthesis netlist (`1_2_yosys.v`) and the final routed netlist (`6_final.v`,
with CTS buffers, resizing, tie and filler cells), IHP standard cells modelled
from their typ liberty by Yosys. Both pass, so the slang frontend and
synthesis kept the behavior, including the program fetched over the program
pads. A mutated synthesis netlist (five `nand2_1` cells turned `nor2_1`)
fails at its first RAM check (`7` read as `1`). Zero-delay, not timing
annotated.

The common contract targets prove each IHP backend alone
(`common_sync_ram_wt_ihp`, `common_sdp_ram_ihp`), and
[`test_hack_chip_asic.py`](../../../../src/nand2tetris/tools/tests/test_hack_chip_asic.py)
checks the ORFS inputs statically (pads, macro placement, clock pad, pinned
views).

```text
python3 tools/build/build.py test hack_chip_smoke
python3 -B tools/asic/asic.py gatesim --design nand2tetris/hack_chip --platform ihp-sg13g2 --target hack_chip_smoke --netlist final
python3 -m unittest src/nand2tetris/tools/tests/test_hack_chip_asic.py
```
