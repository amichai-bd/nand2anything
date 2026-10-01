# Linux RTL layout validation

> **Historical record (#102 E3).** Moved verbatim from `wiki/tools/n2l-layout/PRD.md` (layout migration tool, `rtl_mapping.py`, history-classified). Only relative links were re-resolved.

The Linux source refactor must preserve both cached and retained profiles,
including similarly named modules with different behavior. Reviewers need a
fast, offline check that detects missing files, name collisions and logic
changes without rebuilding Linux or running Quartus.

The checker validates the explicit migration map against locally available
baseline Git objects and current source tokens. It does not claim simulation,
synthesis, timing or physical equivalence. Architecture and source ownership
remain in the [Linux layout contract](../../../src/nand2linux/rtl-layout.md).
