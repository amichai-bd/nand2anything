# nand2linux Quartus preparation

Stages a self-contained DE2-115 source snapshot with a fresh production boot
ROM, exact input hashes, explicit 25 MHz constraints and reproducible Quartus
commands. It never runs Quartus, programs a device or uses donor files; the
firstmate schedules synthesis separately, and report collection is evidence
for review, not timing approval.

## Command line

| Command | Behavior |
| --- | --- |
| `n2l_quartus.py --plan --boot DIR` | Validates the source closure and boot manifest; writes nothing; prints the external commands for scheduled analysis/elaboration (a proposal, not evidence) and the flow compile. |
| `--stage --boot DIR --quartus-root QUARTUS --output DIR` | Copies all inputs to a fresh directory, resolves the vendor-library token, appends the ROM parameter trailer to the QSF, writes the QPF, records every input SHA-256. Existing outputs are rejected; destinations must be in this worktree's `workdir/` without symlink ancestors. |
| `--verify DIR --expected-manifest-sha256 HASH` | See [verification](#snapshot-manifest-and-verification). |
| `--board de2_115` | Default and only value; others (`de10_lite` included) are argument errors. |
| `--profile cached` | The only profile spelling; any other exits 1 as unsupported. |

## Profile

One board profile: the nand2linux implementation (MMU, TLB, I/D caches, SDRAM
controller) on the [DE2-115](../../src/nand2linux/fpga/DE2-115.md)
([owner decision](../../project/architecture.md#nand2linux-board)). The
checked-in [QSF](../../../src/nand2linux/fpga/n2l_de2_115.qsf) is the source,
pin, clock and constraint authority; the
[staging owner](../../../src/nand2linux/cfg/de2_115.json) binds only the QSF's
project and top `n2l_de2_115`, the one ROM consumer, and the producer contract
of a fresh current-source boot build (`n2l_boot.py` inputs must match the
declared list, every output is hash-checked, the hex must be the producer
packing of `boot_loader.bin`). No image reuse path. The profile identity
string is `cached`. `cached_full_warnings.py` checks the recorded per-fit
inventories of the retired DE10-Lite fits (the 109-subject native02 contract
and the 109-subject JTAG keyboard plus 2 Mbaud DMA fit,
`quartus_full_warnings_jtag.json`), each valid only for its log and never
matched against a DE2-115 fit
([Quartus warnings](../../src/nand2linux/fpga/DE2-115.md#quartus-warnings)).

The console's Synthesize runs `n2l_quartus.py --stage --boot <boot dir>
--quartus-root <bin>/.. --output workdir/console/quartus/<run>/stage` then
`quartus_sh --flow compile n2l_de2_115` in the staged QSF directory, recording
log, SOF sha256 and stage manifest hash in `result.json`
([board chips](../n2l-console/SPEC.md#board-chips)).

## Virtual JTAG library

Quartus 25.1's SLD fabric needs `sld_hub.vhd` in library `altera_sld`. The QSF
names `@QUARTUS_MEGAFUNCTIONS@` only in the SLD search-path and VHDL-file
assignments; staging accepts exactly those two and resolves the token to
`vendor/megafunctions` beside the staged QSF. `--quartus-root` (or
`QUARTUS_ROOTDIR`) must contain `libraries/megafunctions/sld_hub.vhd`; missing
or symlinked files fail before writing (planning needs no Quartus). The file is
copied byte for byte into ignored output; source location, SHA-256, staged path
and original QSF SHA-256 are recorded under `vendor_libraries.altera_sld` in
`inputs.json`, and the staged hash joins the input inventory. Vendor bytes and
machine paths are never committed. The console excludes the staged vendor copy
from working-tree freshness.

## Explicit ROM staging

The closure uses the [`n2a_rom`](../../src/common/memory/HAS.md#synchronous-rom-with-initial-contents)
contract with `n2a_rom_intel.sv`, never the portable file. The owner's
`rom_images` map names every `n2a_rom` instance by its exact chain from the top
with the top-level image parameter, producer hex, `.mif` and `DATA_WIDTH x
DEPTH`. Validation fails unless: the chain exists as written (generate labels,
order, the parameter forwarded at every level to `.INIT_FILE`); entries equal
`n2a_rom` sites; the geometry equals what the consumer parameterizes, resolved
only from supported source expressions (`.DATA_WIDTH(n2l_pkg::CACHE_LINE_W)`,
`.DEPTH(DEPTH)` with the consumer's `SIZE_BYTES / CACHE_LINE_BYTES` localparam,
the package's literal line and ROM sizes, no `SIZE_BYTES` override); the hex is
exactly `DEPTH` complete rows; the QSF does not already assign the parameter.
Staging converts the hex to an exact `.mif` (never padded) and appends exactly
one `set_parameter -name <PARAMETER> "<image>.mif"`. Source references, SDCs
and settings must be regular repository files (absolute, escaping, missing or
symlinked paths refused before interpretation).

## Snapshot manifest and verification

The snapshot mirrors repository-relative paths including the transitive
`` `include `` closure and writes `inputs.json` (every file's SHA-256, ROM
records with hex and mif hashes, converter source hash, parameter line, profile
identity); its own SHA-256 is printed and must be pinned in evidence.
`--verify` recomputes every hash, reports missing, modified and unrecorded
files, checks each parameter line appears exactly once without conflicts,
re-derives each `.mif`, and refuses symlinked roots or ancestors, a manifest
hash differing from the caller's required pin (a snapshot cannot vouch for
itself) or another recorded profile (its hash reported as preserved, not
verified).

`quartus_map n2l_de2_115 --analysis_and_elaboration` is the first scheduled
front-end gate before a full compile; it gives no fit, timing, SOF or physical
evidence. Fit acceptance is the fit and STA reports of a fresh compile reviewed
as the [DE2-115 page](../../src/nand2linux/fpga/DE2-115.md#fit-and-timing)
describes; staging writes no timing audit and there is no declarative fit
contract (the MAX 10 `fit_acceptance.json` and `n2l_fit_accept.py` were retired
with the DE10-Lite). Command success is not timing closure.

Product RTL sits in `src/nand2linux/rtl/{core,ls,other}/`
([layout](../../src/nand2linux/README.md#rtl-layout)); recorded source and warning
manifests describe their original executions, and relocation does not
revalidate a warning allowance.
