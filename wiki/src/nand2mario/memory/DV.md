# nand2mario memory verification

## Memory map target

Target `n2m_memory`: cocotb on the public ports, Verilator 5.052, seed 47.
The independent [model](../../../../src/nand2mario/dv/memory/memory_model.py)
is the oracle; the bench plays the peripheral (delay, data, fault) and the
cartridge (ready and response delays over a byte store).

**Definedness.** Stores start as seeded garbage (MEM-R6); a byte is
*defined* after a bus write, and undefined reads check protocol and latency
only.

```sh
python3 tools/build/build.py test n2m_memory [--seed <n>]
```

| Requirement | Check |
| --- | --- |
| Cartridge port, MEM-R3 | ROM reads at `$0000`, `$0001`, `$00FF`, `$0100`, `$3FFF`, `$4000`, `$7FFE`, `$7FFF` forwarded live (fetch kind) from acceptance with one-edge latency; ROM writes forwarded with data; ready after three edges plus response two later gives latency five with the request held; slow write and stalled RAM read alike. |
| Map | First and last address of all ten regions: write then read against the model; unusable and default peripheral do not keep bytes; interior unusable reads `$FF`; interior cartridge RAM forwarded. |
| Echo | Both directions at `$C000`/`$E000`, `$DDFF`/`$FDFF`, `$C5A5`/`$E5A5`; `$DE00` unaliased. |
| IE | Five values read back in full, `interrupt_enable_o` shows `[4:0]`; HRAM ends do not disturb it. OAM, VRAM end bytes; `$FEA0` does not alias OAM. |
| PPU ports | VRAM and OAM end bytes and CPU-written bytes read via port B with next-cycle valid; valid falls without a read. |
| DMA port | Bytes at both OAM ends and one under OAM blocking read back via CPU and PPU. |
| Blocking | `vram_blocked_i`: VRAM read `$FF`, latency one, write dropped, OAM and WRAM reachable; same for `oam_blocked_i`; stores unchanged after lifting. |
| Peripheral | Forwarded request equals the held one for `$FF00`, `$FF7F`; data passes; write arrives; three-cycle responder gives latency four; fault passes; idle never forwards. |
| MEM-R4 | After each response, no response or forward for a random 0-2 idle edges. |
| MEM-R6 | Reset while pending drops the response, clears IE, keeps WRAM; reset while a stalled cartridge waits leaves nothing behind. |
| Random | 600 accesses (half on 32 pre-written hot addresses), random kinds, gaps, ready delays 0-3, response delays 1-3; under 150 undefined reads; at least 100 cartridge accesses including latency 1 and at least 5. |

[`test_memory_map.py`](../../../../src/nand2mario/tools/tests/test_memory_map.py)
checks that RTL package constants, model regions and `cfg/cpu-software.json`
agree, that regions tile the space, and the alias, ROM-only write-ignore and
open-bus rules: `python3 -m unittest discover -s src/nand2mario/tools/tests`.
The [`n2m_system`](../system/DV.md) smoke is the integration consumer.

## Substrate targets

Deterministic cocotb, Verilator 5.052, 25 MHz contract; 32-bit, 16-word
instances so four lanes are observable; seed 41 recorded. Positive compiles
are warning-clean.

| Target | Checks |
| --- | --- |
| `n2m_dual_port_ram_single` | RAM-R5 reset suppresses valid without initializing; full-word A write/read and one-edge validity; RAM-R2 partial merge and all-lane write-first; RAM-R3 read-first B collision; RAM-R1 hold: A data through a write-only request and idle edges, B data while A rewrites, bypassed read/write holds after, back-to-back reads update every edge; memory kept across reset. |
| `n2m_dual_port_ram_dual` | 40 ns A, asynchronous 56 ns B: independent B reads, different-address overlap, partial merge after transfer, B reset keeps storage. |
| `n2m_dual_port_ram_dual_collision_fail` | RAM-R4: must fail on `dual_clock_collision_a` or `_b` (a timeout or Python-only failure is not evidence). |
| `n2m_dual_port_ram_reset` | Full-lane write and both reads under reset: valid falls, data holds, the write never lands, a later disabled read holds data. |
| `n2m_partial_read_write_fail` | RAM-R2: must fail on `a_read_write_all_lanes`. |

```sh
python3 tools/build/build.py test n2m_dual_port_ram_single
python3 tools/build/build.py test n2m_dual_port_ram_dual
python3 tools/build/build.py test n2m_dual_port_ram_reset
python3 tools/build/build.py test n2m_dual_port_ram_dual_collision_fail # expected failure
python3 tools/build/build.py test n2m_partial_read_write_fail # expected failure
```

## ASIC backend

The [ASIC backend](HAS.md#asic-backend) runs over the portable
`n2a_sync_ram_wt` as the behavioral SRAM model, and over its IHP backend
with the DV macro model.

| Target | Checks |
| --- | --- |
| `n2m_dual_port_ram_shared` | 8192 x 8 shared path, seed 584, 20,000 edges: every edge's valids and data equal an independent model of the portable contract. Directed: a write posted under a port-B burst, read-first on its edge, forwarding to later burst reads of its address, retirement, write-first same-port read/write; reset keeps a posted write: under `reset_b_i` with port B still reading and port A sweeping zeros (the boot clear) the posted byte and every clear byte land, and under `reset_a_i` alone with a port-B burst the posted byte is forwarded and retires (both backdoor-checked). Random: port-B bursts of 1-5 edges over eight hot addresses, port-A reads and writes under the sharing rule; final store contents. Disabling forwarding fails it; the earlier `pend_q` reset (dropping a posted write) fails the reset check. |
| `n2m_dual_port_ram_shared_ihp` | The same test over `n2a_sync_ram_wt_ihp.sv` and the DV `RM_IHPSG13_1P_4096x16` model (two bytes per row): the macro mapping the chip uses. |
| `n2m_system_asic_ram`, `n2m_system_background_asic_ram`, `n2m_system_objects_asic_ram` | The [smoke, background and objects](../system/DV.md) targets unchanged except the ASIC backend: the CPU oracle, frame renderer and signatures pass with VRAM and WRAM on the shared store and every sharing assertion live. |

```sh
python3 tools/build/build.py test n2m_dual_port_ram_shared
python3 -m src.nand2mario.tools.system_regression --program system_background_asic_ram \
  --output workdir/<fresh>/out --workdir workdir/<fresh>/sim
```

Blocking-level and DMA timing belong to the [video](../video/DV.md) and
[DMA](../dma/DV.md) plans.
