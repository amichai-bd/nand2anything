# Linux software preparation requirements

The Linux platform needs a reproducible firmware/kernel/initramfs/device-tree
image and an interactive shell proof that runs entirely from this repository.
A developer must be able to inspect the plan without network access, import a
verified pinned cache, or deliberately build pinned upstream software. Missing
or stale inputs fail before simulation. No action silently uses a sibling
checkout, runs an upstream helper outside the repository, or downloads sources
as a side effect of a fast test.

The initial outcome is the filesystem transcript owned by the
[platform HAS](../../src/nand2linux/history/platform/HAS.md). Source pins, licenses,
configuration identity, compiler versions, hashes and load-region checks must
be reviewable. All generated output stays in `workdir/`. Linux-specific tools,
configuration and source are owned by `src/nand2linux/`; the shared builder
continues to own Verilator/cocotb execution.

The canonical recipe (#102) carries the donor VT console and the receive-only
PS/2 keyboard. No profile selector exists and no other recipe is selectable; a
mismatched Image is never accepted. Flat image assembly is not part of this tool;
the N2L1 boot ROM/DT preparation is owned separately.
Board programming, physical serial execution, Quartus, cache tuning and general
package management remain excluded from this software tool.
