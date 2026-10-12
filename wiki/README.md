# Wiki

The wiki owns current roadmaps, requirements, architecture, module
specifications, DV plans, FPGA integration notes, and decisions. Documents
describe the present contract concisely and link to source and tests rather
than repeat implementation details. The [wiki BKM](bkm/bkm_wiki.md) owns the
page set (block `HAS.md` + `DV.md`, tool `SPEC.md`) and word budgets.

The wiki is also published as a browsable site with tabs, search and dark
mode at <https://amichai-bd.github.io/nand2anything/>; the
[wiki site SPEC](tools/wiki-site/SPEC.md) owns how it is built, and every
page is listed in [`cfg/wiki_nav.json`](../cfg/wiki_nav.json).

Start with the canonical indexes:

- [Lavish phone access](tools/lavish/SPEC.md) serves the
  [n2l field guide](presentations/n2l-explorer.html) privately through Tailscale,
  with explicit session ownership and optional feedback listening.

- [Presentations](presentations/README.md) includes the
  [nand2linux UART presentation](presentations/uart-tour.html), covering
  host software, FPGA routing, the five operating modes and file transfers.
  Open the HTML in a browser for slides and interactive route highlighting.
- [Screen showcase](showcase/README.md) tracks five project destinations,
  existing real media/placeholders and pending screenshot/GIF requirements.
- [Project architectures](project/architecture.md) compares the five FPGA
  destinations, software/tool stacks, shared foundations and implemented
  checkpoints without treating target requirements as delivery evidence.
- [Repository ownership](ownership.md) identifies the authority for each kind
  of fact.
- [Root layout](project/root-layout.md) defines where tracked and generated
  content belongs.
- [Best Known Methodologies](bkm) define repository-wide RTL, DV, DevOps,
  FPGA, and wiki practice.
- [nand2tetris specifications](src/nand2tetris) define the Hack ALU/CPU
  checkpoint; the complete Tetris/compiler/minimal-RTOS destination remains
  unimplemented with ISA/software choices unresolved.
- [nand2mario specifications](src/nand2mario) define its source lineage,
  core boundary, system composition, provenance, and verification tiers.
- [nand2doom architecture](src/nand2doom) defines the 25 MHz RV32IM Doom
  platform, its memory and display systems, I/O, software boundary, and
  verification milestones.
- [nand2linux architecture](src/nand2linux) defines the single `n2l_`
  RV32IMA Linux implementation (12.5 MHz DE10-Lite board profile), its
  composition and verification. Per-commit IPC/FPS history:
  [interactive n2l performance dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/).
- [nand2fabric architecture](src/nand2fabric/README.md) owns the RISC-V
  processor/router mesh destination and unresolved distributed-demo choices;
  shared common composition is infrastructure, not mesh delivery.

Product specifications are added with the implementation that first needs
them. Do not create speculative inventories or empty specification
trees.
