# Common memory verification

## Strategy

Cocotb tests drive public ports at 25 MHz against Python dictionary oracles of
the [memory HAS](HAS.md) cycle model (sample the pre-edge word, then apply
writes). Widths come from the ports, so one testcase runs on every geometry and
on Intel wrappers through the DV `altsyncram` stub. Startup values are never
treated as known. Fixed seeds and bounds; output under `workdir/`.

`*_intel_stub` targets prove only lint, port wiring and a stub-accepted
parameter set; the stub is read-first by construction, so passing is not
equivalence with the vendor primitive. Any Intel wrapper pin or parameter
change reruns its stub targets and the source test before a fresh fit.

## Single-port contract

`common_sync_ram`, testcase `sync_ram_contract`, seed 20, 16 cycles, 20 us.

| Requirement | Check |
| --- | --- |
| Minimum / maximum address | Write and read address 0 with `0xa5a55a5a` and `DEPTH-1` with `0x5a5aa5a5` |
| Independent storage | Write elsewhere, return to 0, compare |
| Overwrite and read-first | Replace address 0: old word on the collision edge, new word next read |
| Data patterns | Complementary, mixed and overwrite patterns within `DATA_WIDTH` |

| Target | Backend and geometry |
| --- | --- |
| `common_sync_ram` | portable, 256 x 32 |
| `common_sync_ram_512x141`, `common_sync_ram_16384x8` | portable, Doom I-cache way and framebuffer CPU bank |
| `common_sync_ram_intel_stub` | `n2a_sync_ram_intel.sv` through the stub |
| `common_sync_ram_asic` | `n2a_sync_ram_asic.sv`, 256 x 32 |

## Write-through single-port contract

`test_sync_ram_wt.py`, testcase `sync_ram_wt_contract`, seed 22, 24 cycles,
40 us; widths from the ports.

| Requirement | Check |
| --- | --- |
| Write-through | Writes to 0, `DEPTH-1`, 1 and `DEPTH/2` each return the new word on their own edge |
| Registered reads | Six reads alternating between those words (between banks on IHP) |
| Overwrite | All-bits-different write returns the new word; the next read keeps it |
| Disabled write, bank switch | Storage unchanged; a write then reads of another bank and back |

| Target | Backend and geometry |
| --- | --- |
| `common_sync_ram_wt` | portable, 256 x 32 |
| `common_sync_ram_wt_8192x16` | portable, Hack screen CPU copy |
| `common_sync_ram_wt_ihp` | `n2a_sync_ram_wt_ihp.sv`, 8192 x 16 (two 1P banks), DV macro model |
| `common_sync_ram_wt_8192x8` | portable, nand2mario VRAM/WRAM byte geometry |
| `common_sync_ram_wt_ihp_8192x8` | `n2a_sync_ram_wt_ihp.sv`, 8192 x 8 (two bytes per 1P row, byte-lane mask), DV macro model; addresses 0 and 1 share a row, so the lane mask is checked (an all-ones mask fails it) |

## Simple-dual-port contract

`common_sdp_ram` (`test_sdp_ram.py`), seed 21, 24 cycles, 40 us.

| Requirement | Check |
| --- | --- |
| Reads | Write 0, `DEPTH-1`, 1 while reading elsewhere, then read each; four consecutive reads of different words |
| Distinct-address write | Neither disturbs the read nor is lost |
| Read-first collision | All-bits-different write returns the complete old word, then the new |
| Disabled write | Storage unchanged |
| No hold / stable address | Output changes every edge on alternating addresses; a constant address holds across other writes |
| Enabled variant (`enabled_sdp_contract`: `common_sdp_ram_enabled` 256 x 128 portable, `common_sdp_ram_enabled_intel_stub`, `common_sdp_ram_enabled_ihp` 2048 x 16 over two IHP 2P banks and the DV macro model) | Patterns masked to the port width; addresses toggled and last-read address written while disabled; enabled `OLD_DATA` and later visibility; `DEPTH-1` sits in the second IHP bank |

Targets: `common_sdp_ram` (256 x 32), `common_sdp_ram_16384x8`,
`common_sdp_ram_512x141`, `common_sdp_ram_intel_stub`, `common_sdp_ram_ihp`
(`n2a_sdp_ram_ihp.sv`, 8192 x 16, eight 2P banks and the DV macro model, so
the read-first collision proves the falling-edge read port). Inputs change
1 ns after a rising edge, as from registers, because the IHP read port samples
on the falling edge.

## IHP rising-edge options

`common_ihp_edge_<depth>x<width>` uses `test_ihp_edge_ram.py`, seed 593,
to compare enabled SDP, always SDP, sync and held outputs to the same pre-edge
Python dictionary. Narrow, partial-16-bit, deep-banked and packed cache
geometries are parameterized in `cfg/targets.json`. Inputs deliberately change
after the falling edge and settle before the rising edge. Checks cover output
stability between edges, bank changes, current and pending-write collisions,
uninterrupted writes, enable hold/re-enable, write draining and unknown startup
without a reset assumption. The model fatals on every physical same-address
simultaneous access, so NBA ordering cannot hide a missing read suppression.

`common_ihp_edge_tdp_<depth>x<width>` uses `test_ihp_edge_tdp.py`, seed 593:
alternating writers to one word while both ports read it, simultaneous distinct
writes, bank crossings and seeded traffic. Only the contract's forbidden
same-address dual writes are excluded. The full 16,384x8 host-window lane is
covered; neither depth nor owner-table capacity is reduced.

`common_ihp_edge_dc_<depth>x8_{aligned,half,fast,offset}` reuses the existing
independent-clock oracle and its overlap mask at 1,024 and 2,048 rows. The
separate DC model permits overlap but never corrupts storage. Its deterministic
overlap result is not checked and is not a physical guarantee.

A simulation combining same-clock and direct-DC IHP candidates selects only
`n2a_ihp_dc_2p_model.sv`;
the two model files define the same macro module and must never coexist.
Collision rejection is qualified separately by the same-clock unit targets.

The n2l IHP closure instead retains portable DC pixel storage and uses the
strict same-clock macro model. The [Linux closure guard](../../nand2linux/platform/DV.md),
`AsicCoreTests.test_ihp_keeps_all_portable_pixel_memories` in
`tools/tests/test_n2l_asic_core.py`, requires the
portable DC source, excludes direct IHP DC and DV models from synthesis, and
checks all eight 1024x8 pixel replicas in the profile. The existing independent-clock
oracle still owns overlap masking and later-read storage checks. Neither the
guard nor ideal-model simulation qualifies mapped capacity or timing.

Both DV-only models are independently written from the IHP operation tables,
with all unused pins checked. Official reference: IHP-Open-PDK `5e6d592e`,
`RM_IHPSG13_2P_core_behavioral_bm_bist_ideal.v` (Git blob
`5728ced59a18cfce50015affe0250f91c4cb8a2c`). No vendor simulation source enters
these ordinary Verilator targets. A separate reference-only qualification may
stage the official external cell wrapper and its ideal core, unchanged with
licenses and hashes, under `workdir/`. It selects `FUNCTIONAL`, keeps the
upstream DLY checks, and runs the same public-port oracle. Scoped diagnostic
waivers apply only while including vendor files: filename/module mismatch;
unused error-injection parameters and their zero-value truncation; blocking
assignment of unused access timestamps; and the true-2P array's two drivers
(the tested B write enable is tied off). Product RTL remains warning-clean.
The upstream ideal model has no clock-to-Q delay or collision characterization:
this comparison proves functional agreement, not Liberty timing, SDF, silicon
or signoff. Physical views are separately pinned by the consuming flow; DC
overlap characterization remains an explicit qualification gap.

## True-dual-port contract

`common_tdp_ram` (`test_tdp_ram.py`, testcase `tdp_ram_contract`), seed 22,
26 cycles, 40 us. The oracle applies both ports' writes after sampling and
never drives two writes to one address on one edge.

| Requirement | Check |
| --- | --- |
| Reads | A writes 0, `DEPTH-1`, 1 while B reads elsewhere; four edges of both ports reading different words |
| Same-port read-first, A and B | Old word on the writing port, new next edge; other port undisturbed |
| Mixed-port read-first | A writes X while B reads X, then B writes Y while A reads Y: old words, then new |
| Disabled writes | Storage unchanged |
| Two distinct writes | Both land, each port sees its own old word, then the other's |
| No hold, stable address | Outputs change every edge; a constant A address holds while B writes elsewhere |

Targets: `common_tdp_ram`, `common_tdp_ram_16384x8` (Linux host-window plane),
`common_tdp_ram_intel_stub` (`BIDIR_DUAL_PORT`). Consumer integration:
`n2l_hostwin_soc`, `n2l_hostbridge_contract` ([hostbridge DV](../../nand2linux/hostbridge/DV.md)).

## Independent-clock collision-undefined contract

`test_sdp_ram_dc.py`: 25 MHz write clock, one testcase per read relationship:
`aligned` (40 ns), `half` (80 ns), `fast` (34 ns; gcd 2 ns, so the read edge
walks twenty phases), `offset` (40 ns, 13 ns late). Seed 22,
`DV_MAX_CYCLES=64` read edges, 60 us.

Oracle: a per-address history of (write edge time, value). Each read is
sampled raw and evaluated two write periods later. A read within one write
period of a same-address write is **masked** (never converted or compared);
this window is conservative test policy, not a contract or timing bound.
Unmasked reads equal the last write before the edge. Checked reads must be at
least 75% of reads and at least 32, and read-edge times must lie on the
predicted grid.

| Requirement | Check |
| --- | --- |
| Write then read | Four words, each read twice; a concurrent read elsewhere unaffected |
| Burst while reading | Eight writes while one address is read every edge: stable |
| Deliberate overlap | `collide_write` lands inside a read window (within eight write periods): at least one masked read, then the new word, neighbours unaffected |
| No hold, disabled write, readback | Output changes on six alternating reads; storage unchanged; every word reads back |

Targets: `common_sdp_ram_dc_aligned`, `_half`, `_fast`, `_offset` (256 x 32),
`common_sdp_ram_dc_1024x8` (Linux pixel lane, `fast`),
`common_sdp_ram_dc_intel_stub` (`aligned`). No CDC, metastability or ordering claim.

## Held-read composition

`test_sync_ram_held.py`, seed 23, 40 cycles, 40 us. Oracle: memory plus held
register; nothing compared before the first enabled read.

| Requirement | Check |
| --- | --- |
| Enabled reads, re-enable | One edge each; no added latency after re-enable |
| Hold | Five disabled edges with changing address and writes, including to the frozen address |
| Collisions | Enabled: OLD then new; disabled: output kept, next enabled read new |
| Toggling, readback | Enable alternating every edge; every word reads back |

Targets: `common_sync_ram_held`, `common_sync_ram_held_1024x8`,
`common_sync_ram_held_intel_stub`.

## Synchronous ROM contract

`test_rom.py`, seed 24, 48 cycles, 40 us, parses the committed image for the
geometry (`rom_images/rom_16x8.hex`, `rom_images/rom_4096x32.hex`, made by
`tools/build/rom_image.py` `fixture_image` with a nonzero last word) under the
exact image rule as oracle. It first proves the staged runtime input equals the
tracked file and that `runtime_inputs.json` names it.

| Requirement | Check |
| --- | --- |
| Full sweep (16 x 8) | Every address in stride order |
| Sparse sweep (4096 x 32) | Corners, middle, a fixed odd word, sixteen seeded addresses |
| Back-to-back, constant address | Follows one edge later; stable across edges |
| Startup | Output before the first edge not sampled |

Targets: `common_rom_16x8`, `common_rom_4096x32`, `common_rom_intel_stub` (stub
`$readmemh`-loads the same hex). The positive plusarg case is the Linux fixture
`n2l_cached_boot_rom_plusarg` ([cached DV](../../nand2linux/platform/DV.md#cached-boot-rom-contract)),
run natively with `+BOOT_ROM_HEX=<tracked image>`, because the builder has no
per-target plusarg field.

[`test_rom_image.py`](../../../../tools/build/tests/test_rom_image.py) pins
every P1 failure (`DEPTH ± 1`, `@`, line length, `x`/`z`/`_`, comments, blanks,
CRLF, final newline, 1- and 13-bit high bits), version-stamped `.mif` output,
round trips (committed images, a 128 x 256 line image), the staging record, a
fail-closed `.mif` parser and generator-equal fixtures.

## Negative targets

| Target | Expected `%Fatal` |
| --- | --- |
| `common_sync_ram_invalid_data_width` (`DATA_WIDTH=0`) | `DATA_WIDTH must be at least 1` |
| `common_sync_ram_invalid_min_depth` (`DEPTH=1`), `_invalid_depth` (`DEPTH=3`) | `DEPTH must be a power of two and at least 2` |
| `common_sync_ram_invalid_addr_width` (`DEPTH=8`, `ADDR_WIDTH=2`) | `ADDR_WIDTH must equal $clog2(DEPTH)` |
| `common_sdp_ram_invalid_*`, `common_tdp_ram_invalid_*`, `common_sdp_ram_dc_invalid_*` (data width, depth, addr width) | Same messages, own module |
| `common_sync_ram_held_invalid_depth` | Wrapper diagnostic (or the inner RAM's) |
| `common_rom_invalid_depth`, `common_rom_invalid_data_width` | `n2a_rom` diagnostics; images `rom_invalid_depth_3x8.hex`, `rom_invalid_data_width_16x1.hex` match the clamped geometry |
| `common_rom_missing_plusarg` | `INIT_PLUSARG_FORMAT` set, no plusarg |
| `common_altsyncram_stub_reject_*` (seven) | Stub rejects two-clock `OLD_DATA`, dual-clock `rdcontrol_reg_b` on `CLOCK0`, single-clock `DONT_CARE`, ROM without image, initialized RAM, port-A clock enable, `power_up_uninitialized TRUE`; no product RTL |

A negative passes only on: clean compile (no `%Error`/`%Warning`, exact
executable); nonzero exit with exactly one `%Fatal` matching basename, scope
`<fixture>.dut.<generate label>` (no `TOP.`; held adds its inner instance) and
message; at most Verilator's companion `Verilog $stop` error at that line; no
`forbid` fallback, warning or timeout. Identities are `any_of` lists in
[`negative_oracles.json`](../../../../src/common/dv/memory/negative_oracles.json);
an unexecuted target stays unverified until a supervised run.

## IHP macro models

`src/common/dv/memory/RM_IHPSG13_1P_4096x16_c3_bm_bist.sv` and
`RM_IHPSG13_2P_1024x16_c2_bm_bist.sv` are DV-only models written from the
IHP-Open-PDK datasheet operation tables: no operation, read, masked write and
write-through, output one edge later and held otherwise, `$fatal` unless BIST
is off and `*_DLY` is 1. The 2P model also fails on a same-instant
same-address access by both ports (the datasheet's undefined conflict).
Mutations caught: a read-first `n2a_sync_ram_wt` (write-through check) and a
rising-edge 2P read port (`common_sdp_ram_ihp` registered read). Pad models
for the chip live in `src/common/dv/pads/` (pass-through, supply pads empty).

## Backend boundary unit test

`python3 -m unittest src/common/dv/memory/test_memory_backends.py` (no
simulator) requires:

- identical module, ports and contract parameters per backend pair, and the
  ASIC file's read-first macros;
- the exact `altsyncram` parameters, pins and ties, detecting wrong-clock,
  wrong-tie and RDW mutations (TDP: both same-port modes, `wren_b`/`data_b`)
  and the stub's `BIDIR_DUAL_PORT` rules;
- forbidden literals, no `ifdef`, a backend-neutral held composition, shared
  ROM image selectors;
- the IHP backends' ports equal to their portable twins, the datasheet ties,
  the SDP falling-edge read port, and IHP files only in IHP-only ORFS design
  includes or beside their DV model in Verilator (guard mutations rejected);
- the source-list rules of the [backend boundary](HAS.md#backend-selection-boundary),
  a `.mif` staging entry for every Quartus list with `n2a_rom_intel.sv`, and
  committed ROM images tracked despite the `*.hex` ignore rule;
- an oracle per native target whose RTL is a listed source declaring that label
  and message, `forbid` in the fixture, and `DATA_WIDTH` set to the port width
  so lint cannot preempt the assertion.

## Gaps

Simulation and stubs prove cycle behavior and wiring, not a primitive, mode or
resource count; each consuming FPGA issue owns fresh fitter evidence. Colliding
dual-clock values, byte lanes, image production and project address errors are
outside these contracts.
