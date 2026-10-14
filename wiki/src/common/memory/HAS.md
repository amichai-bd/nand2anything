# Common memory contracts

Shared memory contracts, their backend selection boundary and the SDRAM
sharing boundary. Each read-first contract has a portable and an explicit Intel
MAX 10 M9K backend; IHP ASIC options are described below. The write-through
`n2a_sync_ram_wt` has portable and IHP backends. Address maps, cache policy,
arbitration, images, reset sequencing and board clocks stay product-owned.

<!-- wiki-budget: owns eight memory contracts, the exact altsyncram parameter table, the IHP macro rules and the consumer map in one page -->

## Same-clock cycle model

Applies to `n2a_sync_ram`, `n2a_sdp_ram`, `n2a_sdp_ram_enabled` and each port of
`n2a_tdp_ram`. Every rising edge of the single clock (25 MHz default) captures
into the registered output the word at the read address immediately before the
edge; an enabled write then updates the full word. Same-edge same-address read
and write is **read-first**: the output gets the complete old word, a later
read the new one.

- **Latency:** exactly one edge in every backend; no combinational read.
- **Hold:** none without a read enable; the output re-samples every edge.
- **Masks:** none; byte lanes are composed from independent instances.
- **Reset and initialization:** none (a reset sweep would defeat inference).
  Startup contents and output are unspecified; consumers write before reading
  and ignore the output until a known read completes.
- **Writes:** `write_enable` low leaves storage unchanged; different addresses
  are independent.
- **Geometry:** `DATA_WIDTH >= 1`, power-of-two `DEPTH >= 2`,
  `ADDR_WIDTH == $clog2(DEPTH)`, so every encoded address is a real word and no
  illegal-address policy exists. Widths need not be byte multiples (16,384x8,
  512x128, 512x13 and packed 512x141 are tested). Invalid parameters fail at
  time zero with an `N2A_ASSERT_PARAM` diagnostic naming the module; defensive
  internal dimensions keep invalid sets elaborating until then.
- **Clock:** one clock; an independent read clock is the separate
  [`n2a_sdp_ram_dc`](#independent-clock-read-replica-collision-undefined),
  never a parameter.

| Contract | Ports | Read address | Intel shape |
| --- | --- | --- | --- |
| `n2a_sync_ram` | `clk_i`, `write_enable_i`, `address_i`, `write_data_i`, `read_data_o` | shared with write | `SINGLE_PORT`, port-A `OLD_DATA` |
| `n2a_sdp_ram` | `clk_i`, `write_enable_i`, `write_address_i`, `write_data_i`, `read_address_i`, `read_data_o` | independent | `DUAL_PORT`, mixed `OLD_DATA`, port B on `CLOCK0` |
| `n2a_sdp_ram_enabled` | `n2a_sdp_ram` plus `read_enable_i` | independent | `DUAL_PORT` with `rden_b` |
| `n2a_tdp_ram` | `clk_i`; per port `x_write_enable_i`, `x_address_i`, `x_write_data_i`, `x_read_data_o` (`x` = `a`, `b`) | one per port | `BIDIR_DUAL_PORT`, `OLD_DATA` on A, B and mixed, port B on `CLOCK0` |

`n2a_sync_ram` defaults `DATA_WIDTH=32`, `DEPTH=256`. Portable bodies are the
`N2A_MEM_READ` and `N2A_MEM_WRITE` macro processes, read-first by nonblocking
order, with no vendor primitive or bypass.

### Enabled simple-dual-port same-clock RAM

`n2a_sdp_ram_enabled`: one enabled edge returns the pre-edge word at
`read_address_i`; disabled, no read happens and `read_data_o` keeps the previous
result even if its address is written. Writes are never suppressed by a
disabled read; an enabled same-address collision returns `OLD_DATA`. Both
modules live in each SDP backend file; `n2a_sdp_ram` is the always-enabled
wrapper. Portable: `N2A_MEM_READ_EN`. Intel: `read_enable_i` drives `rden_b`;
MAX 10 [retains output while disabled](https://docs.altera.com/r/docs/683431/current/max-10-embedded-memory-user-guide/read-enable),
[keeps enables independent](https://docs.altera.com/r/docs/683431/current/max-10-embedded-memory-user-guide/intel-max-10-embedded-memory-general-features)
and defines collisions only [single-clock](https://docs.altera.com/r/docs/683431/current/max-10-embedded-memory-user-guide/output-read-data-in-simultaneous-read-and-write).
Linux caches use it (see the [Linux cache geometry](../../nand2linux/platform/MAS.md#cache-geometry));
one 128-bit port may span several M9Ks.

### True dual-port same-clock RAM

`n2a_tdp_ram`: each port reads before the edge, then both ports' writes land.
Same- and mixed-port collisions return the old word to the reader, the new
word next edge. **Two writes to one address in one edge are forbidden**: no
winner is defined; consumers exclude it by protocol.

### Write-through single-port RAM

`n2a_sync_ram_wt` has the ports, parameters, geometry rules, one-edge latency,
every-edge read and no-reset rules of `n2a_sync_ram`, with diagnostics named
`n2a_sync_ram_wt`. Its only difference is the collision: **a write edge
returns the new word** (write-through), the word it stores.

| Edge N inputs | Output after edge N | Storage after edge N |
| --- | --- | --- |
| `write_enable_i = 0`, address A | Word at A before edge N | Unchanged |
| `write_enable_i = 1`, address A, data D | D | A holds D |

It exists because the IHP SG13G2 single-port macro's only same-edge
read-and-write mode is Write-Through, so a direct
1P mapping cannot realize the read-first `n2a_sync_ram` at one edge. The
separate rising-edge backend below uses a 2P macro and a pending-write bypass
to preserve that contract; it does not change this write-through contract. Portable: the read-first
array plus a registered copy of the written word and of `write_enable_i`
selecting it. No Intel backend exists until a Quartus consumer needs one.

A consumer may use either contract for the same array only if it never
consumes the word returned for a write edge, and it asserts that. The Hack
data port is the first such consumer ([chip HAS](../../nand2tetris/chip/HAS.md)).

## Independent-clock read replica (collision-undefined)

`n2a_sdp_ram_dc` has independent write and read clocks, for replicated storage
one domain writes and another scans (Linux pixel replicas).

| Port or parameter | Contract |
| --- | --- |
| `DATA_WIDTH`, `DEPTH`, `ADDR_WIDTH` | As `n2a_sdp_ram`; `n2a_sdp_ram_dc` diagnostics. |
| `write_clk_i`, `write_enable_i`, `write_address_i`, `write_data_i` | Full word stored on each enabled `write_clk_i` edge. |
| `read_clk_i`, `read_address_i`, `read_data_o` | Word at the address as stored at that `read_clk_i` edge; one-edge latency, no enable, no hold. |

A read overlapping a same-word write returns an unspecified value (any bits)
for that read only; storage stays intact and later reads return the written
word. No ordering, handshake or CDC; what overlaps in hardware is the board
fit's timing. No reset, enable, mask or initialization. Simulator values for an
overlap are artifacts; the [DV](DV.md) masking window is test policy.

## Enabled read hold composition

`n2a_sync_ram_held` is `n2a_sync_ram` plus `read_enable_i`, same parameters,
`n2a_sync_ram_held` diagnostics, one file for every backend.

| Edge N inputs | Output after edge N |
| --- | --- |
| `read_enable_i = 1`, address A | Word at A before edge N (a same-edge write to A lands after, so OLD) |
| `read_enable_i = 0` | Unchanged, even across address changes and writes to the held word |
| `write_enable_i = 1` | The write lands regardless of `read_enable_i` |

Output is unspecified until the first enabled read. The inner `n2a_sync_ram`
reads every edge and a delayed qualifier selects it or a captured copy
(`DATA_WIDTH + 1` flops), the Linux display-RAM qualifier promoted verbatim; a
vendor `clocken0` or `rden_a` realization is not this contract.

## Synchronous ROM with initial contents

| Port or parameter | Contract |
| --- | --- |
| `DATA_WIDTH`, `DEPTH`, `ADDR_WIDTH` | As the RAMs; `n2a_rom` diagnostics. |
| `INIT_FILE` | Portable: Verilog-hex word image for `$readmemh`. Intel: the staged `.mif` with identical words. Defaults differ per backend. |
| `INIT_PLUSARG_FORMAT` | Default `""` (fixed `INIT_FILE`). Non-empty (e.g. `"ROM_HEX=%s"`): simulation loads the plusarg image and a missing plusarg is fatal at time zero. Intel rejects non-empty at elaboration. |
| `clk_i`, `address_i`, `read_data_o` | Word one edge later, every edge. No enable, hold, write or reset. |

Image rules, enforced by [`tools/build/rom_image.py`](../../../../tools/build/rom_image.py):

| Rule | Requirement |
| --- | --- |
| P1 completeness | Intel staging precondition: exactly `DEPTH` lines of exactly `ceil(DATA_WIDTH / 4)` hex digits below `2**DATA_WIDTH`; no `@`, `x`, `z`, `_`, comments, blanks or CR; final newline. Fails closed naming the line, never pads or truncates; producers pad. |
| P2 representation | Hex word `i` is `.mif` address `i` (`WIDTH=DATA_WIDTH`, `DEPTH=DEPTH`, hex); `$readmemh` byte order kept. |
| P3 proof | Record of hex and `.mif` sha256, converter version and source sha256, line count, verdict; the `.mif` is parsed back word for word. |
| P4 portable unchanged | `$readmemh` semantics; P1 surfaces short images, never zero fill. |
| P6 plusargs | Same producer expectation; unchecked by portable, unseen by Intel. |

Only the Intel ROM has a non-`UNUSED` `init_file`; Quartus lists with
`n2a_rom_intel.sv` stage a `.mif` per image, never a `.hex`. Simulation targets
name a fixed image by bare file name as a
[builder runtime input](../../../tools/build/SPEC.md#verilator-registry-schema).

## Backend selection boundary

Each contract's files define the **same module name**; product RTL instantiates
the module and holds no vendor primitive, `ramstyle` or memory `SYNTHESIS`
conditional, and no backend file contains an `` `ifdef ``. The source list
selects. Mixing per contract is allowed.

| Contract | Portable (Verilator, inference) | Intel (Quartus lists only) | ASIC (ASIC lists only) |
| --- | --- | --- | --- |
| `n2a_sync_ram` | `src/common/rtl/n2a_sync_ram.sv` | `n2a_sync_ram_intel.sv` | behavioral `n2a_sync_ram_asic.sv`; IHP `n2a_sync_ram_ihp_edge.sv` + SDP |
| `n2a_sync_ram_wt` | `n2a_sync_ram_wt.sv` | — | `n2a_sync_ram_wt_ihp.sv` (IHP 1P macros) |
| `n2a_sdp_ram`, `n2a_sdp_ram_enabled` | `n2a_sdp_ram_portable.sv` | `n2a_sdp_ram_intel.sv` | `n2a_sdp_ram_ihp_edge.sv` (rising edge); `n2a_sdp_ram_ihp.sv` (half-cycle inputs) |
| `n2a_sdp_ram_dc` | `n2a_sdp_ram_dc_portable.sv` | `n2a_sdp_ram_dc_intel.sv` | `n2a_sdp_ram_dc_ihp_edge.sv` (qualification caveat below) |
| `n2a_rom` | `n2a_rom_portable.sv` | `n2a_rom_intel.sv` | — |
| `n2a_tdp_ram` | `n2a_tdp_ram_portable.sv` | `n2a_tdp_ram_intel.sv` | `n2a_tdp_ram_ihp_edge.sv` + SDP |
| `n2a_sync_ram_held` | `n2a_sync_ram_held.sv` in every list; inner RAM per its row | same | same |

The original `n2a_sync_ram_asic.sv` is a behavioral array for Yosys/OpenROAD,
not an SRAM macro. Rules enforced by
[`test_memory_backends.py`](../../../../src/common/dv/memory/test_memory_backends.py):

- No source list (targets, `src/*/cfg/*quartus*.json`,
  `src/nand2linux/fpga/n2l_de2_115.qsf`, ORFS design includes
  `src/*/asic/openroad/*.mk`) holds two backends of one contract; Quartus
  never lists an ASIC or IHP file.
- An IHP backend is listed only by a design include whose configs are all
  `ihp-sg13g2`, or by an explicitly scoped Verilator target with its qualified
  DV macro model. The half-cycle/write-through targets use
  `src/common/dv/memory/RM_IHPSG13_*.sv`; rising-edge targets use
  `n2a_ihp_edge_2p_model.sv`. DV macro and pad models never enter ORFS lists.
- Intel/Quartus vendor simulation models never enter Verilator. Ordinary
  product targets remain independent of every vendor simulation model. A
  separately scoped IHP reference qualification may use externally supplied,
  provenance-pinned official models without vendoring them; the
  [DV plan](DV.md#ihp-rising-edge-options) states its limitations. The DV-only
  [`n2a_altsyncram_port_stub.sv`](../../../../src/common/dv/memory/n2a_altsyncram_port_stub.sv),
  listed only by `*_intel_stub` and `common_altsyncram_stub_reject_*` targets,
  rejects every parameter set outside the five shapes below and models only
  contract semantics.
- Intel files request exactly the parameters, pins and ties below.
- Intel, ASIC and stub files waive only their own `DECLFILENAME` and
  `PINMISSING` around `altsyncram` for pins absent in the mode: `SINGLE_PORT` `address_b`, `data_b`, `q_b`,
  `eccstatus`; `DUAL_PORT` `data_b`, `q_a`, `eccstatus`; `ROM` `wren_a`,
  `data_a`, `address_b`, `data_b`, `q_b`, `eccstatus`; `BIDIR_DUAL_PORT`
  `eccstatus`. Tying them would only cause Warning 287013; none is expected.

Simulation never proves vendor mapping: every consuming board build owes fresh
fitter evidence (mode, clocking, RDW mode, depth, width, M9K count).

## IHP rising-edge backend options

The separate source-list options `n2a_sdp_ram_ihp_edge.sv` (enabled/always
SDP), `n2a_sync_ram_ihp_edge.sv` (also requiring that SDP file),
`n2a_tdp_ram_ihp_edge.sv` (also requiring that SDP file), and
`n2a_sdp_ram_dc_ihp_edge.sv` tile the externally installed
`RM_IHPSG13_2P_1024x16_c2_bm_bist`. Select exactly one backend per public
module. They preserve all valid contract geometries, padding unused physical
rows/bits: `ceil(DATA_WIDTH/16) * max(1, DEPTH/1024)` macros per SDP, sync or
DC instance. These backends require external physical views; their strict behavioral DV
model is authored in this repository, not copied from the PDK.

Same-clock SDP buffers each write for one edge. At edge N, port A commits
edge N-1's write; port B samples edge N's read address. If that address matches
the pending write, the physical read is disabled and a registered copy of the
pending data supplies the result. Thus the current write cannot affect the
current read, and no physical same-address collision occurs. Read enable holds
both macro outputs and registered bank/bypass selection; writes still commit.
Sync ties the logical addresses; the existing held wrapper remains unchanged.
All controls sample rising edges only, with no half-cycle address assumption,
clock multiplication, reset or startup initialization. Accepted writes survive
consumer reset; the pending write must never be flushed by reset.

TDP uses four such SDP arrays: one bank per logical writer, replicated for
each reader. A depth-by-one last-writer table in ordinary logic has two
read-first reads and two writes. Its registered pre-edge ownership selects
each read result. Storage cost is four times the SDP macro count plus DEPTH
owner bits; same-address dual writes are asserted forbidden. This is a
capacity-preserving equivalent, not a native two-port-macro claim.

The direct-DC candidate connects A to the write clock and B to the read clock,
registering the bank selection on the read edge. There is no pending-write delay. Its model
preserves stored data during overlap, matching the official ideal IHP model;
overlap read values remain unspecified. The datasheet's lack of conflict
handling does not characterize silicon overlap behavior: physical storage-
integrity qualification remains a prerequisite tracked in
[#593](https://github.com/amichai-bd/nand2anything/issues/593).

The n2l IHP source closure therefore excludes that candidate and retains
`n2a_sdp_ram_dc_portable.sv` for all eight 1024x8 VGA pixel replicas. This
consumer-specific fallback requires 65,536 standard-cell storage bits, plus
read registers and selection logic; capacity, independent clocks and latency
stay unchanged. Same-clock memories still select the IHP edge backends. Read
overlap can affect only the read path, never storage written solely by its
write clock. Source selection is not mapped-capacity or timing evidence;
synthesis and STA must qualify the complete fallback separately.

Macro ties: DLY=1, BIST disabled, A read disabled, B write disabled, full A
bit-mask. Same-clock reads suppress collisions; DC does not. All required
LEF/Liberty/GDS/CDL views and their provenance must be pinned in the consuming
ASIC flow. Behavioral DV proves the wrapper/model contract only, not silicon,
STA, or physical signoff; the [DV plan](DV.md#ihp-rising-edge-options) owns it.

## IHP SG13G2 SRAM backends

The IHP-Open-PDK macros have one-cycle registered reads (one edge, like the
contracts), a bit mask, a BIST port and `*_DLY` that must be tied 1. Their
same-edge operations are Read, Write and Write-Through; there is no
read-before-write.

| Backend | Macro and banking | Ties | Collision realization |
| --- | --- | --- | --- |
| `n2a_sync_ram_wt_ihp.sv` | `RM_IHPSG13_1P_4096x16_c3_bm_bist`; `DATA_WIDTH` 16 with power-of-two `DEPTH` >= 4096, or `DATA_WIDTH` 8 with power-of-two `DEPTH` >= 8192 (two bytes per row: address bit 0 is the byte lane, a registered lane selects it); high address bits select a bank, a registered bank index selects its output | `A_MEN` = bank select, `A_REN=1`, `A_WEN` = write, `A_BM` all ones (16-bit) or the addressed byte lane (8-bit, byte written on both lanes), `A_DLY=1`, BIST 0 | Native Write-Through; the written lane returns the new byte |
| `n2a_sdp_ram_ihp.sv` | `RM_IHPSG13_2P_1024x16_c2_bm_bist`; `DATA_WIDTH` 16, power-of-two `DEPTH` >= 1024 | Port A: `A_CLK = clk_i`, write only (`A_REN=0`); port B: `B_CLK = !clk_i`, read only; masks all ones (B zero), `*_DLY=1`, BIST 0 | Port B reads on the falling edge, between the previous write and the next; the output register captures it on the rising edge |

The 2P datasheet promises "no conflict handling" between ports; the SDP
backend never needs it because the ports act half a period apart, which
preserves read-first behavior for consumers satisfying its half-cycle input
contract. It is not interchangeable with the rising-edge backend for arbitrary
inputs that are legal only at the rising edge. Its read address must settle
before the falling edge, and the macro clock-to-output (7.3 ns slow corner) plus the bank mux must fit within half a
period; STA checks both. Other geometries fail at elaboration. The views of
both macros come sha256-pinned from one IHP-Open-PDK commit through
[`asic.py install`](../../../tools/asic/SPEC.md#toolchain-pins): ORFS 26Q2
lacks the 2P macro, and its 1P liberty states `max_capacitance` in farads,
which the resizer reads as 0 pF. DV models of both macros are
[DV-only](DV.md#ihp-macro-models).

## Intel altsyncram parameters

Each Intel backend instantiates one `altsyncram` named `u_ram`. All values
are fixed obligations except the two `INTEL_*` module parameters, which default
to DE10-Lite facts so another Intel board can select its family. Unregistered
outputs give one-edge latency; `OLD_DATA` gives read-first; two clocks force
mixed `DONT_CARE`, which is the collision-undefined contract; the TDP port-B
registers must equal `address_reg_b`. Every backend sets
`intended_device_family = INTEL_DEVICE_FAMILY` (default `MAX 10`),
`ram_block_type = INTEL_RAM_BLOCK_TYPE` (default `M9K`), `width_a`,
`widthad_a`, `numwords_a` from the geometry and `power_up_uninitialized = FALSE`.

| Parameter | `sync_ram` | `sdp_ram` | `sdp_ram_dc` | `rom` | `tdp_ram` |
| --- | --- | --- | --- | --- | --- |
| `operation_mode` | `SINGLE_PORT` | `DUAL_PORT` | `DUAL_PORT` | `ROM` | `BIDIR_DUAL_PORT` |
| `width_b`, `widthad_b`, `numwords_b` | unused | = port A | = port A | unused | = port A |
| `width_byteena_a`/`_b` | `1`, B unused | `1`, B unused | `1`, B unused | `1`, B unused | `1`, `1` |
| `outdata_reg_a`/`_b` | `UNREGISTERED` | `UNREGISTERED` | `UNREGISTERED` | `UNREGISTERED` (A) | `UNREGISTERED` (both) |
| `read_during_write_mode_port_a`/`_b` | `OLD_DATA`, B unused | vendor default | vendor default | vendor default | `OLD_DATA`, `OLD_DATA` |
| `read_during_write_mode_mixed_ports` | vendor default | `OLD_DATA` | `DONT_CARE` | vendor default | `OLD_DATA` |
| `address_reg_b`, `rdcontrol_reg_b` | unused | `CLOCK0` | `CLOCK1` | unused | `CLOCK0` |
| `indata_reg_b`, `wrcontrol_wraddress_reg_b`, `byteena_reg_b` | unused | unused | unused | unused | `CLOCK0` |
| `clock_enable_input_*`, `clock_enable_output_*` | `BYPASS` | `BYPASS` | `BYPASS` | `BYPASS` (A) | `BYPASS` |
| `init_file` | `UNUSED` | `UNUSED` | `UNUSED` | `INIT_FILE` (staged `.mif`) | `UNUSED` |
| `init_file_layout` | unused | unused | unused | `PORT_A` (fixed) | unused |

Pins: `clock0` carries `clk_i` or `write_clk_i`; `clock1` carries `read_clk_i`
in `n2a_sdp_ram_dc_intel`, else tied high; `wren_a`, `address_a`, `data_a`
carry the write port (ROM: `address_a` carries `address_i`); `address_b`/`q_b`
carry the read port in `DUAL_PORT`, `q_a` in `SINGLE_PORT` and `ROM`. In
`BIDIR_DUAL_PORT` port A (`wren_a`, `address_a`, `data_a`, `q_a`) and port B
(`wren_b`, `address_b`, `data_b`, `q_b`) map to the `a_*` and `b_*` ports.
Unused existing controls tie inactive: `wren_b=0` where B is read-only,
`rden_*=1`, `byteena_*=1`, `aclr*=0`, `addressstall_*=0`.

Grounding: the Quartus 25.1std rule set (`altsyncram.tdf`) allows `OLD_DATA`
on MAX 10 (a Cyclone III style family), limits mixed modes to
`OLD_DATA|DONT_CARE` and forces `DONT_CARE` with two clocks; the MAX 10 atom
(`fiftyfivenm_atoms.v`) realizes `old_data` as read-before-write, hence
`OLD_DATA` rather than `NEW_DATA_NO_NBE_READ`. Quartus chose these shapes for
inferred nand2doom and [Linux](../../nand2linux/fpga/DE2-115.md#fit-and-timing)
arrays; only a fresh fit proves the explicit backends.

## Consumer mapping

| Consumer array | Geometry | Read address | Write | Contract | Notes |
| --- | --- | --- | --- | --- | --- |
| nand2doom I-cache way data+tag (x2) | 512 x 141 packed `{tag, line}` | `request_set` (= write) | refill | `n2a_sync_ram` | 8 M9Ks/way. |
| nand2doom D-cache way data (x2) | 512 x 128 | `read_set` | refill or hit | `n2a_sdp_ram` | 8 M9Ks each. |
| nand2doom D-cache way tag (x2) | 512 x 13 | `read_set` | refill | `n2a_sdp_ram` | 1 M9K each. |
| nand2doom framebuffer `cpu_ram` (x4) | 16,384 x 8 | `byte_address[15:2]` (= write) | lane write | `n2a_sync_ram` | 16 M9Ks each. |
| nand2doom framebuffer `scan_ram` (x4) | 16,384 x 8 | `scan_address[15:2]` | same lane write | `n2a_sdp_ram` | 16 M9Ks each. |
| nand2doom palette (`u_palette_low`, `u_palette_high`) | 512 x 8, 512 x 4 as `{bank, index}` | A `{~active_bank, index}`, B `{active_bank, scan_index}` | A only | `n2a_tdp_ram` ([video HAS](../../nand2doom/video/HAS.md)) | Ports address different banks; black until first commit. |
| nand2doom bulk UART staging | 4096 x 8 | shared | phase-selected | `n2a_sync_ram` | [io HAS](../../nand2doom/io/HAS.md#bulk-wire-extension) |
| nand2linux VGA bus lanes (`g_lane[*].u_bus`, 4 each, text and font) | 1024 x 8 | shared, `rd_en` | `wr_en && lane_wr_en[lane]`, no reset gating | `n2a_sync_ram_held` | Hold under stall, OLD data on collision; `rst` qualifies assertions only; oracle `n2l_vga_ram_contract` ([display](../../nand2linux/platform/MAS.md#display-and-software-baseline)). |
| nand2linux VGA pixel replicas (`g_lane[*].u_pix`) | 1024 x 8 | `pix_word_idx` on `pix_clk` | lane write on `clk` | `n2a_sdp_ram_dc` | QSF selects Intel. |
| nand2linux cache arrays (`n2l_cache_array u_ram`) | `2**SET_ADRS_WIDTH` x `4*(31-SET_ADRS_WIDTH)` tag (256x92 DE2-115, 64x100 DE10-Lite); `4*2**SET_ADRS_WIDTH` x 128 line | `rd_address` | `!rst && (clearing_Q1H \|\| wr_en)` | `n2a_sdp_ram_enabled` | Consumer clear sweep; oracle `n2l_array_contract`. |
| nand2linux host window (`n2l_hostwin g_lane[*].u_plane`, 4) | 16,384 x 8 | A `host_win_idx`, B `core_win_idx` | A host, B core lane write | `n2a_tdp_ram` ([hostbridge](../../nand2linux/hostbridge/HAS.md#shared-window)) | Disjoint areas; core holds its Q104H word while `ready_Q103H` low. |
| nand2linux boot ROM (`n2l_boot_rom u_rom`) | 256 x 128 | `pick_idx` | none | `n2a_rom` | `BOOT_ROM_HEX_NAME`; `PLUSARG_INIT` selects `+BOOT_ROM_HEX=<file>`; oracles `n2l_boot_rom_contract`, `n2l_boot_rom_plusarg`. |
| nand2tetris ROM, RAM, screen | 32768 x 16, 16384 x 16, 8192 x 16 | | | `n2a_rom`, `n2a_sync_ram`, `n2a_tdp_ram` | [Hack computer](../../nand2tetris/system/HAS.md). |
| nand2tetris ASIC chip RAM, screen CPU copy | 16384 x 16, 8192 x 16 | data address (= write) | CPU or bridge | `n2a_sync_ram_wt` (IHP 4 and 2 banks) | No consumer reads a write edge's word (asserted); [chip](../../nand2tetris/chip/HAS.md). |
| nand2tetris ASIC chip screen scan replica | 8192 x 16 | VGA scan address | every screen write | `n2a_sdp_ram` (IHP 8 banks) | Same writes as the CPU copy; read-first. |
| nand2mario VRAM, WRAM, ASIC lists only (`n2m_dual_port_ram_asic` `g_shared_sram.u_store`) | 8192 x 8 | shared by the two ports | port A, or a posted port-A write | `n2a_sync_ram_wt` (IHP: one bank, two bytes per row) | Never consumes a write edge's word (asserted); [memory ASIC backend](../../nand2mario/memory/HAS.md#asic-backend). |

Coinciding read and write addresses use `n2a_sync_ram` (keeping `Single
Port`); Doom queues and FIFOs are register arrays. Fitter gates match RAM-report
names `<consumer>|<contract>:<instance>|altsyncram:u_ram|...` (held:
`n2a_sync_ram_held:<instance>|n2a_sync_ram:u_ram|...`) and expect:

| Contract | Fitted shape |
| --- | --- |
| `n2a_sync_ram` (also inside held) | `Single Port`, `Single Clock`, `Port A RDW Mode = Old data` |
| `n2a_sdp_ram` | `Simple Dual Port`, `Single Clock`, `Mixed Width RDW Mode = Old data` |
| `n2a_tdp_ram` | `True Dual Port`, `Single Clock`, Port A, Port B and Mixed Width RDW `Old data` |
| `n2a_sdp_ram_dc` | `Simple Dual Port`, `Dual Clock`, `Mixed Width RDW Mode = Don't care` |
| `n2a_rom` | `ROM` |

The Doom mapping expects 166 M9Ks over 15 instances; only a fresh fit
establishes the count.

## Independent-clock classes

| Class | Collision definition | Consumer | Status |
| --- | --- | --- | --- |
| Collision-undefined | Overlap permitted; that read's value unspecified, storage intact | Linux VGA pixel replicas | [`n2a_sdp_ram_dc`](#independent-clock-read-replica-collision-undefined) |
| Collision-excluded | Overlap forbidden by an ownership/CDC protocol and asserted | e.g. [Mario dual-port RAM](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram.sv): port A with same-port `NEW_DATA`, read port B, masks, held reads, valid/reset | Not implemented; more than assertions over `n2a_sdp_ram_dc`; deferred until a product consumer exists |

Promoting the excluded class needs phase-varied traffic tests and an adverse
check of its protocol; neither class may be silently turned into the other.

## SDRAM compatibility boundary

Both systems move 128-bit lines over an x16 device; neither controller is common.

| Property | Linux controller | Doom controller |
| --- | --- | --- |
| Device mode | Sequential BL8, CAS 2 | Sequential BL1, CAS 2 |
| Line transfer | One eight-beat burst | Eight single-beat commands |
| Completion | Read response-valid; writes via idle/busy sequencing | One response with error status per accepted request |
| Phase and capture | Inverted device clock (half a period behind); board capture CL-1, unlike simulation | Own command/CAS capture and board adapter timing |
| Board clock | DE10-Lite 12.5 MHz, DE2-115 25 MHz | 25 MHz |
| Initialization | 5000 power-up cycles (400 us at 12.5 MHz, kept as a count), eight refreshes | Two refreshes |

The Linux [platform MAS](../../nand2linux/platform/MAS.md) and Doom
[memory HAS](../../nand2doom/memory/HAS.md#sdram-controller) own each profile;
neither inherits the other's timing, and no merge or BL1-to-BL8 conversion is
authorized. Promotion needs a compatible consumer, a thin wrapper and
pin-level evidence for capture, masks, beat order, initialization, phase,
refresh and completion against both DV plans.
