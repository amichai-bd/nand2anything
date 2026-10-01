# Cached public-UART loader diagnostics

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/cached/LOADER_WARNINGS.md`; describes the recorded pre-consolidation execution or transfer record. Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

The [exact loader inventory](../../../../src/nand2linux/cfg/cached/loader_warnings.json)
is a source-bound candidate for the Python/public-port loader smoke in
[DV](../platform/DV.md), not permission to run or evidence that it passes. The initial
strict attempt remains fatal261/exit1, with no C++ compilation, simulation or
XML. No diagnostic is removed from that historical record.

The inventory maps193 subjects identically to the prior194 SoC inventory,
including exact location/message/source identity and rationale. The one absent
subject is UNUSEDPARAM `SDRAM_HALF_ADDR_W`, n2l_sdram_pkg.sv:49:20: the added
model consumes that constant. The remaining68 are added below. There are no
changed product unused cones:112 UNUSEDPARAM and63 original UNUSEDSIGNAL
subjects remain; the three new unused subjects belong only to the model.

| Addition | Count | Exact applicability |
| --- | ---: | --- |
|TIMESCALEMOD|41|Fixture alone declares1ns/1ps. Product/model modules have no procedural time delays in this closure; Python clocks/watchdog use explicit ns or cycles. Warnings point at missing declarations with the fixture as the timescale origin. This edge-driven test does not rely on implicit HDL time units.|
|BLKSEQ|24|Donor SDRAM behavioral model's single device-edge process updates command/bank/burst counters and sparse storage immediately before subsequent checks. Device data/drive use nonblocking assignments; controller samples the opposite edge. These are model sequencing, not synthesizable product coding exemptions.|
|UNUSEDSIGNAL|3|read_half index[31:25] is narrowed to25-bit halfword address for64MiB; pin-derived legal indices fit. The two backdoor word functions drop offset[0] under their word-aligned contract; the smoke never calls either backdoor. No misalignment/range-negative coverage is inferred.|

The exact261 count is112 UNUSEDPARAM,66 UNUSEDSIGNAL,41 TIMESCALEMOD,
24 BLKSEQ,17 WIDTHEXPAND and1 PINCONNECTEMPTY. The17 unsigned extensions and
data-array init pin keep their earlier source premises; assertions remain
enabled. No product RTL, model, fixture, compiler flag or assertion is changed
by this inventory. CL2 model capture is not physical CL1 timing proof.

The existing pure diagnostic parser requires returncode0, empty stdout, no
errors, exact subject multiplicities and SHA256 of the complete normalized
warning stream (including context). Normalize only the explicitly bound
absolute worktree prefix. The candidate rendering hash comes from a synthetic
copy omitting only the original final fatal-warning line; that copy lives in
ignored evidence and is not a successful execution. Historical fatal logs
always reject. All50 executed input hashes, pinned5.050 tool hashes and private
ROM identity must be checked separately before and after any future collector.
No builder or nonfatal-collection flag is changed here. A future collection/run
needs independent contract review and explicit scheduling. New/missing/changed
warnings or contexts require fresh disposition, not automatic learning.

## Layout migration boundary

This inventory describes the recorded pre-refactor execution. Source relocation
and symbol/macro changes invalidate its live-input binding; it is not fresh
acceptance for the [flat RTL layout](../rtl-layout.md). Exact old diagnostics
remain unchanged as historical evidence. Current source/token and bounded
elaboration checks are reported separately.
