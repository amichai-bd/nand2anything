# nand2mario system microarchitecture

## Composition

The CPU and DMA masters reach explicit project memory services. Internal
stores are local; cartridge and external storage are reached through bounded
arbiters. Timer, interrupt, joypad, serial, PPU, APU, and snapshot registers
are explicit address-map endpoints. The UART host protocol sits above the
common byte PHY and cannot silently bypass documented permissions or
arbitration.

The PPU produces Game Boy pixel/frame events. A project-owned frame bridge and
RAM transfer complete frames to the display side; common #9 owns only raster
counters and sync events. Frame ownership and any multi-bit clock crossing use
an explicit handshake or memory contract, never a scalar synchronizer.

The SDRAM controller, flash abstraction, and boot copier remain project-owned.
Vendor flash/PLL/memory IP is isolated in the #56 synthesis wrapper and has an
owned Verilator model where simulation needs the behavior.

## Integration order

The canonical sequence is the ordered table in the
[migration manifest](../migration.md), not numeric issue order. Each stage
publishes its interface and focused regression before a dependent stage
consumes it; specifically, #50 publishes the host/load interface before #48
integrates the cartridge loader. #54 is the only initial full-system
simulation target; #56 creates one maintained DE10-Lite top rather than
preserving every legacy proof wrapper.

Generated artifacts live below `workdir/`. No subsystem may make a test pass
by weakening another stage's contract or creating a parallel copy of a common
fact.
