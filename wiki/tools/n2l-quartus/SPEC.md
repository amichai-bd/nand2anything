# Quartus preparation contract

`python3 src/nand2linux/tools/n2l_quartus.py --plan --boot DIR` validates the
single nand2linux implementation's source closure and production boot
manifest without writing. `--stage --boot DIR --quartus-root QUARTUS --output DIR` copies all inputs
to a fresh workdir directory, resolves the explicit vendor-library token and
appends the exact ROM parameter trailer to the checked-in QSF, writes the QPF and a timing audit script,
and records SHA256 of every staged input. Existing output directories are
rejected, preserving earlier evidence. All destinations must be inside this
worktree's workdir and have no symlink ancestors. There is no execution or
programming action in this tool.

## One profile

The tool stages exactly one board profile: the nand2linux implementation with
MMU, TLB, instruction/data caches and SDRAM controller, whose checked-in
[QSF](../../../src/nand2linux/fpga/n2l_de10_lite.qsf) is the source,
pin, clock and constraint authority and whose
[staging owner](../../../src/nand2linux/cfg/de10_lite.json) binds
only the project and top the QSF declares, the one ROM consumer, and the
producer contract of a fresh current-source boot build (`n2l_boot.py`
inputs must match the declared list exactly, every output is hash-checked,
and the hex must be the producer packing of `boot_loader.bin`). There is no
historical-image reuse path. The manifest and contract identity string of this
profile is still `cached` until the canonical rename (consolidation map step
C5); `--profile cached` therefore remains accepted as the spelling the recorded
native evidence used.

The former `retained` profile (the cacheless board list in
`cfg/de10_lite.json`, `fpga/de10_lite.qsf`/`.sdc`, its JSON pin table, ROM
staging, fit contract `cfg/fit_acceptance.json` and warning contract
`cfg/quartus_warnings.json`) was retired by issue #102 at consolidation step
R0. It was never built here. The retirement is explicit, not a remap:
`--profile retained` (or any other value) exits 1 with a message naming the
retirement; `--verify` refuses a snapshot whose manifest recorded `retained`
and reports the recorded manifest hash as preserved, not verified;
`n2l_fit_accept.py` refuses the selector the same way. `cfg/de10_lite.json`
keeps only the clock, UART, boot-memory and loader facts the retained
simulation targets and their boot producer still read. The retained diagnostic
classifier (`--check-warnings`) went with the profile; `cached_full_warnings.py`
checks exact per-fit inventories: the historical 109-subject native02 contract
and the 109-subject JTAG keyboard plus 2 Mbaud-only DMA fit
(`quartus_full_warnings_jtag.json`), each
valid only for its recorded log (owning page:
[QUARTUS_FULL_WARNINGS](../../src/nand2linux/fpga/QUARTUS_WARNINGS.md)).
The [consolidation map](../../../src/nand2linux/cfg/consolidation_map.json)
records each retired file with its justification.

## Console invocation

The console's SOF chip ([console SPEC](../n2l-console/SPEC.md), "Bring-up
pipeline strip") drives this tool unchanged: **Synthesize** runs
`n2l_quartus.py --stage --boot <boot dir> --quartus-root <configured bin directory>/.. --output workdir/console/quartus/<run>/stage`
and then `quartus_sh --flow compile n2l_de10_lite` in the staged QSF directory,
recording the compile log, the SOF sha256 and the stage manifest hash in that
run's `result.json`; the stale flag of the SOF chip compares the staged
`inputs.json` source hashes with the working tree. The tool contract, profile
and snapshot rules below are unchanged.

## Explicit Virtual JTAG library

Quartus 25.1's generated SLD fabric needs `sld_hub.vhd` in library
`altera_sld`. The source QSF names `@QUARTUS_MEGAFUNCTIONS@` only in the
SLD search-path and VHDL-file assignments. Staging accepts exactly those two
assignments and resolves the token to `vendor/megafunctions` beside the staged
QSF. `--quartus-root` (or `QUARTUS_ROOTDIR`) must name an installation with
`libraries/megafunctions/sld_hub.vhd`; missing or symlinked files fail before
writing a snapshot. Planning still needs no Quartus installation.

The vendor file is copied byte for byte into ignored output, and its source
location, SHA256, staged path, and original QSF SHA256 are recorded in
`inputs.json` under `vendor_libraries.altera_sld`. Its staged hash is also in
the ordinary input inventory, so snapshot and post-compile source verification
cover it. Vendor bytes and machine paths are never committed. This narrow
adaptation does not select another RTL implementation or add a simulator
dependency. The console supplies its configured Quartus root and excludes the
staged vendor copy from working-tree source freshness comparisons.

## Explicit ROM staging

The closure composes the explicit
[`n2a_rom`](../../src/common/memory/SHARED_CONTRACTS.md#synchronous-rom-with-initial-contents)
contract, so the Quartus source list carries `n2a_rom_intel.sv` and never the
portable file. The staging owner's `rom_images` map names every `n2a_rom`
instance by its exact instance chain from the top and gives the top-level
image-name parameter, the producer hex, the `.mif` to stage and the
`DATA_WIDTH x DEPTH` geometry. Validation fails unless: the chain exists
exactly as written (generate labels named, parent-child order, the parameter
forwarded at every level to `.INIT_FILE`), the number of `rom_images` entries
equals the number of `n2a_rom` sites in the staged sources, the geometry
equals what the consumer actually parameterizes, resolved from the site
overrides and only the supported expressions of the real source
(`.DATA_WIDTH(n2l_pkg::CACHE_LINE_W)`, `.DEPTH(DEPTH)` with the
consumer's `SIZE_BYTES / CACHE_LINE_BYTES` localparam, the package's literal
line and ROM sizes, and no `SIZE_BYTES` override anywhere), so a changed
width or depth in any of those places is rejected rather than read from the
owner JSON, the hex is exactly `DEPTH` complete rows, and the QSF does not
already assign that parameter. Staging converts the producer hex to an exact
`.mif` (word for word, never padded) and appends exactly one
`set_parameter -name <PARAMETER> "<image>.mif"` line to the staged QSF; the
top parameter, not an edited `$readmemh` string, selects the board image.
Source references, SDCs and settings files must be regular repository files:
absolute, escaping, missing or symlinked paths are refused before their names
are interpreted.

Plans print the external commands for separately scheduled native
analysis/elaboration, compile and timing audit (the flow compile followed by
`quartus_sta -t audit.tcl`; the analysis/elaboration entry is a proposal, not
evidence).

## Snapshot manifest and verification

The snapshot mirrors repository-relative paths, including the transitive
`` `include `` header closure of the staged sources, and writes `inputs.json`
recording the SHA256 of every file, the ROM records (hex and mif hashes, the
converter source hash, the parameter line) and the profile identity. Its own
SHA256 is printed at stage time and must be pinned in the evidence.
`--verify DIR --expected-manifest-sha256 HASH` recomputes every hash, reports
missing, modified and unrecorded files, checks that the staged QSF holds each
recorded parameter line exactly once and no conflicting assignment, re-derives
each `.mif` from its hex, and refuses a snapshot whose root or ancestors are
symlinks, whose manifest hash differs from the caller's pin, or whose manifest
records a retired profile. The caller's hash is required: a snapshot cannot
vouch for itself.

Run `quartus_map n2l_de10_lite --analysis_and_elaboration` as the first
scheduled front-end gate. It must clear syntax/semantic checks and netlist
extraction before a full compile is scheduled. Warnings are reviewed at that
boundary; an analysis pass supplies no fit, timing, SOF or physical evidence.

Staging writes `audit.tcl`, generated by `n2l_fit_accept.render_audit_tcl`
from the acceptance contract (below) so that the collected reports are exactly
what the acceptance parser consumes: exact endpoint inventories that fail
closed on a count mismatch (38 SDRAM write pads, 16 read pads, 14 pixel pads,
the eight synchronizer chains), one `report_timing -npaths 1` per pad and per
register pair, worst 200 setup and 20 hold paths, `report_clocks`,
`report_clock_transfers`, applied and ignored SDC, `report_ucp`,
`check_timing`, per-check domain summaries and recovery/removal summaries, and
the per-group reset reports below, at every available operating condition
labelled `<model>_<temperature>`.
Successful command exit alone is not timing closure. No donor timing is
substituted.

## Native acceptance

`python3 src/nand2linux/tools/n2l_fit_accept.py --accept <working copy>/output_files
--snapshot DIR --expected-manifest-sha256 HASH --run-record JSON` compares a
compiled working copy's map/fit/STA reports with the declarative contract
[`cfg/fit_acceptance.json`](../../../src/nand2linux/cfg/fit_acceptance.json)
and prints a verdict of `PASS`, `FAIL` or `BLOCKED`. It reads reports only; it
launches nothing and derives no expectation from the report under review.
`--profile cached` is accepted as the recorded spelling of the only profile;
any other selector is refused.

The contract states: every fitted RAM instance by its exact hierarchy chain
to its `altsyncram` instance (33 rows) with the exact reported `Type` (`M9K`
for explicit memories, `AUTO` for inferred memories that still occupy M9Ks), mode, clock mode, port
geometry, input/output register facts, read-during-write column and value,
M9K count and MIF expectation; the M9K total (113), one PLL, zero virtual pins
and the pinned board device (`10M50DAF484C7G`, which the fitter summary and
the staged QSF's `DEVICE` assignment must both state); `BOOT_DMA_ENABLE=1`
in both the staged QSF and the mapped top-level entity; the map-report
`altsyncram` parameter set each backend passes (`OPERATION_MODE`,
`ADDRESS_REG_B`/`RDCONTROL_REG_B` `CLOCK0` for `n2a_sdp_ram` and `CLOCK1`
for `n2a_sdp_ram_dc`, `OUTDATA_REG_*` `UNREGISTERED`, `OLD_DATA` /
`DONT_CARE`, `BYPASS` clock enables, `INIT_FILE` / `INIT_FILE_LAYOUT` for the
ROM); the exact six clocks with periods, edges, divide, phase and master,
including the owned 100 ns `jtag_tck` that replaces the vendor
`altera_reserved_tck`; the `sta.summary` tuple set (60 rows: setup/hold/
pulse-width on every clock plus SoC and JTAG recovery/removal in all three
corners); the pad sets, including the JTAG TDI/TMS falling-edge input and
TDO output delays, and their launch/latch clocks;
the applied SDC values per port (both `-max` and `-min`, or the VGA one-row
form), the generated clock's exact source, master, target and divider fields,
the false-path port sets, the asynchronous group partition, the
`derive_clock_uncertainty` coverage derived from the analysed clock transfers
(every pair, all four edge combinations, for setup AND hold as the row
`Flags` state; a setup-only or hold-only row set fails; a pair whose derived
value differs by analysis, such as SoC↔JTAG, declares `setup` and `hold`
values separately); the exact register false paths on the four JTAG
first synchronizer stages and the exactly-once `set_max_delay`/`set_min_delay`
bounds on the two held JTAG buses (report tables `Set Maximum Delay` and
`Set Minimum Delay`, `-from`/`-to` register selectors, no `-through`); the clock transfers
with a disposition (`analyzed` or `false path`); and the `check_timing`
subjects with their owning disposition (the four subjects of the
[final timing evidence](../../src/nand2linux/fpga/QUARTUS_WARNINGS.md)).
Recovery/removal endpoint summaries require the unchanged audit's 200 worst
paths per check/corner, unique source/destination pairs and finite positive
slack. SoC rows use the SoC launch/latch clock; the allowed sources are the
synchronized SoC reset, warm supervisor fault/reset phases and, per check,
the DMA boot owner; destinations are exact declared PS2 peripheral, receiver
and two-stage input-synchronizer registers. Every other row must match one
declared reset arc class by exact launch and latch clock, source, and exact
destination or direct parent hierarchy: SoC reset assertion into the JTAG
`u_scan_reset` (latched by `jtag_tck`) and `u_sys_reset` second stages
(recovery); the synchronized scan reset plus the Intel JTAG hub's own
reset registers inside the `jtag_tck` domain, and the endpoint's synchronized
system reset into its SoC-side state (removal). Every declared source of the
check's SoC set, and every declared source of each of its classes, must
appear in the 200 worst paths; which destination groups fall
inside that truncation varies by corner and fit, so the worst paths only bound
rows (an undeclared group fails) and never prove group coverage.

Group coverage is proved by the untruncated per-group reset report, rendered
when the contract declares `reset_timing_paths.group_report`. The audit lists
every register directly inside each declared destination group in
`audit/reset_groups.list` (`GROUP index group count`, then one `MEMBER` line
per register; an empty group aborts the audit). At every corner, for recovery
and removal, it marks each member `PATH` or `NOPATH` in
`audit/reset_group_<corner>_<check>.list` using `get_timing_paths -npaths 1`
and appends one `report_timing -npaths 1` block per `PATH` member to
`audit/reset_group_<corner>_<check>_<index>.rpt`. A register without a reset
arc (for example PS/2 queue storage) is `NOPATH`, because Quartus writes no
block for it. Acceptance requires the inventory to name exactly the declared
groups; each result list to name exactly its group's members, in order; one
block per `PATH` member; and every block to be that member's single path with
finite positive slack, the SoC launch and latch clock, a source from
`group_report.sources` and a declared destination. Each group needs at least
one timed path for each check at each corner, so a group that drops out of
the 200 worst paths still passes, while a group with no timed register, or
any non-positive slack, fails. Because the JTAG reset domains fill the 200
worst removal paths, the removal check declares no other SoC rows there; SoC
removal into the PS2 groups is evidenced by the per-group report and the
per-clock summary. Per-register reports carry each register's single worst
path, not every source-to-register arc. Global STA summary/domain checks
still require positive slack/zero TNS.
Recovery and removal parse/check independently so one malformed table cannot
hide the other. The asynchronous PS2 clock/data pins join KEY and UART_RX in
the exact no-input-delay list: synchronized external inputs have no specified
phase relative to the SoC clock; this is not a first-stage MTBF bound.

The acceptor also implements legacy per-clock recovery/removal summaries,
frame-Gray register-pair inventories and max-delay constraints. Tests exercise
these through a synthetic contract derived from the real one (recovery/removal
domains on the SoC and pixel clocks, one deliberately unattributed
uncertainty pair, a 32-bit frame-Gray inventory). That synthetic contract is
a test fixture, never an acceptance input.

Each exact snapshot/tool/before-and-after QSF tuple in
`qsf_mutation_dispositions` permits only the recorded version metadata and
duplicate unused-pin tri-state assignment. The first three tuples bind the earlier
#102 source, the DMA-enabled snapshot, and the sequence-wrap fitted snapshot
separately; none authorizes a
different source or mutation. Byte hashes, normalized whole-file suffix, the
preexisting single tri-state assignment and actual fitted unused-pin setting
must all agree. A tuple marked `same_file_aliases` (the JTAG fit) additionally
admits, after that suffix, Quartus's appended absolute references to the
project's own sources: exactly one per original `SYSTEMVERILOG_FILE`,
`SDC_FILE` and `VHDL_FILE` assignment, in the original order, with the same
kind and options, each naming the same relative file under the run record's
working copy behind one common `//wsl.localhost/<distro>` (or `//wsl$`)
prefix. A redirected, reordered, missing, extra or foreign-host reference
fails.
Any other mutation remains BLOCKED. Original mutation/diff and failed-run
history are retained, with the narrowly accepted tuple recorded in verdict
facts; no generic mutation regex or rewritten evidence is permitted. This
does not classify native warnings or imply physical electrical acceptance.

Acceptance rules: every fitted row must match exactly one declared instance
and every declared instance must be fitted (no missing, extra, duplicate or
ambiguous row; the leading hierarchy is never omitted); the ROM's map
`INIT_FILE` and fitted MIF must name the staged `.mif`, whose bytes at the
exact project path in the working copy must equal the snapshot's `mif_sha256`;
each generated `altsyncram_<tag>.tdf` is attributed to one backend and
parameter set through the rows that use it; every per-pad report is a report
of the requested check with exactly one path whose endpoint, clocks and Path
Summary agree and whose slack is finite and positive; synchronizer (and, when
declared, frame-Gray) paths must pair same-index registers from the audit
inventories on the declared clocks, and every inventory register must match
the contract's configured selector (an inventory of unrelated names fails);
unconstrained-path categories are zero, no constraint is ignored, every
`sta.summary` slack is finite positive with zero TNS. A malformed table row,
duplicate keyed row or duplicate unique table is a parse error, never
dropped.

Map-report vocabulary (Quartus 25.1, native02 at `053f9c5`): the Parameter
Settings table prints integer megafunction parameters (`WIDTH_A`,
`WIDTHAD_A`, `NUMWORDS_A`, the port-B triple) as 32-bit `Unsigned Binary`
and some counts as `Signed Integer`; the acceptor decodes each cell by its
`Type` column to the contract's decimal text and rejects a typed cell whose
text is not of that type. The table reports `INTENDED_DEVICE_FAMILY` as the
megafunction's `DEVICE_FAMILY`, names the generated variant in
`CBXI_PARAMETER`, and lists neither `LPM_TYPE` nor
`POWER_UP_UNINITIALIZED`. Those two come from independent generated
evidence, never a default: `CBXI_PARAMETER` must name exactly the variant the
fitter row names, and that variant's `db/altsyncram_<tag>.tdf` header line
(`--altsyncram KEY=VALUE ...`, read from the working copy's project
directory with no symlink component and hashed into the run record's
`reports` under `db/altsyncram_<tag>.tdf`) must be an `altsyncram`
megafunction and must state `POWER_UP_UNINITIALIZED`; every parameter the
header and the map both state (geometry, operation mode, read-during-write
modes, port clock selections, output registers, clock enables, family,
power-up, init file, block type; header keys are case-normalised, Quartus
writes some in lower case) must agree, the header's `DEVICE_FAMILY` must
agree with whichever family alias the map states, a map stating both
`INTENDED_DEVICE_FAMILY` and `DEVICE_FAMILY` with different values is a
conflict, and every contract parameter the header states must be the
contract's value. A header that repeats a key, carries a malformed token or
an unbalanced quote is a parse error. A run record without the generated
headers' hashes is BLOCKED, not PASS.

`FAIL` is a contradicted expectation. `BLOCKED` is an observation without a
disposition: an undeclared `check_timing` subject, an undeclared clock
transfer, uncertainty pair or SDC exception, a generated file shared by
different parameter sets, a fitted MIF name needing attribution, a compile
that mutated a staged file (recorded and reported), or an incomplete run
record. `PASS` requires zero failures and zero blocked items.

Provenance is mandatory and typed: the snapshot is re-verified against the
caller's externally pinned manifest hash; the run record must bind that hash,
a full commit SHA, the Quartus version string exactly as the fit report
states it, a working copy whose files are byte-identical to the snapshot (any
difference needs an exact before/after mutation record and is BLOCKED for
review) and whose project directory (the staged QSF's directory, nested under
`src/nand2linux/fpga/cached/`, the pre-E1 path of today's `src/nand2linux/fpga/`) is where both phases ran (`cwd`) and whose
`output_files` is the report directory under review (no symlink component in
the directory or in any consumed report path below it, including the audit
subdirectory and the report files themselves; identical bytes served through
a link still fail), exactly two owned phase records in order, `full_compile`
(`quartus_sh --flow compile <project>`, whose map/fit/asm/STA children the
parent does not expose individually; the flow report's `Flow Status`, the
fitter status and the presence of the map report and `sta.summary` prove
those stages; exactly one Flow Summary and Fitter Summary table with unique
keys may exist, and the one hierarchical Resource Usage table may repeat its
`--` breakdown rows but not a top-level resource, with `M9Ks`, `PLLs` and
`Virtual pins` present once and agreeing with the Fitter Summary) and
`timing_audit` (`quartus_sta -t audit.tcl`), each with argv naming the tool
and its required arguments, launcher pid and pgid, Windows pid and start
time, start and end times and exit code 0 (a repeated phase means a rerun and
fails; the audit may not start before the compile ends), and the SHA256 of
every report the acceptance reads. A `PASS` here is fitted mapping and static
timing against the declared constraints, not simulation and not board
evidence. The contract file is the only place expectations live; historical
reports are format fixtures at most, never acceptance.

## RTL source layout

Linux product RTL lives one level below `src/nand2linux/rtl/` in three
groups: `core/` (CPU pipeline and packages), `ls/` (load/store logic, caches,
memory controllers and adapters) and `other/` (peripherals, boot ROMs, SoC
decode, board tops and PLL adapters). The former cacheless implementation is
verification-only under `src/nand2linux/dv/retained/` until its obligations
are ported;
[the layout page](../../src/nand2linux/rtl-layout.md) owns the grouping and
the consolidation map owns the dispositions. Commands and software contracts
are unchanged. Historical source and warning manifests record their original
executions; relocation does not revalidate a warning allowance.
