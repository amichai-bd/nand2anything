# Common portable synchronous RAM architecture

## Purpose and consumers

`n2a_sync_ram` is the project-neutral, inferred storage primitive for small
one-clock memories. It gives early CPU and storage smokes one explicit cycle
contract without importing a project address map, image format, byte-lane
policy, or vendor simulation model.

Named consumers are nand2tetris CPU/storage integration, nand2mario, the
nand2doom caches and framebuffer, and nand2linux. A consumer whose
latency, ports, or collision policy differs keeps a thin project wrapper or a
project-owned memory rather than changing this common contract.

The nand2linux [display RAM](../../nand2linux/platform/MAS.md#display-and-software-baseline)
(`n2l_vga_ram`) uses four 1024x8 instances per CPU-facing memory at 12.5 MHz. Its wrapper
owns byte masks, reset write gating and a delayed read qualifier/held-output
mux preserving the one-edge read and disabled-read hold contract. Separate
project-owned pixel replicas provide the second clock; the common RAM is unchanged.

The nand2doom [bulk UART adapter](../../nand2doom/io/HAS.md#bulk-wire-extension)
uses this primitive at 4096x8 for RX/read-response staging. Its disjoint phases
select the one port and wait for the synchronous read before serializing bytes;
it adds no reset or new common-memory behavior.

## Interface

| Port or parameter | Direction/type | Contract |
| --- | --- | --- |
| `DATA_WIDTH` | unsigned parameter, default `32` | Width of stored words and data ports; at least 1. |
| `DEPTH` | unsigned parameter, default `256` | Number of words; a power of two and at least 2. |
| `ADDR_WIDTH` | unsigned parameter, default `$clog2(DEPTH)` | Width of `address_i`; must equal `$clog2(DEPTH)`. |
| `clk_i` | input logic | Single read/write clock; 25 MHz by default. |
| `write_enable_i` | input logic | When high at a rising edge, store `write_data_i` at `address_i`. |
| `address_i` | input logic `[ADDR_WIDTH-1:0]` | Word address used by both read and optional write. Every encoded address is legal. |
| `write_data_i` | input logic `[DATA_WIDTH-1:0]` | Word written when `write_enable_i` is high. |
| `read_data_o` | output logic `[DATA_WIDTH-1:0]` | Registered read result from the most recent rising edge. |

Inputs meet normal synchronous setup/hold requirements around `clk_i`. The
block embeds no frequency-dependent logic and uses the repository-default
25 MHz clock unless an owning consumer specifies another clock.

## Cycle behavior

On every rising edge, `read_data_o` captures the contents addressed immediately
before that edge. When `write_enable_i` is also high, the addressed word is
updated with `write_data_i` for subsequent cycles. A same-address read/write
therefore has deterministic **read-first** behavior: the output receives the
old word on the collision edge and the new word is observable on a later read.

There is no reset port, read enable, or initialization file. Memory contents
and `read_data_o` are unspecified at startup. A consumer must initialize an
address before using a read result from it and must ignore the output until a
known address has completed a read edge. Verilator's two-state startup value
is not part of the contract.

## Configuration failures

Simulation terminates with an actionable diagnostic when `DATA_WIDTH` is zero,
`DEPTH` is smaller than two or not a power of two, or `ADDR_WIDTH` differs from
`$clog2(DEPTH)`. Valid configurations make every encoded address legal and do
not require runtime out-of-range policy.

## Exclusions

This block does not provide dual ports, dual clocks, byte enables, masks, ECC,
reset clearing, ROM/image loading, sparse storage, cache policy, framebuffer
ownership, Quartus IP, or project address decoding. Those behaviors require a
separate owning contract.

## Backends

This contract has three implementations that define the same module name:
the portable `n2a_sync_ram.sv` used by Verilator product targets and by
inference, `n2a_sync_ram_intel.sv`, an explicit Intel MAX 10 M9K
`altsyncram` in `SINGLE_PORT` mode with port-A `OLD_DATA` and an unregistered
output, and `n2a_sync_ram_asic.sv`, a behavioral array for an ASIC source
list that Yosys/OpenROAD can map to registers or soft memory. A source list
selects one; product RTL never does, and no backend file contains an
`` `ifdef ``. The
[shared contracts page](SHARED_CONTRACTS.md#backend-selection-boundary) owns
the selection rule, the exact vendor parameters and the synthesis evidence
obligation. No backend changes any port, contract parameter, or cycle
behavior on this page. The ASIC file is not an OpenRAM macro and is not a
Quartus source.

## Sharing boundaries

The [shared memory and SDRAM boundaries](SHARED_CONTRACTS.md) own the sibling
`n2a_sdp_ram` contract with an independent read address, the same read-first
one-edge cycle model, and the independent-clock classes that remain
unimplemented. They also preserve the separate Linux BL8 and Doom BL1 SDRAM
protocols without claiming a common controller.

## Owned documents

- [Microarchitecture](MAS.md)
- [Verification plan](DV.md)
- [Common inventory](../README.md#candidate-classification)
- [RTL BKM](../../../bkm/bkm_rtl.md)

## Enabled SDP sibling contract

The [enabled same-clock SDP contract](SHARED_CONTRACTS.md#enabled-simple-dual-port-same-clock-ram)
owns independent read/write enables and read-first collision semantics for the
Linux cache tag and single line-wide data arrays. The portable and Intel-stub
`enabled_sdp_contract` oracle initializes distinct 128-bit patterns, toggles
addresses while disabled, writes the last-read address while disabled, and
checks enabled same-address OLD_DATA and subsequent read visibility. The
always-enabled SDP consumers retain their existing oracle and interface.
