# Neutral full-SoC baseline

[Issue #593](https://github.com/amichai-bd/nand2anything/issues/593) owns the
common logical boundaries, memory qualification and reference timing inputs
for the [independent entrants](README.md). Status: **candidate, not yet frozen**.
The [comparison contract](CONTRACT.md) remains the acceptance owner. Physical
placement choices belong to each entrant after this baseline is qualified.

## Full function and state

| Project | Boundary and source owner | Preserved product |
| --- | --- | --- |
| nand2doom | `n2d_asic_soc`; [profile](../../../src/nand2doom/cfg/asic_soc.json), [architecture](../../src/nand2doom/platform/HAS.md#padless-asic-core) | RV32IM, full caches/predictor, debug UART/stream loading, double framebuffer/palette, physical PS/2 and live scan keyboard, complete SDRAM controller |
| nand2linux | `n2l_asic_core`; [profile](../../../src/nand2linux/cfg/asic_core.json), [boundary](../../src/nand2linux/platform/ASIC.md) | RV32IMA/Sv32, I/D caches and TLBs, boot ROM/DMA, UART handoff, host window, CLINT/PLIC, PS/2/scan, video, complete SDRAM controller/crossing |

Each profile retains the larger DE2-115 product configuration. External SDRAM
is 64 MiB per system and stays off die. Clock generation/PLL, physical TAP,
pads, DAC and package are external providers with explicit logical interfaces;
reset/CDC logic and the live scan mailbox remain inside. This is a full
padless digital core, not a pad-equipped tapeout implementation.

Doom's portable elaboration has 29 memories totaling 2,628,176 bits, including
its full 256 KiB physical framebuffer copies. Its initial macro-mapped coarse
inventory has 327 actual IHP two-port instances; the small keyboard FIFO and
constant lookup logic remain synthesized. These are readiness observations,
not final timing or physical results. Linux's complete storage organizations
are listed in its boundary document, including both 16-entry TLBs and 4 KiB
initialized boot ROM.

## Memory implementation

The [common memory contract](../../src/common/memory/HAS.md#ihp-rising-edge-backend-options)
owns the separately qualified rising-edge IHP backends. Same-clock 1RW/1R1W
use a pending write, collision suppression and registered bypass to preserve
read-first latency and disabled-read hold without sampling inputs early.
True 2RW uses four SDP copies plus full live-value ownership state; reset
cannot discard an accepted pending write. No capacity is shrunk or mocked.

Linux's 64 KiB host window consequently uses 256 macros plus 65,536 owner
bits. Its eight 1024 x 8 pixel replicas retain the original portable
independent-clock RTL and all 65,536 data bits in standard-cell storage.
This deliberate area tradeoff avoids relying on undocumented silicon
storage-integrity behavior during a same-word dual-clock macro overlap.
The direct IHP DC backend is an unqualified candidate and is excluded from
the eligible physical source closure. A colliding pixel read remains
unspecified; later stored data must remain correct.

Linux boot bytes come from the existing validated producer, not a placeholder
ROM. The pinned slang frontend drops `$readmemh` initialization; the neutral
flow must bind and exhaustively check all 32,768 ROM INIT bits before any
optimization. An all-X ROM blocks qualification even if simulation passes.

## Technology and evidence

[`cfg/asic_soc_baseline.json`](../../../cfg/asic_soc_baseline.json) locks the
IHP 1.20 V, 25 C typical comparison views. Standard cells, technology LEF,
RC/extraction, DRC and supporting platform files are byte-pinned to the
recorded ORFS revision. The two-port SRAM's independent IHP upstream commit,
LEF/Liberty/GDS/CDL/doc hashes and Apache-2.0 license are recorded separately.
No PDK content is vendored. Existing [tool pins](../../../cfg/asic.json) remain
the single toolchain owner; the baseline pins that file's hash.

```sh
python3 -B tools/asic/soc_inputs.py --orfs "$N2A_ASIC_HOME/orfs" \
  --sram "$N2A_IHP_SRAM" > workdir/<run>/views.json
```

The checker rejects modified/missing views, escaping paths, changed tool pins
or a different ORFS commit. Its receipt proves view identity only. Slow/fast
corners remain unqualified; in particular, the available fast SRAM is -55 C
while bundled fast standard cells are -40 C. Sky130 full-memory qualification
is pending; ASAP7 remains predictive only. No cross-platform result is implied.

Final qualification requires clean-head behavioral/compatibility tests,
initialized-ROM proof, exact mapped memory/state/clock inventories, all-port
reference timing coverage and the independent review/CI gate. Real synthesis,
floorplan, placement or route failures are retained as failures. Setup/hold
closure, route/DRC/LVS and pad/package/signoff remain separately reported
stages, never inferred from an elaboration or a screenshot.
