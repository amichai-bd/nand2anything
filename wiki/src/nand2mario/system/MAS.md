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

## Current `n2m_system` structure

`n2m_system` is pure structure plus one tie-off block:

- `u_timebase` → `machine_cycle_enable` → `u_cpu`.
- `u_cpu.request_o` → `u_memory.request_i`; `u_memory.response_o` →
  `u_cpu.response_i`. The memory's one-edge registered response means the
  CPU's early-response buffer, not a stall, absorbs the latency; the machine
  enable arrives 23 or 24 edges apart, so no instruction is stretched.
- `u_memory.interrupt_enable_o` → `u_cpu.interrupt_enable_i`.
- `u_memory.io_request_o` → default responder → `u_memory.io_response_i`.
  The responder is an `always_comb` that mirrors `io_request.valid` into
  `io_response.valid` with `read_data = $FF` and `fault = 0`. It is replaced
  by the peripheral mux when the first register-mapped subsystem attaches.
- The ROM load port and the CPU observation/status ports pass straight
  through.

The composition owns no registers of its own. Every block consumes the same
`clk_i` and `reset_i`; there is no second clock domain, generated clock or
clock gate. Verilator elaborates the composition with no combinational loop
(the memory's held-request design guarantees this; see the
[memory MAS](../memory/MAS.md#request-pipeline)).

## Integration rules

Each subsystem publishes its interface and focused regression before a
dependent subsystem consumes it; the packetized host/load interface is
published before the cartridge loader consumes it. One full-system simulation
target and one maintained DE10-Lite top exist rather than per-subsystem proof
wrappers.

Generated artifacts live below `workdir/`. No subsystem may make a test pass
by weakening another stage's contract or creating a parallel copy of a common
fact.

## Source ownership

- [System top](../../../../src/nand2mario/rtl/system/n2m_system.sv)
- [System smoke test](../../../../src/nand2mario/dv/system/test_system.py)
  and [its program](../../../../src/nand2mario/sw/system/memory_smoke.asm)
- [Regression preparation](../../../../src/nand2mario/tools/system_regression.py)
