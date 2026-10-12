# nand2linux

nand2linux has one RV32IMA Linux implementation: the CPU with MMU, TLB,
instruction/data caches and SDRAM controller. Product RTL is grouped under
`rtl/{core,ls,other}/` with `n2l_` symbols. The
[layout map](../../wiki/src/nand2linux/README.md#rtl-layout) records the groups, the
style vocabulary and exact source identities.

- [Platform architecture](../../wiki/src/nand2linux/platform/HAS.md),
  [module contracts](../../wiki/src/nand2linux/platform/MAS.md) and
  [verification plan](../../wiki/src/nand2linux/platform/DV.md)
- [Software preparation commands](../../wiki/tools/n2l-linux/SPEC.md)
- [Per-file source provenance](cfg/provenance.json)

No sibling checkout is required. Firmware, upstream sources and generated
images live only in `workdir/`. The imported owner-authored source is used with
the owner's explicit permission; no third-party work is relicensed.
