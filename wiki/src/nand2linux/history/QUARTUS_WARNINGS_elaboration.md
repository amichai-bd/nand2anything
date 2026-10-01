# Cached native elaboration diagnostics

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/cached/QUARTUS_WARNINGS.md`; describes the recorded pre-consolidation execution or transfer record. Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

The [exact inventory](../../../../src/nand2linux/cfg/cached/quartus_elaboration_warnings.json)
is a conditional source disposition for Quartus25.1std analysis/elaboration of the cached
DE10-Lite board only. It is not a full-compile warning contract or approval.
Match every subject, count, source path/line and hash; reject any new, missing,
changed or duplicate diagnostic and every error. Root-owned QSF normalization
has its own applicability check; tool exit0 does not override wrapper failure.
Original native-elab001 wrapper failure remains recorded, not relabeled PASS.

| Code | Count | Narrow source rationale and remaining obligation |
| --- | ---: | --- |
|10335|10|Foreign ASYNC_REG hints ignored; review actual reset/UART/pixel/frame synchronizer chains and fitted CDC constraints, rather than infer safety from the attribute.|
|10036|30|Exact BOARD1-excluded flat/packet signals, assertion-only observations, unused telemetry/legacy derived flags, plus two function-consumed UART subjects below.|
|10037|7|Exact DFF_MEM_RST uses literal enable1 in regfile, three PLIC arrays, RX/TX16550 arrays and PHY TX array. Macro constant folding is intentional.|
|10230|1|rv_regfile REG_ADDR assigns genvar0..31 into5 bits with RV_REG_COUNT32; every elaborated index fits.|
|10030|3|Historical only: the recorded elaboration inferred the former `n2l_boot_rom` array (rom.data_a/waddr_a/we_a at n2l_boot_rom:67). The cached boot ROM now composes the explicit `n2a_rom` Intel backend, so a fresh elaboration must report no 10030; one that does fails.|
|10762|3|CLINT read/write and16550 read case expressions are32-bit; exact defaults provide read-zero/write-no-op. Analysis complexity is not a missing default waiver.|
|12125|1|Only generated db/altpll_p9s1.tdf from this pinned three-output PLL; retain generated identity and parameter readback. No arbitrary external-source allowance.|

The UART `lsr` and `msr` subjects are conditionally disposed as elaboration
diagnostics despite function consumption: `read_word(WORD1)` reads both and
feeds registered CPU/host outputs. Neither is dead source. Preserve these
expressions and their cone; fitted status value/dependency evidence remains
required. This disposition never authorizes deletion or tying status low.

The pure `match_native_diagnostics` parser in
[cached_warnings.py](../../../../src/nand2linux/tools/cached_warnings.py)
requires native exit0, the exact version and successful0-error/55-warning
summary, and every exact warning with multiplicity. New, changed, missing,
duplicate, malformed or critical warnings and error diagnostics reject.
Only the explicitly supplied execution-tree UNC prefix is removed from paths;
no basename matching or arbitrary path normalization is permitted. The caller
must separately bind all47 input hashes, tool identity and exact generated TDF
hash in the inventory. Matching diagnostics is not overall flow acceptance.

No recognized synchronizer assignment was present in the reviewed QSF.
Ignored ASYNC_REG attributes provide no placement, preservation or MTBF proof.
Require actual fitted chains, no harmful merging/retiming, interstage timing
and reset release. The9-bit VGA settings bus uses stable software settings and
frame-start commit, not atomic acknowledged CDC; status level bits are not an
atomic snapshot. Later capture must establish its own stability premises.
ROM geometry, initialized row contents, read path/write-disable and effective
pins also remain fitted gates.

The reviewed QSF mutation is a separate exact applicability check: only CRLF
to LF plus46 appended lines (blank, version, equivalent tri-state unused-pin
setting, same SDC UNC and same ordered42 HDL UNCs). Preserve both raw versions;
verify each resolved file identity. No general QSF normalization exemption or
relabeling of the original supervisor exit1 is permitted.

The literal PLL parameters are50MHz input, c0 divide4 phase0, c1 divide4
phase40000ps, c2 divide2 phase0 (all50% duty). Thus SoC/SDRAM12.5MHz and pixel25MHz
supersede stale donor SDC prose; no constraint command is changed here. Clock
derivation, cross-domain policy, RAM modes, fit and numerical setup/hold remain
separate gates. No native RAM OLD_DATA conclusion follows from elaboration.

Verilator's194-subject contract is independent and cannot suppress these native
diagnostics or future fixture warnings. No broad code-level waiver, source RTL
edit or automatic learning is part of this inventory.

The [full-fit conditional contract](../fpga/QUARTUS_WARNINGS.md) owns the separate91
subjects and completed timing-report disposition; this55-subject parser does
not classify full compilation or grant physical approval.

## Layout migration boundary

This inventory describes the recorded pre-refactor execution. Source relocation
and symbol/macro changes invalidate its live-input binding; it is not fresh
acceptance for the [flat RTL layout](../rtl-layout.md). Exact old diagnostics
remain unchanged as historical evidence. Current source/token and bounded
elaboration checks are reported separately.
