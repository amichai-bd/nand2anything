# Quartus preparation contract

`python3 src/nand2linux/tools/n2l_quartus.py --plan --boot DIR` validates the
single nand2linux implementation's source closure and production boot
manifest without writing. `--stage --boot DIR --quartus-root QUARTUS --output DIR` copies all inputs
to a fresh workdir directory, resolves the explicit vendor-library token and
appends the exact ROM parameter trailer to the checked-in QSF, writes the QPF,
and records SHA256 of every staged input. Existing output directories are
rejected, preserving earlier evidence. All destinations must be inside this
worktree's workdir and have no symlink ancestors. There is no execution or
programming action in this tool.

## One profile

The tool stages exactly one board profile: the nand2linux implementation with
MMU, TLB, instruction/data caches and SDRAM controller, whose checked-in
[QSF](../../../src/nand2linux/fpga/n2l_de2_115.qsf) is the source,
pin, clock and constraint authority and whose
[staging owner](../../../src/nand2linux/cfg/de2_115.json) binds
only the project and top the QSF declares, the one ROM consumer, and the
producer contract of a fresh current-source boot build (`n2l_boot.py`
inputs must match the declared list exactly, every output is hash-checked,
and the hex must be the producer packing of `boot_loader.bin`). There is no
image reuse path. The manifest and contract identity string of this profile is
`cached`; `--profile cached` is accepted as that spelling.

No other profile exists. `--profile retained` (or any other value) exits 1
with a message stating that the profile is not supported; `--verify` refuses a
snapshot whose manifest records any other profile and reports the recorded
manifest hash as preserved, not verified. `cached_full_warnings.py` checks
the recorded exact per-fit inventories of the retired DE10-Lite fits: the
109-subject native02 contract and the 109-subject JTAG
keyboard plus 2 Mbaud-only DMA fit (`quartus_full_warnings_jtag.json`), each
valid only for its recorded log (owning page:
[Quartus warnings](../../src/nand2linux/fpga/DE2-115.md#quartus-warnings)).

## Board selection

nand2linux has one board, the
[DE2-115](../../src/nand2linux/fpga/DE2-115.md)
([owner decision](../../project/architecture.md#nand2linux-board)).
`--board de2_115` (the default and the only accepted value) stages it through
[`cfg/de2_115.json`](../../../src/nand2linux/cfg/de2_115.json), which binds
`n2l_de2_115.qsf` and top `n2l_de2_115`; any other value, `de10_lite`
included, is an argument error. The recorded warning inventories are
DE10-Lite fits of the shared design and are not matched against a DE2-115
fit.

## Console invocation

The console's SOF chip ([console SPEC](../n2l-console/SPEC.md), "Bring-up
pipeline strip") drives this tool unchanged: **Synthesize** runs
`n2l_quartus.py --stage --boot <boot dir> --quartus-root <configured bin directory>/.. --output workdir/console/quartus/<run>/stage`
and then `quartus_sh --flow compile n2l_de2_115` in the staged QSF directory,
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
analysis/elaboration and the flow compile (the analysis/elaboration entry is
a proposal, not evidence).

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
records any profile other than the single supported one. The caller's hash is required: a snapshot cannot
vouch for itself.

Run `quartus_map n2l_de2_115 --analysis_and_elaboration` as the first
scheduled front-end gate. It must clear syntax/semantic checks and netlist
extraction before a full compile is scheduled. Warnings are reviewed at that
boundary; an analysis pass supplies no fit, timing, SOF or physical evidence.

## Fit and timing

Fit acceptance for the DE2-115 is the Quartus fit and STA reports of a fresh
compile of the staged project, reviewed as the
[DE2-115 board page](../../src/nand2linux/fpga/DE2-115.md#fit-and-timing)
describes. Staging writes no timing audit script and there is no declarative
fit contract: the MAX 10 contract (`fit_acceptance.json`) and its
`n2l_fit_accept.py` checker were retired with the DE10-Lite target.
Successful command exit alone is not timing closure. No donor timing is
substituted.

## RTL source layout

Linux product RTL lives one level below `src/nand2linux/rtl/` in three
groups: `core/` (CPU pipeline and packages), `ls/` (load/store logic, caches,
memory controllers and adapters) and `other/` (peripherals, boot ROMs, SoC
decode, board tops and PLL adapters);
[the layout page](../../src/nand2linux/rtl-layout.md) owns the grouping.
Recorded source and warning manifests describe their original executions; a
source relocation does not revalidate a warning allowance.
