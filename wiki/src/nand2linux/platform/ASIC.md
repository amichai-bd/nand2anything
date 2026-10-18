# Full Linux digital-core boundary

`n2l_asic_core` is the padless full [DE2-115 profile](../fpga/DE2-115.md).
It preserves the board's functional composition: RV32IMA/Sv32, both caches
and TLBs, boot ROM, enabled boot DMA, both serial UART PHYs and handoff,
CLINT/PLIC, common UART memory endpoint, host bridge/window, VGA, physical PS/2, JTAG keyboard endpoint,
warm reset, SDRAM controller/crossing and status counters. This is a source
boundary, not a qualified silicon implementation. [Issue #593](https://github.com/amichai-bd/nand2anything/issues/593)
owns memory mapping, boot-image and physical baseline qualification.

## Adaptation

| Boundary | Contract |
| --- | --- |
| `clk` | 25 MHz CPU, MC, caches, peripherals; 40 ns period |
| `clk_mem` | 100 MHz controller; 10 ns period, every fourth rising edge aligned to `clk` |
| `clk_sdram` | 100 MHz external SDRAM clock, nominal -3 ns relative to `clk_mem`; forwarded unchanged to `DRAM_CLK` |
| `clk_vga` | 25 MHz pixel clock, aligned to `clk` |
| `clk_vga_dac` | 25 MHz, +20 ns relative to `clk_vga`; forwarded to `VGA_CLK` |
| `async_reset`, `clocks_valid` | Active-high reset or invalid clocks asserts the existing CPU-domain reset synchronizer asynchronously; release takes two CPU edges. Clock generation/validity qualification are outside the core. All existing functional, scan and pixel reset/CDC logic remains. |
| `DRAM_DQ_i`, `DRAM_DQ_o`, `DRAM_DQ_oe` | 32-bit input, 32-bit output and one active-high bus-wide output enable. Pad driver uses OE; byte write masks remain `DRAM_DQM[3:0]`. External SDRAM and pads are not instantiated. |
| JTAG | External scan `jtag_tck`, `jtag_tdi`, two-bit `jtag_ir`, capture/shift/update/update_ir and `jtag_tdo` connect to the real keyboard mailbox endpoint. External TAP/hub is outside the boundary. No idle virtual-TAP replacement is selected. |
| UART, PS/2, VGA | Same serial console, receive-only keyboard and VGA/DAC pins as the board; RGB nibble replication and blank/sync levels preserved |
| Status | Board LED/HEX outputs preserved; `status_key` replaces active-low KEY1 and `clocks_valid` replaces PLL-lock status |

Only `BOOT_ROM_HEX_NAME` is configurable. Boot DMA is fixed enabled; I-cache
sets/ways are 512/8 and D-cache 256/4, each with 16-byte lines. The SoC's
default caches and VGA remain enabled. External debug/host-injection inputs
retain the board ties. The common endpoint, coherent held loader and distinct
N2B1 bench reset follow the [platform contract](HAS.md); the legacy UART host
bridge remains active. Software time
units, UART exact 2 Mbaud behavior and boot timeouts retain `CLK_SCALE=2`.

`n2l_soc.SDRAM_DQ_SPLIT` and `n2l_sdram_ctrl.DQ_SPLIT` default to zero, so
existing FPGA/DV consumers retain resolved `DRAM_DQ`. The ASIC sets split
mode; the selected controller branch contains no tristate assignment. The
SoC resolves legacy pins locally and always connects its child using split
ports; that child's unused legacy inout is intentionally open (slang cannot
inline a connected inactive inout). The input mux precedes the existing fast
input register, while output data
and OE are exactly the existing registered values. No clock, state-machine,
capture cycle or output register changes.

The board [SDRAM/VGA timing contracts](../fpga/DE2-115.md#sdram) describe the
external device. A physical entrant must bind actual min/max input/output,
clock uncertainty, load and pad assumptions in its qualified timing record;
this RTL alone does not establish those budgets or timing closure.

## Storage retained

| Storage | Full-profile organization |
| --- | --- |
| I-cache | 4096 x 128 data; 512 x 159 tags/tree-PLRU; 4096 valid flops |
| D-cache | 1024 x 128 data; 256 x 92 tags/state |
| TLB | Two 16-entry fully associative arrays; 49-bit entries plus valid state and replacement/control counters |
| Boot ROM | 256 x 128, 4 KiB; boot-record and four-line DMA stub overlay retained |
| Boot payload | 8192 x 8 simple-dual-port RAM |
| Host window | Four 16384 x 8 true-dual-port byte planes, 64 KiB logical/physical |
| VGA text and font | Each four 1024 x 8 bus planes plus four pixel replicas; 8 KiB logical, 16 KiB physical combined |

The source closure also retains register file, predictor, instruction
buffers, cache transaction queues, memory read/write queues, UART FIFOs,
bridge buffers, PS/2 FIFO and mailbox/control state. The table is the major
array inventory, not a replacement for an elaborated physical-memory report.
Portable memories preserve their common enabled-read, read-first, mask and
collision contracts; no SRAM macro compatibility is implied.

## Closure and verification

`src/nand2linux/cfg/asic_core.json` owns the ordered 80-file portable closure.
It excludes only the board top, FPGA PLL and FPGA virtual-JTAG bridge from
the board QSF, substitutes the common portable memory backends and adds the
ASIC top. The helper fails closed on board-list drift:

```sh
python3 -B src/nand2linux/tools/n2l_asic_core.py --sources
python3 -B src/nand2linux/tools/n2l_asic_core.py --boot workdir/<run>/boot \
  --backend ihp --emit-rom-binding workdir/<run>/rom-binding
```

The receipt hashes every source, transitive header, profile, reference QSF,
ROM and boot output. Product receipts require the existing current-source
`n2l_boot_build.py` producer validation, including complete hex/binary
packing. That producer requires GCC 13.2, binutils 2.42 and DTC 1.7.2.
`--fixture-rom` accepts a complete 256 x 128 fixture only with an explicit
`structural-fixture-only` receipt; it never establishes firmware equivalence.

`--backend ihp` substitutes only the common edge-preserving sync, SDP and TDP
compositions. All eight 1024 x 8 dual-clock VGA pixel replicas retain the
portable implementation and map to standard cells: 65,536 storage bits are
preserved. Direct IHP dual-clock overlap storage integrity is unqualified, so
that candidate is excluded. The receipt names and hashes every selected file
and records the fallback geometry. External macro views and physical
qualification remain separately owned.

### Required boot ROM binding

The pinned slang frontend silently drops `$readmemh` initialization, including
with an absolute image path; its inferred ROM `INIT` is entirely unknown.
Physical synthesis therefore requires the generated `bind-rom.tcl` as
`SYNTH_CANONICALIZE_TCL`, after hierarchy checking and before optimization.
Only a validated current-source product producer may emit this hook; fixture
receipts and receipts without a hook are marked synthesis-ineligible.

The hook flattens the frontend hierarchy (retaining macro blackboxes), collects
memories, then selects exactly
`n2l_asic_core/u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom.memory`, rejects
identity/geometry/port mismatches or partial conflicting initialization, and
sets its 32,768-bit `INIT` from the complete 256-word image. Address zero is
the least-significant 128-bit slice. Before/after JSON snapshots prove every
bit equals the image and the entire design differs only in that parameter;
the registered read path and all other cells remain unchanged. The generated
hook, verifier and image are hashed in the receipt. This is storage-content
binding, not a claim of Linux boot or timing closure. The hook uses the
existing ORFS extension point and changes no shared flow or common ROM RTL.

`test_n2l_asic_rom` exhaustively checks image ordering and rejects a changed
bit in every address, unknown contents, wrong identity/geometry, changed read
connections, image drift and output outside `workdir/`. The full-core
canonicalization proof additionally checks the actual elaborated design.

### Mapped ROM contents

The [ASIC initialized-memory gate](../../../tools/asic/SPEC.md#known-limitations)
also requires proof after technology mapping. The project helper
`src/nand2linux/tools/n2l_asic_rom_mapped.py` provides `extract`,
`verify-emitted` and `simulate` commands; each exposes its required inputs with
`--help`. This is a zero-delay cut-boundary proof, not full mapped-SoC boot.

Read the exact final Verilog with admitted Liberty definitions using only
`read_liberty -lib`, `read_verilog` and `write_json`. Derive simulation models
from the same Liberty using `read_liberty -ignore_miss_func`,
`write_verilog -noattr` and `write_json`. Record scripts, tool/input hashes,
exit codes and immutable final-Verilog hashes; no optimization belongs in
either artifact readback. The extractor proves the canonical ROM's exact
address, output and positive-edge clock aliases, then retains every cell and
pin in that final mapped cone. Missing drivers, hidden inputs, unsupported
models and guessed aliases fail closed. A separate no-optimization readback
of the emitted cone must preserve every selected cell, pin and original bit.

Simulation reuses the unchanged shared Verilator/cocotb driver, at 25 MHz,
seed 593 and 1 ns/1 ps. Only the two generated model/netlist files receive
exact-file lint exclusions. The independent validated boot image supplies
all 256 expected 128-bit words. The test covers all 65,536 ordered address
pairs and high-, low- and falling-edge holds; the original ROM has no enable
or reset port. Separate output-bit and clock-inversion mutants must fail
behaviorally. Extraction or simulation alone is not the composite proof:
retain artifact/model provenance, exact emission equivalence, full coverage
and both negative controls. An expired wall bound stops the owned process
group and preserves the failure receipt; rerun into a fresh output with a
larger bound if the run was progressing.

Tests: `python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_asic_core`
checks closure/drift, source-body adaptation and receipt rejection.
`build.py test n2l_sdram_split_legacy` and `n2l_sdram_split_fast` reuse the
independent public-pin device oracles on split DQ; their existing resolved
counterparts remain compatibility checks. These cover real read/write beats,
byte masks, refresh and capture timing. See the [platform DV plan](DV.md)
for the retained CPU, boot, reset and peripheral behavior campaigns.


`n2l_asic_core_smoke` instantiates the actual full top and exercises cold reset,
clock-valid withdrawal, five-clock forwarding, SDRAM initialization and the
real serial identify/handoff exchange twice across cold rearm. It deliberately
never commits boot, so its structural ROM is not executed. Full DMA integrity,
CPU boot, JTAG injection and warm reset remain the existing behavioral targets;
this smoke does not replace them.

### Exact simulation diagnostics

`n2l_asic_core_lint.v` admits exactly 136 Verilator 5.052 subjects in 272
relative/absolute-path directives for this full fixture only. The source/target
identity and exact rules are pinned by `cfg/asic_core_lint.json` and the unit
guard. The uncontrolled run must still fail on those warnings; no category-wide
waiver or nonfatal-warning mode is used. 125 subjects match already admitted
project subjects (unused package constants/record fields and the PLIC bounded
comparison). Eleven boundary subjects are:

- Two intentionally open `DRAM_DQ` legacy ports, documented above.
- Three external debug/host result signals, deliberately unconsumed as on the
  board, and retirement record bits below the PC used by status logic.
- Five reset diagnostics: cold reset, `rst_func_i` and the separate
  cold/warm-only `uart_link_reset` deliberately feed both
  synchronous and asynchronous consumers; the endpoint system/scan synchronizer
  stages feed asynchronous reset consumers and synchronous assertion monitors.
  The UART reset preserves the endpoint and PHY through the bench functional
  reset and Release stop bit. Its asynchronous consumers clear link state;
  synchronous consumers reset boot arbitration on CPU edges. This disposition
  makes no CDC/MTBF claim.

`n2l_split_dq_lint.v` adds only the exact intentional open controller-inout
subject to existing SoC targets, retaining their existing warning controls.
The prior board/fast/warm/ROM source pins were requalified with uncontrolled
Verilator 5.052 inventories over all 92 affected original targets (36 distinct
source/parameter/define/public-depth closures): no removed subjects and only this one added subject where the SoC
is present. The exact split targets reuse the independently checked controller
closures; warning categories and prior subject scopes are unchanged.
Physical slang uses the explicit profile arguments `--ignore-assertions` and
`--allow-use-before-declare`: verification macros are ignored only in synthesis;
existing module-scope declaration ordering remains unchanged. Verilator keeps
assertions enabled.
