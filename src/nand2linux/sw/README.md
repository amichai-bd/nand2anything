# Linux software ownership

This project contains its boot firmware, linker scripts, DTS, runtime helpers,
Linux console driver, userspace display exporter and distinct flat/display/cached
Buildroot recipes. [third_party](third_party/README.md) contains pinned public
OpenSBI, Buildroot, kernel, userspace and build-dependency inputs with licenses.
Project host tools and tests live in `../tools/`. [demos](demos/README.md)
holds the original 80x30 terminal demos (spinning torus, glyph rain) built
and run through the console TUI's Build/Upload/Run workflow (#109).
[dropbox](dropbox/README.md) is the one directory the console's Host files
section lists: files there are sent to Linux as is or compiled and sent.
[dma_probe](dma_probe/README.md) holds the 4 KiB UART-marker firmware that
witnesses CPU release in physical `/dma-probe` runs.

Source availability, a successful build and a physical run are separate gates.
Existing evidence remains bound to its original source/artifact hashes;
documentation normalization is not a new execution.
