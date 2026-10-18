# nand2linux Quartus preparation

Stages a self-contained DE2-115 snapshot, or explicitly builds a fresh boot
ROM, compiles it and gates the fitted image. The firstmate schedules native
execution. Programming and durable library publication belong to the bench;
this tool performs neither.

## Command line

| Command | Behavior |
| --- | --- |
| `n2l_quartus.py --plan --boot DIR` | Validates the source closure and boot manifest; writes nothing; prints the external commands for scheduled analysis/elaboration (a proposal, not evidence) and the flow compile. |
| `--stage --boot DIR --quartus-root QUARTUS --output DIR` | Copies all inputs to a fresh directory, resolves the vendor-library token, appends the ROM parameter trailer to the QSF, writes the QPF, records every input SHA-256. Existing outputs are rejected; destinations must be in this worktree's `workdir/` without symlink ancestors. |
| `--verify DIR --expected-manifest-sha256 HASH` | See [verification](#snapshot-manifest-and-verification). |
| `--build --output DIR` | Fresh boot, stage/verify, full compile and all-corner audit; writes `compile.json`, exits zero only when every gate passes. |
| `--source-checkout DIR --expected-source-commit SHA` | Build that clean exact checkout; output must be below its `workdir/`. Default source is the launcher checkout. Launcher hashes remain separate. |
| `--acceptance FILE` | Exact reviewed source/tool-bound contract; absent default `cfg/de2_115_acceptance.json` is unqualified, never an implicit allowance. |
| `--check-build DIR --expected-build-sha256 HASH --acceptance FILE` | Offline revalidation of the pinned original `compile.json`; creates a separate, exclusive `qualification.json`. No native execution or original-record rewrite. |
| `--timeout-seconds N` | Full compile scheduling bound, default 5400 seconds; boot/stage/verify 120 seconds each, audit 600 seconds. A progressing timeout needs a newly scheduled fresh run with a larger bound. |
| `--gcc PATH --objcopy PATH --dtc PATH` | Optional fresh boot-producer executable overrides, retaining its pinned-version checks. |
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
evidence. The explicit build action implements the gates below; staging alone still
writes no timing audit and grants no fit acceptance. Retired DE10-Lite
contracts never qualify this board. Command success is not timing closure.

Product RTL sits in `src/nand2linux/rtl/{core,ls,other}/`
([layout](../../src/nand2linux/README.md#rtl-layout)); recorded source and warning
manifests describe their original executions, and relocation does not
revalidate a warning allowance.

## Full-build gate and evidence

[`de2_115_build.json`](../../../src/nand2linux/cfg/de2_115_build.json) declares
native version, device/top, exact clock periods, corners and mandatory timing
checks. `--build` runs the source checkout's boot producer and stager, verifies
its pinned manifest before native execution, then runs `quartus_sh --flow
compile n2l_de2_115` and `quartus_sta -t audit.tcl`. It changes no RTL, QSF or
SDC settings. Existing output is refused. The source must be clean at the
same commit before and after execution; boot and native executable hashes
must remain unchanged. Each step retains its command, exit/timeout result,
log and owned-process cleanup receipt. Failures keep the output.

The CLI holds `/tmp/n2l-quartus.lock`; the registry sets `quartus_lock: flow`
to prevent nested acquisition. Only the board host also takes the existing
heavy lock; WSL does not. Neither lock is a hardware authorization.

All gates must pass:

- **Inputs:** original pinned stage manifest, every staged member unchanged;
  a native QSF rewrite needs its exact reviewed post-compile hash.
- **Fit:** successful fitter summary, exact device/top, fitted
  `BOOT_DMA_ENABLE=1`, nonempty map/fit/STA/assembler reports and SOF.
- **Timing:** complete declared corners/checks with finite nonnegative slack,
  zero TNS, exact fitted clock periods; all native audit corners present,
  no ignored constraints and zero unconstrained categories. Detailed
  setup/hold/recovery/removal and pulse-width reports are retained per corner.
- **Warnings:** full-compilation success summary, no errors, critical or
  unknown warning forms; exact ordered compile/audit warning inventories and
  exact reviewed `check_timing` report hashes. No code-only allowlist.

`n2l.de2-115-acceptance.v1` requires a nonempty `review`, `source_commit`,
`input_sha256`, `tools`, `config_sha256`, `audit_sha256`, `warnings` (ordered
`compile`/`audit` lists) and `check_timing_sha256` (`check-N.rpt` keys).
`post_qsf_sha256` admits only that exact reviewed native rewrite. The literal
project-directory prefix is removed from warning lines. Historical inventories
are references, not acceptance for changed source. A fresh fit without this
contract emits diagnostic evidence and exits 1; it is not eligible for a bench
receipt. Native report formats still require validation on the scheduled fit.

`compile.json` (`n2l.de2-115-build.v1`) records `passed`, `inputs_passed`,
`fit_passed`, `timing_passed`, `warnings_passed`, failures, actual source commit,
clean pre/post identity, separate launcher hashes, boot/native tool identities,
input/manifest/audit/config hashes, SOF path/hash/bytes, worst slack and all timing
rows. `completed_utc` includes its timezone; it is build completion, not import
time. Local paths remain private evidence. Relative path roots are:

| Field/artifact | Root |
| --- | --- |
| `sof` | Source checkout |
| `report_sha256`, `evidence_sha256` | Build output directory |
| `stage/inputs.json` member paths | Build output `stage/` |
| `input_sha256` | Source-relative inputs plus stager-owned `boot/`, `cached-staging.json` and stage-relative vendor members |

The bench entry uses `workdir/bench-build` and requires all five gate booleans
true. Its SOF is `stage/src/nand2linux/fpga/output_files/n2l_de2_115.sof` below
that output. The library publisher preserves the evidence before tree deletion.
The console's existing Synthesize path is unchanged.

## Offline qualification

After independent review, the explicit acceptance contract additionally pins
`build_sha256`, the SHA-256 of the **original** `compile.json`:

```text
python3 src/nand2linux/tools/n2l_quartus.py --check-build workdir/bench-build \
  --expected-build-sha256 <original-compile-json-sha256> --acceptance <reviewed.json>
```

The checker validates clean exact source, original pre/post source identity,
launcher/config identity, current tool executable hashes, every preserved
input/report/log/SOF/ownership-receipt hash and all seven successful native-flow
step records, then reapplies the gates. Missing, added or mutated evidence,
failed cleanup and mismatched acceptance refuse qualification. It writes an
exclusive `qualification.json` (`n2l.de2-115-qualification.v1`) with original
build hash, acceptance hash, verdict and timestamp; repeat calls cannot overwrite
it. The original unqualified/exit-1 fit remains unchanged. Qualification does
not publish, program, change bench receipts or prove physical behavior.

## Tests

`test_n2l_quartus_build.py` uses synthetic reports and fake tool orchestration
for success, missing coverage, timing/warning/fit failures, source selection,
input mutation, offline evidence tampering and preservation of original failure.
The existing `test_n2l_quartus*.py` suites continue to own staging/ROM validation.
No unit test runs Quartus or accesses a board.
