# nand2mario memory verification plan

## Memory map target

`n2m_memory` is a deterministic cocotb test on the public ports of the
responder (bus request/response, peripheral port, `interrupt_enable_o`, ROM
load port) using Verilator 5.052 through the repository builder at the 25 MHz
clock contract. The oracle is the independent Python
[memory-map model](../../../../src/nand2mario/dv/memory/memory_model.py)
written from [HAS.md](HAS.md); it never reads the RTL. The bench samples
every value in the read-only phase before a rising edge, exactly what the CPU
samples at that edge, and plays the peripheral with a programmable delay,
data and fault. Seed 47 is the registry default; the random phase prints and
accepts any seed.

Definedness rule: store bytes have no power-up or reset value
([HAS](HAS.md#bus-protocol-and-latency)), so the bench first fills every
ROM, VRAM, WRAM, OAM and HRAM word with seeded nonzero garbage through the
simulator hierarchy before the first edge. The model marks a store byte
*defined* only after the load port (ROM) or a bus write (RAM) established it.
A read of a defined byte must return the model's value; a read of an
undefined byte checks only protocol and latency, is counted, and asserts
nothing about the value. The test therefore cannot pass by relying on the
simulator's default zeros, and it never asks the RTL for a reset of storage.

Checks, in order:

- ROM load port: a seeded 32 KiB image is loaded, the first 256 bytes while
  `reset_i` is high, then read back at `$0000`, `$0001`, `$00FF`, `$0100`,
  `$3FFF`, `$4000`, `$7FFE` and `$7FFF` with exactly one edge of latency.
- ROM write-ignore at both ends, each still answered exactly once.
- Every region boundary (first and last address of all ten regions): a write
  followed by a read, compared with the model so stores keep the byte while
  ROM, absent cartridge RAM, the unusable window and the default peripheral
  do not; interior absent/unusable addresses read `$FF`.
- Echo aliasing in both directions and at both window ends (`$C000`/`$E000`,
  `$DDFF`/`$FDFF`, `$C5A5`/`$E5A5`), and no alias for `$DE00`.
- IE: five values including all eight bits read back unchanged while
  `interrupt_enable_o` shows bits `[4:0]`; HRAM ends `$FF80`/`$FFFE` do not
  disturb it.
- OAM and VRAM end bytes; a write to `$FEA0` does not alias OAM.
- PPU VRAM read port: both VRAM end bytes and a byte written by the CPU read
  back through port B with next-cycle valid, and valid falls without a read.
- PPU blocking: with `vram_blocked_i` high a VRAM read returns `$FF` with
  latency one and a VRAM write is dropped while OAM and WRAM stay reachable;
  the same for `oam_blocked_i` and OAM; lifting each level shows the stores
  unchanged.
- Peripheral port: the forwarded request equals the held CPU request for
  `$FF00` and `$FF7F`; read data passes through; a write reaches the
  peripheral; a responder that waits three cycles yields latency four; a
  peripheral fault is passed to the CPU; an idle bus never forwards.
- One response per request: after each sampled response the bench withdraws
  and checks that no response or forward appears for a random 0-2 idle edges.
- Reset while a request is pending drops the response, clears IE and keeps
  WRAM and ROM contents.
- 600 seeded random reads and writes over the whole address space (half on 32
  hot addresses, all written first) against the model, with random access
  kinds and idle gaps; fewer than 150 of the reads may land on undefined
  bytes so most reads compare values.

Run:

```sh
python3 tools/build/build.py test n2m_memory
python3 tools/build/build.py test n2m_memory --seed <n>
```

The RTL's own assertions (`request_held`, `request_matches_held`,
`io_response_requested`, `*_read_served`) are active and fatal; a protocol
violation by the bench or the design ends the run.

## Consistency unit test

[`test_memory_map.py`](../../../../src/nand2mario/tools/tests/test_memory_map.py)
checks that the RTL package constants, the Python model's regions and the
software placement facts in `cfg/cpu-software.json` agree, that the model's
regions tile the address space, and that the model's alias, read-only and
open-bus rules hold. It runs with the other project tool units:

```sh
python3 -m unittest discover -s src/nand2mario/tools/tests
```

## System smoke

The composed [`n2m_system`](../system/DV.md) smoke executes a local program
against the memory map with the real timebase and checks an exact memory
signature; it is the integration consumer of this block.

## Substrate targets

The deterministic cocotb tests use Verilator 5.052 through the repository
builder at the configured 25 MHz system-clock contract. Both fixtures use a
32-bit, 16-word instance so all four byte enables are observable. Seed 41 is
recorded even though the initial test is directed.

`n2m_dual_port_ram_single` checks:

- reset suppresses both valid outputs without initializing storage;
- full-word port-A write/read and one-request-edge read validity;
- partial-byte merging followed by readback, and all-lane write-first
  same-port read/write behavior;
- read-first port-B data on a same-edge mixed-port collision;
- data and valid hold/update behavior; and
- memory preservation across reset.

`n2m_dual_port_ram_dual` uses a 40 ns A clock and a deliberately asynchronous
56 ns B clock. It checks independent B reads, allowed different-address
read/write overlap, partial-byte merging observed after transfer, and
B-domain reset without clearing storage.

`n2m_dual_port_ram_dual_collision_fail` deliberately presents overlapping A
write and B read requests to one address. Acceptance requires the command to
fail because `dual_clock_collision_a` or `dual_clock_collision_b` fires; a
testcase timeout or Python-only failure is not equivalent evidence.

`n2m_dual_port_ram_reset` presents a full-lane write and reads on both ports
while both resets are asserted, then checks that valid fell, data held, the
write never reached the array, and a later disabled read holds data while its
valid falls. It is the directed proof that the register/memory-port split
preserved the reset contract rather than merely renaming tokens.

`n2m_partial_read_write_fail` deliberately combines a port-A read with a
partial write. Acceptance requires the `a_read_write_all_lanes` assertion to
reject the unsupported collision.

All positive compiles must be warning-clean. Generated binaries, XML, and logs
remain below the issue worktree's `workdir/`.

Run:

```sh
python3 tools/build/build.py test n2m_dual_port_ram_single
python3 tools/build/build.py test n2m_dual_port_ram_dual
python3 tools/build/build.py test n2m_dual_port_ram_reset
python3 tools/build/build.py test n2m_dual_port_ram_dual_collision_fail # expected failure
python3 tools/build/build.py test n2m_partial_read_write_fail # expected failure
```

## Limits

These tests prove the portable functional contracts, not Quartus block-memory
selection, initialization files, timing closure, or safe transfer of ownership
between unrelated domains. The memory map test drives the PPU
blocking levels directly; their timing is owned by the
[video DV plan](../video/DV.md). DMA, banking and peripheral registers
arrive with their subsystems and attach through the documented ports.
