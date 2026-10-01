# nand2mario memory substrate high-level architecture

## Purpose

`n2m_dual_port_ram` is the project-local inferred-memory substrate for blocks
that need a byte-enabled write/read port A and an independent read-only port B.
It serves later nand2mario CPU, PPU, frame, snapshot, and host-owned memories
whose port shape is not covered by the narrow common `n2a_sync_ram` contract.
It remains nand2mario-owned until another real consumer proves the exact same
latency, byte-lane, collision, and clock-domain contract.

## Supported configuration

- `DATA_WIDTH` is a positive multiple of eight and at least eight bits.
- `DEPTH` is a power of two and at least two words.
- `ADDR_WIDTH` equals `$clog2(DEPTH)` and `BYTE_LANES` equals
  `DATA_WIDTH / 8`.
- Port A reads and writes. Port B reads only.
- `DUAL_CLOCK=0` clocks both ports from `clk_a_i`; `clk_b_i` is ignored.
- `DUAL_CLOCK=1` clocks port A from `clk_a_i` and port B from `clk_b_i`.

The default project system clock is 25 MHz. A consumer using the dual-clock
mode owns the need and frequency contract for its B domain and must provide
domain-safe ownership outside this RAM.

## Access and latency contract

Each request is sampled on its port's rising edge. When `read_*_i` is sampled
high, the corresponding data and valid outputs update after that edge and
remain stable until a later read. When no read is sampled, valid becomes low
and data holds.

Port A byte enables map lane zero to bits `[7:0]`, lane one to `[15:8]`, and so
on. A write changes only enabled lanes. A simultaneous port-A read/write is
supported only when every byte lane is enabled; it is write-first and returns
`write_data_a_i`. A partial write is supported when `read_a_i` is low, and a
later read observes the enabled-lane merge. An assertion rejects a partial
same-port read/write because common FPGA memories do not give the disabled
lanes one portable collision value.

In single-clock mode, a simultaneous port-A write and port-B read of the same
address is read-first on B: B returns the complete pre-write word. Reads and
writes of different addresses proceed independently.

In dual-clock mode, any overlap between an A write request and a B read request
to the same address is forbidden, independent of exact edge coincidence. The
owner must arbitrate or transfer ownership before presenting that window; RTL
assertions on both domains reject it. Different-address overlap is supported.

## Reset and initialization

`reset_a_i` and `reset_b_i` are active-high synchronous resets in their
respective domains. Reset suppresses that port's request, clears its valid
output, and leaves its data output and the entire array unchanged. There is no
power-up initialization contract. Consumers and tests establish known data
through port A before reading it.

There is no vendor primitive or simulation replacement in the functional RTL.
Quartus-specific primitive selection, preload policy, and synthesis proof are
later FPGA-adapter responsibilities; Verilator observes this same inferred
array implementation.

## Reuse boundary

Use common `n2a_sync_ram` for a one-clock, one-address, whole-word read-first
memory. Use this project block only when the second port, byte enables, valid
strobes, or explicit dual-clock ownership is required. Common reset release,
scalar CDC, and assertion definitions continue to come from `src/common/`.

Source lineage and the independent-rewrite requirement are recorded in the
[migration manifest](../migration.md). The microarchitecture and focused
verification are specified in [MAS.md](MAS.md) and [DV.md](DV.md).
