# nand2mario storage architecture

`n2m_sdram_ctrl`, adapted from the MIT reference, serves one 16-bit SDRAM
access at a time at 25 MHz; `n2m_sdram_backing` implements the cartridge
[backing](../cartridge/HAS.md#backing-port) and
[load](../cartridge/HAS.md#load-port) ports over it, selected by
[`CART_SDRAM`](../system/HAS.md#cartridge-backing). The nand2doom controller
is cache-line oriented, so both stay project-owned
([common inventory](../../common/README.md)). Out of scope: pins and
Quartus ([board](../fpga/HAS.md)), save persistence, other requesters.

## Device and board assumptions

ISSI IS42S16320D: 4 banks x 8192 rows x 1024 columns x 16 bits. The data
bus is split into `dram_dq_o`, `dram_dq_oe_o`, `dram_dq_i`; the
[board top](../fpga/HAS.md) resolves `DRAM_DQ` and owns pins, I/O
standards, SDC and Quartus.

`dram_clk_o` is the inverted system clock: the device samples 20 ns after
the launching controller edge, and the read word it launches next is
captured at the following controller edge (CL2, one beat). A PLL-sourced
pin clock must keep this relation or re-qualify capture; the device model
returns a poison word at any other edge.

| Timing (40 ns clocks) | Controller | Model checks (datasheet minimum) |
| --- | --- | --- |
| tRCD, tRP | 3, 3 | 1, 1 |
| tRC (refresh to next) | 4 | 2 (also tRAS, tRFC) |
| tWR after the write beat | 3 | 2 |
| tMRD | 3 | 2 |
| Power-up NOP | 5000 clocks (200 us) | 100 us; eight refreshes before MRS |
| Refresh | Every 160 idle clocks | 195-clock gap (64 ms / 8192 rows) |

## Controller interface

[`n2m_sdram_ctrl`](../../../../src/nand2mario/rtl/storage/n2m_sdram_ctrl.sv),
constants in [`n2m_sdram_pkg`](../../../../src/nand2mario/rtl/storage/n2m_sdram_pkg.sv).
One requester, one outstanding access, all registers on `clk_i`, synchronous
active-high `reset_i`.

| Signal | Dir | Contract |
| --- | --- | --- |
| `request_valid_i` | in | Held until sampled with `request_ready_o`. |
| `request_write_i` | in | 1 write, 0 read. |
| `request_address_i[25:0]` | in | Byte address, bit 0 zero; bank `[25:24]`, row `[23:11]`, column `[10:1]`. |
| `request_write_data_i[15:0]`, `request_byte_enable_i[1:0]` | in | Write word and lanes (bit 0 low byte); ignored on reads. |
| `request_ready_o` | out | Initialized, idle and no refresh due (state only). |
| `response_valid_o`, `response_data_o[15:0]` | out | One one-clock pulse per accepted request, writes too; read word holds until the next read. |
| `idle_o`, `initialized_o` | out | Idle; initialization done (falls only with `reset_i`). |
| `dram_*` | pins | `dram_cke_o` high, `dram_cs_n_o` low outside reset; DQM high until initialized, then low except masked write lanes. |

**Initialization** (clock 0 = first after reset release): NOP to 5000,
PRECHARGE ALL at 5000, eight AUTO REFRESH at 5003 + 4k, LOAD MODE
`13'h020` (burst 1, sequential, CL2) at 5035, `initialized_o` from 5036,
`idle_o`/`request_ready_o` from 5038.

**Access** (clock 0 = the clock the accepting edge ends): ACTIVATE at 1,
READ/WRITE at 4. Read: capture at the edge ending clock 5, PRECHARGE at 6,
`response_valid_o` in clock 9, idle at 10. Write: word and mask in clock 4,
PRECHARGE at 7, response in 10, idle at 11. Every access precharges; no row
stays open.

**Refresh**: age counts from the clock after an AUTO REFRESH; at 160 in idle
`request_ready_o` falls, AUTO REFRESH issues next clock (age 161; idle
refreshes 162 apart) and idle returns four clocks later, a five-clock stall
that never interrupts an accepted access. The worst age is 172, inside the
asserted 195-clock deadline.

## SDRAM cartridge backing

[`n2m_sdram_backing`](../../../../src/nand2mario/rtl/storage/n2m_sdram_backing.sv)
serves the mapper on the backing port (ROM reads, RAM reads and writes) and
the loader or preload on the load port (ROM and RAM reads and writes).

| ID | Requirement |
| --- | --- |
| SDB-R1 | ROM byte `a` at device address `a` (below 2 MiB); RAM byte `a` at 2 MiB + `a` (bits above 32 KiB ignored); lane = address bit 0, the other lane masked on writes. |
| SDB-R2 | Both ports stall until initialized (`initialized_o` mirrors the controller) and while an access is in flight. |
| SDB-R3 | Mapper `ready_o` is state only; `load_ready_o` also needs no mapper request that edge, so the mapper wins. Each port gets exactly one response for its own request. |
| SDB-R4 | From acceptance: read responds 9 clocks later, write 10; acceptance waits up to 5 for refresh and 11 for the other port. With the mapper alone the worst CPU latency is 5 + 9, inside the 23/24-clock machine cycle. |
| SDB-R5 | Only system `reset_i` resets backing and controller. Core reset keeps contents, initialization and an in-flight access; a late mapper response during core reset is ignored. Contents are undefined at power-up; the loader reloads them. |

## Architecture

**Controller.** One `sdram_state_t` record (`N2A_DFF_RST_VAL`,
`SDRAM_RESET_STATE`): phase, next phase after a wait, 13-bit count, 8-bit
saturating refresh age, initial refresh count, initialized flag, captured
request and read word. One `always_comb` gives next state and command:

| Phase | Command and transition |
| --- | --- |
| `POWERUP` | NOP for `SDRAM_POWERUP_CLOCKS`, then `INIT_PRECHARGE`. |
| `INIT_PRECHARGE`, `PRECHARGE` | PRECHARGE, A10 high; tRP; `INIT_REFRESH` before init, `COMPLETE` after. |
| `INIT_REFRESH`, `REFRESH` | AUTO REFRESH, age 0; tRC; eighth initial refresh to `MODE`, others `IDLE`. |
| `MODE` | LOAD MODE `13'h020` on bank 0, initialized, age 0; tMRD; `IDLE`. |
| `WAIT` | Count down to the recorded phase. |
| `IDLE` | A due refresh wins over a same-edge request; else capture and `ACTIVATE`. |
| `ACTIVATE` | Row; tRCD; `READ` or `WRITE`. |
| `READ` | Column; `SDRAM_CAS_LATENCY - 1` later capture `dram_dq_i`; `PRECHARGE`. |
| `WRITE` | One clock: column, word with `dram_dq_oe_o`, mask on DQM; `RECOVERY`. |
| `RECOVERY` | tWR - 1 clocks; `PRECHARGE`. |
| `COMPLETE` | `response_valid_o` one clock; `IDLE`. |

`request_ready_o = idle && age < REFRESH_INTERVAL`. Fatal assertions:
aligned acceptance, nothing before init, stable stalled requests, age within
deadline, refresh only from idle, response at 9/10 and idle at 10/11, DQ
driven only in write, captured row/column with A10 low, known payload;
`N2A_ASSERT_PARAM` bounds the 8-bit age.

**Backing adapter.** `busy_q`, `source_q` (load port owns it), `lane_q`;
`ready_o = !busy_q && ctrl_ready`, `load_ready_o = ready_o && !request_i.valid`;
`accept` drives `request_valid_i` the same cycle. Address
`{4'b0, ram, offset}` with bit 0 cleared; byte duplicated, enable
`address[0] ? 2'b10 : 2'b01`; `complete = busy_q && ctrl_response_valid`
routes by `source_q`. Assertions: known requests, `rom_write_rejected`, one
outstanding per port, completion only while busy, ready implies idle.

## Adaptation record

Source: reference revision `21614b96fdd7ff0fa101c13a504ba15c533adf34`,
`src/rtl/storage/n2m_sdram_ctrl.sv`
(`3180497b6542c323e236e23f1a2ccdf6822239ebb99ffa50cdd1ba37176c7f86`),
`src/rtl/storage/n2m_sdram_pkg.sv`
(`2682a7a28943a40f75b29940eea8206f1501cc4ae21e3d5e83f52500b3df0cdf`),
`src/rtl/storage/LICENSE-sdram-controller.txt`
(`16de8866e862560fdf969e5ef613b621f81c78a36eacbf82fd8aa549aaa1d80a`),
verified against the [source lineage](../source-lineage.md). SPDX `MIT`,
the notice reference and the notice file
([`LICENSE-sdram-controller.txt`](../../../../src/nand2mario/rtl/storage/LICENSE-sdram-controller.txt))
are retained verbatim; headers still credit the bui-bui / FPGA-MAFIA origin.

Modifications, both files:

1. **Single-beat x16** instead of a 128-bit eight-beat line: 16-bit data, `request_byte_enable_i` through DQM, mode `13'h020` (was `13'h023`), one-word capture at `CAS_LATENCY - 1`, one write beat; line, beat and row-crossing constants and assertions removed, a column-consistency assertion added.
2. **Write completion**: `response_valid_o` also for writes (the backing port needs one response per request).
3. **Split data bus** `dram_dq_o`/`dram_dq_oe_o`/`dram_dq_i` instead of `inout tri DRAM_DQ`; capture and drive window unchanged.
4. **Synchronous reset** (`N2A_DFF_RST_VAL`) instead of asynchronous; `dram_cke_o`, `dram_cs_n_o` and outputs follow `reset_i` directly.
5. **Deadline parameter** `REFRESH_DEADLINE_CLOCKS` beside `REFRESH_INTERVAL`, so the negative target reaches the model's check first.
6. **Conventions**: `_i`/`_o` names, `logic` ports without `var`, `N2A_DFF_RST_VAL`/`N2A_ASSERT`/`N2A_ASSERT_KNOWN`/`N2A_ASSERT_PARAM` for `DFF_ARST_VAL`/`N2M_ASSERT*`, no `` `timescale``, `` `default_nettype none`` only at the top, package constants under the unused-parameter waiver, latency constants added.

Unchanged: initialization and clock numbers, inverted pin clock, wait
loads, refresh interval and deadline, idle-only refresh priority, address
mapping and state machine shape. The adapter, device model and tests are
owned rewrites.

## Files

| Path | Role |
| --- | --- |
| [`rtl/storage/`](../../../../src/nand2mario/rtl/storage/) | Package, controller, backing adapter, MIT notice |
| [`dv/storage/n2m_sdram_model.sv`](../../../../src/nand2mario/dv/storage/n2m_sdram_model.sv) | Device model |
| [`dv/storage/sdram_pin_monitor.py`](../../../../src/nand2mario/dv/storage/sdram_pin_monitor.py) | Pin monitor |
| [`dv/storage/`](../../../../src/nand2mario/dv/storage/) fixtures and tests | [DV](DV.md) |
