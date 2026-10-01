# nand2doom coherent frame capture requirements

## Purpose

Capture one completed gameplay framebuffer and its demonstrably matching
RGB444 palette through the existing N2D1 endpoint. The sole authorized operator
uses the tool after loading the exact capture-enabled Doom image. Capture
pauses game execution; VGA and the hardware clock continue running.

## Requirements

- Retain exactly 64,000 row-major 320x200 indices and 256 little-endian u32
  RGB444 entries. Partial data, boot/title/wipe intermediates, inactive palette
  readback, and uninitialized firmware are not successful captures.
- Firmware proves the completed gameplay boundary and known displayed palette,
  lets a complete stable raster finish, then parks until explicit release.
- One existing N2D1 Client and serial handle own the operation. Bounded commands
  use maintained Halt for coherent cache access. No retries or speculative
  cleanup follow uncertain transport failures.
- Require the same client's N2B2 capabilities after running identity Ping and
  before Halt. Read pixels/shadow in exactly 17 CRC32-validated bulk exchanges;
  unsupported endpoints fail without fallback. Small mailbox/control commands
  retain their N2D1 encoding.
- Bind addresses and identity to the exact builder manifest/ELF/binary. Native
  Windows needs only Python's standard library and local repository modules for
  planning, plus optional pyserial for an explicitly requested live operation.
- Bound a whole capture, including release acknowledgement, to 120 seconds.
  Record the operator's prior-clock-history assumptions and actual firmware
  sample-generation witnesses. Never imply that a resumed CPU repairs a missed
  counter period.
- Write fresh ignored `workdir/` artifacts and provenance. The separate
  [offline decoder](../n2d-frame-decode/SPEC.md) owns PNG/GIF reconstruction.

## Exclusions

This tool does not discover hardware, load images, reset CPUs, program devices,
commit palettes, inject input, access cameras, or publish media. It does not
prove physical VGA electrical/sync correctness or native gameplay frame rate.
Physical operation and README media acceptance remain the firstmate's phase
of issue #68. Simulation is independent evidence, never a physical capture.

- [Protocol and CLI](SPEC.md)
- [Firmware contract](../../src/nand2doom/software/HAS.md#coherent-capture)
