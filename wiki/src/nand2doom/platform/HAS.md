# nand2doom platform architecture

nand2doom is a 25 MHz RV32IM machine-mode system without MMU or TLB whose
product milestone is freestanding C Doom with VGA video and keyboard input.
The [RISC-V ownership boundary](../../riscv/ownership.md) owns neutral
execution ports and observation; nand2doom owns the trap adapter, physical
address map, caches, precise debug stop and every Doom device. nand2linux
privilege, MMU, interrupt, firmware and address-map policy are not parameters
of this platform. The [DV plan](DV.md) owns verification.

| Owner | Responsibility | Primary interfaces |
| --- | --- | --- |
| [RV32IM core](../core/HAS.md) | Six-stage in-order pipelined execution, traps, retirement, precise debug stop by drain | instruction/data word ports, retirement, debug control |
| [Memory](../memory/HAS.md) | I-cache, D-cache, line arbitration, SDRAM, coherence at debug halt | core word ports, 128-bit SDRAM lines, physical SDRAM pins |
| [Video](../video/HAS.md) | Double-buffered 8bpp framebuffer, palette, 2x scanout, RGB/sync | uncached CPU/host port, VGA RGB444/HSYNC/VSYNC |
| [I/O](../io/HAS.md) | UART packet debug and unified PS/2/host Set-2 input | serial pins, host-memory master, Virtual JTAG keyboard, input MMIO |
| [Software](../software/HAS.md) | `ilp32` runtime, linker/image format, Doom platform shim | SDRAM image, MMIO, framebuffer, external game-data manifest |
| [FPGA](../fpga/HAS.md) | Board tops, clocks, pins, Quartus gate | board pins |
| [ASIC top](#asic-top) | Chip-level wrapper, ASIC closure and reference SDC | chip ports |

Shared blocks are reused only through project-neutral contracts; decode,
cacheability, boot and error policy stay thin nand2doom integration.

## Requirements

| ID | Requirement |
| --- | --- |
| PLAT-R1 | One 25 MHz system/pixel clock; portable Verilator tops receive it directly with no vendor library. Reset asserts asynchronously and releases synchronously. |
| PLAT-R2 | Reset starts SDRAM initialization, clears valid and control state, blanks VGA, empties input queues, invalidates caches and holds the CPU at PC `0x0000_0000`. After SDRAM initialization the host may load; only an explicit Resume executes. No boot ROM, filesystem or monitor. |
| PLAT-R3 | Every accepted data request selects exactly one owner; unmapped requests return an access error with no side effect. |
| PLAT-R4 | Every accepted operation completes or errors; arbitration is starvation-free; no block drops backpressure. |
| PLAT-R5 | A framebuffer swap takes effect only at vertical blank; a swap and palette commit in one write flip at the same blank. |
| PLAT-R6 | Precise Halt succeeds only when I-cache invalidation and D-cache maintenance both succeed; a writeback error keeps debug memory closed, times out the Halt and retries while halt stays requested. Timeout never resumes. |
| PLAT-R7 | The product top has no preload, fault-injection, direct-array or fast-memory port. |

## Address map

32-bit byte addresses. Subsystem pages own register offsets.

| Inclusive range | Owner | Behavior |
| --- | --- | --- |
| `0x0000_0000`-`0x03ff_ffff` | SDRAM | 64 MiB cached executable/read/write memory; reset vector at the first word. |
| `0x1000_0000`-`0x1000_ffff` | Framebuffer | Uncached 64 KiB back-bank window; first 64,000 bytes are 320x200 indices. |
| `0x1001_0000`-`0x1001_0fff` | Palette | Uncached inactive-bank entries and defined readback; 256 32-bit entries. |
| `0x1002_0000`-`0x1002_ffff` | Framebuffer front view | Uncached read-only view of the displayed bank in the same layout; a write is an access error. |
| `0x2000_0000`-`0x2000_0fff` | System | Identification, completion/failure marker, monotonic tick, reset/halt status. |
| `0x2000_1000`-`0x2000_1fff` | Video control | Palette commit, framebuffer swap, active banks, frame sequence, and video status. |
| `0x2000_2000`-`0x2000_2fff` | Input | Unified FIFO data/status/control/inject for PS/2, UART and JTAG events ([registers](../io/HAS.md#ps2-mmio-registers)). |
| `0x2000_3000`-`0x2000_3fff` | UART application/status | Optional software byte queues and transport diagnostics; not the host debug master. |
| all other addresses | Platform decoder | Access error with no side effect. |

### System and video-control registers

| Window | Offset | Access | Definition |
| --- | ---: | --- | --- |
| System | `0x000` | read | Identity |
| System | `0x004` | read/write, byte strobes | Software completion/failure marker |
| System | `0x008` | read | Wrapping 25 MHz tick |
| System | `0x00c` | read | Halt and maintenance status |
| Video | `0x000` | write lane 0 | Bit 0 requests a palette commit |
| Video | `0x004` | read | Active palette bank, pending commit, frame sequence |
| Video | `0x008` | read/write lane 0 | Write: bit 0 swap, bit 1 palette commit, armed the same clock. Read `{30'b0, swap_pending, front_bank}`. No lane 0 is an access error. |

## Composition

[`n2d_system`](../../../../src/nand2doom/rtl/other/n2d_system.sv) is the
synthesizable single-clock integration top: core, both caches, UART debug,
framebuffer/palette/VGA and the unified Set-2 FIFO behind an external
three-master line-memory boundary (I-cache, D-cache, halted UART SDRAM
adapter). `FRAMEBUFFER_FULL_WIDTH` selects the
[bank geometry](../video/HAS.md#framebuffer-and-palette): full width by default
and on the DE2-115, half width on the DE10-Lite.

- Instruction traffic always enters the I-cache. Data addresses select
  exactly one of SDRAM via the D-cache, the back-bank window, the front view,
  palette, system/video control or input; a front-view write decodes as
  unmapped.
- Both framebuffer windows share one always-ready port with a one-clock
  response landing in the core's memory-completion slot, so framebuffer
  accesses complete without a hold (UNCACHED_WAIT zero), stores are
  effectively posted, and program order holds against swap requests.
- One registered owner routes the single outstanding data response; a
  request accepted on the response-sampling edge takes ownership on that
  edge, so the core can issue back to back across devices.
- Framebuffer and palette debug transactions pass through a second atomic
  staging adapter and a line-to-word bridge
  (`n2d_debug_device_line_bridge`) into their published ports, so an aborted
  multiword device command has no side effect.
- PS/2, UART `CMD_INPUT` and the JTAG byte stream meet only at the FIFO;
  input never enters a debug-memory adapter or maintenance control.
- `framebuffer_front_bank_o` and `framebuffer_swap_pending_o` let monitors
  attribute writes to the back bank and take frames at swaps; debug
  framebuffer requests always use the back bank.
- Assertions: one-hot decode, framebuffer bounds, debug exclusion after
  maintenance failure, reset-only use of simulation preload.

Scanout uses embedded RAM, so SDRAM bandwidth is shared only by instruction
fills, data fills/writebacks and halted-host traffic. Software draws directly
into the back bank with uncached stores that never miss in or evict from the
D-cache. The [maintained Halt bound](../memory/HAS.md#maintained-halt-bound)
gives 65,536 clocks; short debug watchdogs stay 4,096.

### Simulation wrappers

| Wrapper | Memory | Loading |
| --- | --- | --- |
| `n2d_c_runtime_system` | Fast model | Serial UART Load of the manifest |
| `n2d_integrated_system` | Fast model | Simulation-only 256-byte byte-enabled preload of the exact manifest while product reset is asserted; excluded under `SYNTHESIS`; assertion rejects use after release |
| `n2d_sdram_system` | Product `n2d_memory_controller` and `n2d_sdram_device_model` | Preload; system held in reset until SDRAM initialization |

Both fast wrappers run the same generated RV32IM/ILP32 image.
`n2d_system_product` compiles only the synthesizable closure and structurally
excludes every wrapper.

## ASIC top

[`n2d_asic_top`](../../../../src/nand2doom/rtl/other/n2d_asic_top.sv) is the
frozen full-SoC top every ASIC floorplan entry synthesizes. It equals
`n2d_de2_115`: the same `n2d_system` parameters, `n2d_memory_controller`,
`n2a_reset_sync`, reset order and inverted `DRAM_CLK`/`VGA_CLK`. Only what a
chip forces differs:

| Board part | ASIC top |
| --- | --- |
| PLL from `CLOCK_50`, `KEY[0]` and lock | `clk_25_i` pad (25 MHz), `reset_n_i` |
| `LEDR`, `LEDG`, `HEX*`, `VGA_BLANK_N`, `VGA_SYNC_N`, `DRAM_DQM[3:2]` constants | Dropped |
| 8-bit `{c, c}` DAC channels | `vga_{r,g,b}_o[3:0]`, `vga_hs_o`, `vga_vs_o`, `vga_clk_o` |
| `inout DRAM_DQ[15:0]` | `dram_dq_o`, `dram_dq_oe_o`, `dram_dq_i` for a bidirectional pad cell |
| Virtual JTAG hub inside `n2d_system` | `jtag_{tck,tdi,capture,shift,update,update_ir}_i`, `jtag_ir_i[1:0]`, `jtag_tdo_o` through `JTAG_SCAN_PORTS = 1` ([I/O](../io/HAS.md#jtag-keyboard-composition)), so synthesis keeps the endpoint |

Other ports keep the board names in lower case (`uart_*`, `ps2_*`,
`dram_*_o`, `dram_addr_o`, `dram_ba_o`, `dram_dqm_o[1:0]`).

ASIC inputs live in `src/nand2doom/asic/openroad/`
([flow](../../../tools/asic/SPEC.md#design-inputs)):

- [`n2d_asic_top.mk`](../../../../src/nand2doom/asic/openroad/n2d_asic_top.mk)
  holds the ordered 44-file closure and one backend per memory contract:
  `n2a_sync_ram_asic`, the portable SDP and TDP RAMs, and the portable TAP
  (still instantiated, its outputs unused). Every array stays behavioral;
  macro mapping and its proofs are entry work.
- [`ihp-sg13g2/n2d_asic_top/constraint.sdc`](../../../../src/nand2doom/asic/openroad/ihp-sg13g2/n2d_asic_top/constraint.sdc)
  is the shared reference constraint, in ns. It is a 1:1 translation of
  `n2d_de2_115.sdc`: `core_clock` (the clk_25 domain, 40 ns), the
  `sdram_clock` and `vga_dac_clock` inverted generated clocks, and TCK at
  100 ns. It carries the product JTAG exceptions (80/100 ns mailbox
  max-delays and first-stage synchronizer false paths), selected as
  bit ranges of the endpoint's records because struct names do not survive
  synthesis. Every IO budget is FPGA-derived and is to be re-derived for IHP
  pads. The only unconstrained endpoints are the two forwarded clock outputs
  and the three UART/PS/2 first synchronizer stages, which are false-pathed
  inputs as on the board.

Synthesis with the ORFS slang flags (`--compat=vcs --keep-hierarchy
--ignore-assertions`, `SYNTHESIS`) and the cell naming ORFS uses gives
0 errors and 0 warnings. The generic IHP map at typ 1.20 V is not timing
driven and keeps the arrays as `$mem_v2`:

| Measure | Result |
| --- | --- |
| Standard cells, area | 79,464 cells, 1.244 mm² |
| Flops | 11,870, of which 432 are the JTAG keyboard endpoint (188 in the TCK domain). The idle portable TAP instead leaves 11,447, of which 11 are endpoint flops and none are TCK-domain. |
| Left as `$mem_v2` | 29 RAM arrays (2.63 Mbit, including the 8x10 keyboard FIFO) and 5 small constant tables |

## RTL style

All product files keep the `n2d_` prefix under `src/nand2doom/rtl/{core,ls,other}/`
([project layout](../README.md#product-source-layout-and-compatibility)).
Product RTL writes no clocked process of its own: each register group is a
packed struct (or a few scalars) computed in a blocking `always_comb` from
`_q` values and registered through one canonical
[common register macro](../../common/clock_reset/HAS.md); asynchronous-reset
blocks use the asynchronous forms. Flop arrays use the common array and
indexed-write macros; RAMs use `n2a_sync_ram`/`n2a_sdp_ram`/`n2a_tdp_ram`.
Nets are `logic` with separate `assign`s; `DRAM_DQ` is the only `tri`.
Assertions use the common clocked, property, initial and parameter forms; no
product file has an `` `ifdef SYNTHESIS ``. Vendor-versus-portable selection
is only by source lists naming one backend per pair. Pure helpers live in
`n2d_pkg`; every state record and enum is a package type
([RTL BKM](../../../bkm/bkm_rtl.md#types-and-shared-constants-live-in-packages)):
core-stage records in `n2d_core_pkg`, others in the type-only
`n2d_core_types_pkg`, `n2d_ls_types_pkg` and `n2d_types_pkg`. A
parameter-sized field is its own zero-reset register beside the record. Each
source list names a package before its first user.

## Milestones

In order: (1) build/DV, reset and RAM foundations; (2) register file,
decode/ALU, load/store, retirement; (3) RV32I program, RV32M, compiled C;
(4) caches, controller, fast memory, pin-level SDRAM; (5) UART host debug;
(6) PS/2 and framebuffer/VGA; (7) owned C renderer stress test; (8) licensed
Doom and game-data policy; (9) Doom boot, frame and input evidence;
(10) Quartus and authorized physical bring-up.

Cache geometry or M-unit latency changes need preserved behavior and a
measured need. Reference designs are interface and test evidence only; code
is adapted only with the provenance record AGENTS.md requires. Proprietary
game assets and commercial build output are excluded.
