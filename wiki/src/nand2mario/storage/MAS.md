# nand2mario storage microarchitecture

## Blocks

- [`n2m_sdram_pkg`](../../../../src/nand2mario/rtl/storage/n2m_sdram_pkg.sv):
  the device constants (clock, address and data widths, power-up and
  refresh counts, tRP/tRCD/tRC/tWR/tMRD wait loads, the mode register
  value, the contract latencies), the command and phase encodings, the
  controller state record with its reset value and the bank/row/column
  address helpers. No logic.
- [`n2m_sdram_ctrl`](../../../../src/nand2mario/rtl/storage/n2m_sdram_ctrl.sv):
  the controller state machine.
- [`n2m_sdram_backing`](../../../../src/nand2mario/rtl/storage/n2m_sdram_backing.sv):
  the two-port cartridge backing adapter around one controller.
- [`LICENSE-sdram-controller.txt`](../../../../src/nand2mario/rtl/storage/LICENSE-sdram-controller.txt):
  the MIT notice the two adapted files reference.

## Controller

The whole state is one `sdram_state_t` record (`N2A_DFF_RST_VAL` with
`SDRAM_RESET_STATE`): phase, the phase to enter after a wait, a 13-bit
count, the 8-bit saturating refresh age, the initialization refresh count,
the initialized flag and the captured request (write, address, write word,
byte enables) plus the read word. One `always_comb` computes the next state
and the command of the current clock:

| Phase | Command and transition |
| --- | --- |
| `POWERUP` | NOP for `SDRAM_POWERUP_CLOCKS`, then `INIT_PRECHARGE`. |
| `INIT_PRECHARGE`, `PRECHARGE` | PRECHARGE with A10 high; wait tRP; then `INIT_REFRESH` before initialization or `COMPLETE` after. |
| `INIT_REFRESH`, `REFRESH` | AUTO REFRESH, age to zero; wait tRC; the eighth initial refresh continues to `MODE`, every other to `IDLE`. |
| `MODE` | LOAD MODE `13'h020` on bank 0, `initialized` set, age to zero; wait tMRD; `IDLE`. |
| `WAIT` | Count down, then the recorded phase. |
| `IDLE` | A due refresh (`!request_ready_o`) wins over a request presented on the same edge; otherwise an accepted request is captured and `ACTIVATE` follows. |
| `ACTIVATE` | ACTIVATE with the row; wait tRCD; `READ` or `WRITE`. |
| `READ` | READ with the column in its first clock; in the clock `SDRAM_CAS_LATENCY - 1` later the word on `dram_dq_i` is captured and `PRECHARGE` follows. |
| `WRITE` | One clock: WRITE with the column, the word on `dram_dq_o` with `dram_dq_oe_o` and the lane mask on DQM; then `RECOVERY`. |
| `RECOVERY` | tWR - 1 clocks, then `PRECHARGE`. |
| `COMPLETE` | `response_valid_o` for this one clock, then `IDLE`. |

`request_ready_o = idle && age < REFRESH_INTERVAL`; `response_valid_o` is
the `COMPLETE` phase for reads and writes alike; `dram_cke_o`, `dram_cs_n_o`
follow reset; the DQM pins are high until initialized and otherwise the
inverted byte enables during the write clock. Assertions (simulation only,
fatal): word-aligned acceptance, no request before initialization, a
stalled request stays stable, the refresh age never exceeds the deadline
parameter, a refresh issues only from idle, the response pulse appears
exactly at the contract clock for reads (9) and writes (10) and idle returns
exactly at 10 and 11 (acceptance history shift registers), DQ is driven only
in the write phase, ACTIVATE/READ/WRITE carry the captured row and column
with A10 low, and an accepted payload is known. `N2A_ASSERT_PARAM` rejects
a refresh interval or deadline the 8-bit age cannot represent.

## Adaptation record

Source: the pinned reference revision `21614b96fdd7ff0fa101c13a504ba15c533adf34`,
files `src/rtl/storage/n2m_sdram_ctrl.sv` (SHA-256
`3180497b6542c323e236e23f1a2ccdf6822239ebb99ffa50cdd1ba37176c7f86`),
`src/rtl/storage/n2m_sdram_pkg.sv`
(`2682a7a28943a40f75b29940eea8206f1501cc4ae21e3d5e83f52500b3df0cdf`) and
`src/rtl/storage/LICENSE-sdram-controller.txt`
(`16de8866e862560fdf969e5ef613b621f81c78a36eacbf82fd8aa549aaa1d80a`), all
verified against the [source lineage](../source-lineage.md) before
adaptation. The SPDX `MIT` identifier, the notice reference and the notice
file are retained verbatim; the reference itself ports the bui-bui /
FPGA-MAFIA controller, which the file headers still credit.

Modifications, both files:

1. **Single-beat x16 access** instead of a 128-bit eight-beat line: the
   request and response data are 16 bits, `request_byte_enable_i` masks the
   written lanes through DQM, the mode register selects burst length one
   (`13'h020`, was `13'h023`), the read phase captures one word at
   `CAS_LATENCY - 1` and the write phase drives one beat; the line, burst
   beat and row-crossing constants and assertions are removed and a
   column-consistency assertion takes the row-crossing one's place.
2. **Write completion**: `response_valid_o` pulses for writes too (the
   reference answered reads only), because the cartridge backing port
   requires exactly one response per request.
3. **Split data bus** `dram_dq_o`/`dram_dq_oe_o`/`dram_dq_i` instead of the
   `inout tri DRAM_DQ` pin; the board top resolves the pin. The read capture
   and the drive window are unchanged.
4. **Synchronous reset** (`N2A_DFF_RST_VAL`) instead of the reference's
   asynchronous reset, matching every other nand2mario block; `dram_cke_o`,
   `dram_cs_n_o` and the outputs still follow `reset_i` directly.
5. **Deadline parameter** `REFRESH_DEADLINE_CLOCKS` beside
   `REFRESH_INTERVAL`, so the negative target can prove the device model's
   deadline check without the controller's own assertion firing first.
6. **Repository conventions**: `_i`/`_o` port names, `logic` ports without
   `var`, the repository macro headers (`N2A_DFF_RST_VAL`, `N2A_ASSERT`,
   `N2A_ASSERT_KNOWN`, `N2A_ASSERT_PARAM`) in place of the reference's
   `DFF_ARST_VAL`/`N2M_ASSERT*`, no `` `timescale``, `` `default_nettype
   none`` only at the top, package constants wrapped in the unused-parameter
   lint waiver, latency constants added to the package.

Unchanged: the initialization sequence and its clock numbers, the inverted
pin clock, tRP/tRCD/tRC/tWR/tMRD wait loads, the refresh interval and
deadline, the idle-only refresh with a due refresh winning over a request,
the address mapping and the one-record state machine shape.

## Backing adapter

Registers (`N2A_DFF_RST`/`N2A_DFF_RST_EN`, system reset): `busy_q` (an
access is in flight), `source_q` (it belongs to the load port) and `lane_q`
(the byte lane it reads). Combinational:

- `ready_o = !busy_q && ctrl_ready`; `load_ready_o = ready_o &&
  !request_i.valid`; `accept_mapper`/`accept_loader` are the two accepted
  requests, `accept` their OR and the controller's `request_valid_i`, so the
  controller accepts in the same cycle the port does.
- The selected request's fields (`write`, `ram`, `address`, `write_data`)
  are muxed by `accept_mapper`; the device address is `{4'b0, ram, 0 or
  ram offset[14:0] / ROM offset[20:0]}` with bit 0 cleared; the write word
  duplicates the byte on both lanes and the byte enable is `address[0] ?
  2'b10 : 2'b01`.
- `complete = busy_q && ctrl_response_valid`; `busy_d = accept || (busy_q &&
  !ctrl_response_valid)`; `source_q`/`lane_q` are loaded on `accept`.
  `response_o.valid = complete && !source_q`, `load_response_o.valid =
  complete && source_q`, both with the lane-selected byte.

Assertions: known requests, a ROM write on the mapper port rejected
(`rom_write_rejected`, proven by the expected-fatal target), one outstanding
request per port, a controller completion only while busy, ready implies
the controller idle.

## Provenance boundary

The reference storage arbiter (`n2m_storage_arbiter`, license code `N`) is
behavior evidence only; the backing adapter is an independent rewrite around
the cartridge backing port. The device model and every test are owned.

## Source ownership

- [Package](../../../../src/nand2mario/rtl/storage/n2m_sdram_pkg.sv),
  [controller](../../../../src/nand2mario/rtl/storage/n2m_sdram_ctrl.sv),
  [backing adapter](../../../../src/nand2mario/rtl/storage/n2m_sdram_backing.sv)
  and the [MIT notice](../../../../src/nand2mario/rtl/storage/LICENSE-sdram-controller.txt)
- [Device model](../../../../src/nand2mario/dv/storage/n2m_sdram_model.sv),
  [pin monitor](../../../../src/nand2mario/dv/storage/sdram_pin_monitor.py),
  [controller fixture](../../../../src/nand2mario/dv/storage/n2m_sdram_ctrl_fixture.sv)
  and [test](../../../../src/nand2mario/dv/storage/test_sdram_ctrl.py),
  [backing fixture](../../../../src/nand2mario/dv/storage/n2m_sdram_backing_fixture.sv)
  and [test](../../../../src/nand2mario/dv/storage/test_sdram_backing.py)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
