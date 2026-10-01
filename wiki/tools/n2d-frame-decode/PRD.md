# nand2doom offline frame decoder requirements

## Outcome

Convert supplied framebuffer/palette byte snapshots into exact PNG images and a
small sampled GIF for inspection and eventual documentation. This tool supports
the physical showcase without acquiring data or deciding whether it is genuine
hardware evidence.

## Users and boundaries

A capture operator supplies complete coherent frame/palette pairs and explicit
playback durations. The decoder accepts the existing
[indexed video format](../../src/nand2doom/video/HAS.md#framebuffer-and-palette),
preserves every pixel and sample, and fails on malformed input. It must not open
serial, import firmware, access the board, fetch game assets, modify a README,
or label a successful decode as physical acceptance.

The caller owns active-palette identity, complete-frame synchronization and
SOF/firmware/input provenance. Palette MMIO reads the inactive bank; merely
dumping it is not proof of the displayed colors. A CPU halt may also freeze a
partially drawn frame.

## Acceptance

- Exactly 64,000 row-major indices and 256 little-endian RGB444 words per frame.
- Lossless deterministic PNGs and an animated GIF using frame-local palettes.
  Even identical adjacent samples retain their individual durations/order.
- Finite input/output bounds, fail-closed validation, explicit sampled durations
  rather than claims about measured game frame rate.
- A non-mutating dry-run and fresh workdir-only output directory, with hashes
  identifying input bytes and generated images.
- Hardware-free tests for format boundaries, exact RGB roundtrip, palette
  changes, repeated frames, determinism and CLI safety.

See the [SPEC](SPEC.md) for commands and precise limits. Curating and publishing
README media, obtaining snapshots and physical VGA/camera validation belong to
the capture workflow, not this decoder.
