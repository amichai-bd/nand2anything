# nand2mario memory substrate verification plan

## Targets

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

These tests prove the portable functional contract, not Quartus block-memory
selection, initialization files, timing closure, or safe transfer of ownership
between unrelated domains. Those require the consuming integration and later
DE10-Lite synthesis issues.
