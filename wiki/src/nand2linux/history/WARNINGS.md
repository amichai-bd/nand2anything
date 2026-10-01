# Cached Verilator diagnostic contract

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/cached/WARNINGS.md`; describes the recorded pre-consolidation execution or transfer record. Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

The cached profile pins Verilator **5.050**. With the same asserted BOARD=1
source closure, 5.052 fails internally on the existing MC array-field `$past`
assertion; 5.050 retains that assertion and reaches its fatal-warning exit.
Neither historical run is a PASS. No MC/datapath edit is justified by that
compatibility result.

The exact reviewed inventory is
[verilator_warnings.json](../../../../src/nand2linux/cfg/cached/verilator_warnings.json).
It binds each code/path/line/column/object/message/count, source hash and source
reasoning. The contract is limited to the literal40-source SoC BOARD=1
elaboration and its source manifest; it cannot classify another top, tool,
parameterization or changed source. Independent disposition accepts these194
subjects for this exact profile only. The frozen JSON retains its original
candidate-status annotations; this owning applicability statement records the
completed review without changing the matched subjects or rendering hash.
It is not a global unused/width waiver or general authorization for nonfatal runs.

The194 subjects comprise113 UNUSEDPARAM,63 UNUSEDSIGNAL,17 WIDTHEXPAND and one
PINCONNECTEMPTY. Package constants unused by this selected composition remain
part of the reference package; removing them is not needed. Board-disabled
packet-host/flat fields and intentionally projected record fields are assessed
individually in the inventory. Unused diagnostics alone do not prove their
intent: the listed consumers and explicit selected-profile assumptions govern.

Independent bounded review found no functional blocker in the17 width sites
and exact empty data-init output; its pinned evidence is recorded in the
contract. The remaining176 subjects have separate exact-profile disposition;
the width analysis alone does not justify them. The width subjects
operate on unsigned10-bit raster or12-bit byte addresses.
Zero extension to32 bits preserves unsigned values. Visible cell arithmetic
has maximum `(479 >> 4)*80+(639 >> 3)=2399`; font concatenation is at most4095.
Raster comparisons use nonnegative bounds through800/525 within10-bit range.
The font bound assertion4096 is tautological for12-bit address, but retained;
it is not evidence of address-generation correctness. No truncating or signed
behavior is being waived. Changed source or conditions require fresh review.

The empty init_done pin belongs only to data arrays with CLEAR_ON_RESET=0.
Their validity is controlled by the separately connected tag-array init_done
and tag sweep, not data clearing. Exact source wiring and the cache-init hold
must be reviewed; no general disconnected-output waiver is implied.

[cached_warnings.py](../../../../src/nand2linux/tools/cached_warnings.py) never
launches Verilator. It requires returncode0, no error diagnostic, exact subjects
with counts, SHA256 of the complete diagnostic rendering, empty stdout and unchanged source
hashes. Historical exit1 logs fail. A scheduled collector may use
nonfatal warning collection only behind independent review of this exact
contract and a wrapper that fails when this parser fails. Pinned5.050
`--quiet-stats` suppresses only its terminal summary/report so stdout remains
empty; it does not suppress warnings/errors or disable assertions. The broader
`--quiet` option is not this reviewed policy. Donor -Wno-fatal
alone is never acceptance. New/missing/changed/duplicate warnings, changed
context or any actual error fail; a different warning inventory requires a new
review, not automatic learning. Functional assertions and native timing remain
separate gates.

The public-UART loader fixture has a separate
[261-subject candidate contract](LOADER_WARNINGS.md). The194-subject contract
does not extend to it implicitly.
The [conditional native elaboration inventory](QUARTUS_WARNINGS_elaboration.md) is also
separate; matching it proves neither fitted behavior nor whole-flow success.

## Source repairs after the C1 closure (issue #102)

The independent disposition of the archived 267-subject `--Wall` closure at
`8a2541e` (17 WIDTHEXPAND, 1 CMPCONST, 1 PINCONNECTEMPTY, 112 UNUSEDPARAM,
66 UNUSEDSIGNAL, 24 BLKSEQ, 46 TIMESCALEMOD) found no functional defect and
ranked the width sites and the open pin as source repairs. Applied, without
changing clocks, registers, assertions, timing or model scheduling:

- `n2l_cached_vga_sync_gen`: the 10-bit counters are zero-extended once to
  32-bit `pixel_x_w`/`pixel_y_w` and every comparison with a package timing
  constant reads the widened copy; increments and wrap stay 10-bit. The
  constants (800/525 totals, 640/480 visible, porch sums) are all below 1024,
  so the values are those the implicit extension produced.
- `n2l_cached_vga_engine`: the coordinates are zero-extended to 32 bits before
  the shift and the multiply by the column count, then the 12-bit index cast
  applies; the two range assertions zero-extend the 12-bit addresses to the
  32-bit bounds. The bounds are never narrowed (4096 in 12 bits is 0). The
  font bound stays true by representation; if a tool reports that as a
  constant comparison, that exact property is disposed, not weakened.
- Dead locals removed after exact all-reference scans, each with no reader
  in any tracked file: the CLINT's `msip_write`/`mtimecmp_write` flags (the
  register updates are `next_msip`/`next_mtimecmp`, which stay), the bus's
  registered `host_read_ram_q` (a RAM read completes through the adapter's
  DONE pulse, which stays), and the MMU's `VPN_W` constant. The register
  file's per-entry write enable is declared inside the writable-register
  branch (x0 never had one), and the SoC's `CACHE_DISABLE` plusarg variable
  is declared inside the simulation-knob branch that reads it. The public
  `UART_CLKS_PER_BIT` and `RAM_UNWRITTEN_WORD` parameters stay until the
  canonical migration; no public interface is deleted for a diagnostic.
- `n2l_cached_cache_pipe_wrap`: the four data arrays (`CLEAR_ON_RESET = 0`,
  `init_done` equal to the reset's complement) drive a named per-way unused
  sink; the tag array's `init_done` remains the readiness term.

`test_vga_width.py` guards these source facts and the geometry.

One strict lint-only frontend of the halt-regression closure (46 sources,
`--lint-only --timing --assert --Wall --no-public-flat-rw --public-depth 1`,
Verilator 5.052) ran at `bdd9672` and exited 1 with 259 warnings:
27 BLKSEQ, 1 CMPCONST, 45 TIMESCALEMOD, 112 UNUSEDPARAM, 72 UNUSEDSIGNAL and
2 WIDTHEXPAND. Against the archived C1 closure: the 17 VGA width subjects and
the open pin are absent, the loader projection, the UART PHY timescale and the
two memory-controller unused bits are outside this closure, and the closure
adds the model's three command-record statements (blocking, like the model's
other bookkeeping, read only by the harness after the device edge), nine
`n2l_cached_vga` signals whose consumers are not generated under
`SCANOUT_ENABLE = 0` (valid only for that configuration, never for a
scan-out-enabled closure), and two fixture width subjects in the hex-digit
arithmetic, repaired by 8-bit literals in the following head. This closure
has scan-out disabled, so the absence of the 17 VGA subjects is not executed
confirmation of the VGA repairs; a scan-out-enabled check is a separate
obligation. Every diagnostic remains a failure. The
remaining subjects (the PLIC range term, package constants, record
projections, the model's blocking sequencing and the timescale set) have an
exact-subject exception proposal in the issue workdir bound to the current
source hashes; it is not installed, and none of these is a category or path
waiver. The inventory of the new fixtures' own diagnostics is unknown until a
bounded frontend run at a frozen head.

## Halt-regression target-local control

`n2l_cached_halt_regression` lists
[`n2l_cached_halt_lint.v`](../../../../src/nand2linux/dv/platform/n2l_halt_lint.v)
first, as do `n2l_cached_linux_extensions` and `n2l_cached_platform_registers`,
which compile the identical source list with the same top and public depth; no
other target, closure or QSF lists it. Its 448 `lint_off` lines
(224 native rules, each `-rule`, exact `-file` in both path forms, full exact
`-match` message) are byte-identical to the reviewed proposal whose plan the
independent review approved subject by subject at `bbf100c`: the strict
no-control lint of this closure reported 251 diagnostics (27 BLKSEQ, 1 CMPCONST,
45 TIMESCALEMOD, 111 UNUSEDPARAM, 67 UNUSEDSIGNAL), the plan binds each to
its line, source hash and rationale, and the reviewed-control lint at the same
head reported zero diagnostics. Rationale groups: package definitions unused by
this closure and retained pending the package/consumer consolidation (109,
including the eight UART packet constants with no demonstrated consumer);
exact record slices and BOARD=1-inactive signals (50); the four live
status outputs the SoC does not consume, which prove neither SDRAM drain nor
completion; the response status projection, valid for this closure only; the
model's halfword-index geometry and the backdoor's word-aligned contract with
the fixture as its validated caller; the model's procedural sequencing (24) and
its post-device-edge observer record (3); the PLIC range term true at
`N_SRC = 7`; the nine VGA signals whose consumers are not generated under
`SCANOUT_ENABLE = 0`; the units without a timescale in a closure whose fixture
declares one (45); and the two public SoC parameters that feed only the
BOARD=0 packet host and flat RAM.

Limitations. A `lint_off -match` rule has no line restriction and silences
every diagnostic of that rule, file and message, so the file is valid only
against sources hash-identical to the baseline inventory with the identical
top, flags and visibility. Any change to a covered source requires a new
strict no-control inventory and a regenerated, re-reviewed control. The
grammar is Verilator 5.052's: `-lines` cannot be combined with `-match`, and
an earlier draft that did so failed with syntax errors before reaching any
product diagnostic. The disappearance of the 17 VGA width subjects in this
scan-out-disabled closure is not executed proof of the VGA repairs. Nothing
here is a category, file or path waiver; the loader smoke, the board build and
the unit targets inherit none of it. `test_rtl_paths.py` pins the file hash,
its body hash, the exact grammar, the pair of path forms per rule, its first
position in exactly this target, and rejects the mutations listed there.

## Flat-layout source boundary

This diagnostic inventory remains pinned to its original execution. Flat paths,
new symbols and macro adapters require fresh diagnostic review; original hashes
and subjects are not relabeled as current acceptance. The [layout contract](../rtl-layout.md)
owns the current source map and source-only equivalence boundary.
