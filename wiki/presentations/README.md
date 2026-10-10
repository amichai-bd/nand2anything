# Presentations

Open these standalone HTML presentations in a browser. They work offline;
linked specifications remain the source of truth.

- [nand2linux field guide](n2l-explorer.html): responsive phone/desktop landing
  page for architecture, performance evidence, LOC/source files and delivery.
  Dated source snapshot with pinned references and clearly marked current
  GitHub navigation. No scripts or remote assets. See [private Lavish phone
  access](../tools/lavish/SPEC.md) for the retained review surface.

- [nand2linux UART](uart-tour.html): software, FPGA routing, operating modes,
  VGA/keyboard and file transfers. Use the arrow keys or slide menu to navigate.
- [nand2linux hardware — simple view](n2l-hardware-simple.html): static block
  diagrams and short CPU/memory/UART explanations. Opens without JavaScript
  or the repository; suitable for saving from an email attachment. Architecture
  owners: [platform](../src/nand2linux/platform/HAS.md) and
  [host bridge](../src/nand2linux/hostbridge/HAS.md).
- [nand2linux — every module instance](n2l-hardware-all-instances.html): complete
  static block diagrams, one box per instance (135 board / 101 simulation),
  with full path indexes. No JavaScript or checkout required. Nested boxes show
  RTL hierarchy, not pin connectivity; vendor internals remain opaque. Derived
  from the [canonical RTL model](../src/nand2linux/rtl-diagram/README.md).
