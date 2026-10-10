# nand2mario DMA microarchitecture

## Decomposition

One module and one package under `src/nand2mario/rtl/dma/`:

- [`n2m_dma_pkg`](../../../../src/nand2mario/rtl/dma/n2m_dma_pkg.sv): the
  register address, the transfer length, `source_page` (the `$E0-$FF`
  alias) and `restricted(address, page)` (OAM `$FE00-$FEFF` and the source bus: VRAM for a `$80-$9F` source, else the external bus; I/O, HRAM and IE never).
- [`n2m_dma`](../../../../src/nand2mario/rtl/dma/n2m_dma.sv): register,
  tick-stepped transfer state, byte engine and CPU bus gate.

Every register is a canonical macro form; next-state logic is blocking
combinational code.

## Register

`page_q` is one `N2A_DFF_RST_EN` register written from the peripheral
write data when the forwarded request is a write to `$FF46`; the response
is combinational (`valid = request.valid && selected`, data `page_q`).

## Tick-stepped state

Four registers advance only on a tick (`machine_cycle_enable_i`):

- `pending_q` is set by the register write (on its edge, winning over a
  simultaneous tick) and cleared at the next tick, which copies it into
  `armed_q`.
- At a tick with `armed_q`: `active_q <= 1`, `offset_q <= 0`, `need_q <= 1`
  (byte 0 is due). At a tick with `active_q` and not `armed_q`: when
  `offset_q == 159` the transfer ends (`active_q <= 0`), else `offset_q`
  increments and `need_q` is set. A restart (only reachable while armed,
  since a register write during a running transfer is restricted by the
  gate) therefore wins over the old transfer at the tick where it starts.
- `active_o = active_q` is the restriction level; it rises at the tick
  ending the armed cycle and falls 160 ticks later.

## Byte engine

`need_q` asks for one memory read of `{source_page(page_q), offset_q}`.
`engine_start = need_q && !cpu_busy_q` presents the read; `busy_q` holds it
until `mem_response_i.valid`, on whose edge `oam_write_o` pulses with
`offset_q` and the response data (no data register: the memory's response
comes from registered store outputs). On the on-chip backing a byte
completes inside its machine cycle (at most about five edges of the 23 or 24
available). A slower backing (SDRAM serving a direct load or refresh) may
still owe the byte at the next tick: the offset then holds, no new read is
armed (`byte_not_rearmed_while_owed`), and the transfer stretches by that
machine cycle; a pending (re)start likewise waits for the owed byte. The
timing is exact whenever the backing answers within the cycle.

## CPU bus gate

- `cpu_accept = cpu_request_i.valid && !cpu_busy_q && !engine_present`
  where `engine_present = engine_start || busy_q`. `cpu_busy_q` is set by
  the accept and cleared by the CPU response.
- A restricted request (`active_q && restricted(address)` at the accept)
  sets `blocked_q` for one cycle: the response is `valid, no fault, $FF`
  and the request is never forwarded, so neither the memory map nor the
  peripheral port (and so not the DMA register) sees it.
- Otherwise the request is forwarded (`mem_request_o = cpu_request_i` with
  `valid = cpu_forward`) from the accept cycle until the memory's response,
  which is passed through to the CPU. A request presented while the engine
  holds the memory waits (not forwarded, not accepted) and is accepted on
  the cycle after the engine's response.
- The memory request mux presents the engine's read whenever
  `engine_present`, else the CPU's request; because the engine never starts
  while a CPU request is outstanding and the CPU is never accepted while
  the engine is present, the memory map's held-request assertions hold
  across the switch (`one_master_outstanding`, `response_has_owner`).

## Assertions

`byte_not_rearmed_while_owed`, `one_master_outstanding`, `response_has_owner`,
`offset_in_transfer`, `cpu_request_held` (the CPU holds its request until
the response) and known controls are simulation-only fatal assertions.

## Source ownership

- [Package](../../../../src/nand2mario/rtl/dma/n2m_dma_pkg.sv) and
  [block](../../../../src/nand2mario/rtl/dma/n2m_dma.sv)
- [Python model](../../../../src/nand2mario/dv/dma/dma_model.py),
  [focused test](../../../../src/nand2mario/dv/dma/test_dma.py) and
  [fixture](../../../../src/nand2mario/dv/dma/n2m_dma_fixture.sv)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
