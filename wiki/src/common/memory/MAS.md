# Common portable synchronous RAM microarchitecture

## Selected structure

`n2a_sync_ram` contains one unpacked array of `DATA_WIDTH`-bit words and one
registered output. Two canonical macro processes from `macros.vh` own the
operations:

1. `N2A_MEM_READ` samples the pre-edge array word selected by `address_i`
   into `read_data_o` on every rising edge;
2. `N2A_MEM_WRITE` schedules `write_data_i` into the selected array word when
   `write_enable_i` is high.

Both are nonblocking assignments in separate port processes, so a same-edge
collision is read-first without bypass logic. The portable structure is
ordinary synthesizable SystemVerilog
intended for RAM inference; it contains no vendor primitive, generated clock,
reset sweep, initialization loop, or simulation-only storage replacement. The
Intel backend file replaces only the storage with one `altsyncram` instance
of identical latency and collision behavior. The sibling `n2a_sdp_ram`
portable backend uses the same two macros with independent read and write
addresses.

## Timing

| Edge N inputs | Edge N result | Following observation |
| --- | --- | --- |
| `write_enable_i=0`, address A | output register captures old `memory[A]` | `read_data_o` reports A after edge N |
| `write_enable_i=1`, address A, data D | output captures old `memory[A]`; memory A becomes D | old A reports after edge N; D reports after a later read of A |

There is no combinational read path. Changing `address_i` between edges does
not change `read_data_o`.

## Parameters and elaboration

The supported configuration space is `DATA_WIDTH >= 1`, power-of-two
`DEPTH >= 2`, and `ADDR_WIDTH == $clog2(DEPTH)`. Defensive internal dimensions
remain syntactically legal for invalid values so generate-time initial checks
produce stable diagnostics when simulated. An explicitly sized internal
address keeps an invalid address-width probe warning-clean until its diagnostic
fires; it is identical to `address_i` for every supported configuration. Those
defensive dimensions do not expand the supported interface.

The parameter checks are `N2A_ASSERT_PARAM` forms, which expand to explicit
`generate/endgenerate` blocks for Quartus Standard parsing with fixed
labels and messages. This does not change their diagnostics or add
reset/initialization to the inferred storage.

Power-of-two depth is deliberate: all bit patterns on the address port select
a real word, so the common block needs no project-specific illegal-address
response or inference-obscuring range guard.

## Initialization and reset

Neither the array nor output register has reset or initial assignment. Reset
clearing a memory array can prevent block-memory inference and would impose an
expensive policy on every consumer. Project wrappers own boot images and
initialization sequences. Tests establish known contents through interface
writes before checking reads.

## Source mapping

| Contract | Path |
| --- | --- |
| Portable RTL | `src/common/rtl/n2a_sync_ram.sv` |
| Intel backend RTL (Quartus source lists only) | `src/common/rtl/n2a_sync_ram_intel.sv`; parameters owned by [SHARED_CONTRACTS](SHARED_CONTRACTS.md#intel-altsyncram-parameters) |
| ASIC backend RTL (ASIC source lists only) | `src/common/rtl/n2a_sync_ram_asic.sv`; same ports, contract parameters, and read-first macros as the portable file. Probed by `common_sync_ram_asic`. |
| Intel wiring probe | `cfg/targets.json` target `common_sync_ram_intel_stub` through `src/common/dv/memory/n2a_altsyncram_port_stub.sv` |
| Behavioral test and Python model | `src/common/dv/memory/test_sync_ram.py` |
| Invalid-parameter fixtures | Four `src/common/dv/memory/n2a_sync_ram_invalid_*_fixture.sv` probes cover zero data width, too-small and non-power-of-two depths, and address-width mismatch; each has a matching target. |
| Declarative Verilator target | `cfg/targets.json` target `common_sync_ram` |

## Enabled SDP sibling contract

The [enabled same-clock SDP contract](SHARED_CONTRACTS.md#enabled-simple-dual-port-same-clock-ram)
owns independent read/write enables and read-first collision semantics for the
Linux cache tag and single line-wide data arrays. The portable and Intel-stub
`enabled_sdp_contract` oracle initializes distinct 128-bit patterns, toggles
addresses while disabled, writes the last-read address while disabled, and
checks enabled same-address OLD_DATA and subsequent read visibility. The
always-enabled SDP consumers retain their existing oracle and interface.
