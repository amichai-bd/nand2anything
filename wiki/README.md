# Wiki

The wiki owns current roadmaps, requirements, architecture, specifications,
DV plans, FPGA notes and decisions, linking to source and tests rather than
repeating them. The [wiki BKM](bkm/bkm_wiki.md) owns the page set and word
budgets. The browsable site (tabs, search, dark mode) is at
<https://amichai-bd.github.io/nand2anything/>, built per the
[wiki site SPEC](tools/wiki-site/SPEC.md) from
[`cfg/wiki_nav.json`](../cfg/wiki_nav.json).

| Start here | Owns |
| --- | --- |
| [Project architectures](project/architecture.md) | The five destinations, shared foundations and each project's implemented checkpoints and status |
| [Repository ownership](ownership.md) | Which document is the authority for each kind of fact |
| [Root layout](project/root-layout.md) | Where tracked and generated content belongs |
| [Best Known Methodologies](bkm/README.md) | Repository-wide RTL, DV, DevOps, host, FPGA and wiki practice |
| [Screen showcase](showcase/README.md) | Real media and placeholders per destination, with provenance |
| [Performance history](perf-history/README.md) | Per-PR n2l performance records; [interactive dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/) |
| [Presentations](presentations/README.md) | HTML decks, including the [UART tour](presentations/uart-tour.html) (host software, FPGA routing, five operating modes, file transfers) |
| [Lavish phone access](tools/lavish/SPEC.md) | Private Tailscale access to the [n2l field guide](presentations/n2l-explorer.html), with session ownership and optional feedback |

Project specifications: [nand2tetris](src/nand2tetris/README.md),
[nand2mario](src/nand2mario/README.md), [nand2doom](src/nand2doom/README.md),
[nand2linux](src/nand2linux/README.md) and
[nand2fabric](src/nand2fabric/README.md); the architecture page states what
each has delivered. Specifications arrive with the implementation that first
needs them; no speculative inventories or empty trees.
