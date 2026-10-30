# PS/2 keyboard input verification

## Strategy

Python oracles ([`ps2_model.py`](../../../../src/nand2linux/dv/input/ps2_model.py)
queue/transaction model, [`ps2_bus_model.py`](../../../../src/nand2linux/dv/input/ps2_bus_model.py)
legality model) score Verilator fixtures through public ports; the driver is
compiled natively against fake input/MMIO boundaries. Linux targets live in
[`src/nand2linux/cfg/targets.json`](../../../../src/nand2linux/cfg/targets.json),
the two receiver contracts in the shared [`cfg/targets.json`](../../../../cfg/targets.json).
None of this is kernel execution, physical keyboard→VT delivery (unproven; no
attached-keyboard test is claimed) or board timing evidence; the
[image003 qualification](../../../tools/n2l-linux/SPEC.md#image003-diagnostic-disposition)
separately records the kernel and driver build.

```sh
python3 tools/build/build.py test n2a_ps2_rx_contract      # also _12m5
python3 tools/build/build.py test n2l_ps2_contract
python3 tools/build/build.py test n2l_ps2_bus_contract
python3 tools/build/build.py test n2l_ps2_soc_fault
python3 -B -W error -m unittest src.nand2linux.dv.input.test_ps2 \
  src.nand2linux.dv.input.test_ps2_bus src.nand2linux.dv.input.test_ps2_soc_fault
python3 -B -Werror -m unittest src.nand2linux.tools.tests.test_ps2_driver
```

## Test map

| Requirement | Test |
| --- | --- |
| PS2-R1, PS2-R2 | `n2a_ps2_rx_contract`, `_12m5`, `n2l_ps2_contract`; offline queue model |
| PS2-R2..R5 | [`n2l_ps2_bus_contract`](#canonical-bus-contract-n2l_ps2_bus_contract) |
| PS2-R3 | [`n2l_ps2_soc_fault`](#whole-soc-precise-faults-n2l_ps2_soc_fault) |
| PS2-R5, CPU consumer | [`n2l_software_console`](#cpu-software-consumer-n2l_software_console) |
| PS2-R6 | [Driver regression](#linux-driver-state-regression), [console teardown](#persistent-console-relay-teardown) |
| PS2-R7 | [`n2l_jtag_keyboard_contract`, `n2l_jtag_host_session`](#jtag-and-physical-input-composition) |

## Offline checks

The queue model covers all byte/error combinations, raw prefixes,
full/pop/push/drop-new, draining, disable/CONTROL priority, timeout diagnostics
and clock rounding (2500 clocks at 12.5 MHz, 5000 at 25 MHz for 200 µs) and
accepts a clock-activity event from each settled falling edge. The legality
model enumerates every word offset, shift, width, atomic, PTE and
reserved-bit shape with its mcause. The SoC program test pins its encodings and
cycle budget; `ProgramTests` derive the unmapped probe from
`cfg/memory_map.yaml` (no region may contain `0x2000_0300`; `0x2000_0200` must
be `n2l_mailbox`).

## Isolated contracts

`n2a_ps2_rx_contract`, `n2a_ps2_rx_contract_12m5` and `n2l_ps2_contract`:
public ports, seed 74, 1ns/1ps, 250000 cycles, 120 s, 40 or 80 ns period,
1/7/19 ns asynchronous pin phases. The [common receiver DV](../../common/ps2/DV.md)
owns the receiver matrix; the `public_port_fifo` matrix covers response stalls,
all 15 non-full CONTROL strobes, reserved bits, unchanged diagnostics on
invalid writes, clear-activity, full simultaneous stop/pop, pointer wrap,
tagged frames, reset/disable/abort at every partial-frame phase, the
stop/CONTROL matrix and the held-valid case (zero pops while ready is low, two
pops for two ready cycles). These three have not run in this registry.

## Canonical bus contract (`n2l_ps2_bus_contract`)

[`n2l_ps2_bus_fixture`](../../../../src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv)
holds the product `n2l_bus`, `n2l_plic` and `n2l_ps2` under a core-protocol
player (Q102H checks, Q103H request with `ready_Q103H`, Q105H response after two
advancing edges), the host port, PS/2 pins, a UART source-1 stimulus and both
PLIC contexts, at 12.5 MHz (80 ns, 1ns/1ps, seed 74, 120000 cycles, 180 s).
[`test_ps2_bus.py::ps2_bus_contract`](../../../../src/nand2linux/dv/input/test_ps2_bus.py), in order:

1. Reset state; the Q102H legality matrix (all offsets, shifts,
   read/write/reserved/narrow/atomic/PTE shapes, window edges; RAM/UART/PLIC
   not faulting) against the oracle with no pop or diagnostic change.
   `0x20000100` (warm reset) returns tied-zero data without error or PS/2
   request; `0x1ffffffc`, `0x20000300` and `0x20001000` fault.
2. Enable; `1C F0 1C E0 75 E0 F0 75` to a full FIFO; in-order drain with the
   level dropping on the last pop; defined empty read.
3. One-shot acceptance: a DATA request held across a five-cycle stall is
   accepted once; a back-to-back request pops a second byte.
4. STATUS keeps activity bit 11: `0x802` after draining, `0x809` disabled with
   one byte, 2 after clear_errors or cold reset, `0xc02` for an incomplete
   frame (activity and timeout, empty FIFO).
5. Host DATA/STATUS/CONTROL answer ERROR without pop or enable change while the
   PLIC answers; parity/stop tags, sticky diagnostics, `clear_errors`; nine
   bytes overflow, ninth dropped.
6. PLIC source 2 priority/enable/threshold, claim 2, no re-interrupt in
   service, re-pending while nonempty, disable masking with the byte kept,
   UART source 1 claiming 1 unaffected; reset cancelling a posted response.

Every read compares with the model's status and head; the fixture restates the
SoC handshake assertions.

**Lint controls.** [`n2l_ps2_bus_lint.v`](../../../../src/nand2linux/dv/input/n2l_ps2_bus_lint.v)
is listed first and carries the package/bus/PLIC exemptions the unit and halt
controls record (both path forms), plus six exact `UNOPTFLAT` subjects under
`n2l_ps2_bus_fixture`: `clint_req_o`, `vga_req_o`, `host_clint_req_o`,
`host_vga_req_o`, `warm_reset_req_o`, `host_warm_reset_req_o`. Each is a packed
public silence-witness output whose `wr_en`/`lane_wr_en` derive only from
inputs (no bit-level cycle). The wrapper keeps all 46 ports;
`n2l_ps2_bus_dut.sv` precedes the fixture, each module in its own file; no
`DECLFILENAME` exemption. One `SYNCASYNCNET` subject,
`n2l_ps2_bus_fixture.reset_i`, is controlled by full message and path: its
sites are the peripheral `N2A_DFF_ARST_VAL` reset and the fixture assertion's
`disable iff(reset_i)` (DV bookkeeping, no board reset approval).
`test_ps2_bus_lint.py` binds the rationale to exact bytes, target membership,
messages and extracted field dependencies and rejects feedback, path, net and
message mutations. The uncontrolled inventory has 303 subjects; a source change
needs fresh strict inventory and behaviour. Injection stays idle in this
fixture.

## Whole-SoC precise faults (`n2l_ps2_soc_fault`)

Over the `n2l_halt_fixture` closure (public ports, SDRAM model, 25 MHz, seed 85,
control file first, `max_cycles = (SDRAM_POWERUP_CYCLES + 1500) + 3000 + 8 = 9508`,
asserted), a literal-word RV32IMA program
([`test_ps2_soc_fault.py`](../../../../src/nand2linux/dv/input/test_ps2_soc_fault.py))
with an mepc+4 handler runs legal `lw STATUS` (2), `sw CONTROL 1`,
`lw CONTROL` (1), then `lb DATA`, `lh STATUS`, `lw DATA+1`, `sw DATA`,
`sb CONTROL`, `sw CONTROL 8`, `lw +0x58`, `amoswap.w CONTROL`, `lw +0x300`,
`lw +0xfc`, plus legal `lw DATA` (0) and `lw +0x100` (warm CAPABILITY
`0x57520100`, no pop). Required: causes `5 5 4 7 7 7 5 7 5 5` at the expected
PCs, legal values, no memory transaction on a trap and exactly four word
transactions into the window. Recorded pass: seed 85, 209740 ns.

## CPU software consumer (`n2l_software_console`)

An opt-in public-pin wrapper enables PS/2 on the halt/SDRAM composition
(defaults keep it idle). A literal 72-word image sets up text/font words and
byte-lane text updates, enables PS/2 and source 2, then reaches a marker; debug
halt must acknowledge within 16 NOPs, before any DATA read. Six serial frames
are then injected; software checks STATUS, claims source 2, drains six bytes in
order, completes, checks no pending claim, clears activity and writes a byte to
text RAM; a held host READ checks the cached signature. The decoder compares
every PC, instruction, destination/value, privilege, absence of CSR/traps and
all 26 memory effects.

Budget at 25 MHz: half-bit 1000 clocks; six frames 132096 clocks; startup 6500,
execution 7800, two halt bounds of 220, READ 200 and overhead give 147053
cycles, seed 74, 120 s. Recorded pass: 137566 cycles, 71 retirements, 26
effects, bytes `1c f0 1c e0 75 f0`, source 2, signature `0x600d0074`.

Warnings: 227 (200 subjects), not lint PASS; 199 match the halt control, and a
software-only companion matches the reset net
`n2l_software_console_fixture.u_fixture.u_n2l_soc.rst_func_i` (sites
`n2l_ps2.sv:114` asynchronous reset and `n2l_soc.sv:867` `$past(!rst_func_i)`).
The wrapper declares 1ns/1ps. The target guard binds the halt closure plus its
own control and wrapper and rejects widening and drift. Default halt, ROM and
G2 elaborations keep their accepted 227/200 inventories.

## Linux driver state regression

`test_ps2_driver` compiles the real driver tables, decoder, IRQ and
open/close functions (compile cap 5 s, run 2 s, no SDK/HDL/device): plain and
extended make, repeat value 2, break and orphan break, held modifier/key
release on tagged errors, overflow/parity/frame/timeout discard, prefix/Pause
reset, fresh make after error, unknown-code non-release, activity non-error,
close/open and a stale IRQ after close. The input boundary models Linux
6.12.109's 0/1 versus repeat-2 filtering. Mutants that must fail: booleanized
repeat, omitted release, stale IRQ admission, each on a harness assertion
(exit 3, never a SIGABRT crash or host core dump). Locking is source-reviewed; SMP
races are not tested.

## Persistent console relay teardown

`test_console_input.py` runs host-built console, peer, relay and workbench
binaries for live and workbench relays: fault a session, send its owner-bound
STOP, observe END status 1 and shell status 1, then deliver VT input to the
same boot shell; incomplete END never releases keyboard ownership. With relay
diagnostics enabled the workbench test verifies a bounded private file, full
transfer metadata, frozen first-fault metadata, observed STOP and the nonzero
result; disabled diagnostics write nothing; the cache and Buildroot staging
include the diagnostic header.

## JTAG and physical input composition

`n2l_jtag_keyboard_contract` (25 MHz) runs the common endpoint
([common DV](../../common/jtag/DV.md)) with the real `n2l_ps2`, receiver,
FIFO and MMIO through public pins (`test_jtag_keyboard.py`, extending the
common `Bench`):

- Ordered Set-2 bytes, exact accepted/refused replay, serial reception and
  parity tags, full FIFO, partial and zero refusal.
- IR0/3 bypass, IR2 status without submit, IR change aborting a scan,
  short-scan rejection, the hub's late TDI leaving command and status intact.
- Malformed framing and wrong sequence failing closed, sequence wrap,
  busy-submission refusal, stopped TCK while input continues.
- CONTROL collisions at prefixes 0..3 (enable, disable, clear FIFO, clear
  diagnostics); a stop-edge collision gives physical priority; a full-FIFO pop
  accepts one byte and returns the old head; reset at each prefix with stopped
  TCK permits only a fresh sequence 0.

Acceptance is checked at the sink handshake and by draining DATA. UART bridge
tests reject the keyboard opcode while preserving the other transports.
`n2l_jtag_host_session` runs the Python host session against this fixture:
physical then host bytes, zero/partial refusal with suffix resubmission,
reconnection from sequence/total, reply loss after Update-DR without replay,
and FPGA reset stopping the host before the next submit.

## JTAG SoC warning boundary

SoC fixtures tie scan inputs idle and bind TDO to an unused signal.
`n2l_jtag_soc_lint.v` follows the endpoint source only in targets with the
product SoC. It carries no `TIMESCALEMOD` rule (those targets set 1ns/1ps) and
admits the full `SYNCASYNCNET` message for the two named JTAG reset vectors in
each of eleven fixture hierarchies, with no wildcard. The reset vector shifts
bit 0 into bit 1, which asserts local reset asynchronously and releases on its
destination clock, within one domain. `test_jtag_soc_lint.py` binds the reset,
endpoint and rules to source hashes and rejects wider classes, paths, nets and
duplicates; changes need fresh strict lint of all eleven SoC tops. Native
timing, mailbox bounds and reset recovery/removal remain separate acceptance.
