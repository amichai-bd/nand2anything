# Cached reference transfer

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/cached/PROVENANCE.md`; describes the recorded pre-consolidation execution or transfer record. Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

Issue #85 explicitly authorizes owner-directed adaptation from local owner-authored Linux baseline
commit `45c50549943d6bebe51b252e7c2bd29fd5ade04c`. See the owning
[architecture](../platform/HAS.md) and exact
[per-file source manifest](../../../../src/nand2linux/cfg/cached/source_manifest.json).
The latest comparison pin `9b6eb19b5a45eb863988929bb55b979b7e15dca8`
contributes no files or later fixes in this baseline.

The manifest binds Git blob IDs, SHA256, original modes/notices, destination
hashes and each adaptation. It is a historical transfer record: its
`destination` paths and hashes are the files as transferred at that time (the
#90 flattening and the #96 grouping and identifier renames moved them since),
no tool resolves those destinations today, and the current locations are
owned by the [layout page](../rtl-layout.md). HDL includes and QSF source/search paths are made
destination-local; Quartus workers are bounded at two. There are no module,
signal, cache/TLB/MC, software behavior or SDC command changes. Source lists
are exclusive because the historical flat profile retains some module names.

The reference has no blanket repository license. Do not label all transferred
files MIT. The MAFIA-derived cache/memory portions retain the scoped original
[MIT notice](../../../../src/nand2linux/cfg/cached/provenance/mafia/LICENSE) and ancestry revision
`0939fe7586f472942f64003c26048e1bf37e5c85`; notices on each derivative remain.
The Linux VT driver retains its GPL notice. Other files record their actual
notice facts and explicit owner-authorized adaptation, without an invented
per-file SPDX grant. External Buildroot/OpenSBI/Linux licenses still apply.

Copied MAFIA and VGA provenance pages retain upstream evidence. The sole MAFIA
Markdown adaptation renders its donor-only MAS link as a historical path, as
recorded in the source manifest; the original donor bytes/hash remain pinned.
Other relative paths, historical claims and the moving `git log` example refer
to the donor tree, not destination commands or proof. The VGA ancestry is bound here
to the selected immutable donor tree. Likewise retained source comments may
describe old clock defaults or a once-reserved VGA; executable board parameters
and the owning destination MAS govern the actual selected composition.

Reference memory-map metadata lists donor generator paths. It is preserved
as the immutable map input with matching generated package/C header/DTS, not
an instruction to invoke donor tooling from the destination. Software and ROM
builders must consume the destination paths explicitly; donor runtime imports
or compiled outputs are not part of this transfer.
