# nand2mario system microarchitecture

## Composition

The CPU and DMA masters reach explicit project memory services. Internal
stores are local; cartridge and external storage are reached through bounded
arbiters. Timer, interrupt, joypad, serial, PPU, APU, and snapshot registers
are explicit address-map endpoints. The UART host protocol sits above the
common byte PHY and cannot silently bypass documented permissions or
arbitration.

The PPU produces Game Boy pixel/frame events. A project-owned frame bridge and
RAM transfer complete frames to the display side; common VGA timing owns only raster
counters and sync events. Frame ownership and any multi-bit clock crossing use
an explicit handshake or memory contract, never a scalar synchronizer.

The SDRAM controller, flash abstraction, and boot copier remain project-owned.
Vendor flash/PLL/memory IP is isolated in the synthesis wrapper and has an
owned Verilator model where simulation needs the behavior.

## Integration rules

Each subsystem publishes its interface and focused regression before a
dependent subsystem consumes it; the packetized host/load interface is
published before the cartridge loader consumes it. One full-system simulation
target and one maintained DE10-Lite top exist rather than per-subsystem proof
wrappers.

Generated artifacts live below `workdir/`. No subsystem may make a test pass
by weakening another stage's contract or creating a parallel copy of a common
fact.
