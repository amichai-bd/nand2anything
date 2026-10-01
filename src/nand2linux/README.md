# nand2linux

nand2linux has one RV32IMA Linux implementation: the CPU with MMU, TLB,
instruction/data caches and SDRAM controller. Product RTL is grouped under
`rtl/{core,ls,other}/` with `n2l_` symbols. The former cacheless
implementation is verification-only under `dv/retained/` until each of its
oracles is ported (issue #102; dispositions in
[`cfg/consolidation_map.json`](cfg/consolidation_map.json)). The
[layout map](../../wiki/src/nand2linux/rtl-layout.md) records the groups, the
style vocabulary and exact source identities; software and timing contracts
are unchanged.

- [Platform architecture](../../wiki/src/nand2linux/platform/HAS.md),
  [module contracts](../../wiki/src/nand2linux/platform/MAS.md) and
  [verification plan](../../wiki/src/nand2linux/platform/DV.md) (canonical)
- [Software preparation commands](../../wiki/tools/n2l-linux/SPEC.md)
- [Per-file source provenance](cfg/provenance.json)
- Historical, verification-only records of the retained cacheless implementation:
  [retained platform architecture](../../wiki/src/nand2linux/history/platform/HAS.md),
  [retained verification and checkpoint compatibility](../../wiki/src/nand2linux/history/platform/DV.md),
  [migration manifest](../../wiki/src/nand2linux/history/migration.md)

No sibling checkout is required. Firmware, upstream sources and generated
images live only in `workdir/`. The imported owner-authored source is used with
explicit permission for issue #60; no third-party work is relicensed.
