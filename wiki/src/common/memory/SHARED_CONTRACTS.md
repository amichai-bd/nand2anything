# Shared memory and SDRAM contract boundaries

## Status and ownership

Linux cacheless `n2l_display`/`n2l_board_memory` consumers and their named
targets below are historical examples, retired by #102 C4. Their contract
provenance remains useful; they are not current registry entries. Canonical
Linux VGA/cache/ROM consumers and common memory targets remain supported.

This page owns the shared memory contract classes, their backend selection
boundary, and the SDRAM sharing boundary. It owns the implemented contracts,
each with one portable backend and one explicit Intel MAX 10 M9K backend:
the same-clock `n2a_sync_ram`, `n2a_sdp_ram`, `n2a_sdp_ram_enabled` and true-dual-port
`n2a_tdp_ram`, the independent-clock collision-undefined `n2a_sdp_ram_dc`,
and the initialized `n2a_rom`. It also
owns the backend-neutral held-read composition `n2a_sync_ram_held` and names
the collision-excluded independent-clock class that remains unimplemented.
Address maps, cache policy, arbitration, image production, reset sequencing
and board clock choices remain product-owned. Structural extraction must
preserve consumer behavior rather than force incompatible controllers behind
one interface.

## Implemented same-clock contracts

Both contracts share one cycle model. Every rising edge of the single clock
captures into the registered output the word stored at the read address
immediately before that edge. When the write enable is high at that edge, the
full word at the write address is updated afterwards. A same-edge same-address
read and write is therefore **read-first**: the output receives the complete
old word and the new word is observable on a later read. There is no reset,
read enable, byte mask, initialization file, bypass, or second output
register. Startup contents and output are unspecified; a consumer initializes
an address before relying on its value and ignores the output until a known
address has completed a read edge. Read latency is exactly one rising edge in
both backends; no backend may add or remove a register stage.

| Contract | Ports | Read address | Intel shape |
| --- | --- | --- | --- |
| `n2a_sync_ram` ([HAS](HAS.md)) | `clk_i`, `write_enable_i`, `address_i`, `write_data_i`, `read_data_o` | Shared with the write address | `SINGLE_PORT`, port-A read-during-write `OLD_DATA` |
| `n2a_sdp_ram` | `clk_i`, `write_enable_i`, `write_address_i`, `write_data_i`, `read_address_i`, `read_data_o` | Independent of the write address | `DUAL_PORT`, mixed-port read-during-write `OLD_DATA`, port B on `CLOCK0` |
| `n2a_tdp_ram` ([below](#true-dual-port-same-clock-ram)) | `clk_i`; port A `a_write_enable_i`, `a_address_i`, `a_write_data_i`, `a_read_data_o`; port B `b_write_enable_i`, `b_address_i`, `b_write_data_i`, `b_read_data_o` | One address per port, shared by that port's read and write | `BIDIR_DUAL_PORT`, `OLD_DATA` on port A, port B and the mixed relationship, every port-B register on `CLOCK0` |

`n2a_sdp_ram` parameters and legality match `n2a_sync_ram`: `DATA_WIDTH >= 1`,
power-of-two `DEPTH >= 2`, `ADDR_WIDTH == $clog2(DEPTH)`. Every encoded
address is legal. Invalid parameters terminate simulation at time zero with an
`n2a_sdp_ram` diagnostic. Widths are not restricted to byte multiples; the
nand2doom geometries 16,384x8, 512x128, 512x13 and packed 512x141 are all
supported and tested.

Exact semantics that a consumer may rely on:

- **Latency**: one edge. `read_data_o` never changes between edges.
- **Hold**: none. There is no read enable, so the output re-samples the read
  address on every edge. A consumer needing a held output uses the
  [held-read composition](#enabled-read-hold-composition) below or owns the
  qualifier itself (the Linux display RAM wrapper is the original pattern).
- **Masks**: none. Writes are full words. Byte-lane behavior is composed by
  the consumer from independent instances or by a separate masked contract;
  the Doom framebuffer's four byte banks and the Linux display lanes are the
  existing patterns.
- **Collision**: same-edge same-address write and read returns the complete
  pre-write word. Reading a different address on a write edge is unaffected.
- **Initialization and reset**: none in either backend. File initialization
  is the separate [`n2a_rom`](#synchronous-rom-with-initial-contents)
  contract; an output reset or clear sweep needs a separate contract.
- **Clock**: one clock for both ports, 25 MHz by default. The vendor backend
  requests single-clock mode; an independent read clock is the separate
  [`n2a_sdp_ram_dc`](#independent-clock-read-replica-collision-undefined)
  contract, never a parameter of these modules.

A write with `write_enable_i` low leaves storage unchanged regardless of the
write address and data. Writes and reads on the same edge to different
addresses are independent. Unspecified behaviors are limited to startup
contents; nothing else is left to the backend.

### Enabled simple-dual-port same-clock RAM

`n2a_sdp_ram_enabled` adds `read_enable_i` to the `n2a_sdp_ram` interface.
One enabled rising edge returns the pre-edge word at `read_address_i`.
When disabled, no read is activated and `read_data_o` retains the preceding
read result, even if its old address is written. Writes use their independent
`write_enable_i` and are never suppressed by disabled reads. An enabled
same-address read/write returns `OLD_DATA`. Geometry, startup, no-reset and
full-word write rules match the always-enabled SDP contract.

Both modules reside in each existing SDP backend source file. The old module
is an always-enabled compatibility wrapper, so Doom framebuffer/cache and common
geometry consumers keep their port list and every-edge read behavior. Linux
I/D caches consume the enabled module: one tag RAM and one 256x128 data RAM per
cache. The cache owns selected-way addressing, writes and reset sweeps.

The portable backend uses `N2A_MEM_READ_EN`. Intel uses one explicit `DUAL_PORT`
`altsyncram`, with `read_enable_i` connected to `rden_b`, port-B address/read
control on `CLOCK0`, unregistered output and mixed-port `OLD_DATA`. This disables
the primitive read itself. The [MAX 10 read-enable contract](https://docs.altera.com/r/docs/683431/current/max-10-embedded-memory-user-guide/read-enable)
promises retained output while disabled; [read/write enables are independent](https://docs.altera.com/r/docs/683431/current/max-10-embedded-memory-user-guide/intel-max-10-embedded-memory-general-features).
Known collision behavior requires the selected [single-clock configuration](https://docs.altera.com/r/docs/683431/current/max-10-embedded-memory-user-guide/output-read-data-in-simultaneous-read-and-write).
The project-owned primitive stub checks wiring/contract parity; it is not vendor
simulation, fitter mapping, physical power or board evidence. One logical 128-bit
port may occupy several physical M9Ks.

### True dual-port same-clock RAM

`n2a_tdp_ram` is the same cycle model with two read/write ports on one
clock. Each port has one address shared by its read and its write: on every
rising edge each port captures into its own registered output the word
stored at its address immediately before that edge, then the enabled writes
of both ports land. Parameters and legality are those of `n2a_sdp_ram`
(`DATA_WIDTH >= 1`, power-of-two `DEPTH >= 2`, `ADDR_WIDTH == $clog2(DEPTH)`,
time-zero `n2a_tdp_ram` diagnostics), and the same-port rules above (one-edge
latency, no hold, no masks, no reset or initialization, 25 MHz default)
apply to each port. Exact semantics a consumer may rely on:

- **Same-port collision**: an enabled write on a port and that port's read
  of the same address on one edge return the complete old word on that port
  (`OLD_DATA` on port A and on port B).
- **Mixed-port collision**: an enabled write on one port and the other
  port's read of the same address on one edge return the old word on the
  reading port (mixed-port `OLD_DATA`); the new word is visible to either
  port's next read.
- **Two writes to one address in one edge are forbidden.** No winner is
  defined and no test asserts one; the portable body's process order is not
  a promise. A consumer excludes the case by protocol (the nand2linux shared
  host window keeps the two directions in disjoint areas).
- **Distinct addresses**: both ports may write, or read, or one of each, on
  the same edge with no interaction.

Byte lanes are composed by the consumer from independent instances, one per
lane, exactly as the simple-dual-port framebuffer and display patterns; the
nand2linux shared host window's four 16,384 x 8 planes are the existing
consumer.

## Independent-clock read replica (collision-undefined)

`n2a_sdp_ram_dc` is a simple-dual-port RAM whose write port and read port
have independent clocks. It exists for explicitly replicated storage that one
domain writes and another scans, such as the Linux pixel replica lanes. It is
the **collision-undefined** class: an overlapping same-word access is
permitted and only that read's value is unspecified.

| Port or parameter | Contract |
| --- | --- |
| `DATA_WIDTH`, `DEPTH`, `ADDR_WIDTH` | As `n2a_sdp_ram`: `DATA_WIDTH >= 1`, power-of-two `DEPTH >= 2`, `ADDR_WIDTH == $clog2(DEPTH)`; invalid values fail at time zero with an `n2a_sdp_ram_dc` diagnostic. |
| `write_clk_i`, `write_enable_i`, `write_address_i`, `write_data_i` | On every rising `write_clk_i` edge with `write_enable_i` high the full word is stored at `write_address_i`. |
| `read_clk_i`, `read_address_i`, `read_data_o` | On every rising `read_clk_i` edge `read_data_o` captures the word at `read_address_i` as stored at that edge. One read-clock edge latency, no enable, no hold. |

Exact semantics:

- **Collision**: a read that overlaps a write to the same word returns an
  unspecified value for that read only (any value, including a mix of old
  and new bits). Storage is never corrupted; every non-colliding read
  follows storage, so the next non-overlapping read of that word returns the
  written word and every other word is unaffected. No ordering, handshake or
  clock-domain crossing is provided; a consumer that needs a defined value
  owns an ownership protocol. What counts as "overlapping" in hardware is
  the device's setup/hold and clock relationship, owned by device timing and
  the consuming board's fresh fit; this contract promises no timing bound.
- **No reset, read enable, mask or initialization**, exactly as `n2a_sdp_ram`.
- **Startup**: contents and output unspecified until a word has been written
  and read without overlap.
- **Verification boundary**: the portable backend and the stub resolve an
  overlap in simulator delta order. That value is an artifact. The DV plan
  masks every read whose edge lies within one write-clock period of a write
  to the same word; that window is a deliberately conservative **masking
  policy** of the tests, not part of the contract and not a vendor-safe
  timing bound. Tests assert neither old-or-new membership nor bit stability
  for a masked read and claim no CDC or metastability property.

The **collision-excluded** class (an ownership protocol makes overlap
impossible and assertions check it) is distinct and stays unimplemented in
common. A collision-excluded read-replica consumer could add assertions
around this one-write/one-read backend, but the full Mario dual-port RAM is
more than that: it has one writable port A with a same-port `NEW_DATA` read,
a second read port B, byte masks, held and enabled reads and valid/reset
behavior on both ports, so it remains a separate class with no product
consumer today. Neither class may be folded into this contract's semantics.

## Enabled read hold composition

`n2a_sync_ram_held` adds a read enable with hold to the `n2a_sync_ram`
contract without a new storage class or vendor shape. Ports are
`n2a_sync_ram`'s plus `read_enable_i`; parameters and legality are identical
and invalid values fail at time zero with an `n2a_sync_ram_held` diagnostic.

| Edge N inputs | Output after edge N |
| --- | --- |
| `read_enable_i = 1`, address A | the word at A immediately before edge N (one-edge latency; a same-edge write to A lands afterwards, so the OLD word is shown) |
| `read_enable_i = 0` | unchanged: the output after edge N-1 is held while the address and any writes change, including a write to the held word |
| any, `write_enable_i = 1` | the write lands regardless of `read_enable_i` |

Startup output is unspecified until the first enabled read completes an
edge. The composition is one file for both backends: the inner
`n2a_sync_ram` reads every edge and takes its portable or Intel backend from
the source list; a one-cycle-delayed read qualifier selects the fresh word or
a captured copy (`DATA_WIDTH + 1` fabric flops per instance, no extra RAM).
This is the proven Linux display-RAM qualifier promoted verbatim. A vendor
read-enable or clock-enable realization is not this contract: `clocken0`
would also gate writes, and `rden_a` semantics would need fresh evidence.
The fitted shape of the inner RAM is unchanged: `Single Port`,
`Port A RDW Mode = Old data`, which a consuming board build must prove.

## Synchronous ROM with initial contents

`n2a_rom` is a read-only memory with one registered read port and contents
fixed at power-up from an image.

| Port or parameter | Contract |
| --- | --- |
| `DATA_WIDTH`, `DEPTH`, `ADDR_WIDTH` | As the RAM contracts; invalid values fail at time zero with an `n2a_rom` diagnostic. Every encoded address is a real word; reads outside `DEPTH` do not exist. |
| `INIT_FILE` | Untyped string parameter naming the image. Portable backend: a Verilog-hex word image for `$readmemh`. Intel backend: the staged Intel `.mif` holding the identical words. The default differs per backend for this reason. |
| `INIT_PLUSARG_FORMAT` | Untyped string, default `""` meaning the fixed `INIT_FILE`. Non-empty (for example `"ROM_HEX=%s"`): a simulation loads the image named by that plusarg and a missing plusarg is fatal at time zero. The Intel backend rejects a non-empty value at elaboration; plusargs do not exist on a board. |
| `clk_i`, `address_i`, `read_data_o` | `read_data_o` shows the word at `address_i` one rising edge later, on every edge. No enable, hold, write port or reset. |

The shared parameters are the geometry and the image selectors; the image
format behind `INIT_FILE` is backend-specific, and the Intel file adds only
its two `INTEL_*` vendor facts like the other Intel backends.

Image rules, owned here and enforced by
[`tools/build/rom_image.py`](../../../../tools/build/rom_image.py):

- **P1 completeness** is a hard precondition of Intel staging: exactly
  `DEPTH` data lines, no `@` address records, every line exactly
  `ceil(DATA_WIDTH / 4)` hex digits with value below `2**DATA_WIDTH` (unused
  high nibble bits zero), no `x`, `z`, `_`, comments, blank lines or
  carriage returns, and a final newline. Any violation fails staging closed
  and names the line; the converter never pads, truncates or reorders.
  Padding to full depth is the image producer's responsibility (the Linux
  boot image pipelines already emit exactly `DEPTH` lines).
- **P2 representation**: word `i` of the hex becomes `.mif` address `i` with
  the identical `DATA_WIDTH`-bit value, `WIDTH=DATA_WIDTH`, `DEPTH=DEPTH`,
  hex radix; a 128-bit cached line keeps the producer's byte order exactly
  as `$readmemh` loads it.
- **P3 proof**: the staging record holds sha256 of the hex and the `.mif`,
  the converter version and the converter's own source sha256, the line
  count and the completeness verdict, and the `.mif` is parsed back and
  compared word-for-word before it is written.
- **P4 portable side unchanged**: `$readmemh` semantics are kept, so a short
  image would leave words uninitialized in simulation; the difference is
  surfaced by P1 on the Intel side, never papered over with zero fill.
- **P6 plusargs**: a plusarg-selected simulation image is subject to the same
  producer expectation; the portable backend does not check it and the
  Intel backend never sees plusargs.

The Intel ROM is the only backend allowed a non-`UNUSED` `init_file`; a
Quartus configuration that lists `n2a_rom_intel.sv` must declare a staged
`.mif` for every ROM image and never pass a `.hex` to it
(`test_memory_backends.py` pins both). A simulation target that loads a
fixed image names it by bare file name and declares the tracked image as a
[builder runtime input](../../../tools/build/SPEC.md#verilator-registry-schema),
which `build.py test` stages into the target's private simulator directory;
the test verifies the staged bytes against the tracked file.

## Backend selection boundary

Each contract has exactly one portable file and one Intel file that define
the **same module name**. Product RTL instantiates the contract module and
contains no vendor primitive, `ramstyle` attribute, or `SYNTHESIS`
conditional for memory. The source list is the selection boundary:

| Contract | Portable backend (Verilator and inference) | Intel backend (Quartus source lists only) |
| --- | --- | --- |
| `n2a_sync_ram` | [`src/common/rtl/n2a_sync_ram.sv`](../../../../src/common/rtl/n2a_sync_ram.sv) | [`src/common/rtl/n2a_sync_ram_intel.sv`](../../../../src/common/rtl/n2a_sync_ram_intel.sv) |
| `n2a_sdp_ram` | [`src/common/rtl/n2a_sdp_ram_portable.sv`](../../../../src/common/rtl/n2a_sdp_ram_portable.sv) | [`src/common/rtl/n2a_sdp_ram_intel.sv`](../../../../src/common/rtl/n2a_sdp_ram_intel.sv) |
| `n2a_sdp_ram_dc` | [`src/common/rtl/n2a_sdp_ram_dc_portable.sv`](../../../../src/common/rtl/n2a_sdp_ram_dc_portable.sv) | [`src/common/rtl/n2a_sdp_ram_dc_intel.sv`](../../../../src/common/rtl/n2a_sdp_ram_dc_intel.sv) |
| `n2a_rom` | [`src/common/rtl/n2a_rom_portable.sv`](../../../../src/common/rtl/n2a_rom_portable.sv) | [`src/common/rtl/n2a_rom_intel.sv`](../../../../src/common/rtl/n2a_rom_intel.sv) |
| `n2a_tdp_ram` | [`src/common/rtl/n2a_tdp_ram_portable.sv`](../../../../src/common/rtl/n2a_tdp_ram_portable.sv) | [`src/common/rtl/n2a_tdp_ram_intel.sv`](../../../../src/common/rtl/n2a_tdp_ram_intel.sv) |
| `n2a_sync_ram_held` | [`src/common/rtl/n2a_sync_ram_held.sv`](../../../../src/common/rtl/n2a_sync_ram_held.sv) in every list; the inner `n2a_sync_ram` follows its own row | same file |

Rules enforced by
[`test_memory_backends.py`](../../../../src/common/dv/memory/test_memory_backends.py):

- No Verilator target and no Quartus configuration lists both files of a pair.
  The checked Quartus configurations are `src/*/cfg/*quartus*.json` and the
  Linux checked-in QSF `src/nand2linux/fpga/n2l_de10_lite.qsf`; the
  former Linux `cfg/de10_lite.json` source list was retired by #102 (R0) and
  the test checks it stays absent.
- Vendor simulation models never enter the Verilator flow. The only Verilator
  view of an Intel backend is the DV-only
  [`n2a_altsyncram_port_stub.sv`](../../../../src/common/dv/memory/n2a_altsyncram_port_stub.sv),
  which is listed solely by targets named `*_intel_stub` (wiring probes) and
  `common_altsyncram_stub_reject_*` (adverse shape probes with no product
  RTL) and never by a Quartus source list. The stub rejects at elaboration
  every `altsyncram` parameter combination outside the five shapes in the
  parameter table below, including clock-enable, power-up and
  initialization settings, and models only each contract's semantics
  (read-first on every port, simulator-ordered dual-clock overlap, or
  `$readmemh`-loaded ROM contents); it proves wiring and parameter legality,
  not vendor behavior.
- The Intel files request the exact parameter table below and the exact pin
  connections and tie levels listed there; any other value, a wrong clock, a
  wrong tie or a changed read-during-write mode fails the unit test, which
  also checks that representative mutations are detected.
- Because one module name lives in two differently named files, each backend
  file and the stub waive only Verilator's `DECLFILENAME` lint for themselves.
  The only other waiver is `PINMISSING` around the `altsyncram` instance in
  each Intel file, and it covers exactly the pins that do not exist in the
  requested mode: in `SINGLE_PORT` the port-B inputs `address_b` and `data_b`
  and the outputs `q_b` and `eccstatus`; in `DUAL_PORT` (either clock mode)
  the port-B write input `data_b` (port B is read-only) and the outputs `q_a`
  and `eccstatus`; in `ROM` the write inputs `wren_a` and `data_a`, the
  port-B inputs `address_b` and `data_b` and the outputs `q_b` and
  `eccstatus`; in `BIDIR_DUAL_PORT` only the output `eccstatus` (both ports
  are fully connected). Those pins stay unconnected, as Intel-generated wrappers leave them; a tied
  but mode-inapplicable input would only produce Quartus Warning 287013
  ("defined but never used") without changing the netlist. Every functional
  pin and every mode/latency/read-during-write parameter is connected or set
  explicitly; the source test pins this pin set per mode. This is not a
  Quartus warning acceptance: no 287013 is expected from these files.

A project selects a backend in its Quartus configuration by listing the Intel
file in place of the portable one. Mixing is allowed per contract: a project
may keep `n2a_sync_ram.sv` inferred while listing `n2a_sdp_ram_intel.sv`.
Behavioral evidence always comes from the portable backend and the stub
targets; Quartus fitter evidence (mode, single clock, `Old data` on the used
port relationship, depth, width, M9K count) is required for the Intel backend
in every consuming board build. Simulation never proves vendor mapping.

## Intel altsyncram parameters

Every Intel backend instantiates one `altsyncram` named `u_ram` with these
parameters. Values marked *fixed* are contract obligations; the two
`INTEL_*` module parameters default to the DE10-Lite facts and exist only so
another Intel board wrapper can select its family without changing behavior.

| Parameter | `n2a_sync_ram_intel` | `n2a_sdp_ram_intel` | `n2a_sdp_ram_dc_intel` | `n2a_rom_intel` | `n2a_tdp_ram_intel` | Why |
| --- | --- | --- | --- | --- | --- | --- |
| `operation_mode` | `SINGLE_PORT` (fixed) | `DUAL_PORT` (fixed) | `DUAL_PORT` (fixed) | `ROM` (fixed) | `BIDIR_DUAL_PORT` (fixed) | One read/write port; one write port A plus one read port B; the same with two clocks; one read-only port; two read/write ports. |
| `intended_device_family` | `INTEL_DEVICE_FAMILY`, default `MAX 10` | same | same | same | same | MAX 10 belongs to the Cyclone III style M9K family whose rules allow `OLD_DATA` on both same-clock relationships. |
| `ram_block_type` | `INTEL_RAM_BLOCK_TYPE`, default `M9K` | same | same | same | same | Explicit block request. The earlier inferred designs fitted the same geometries as M9K under `AUTO`. |
| `width_a`, `widthad_a`, `numwords_a` | `DATA_WIDTH`, `ADDR_WIDTH`, `DEPTH` | same | same | same | same | Port A geometry. |
| `width_b`, `widthad_b`, `numwords_b` | unused | equal to port A (fixed) | equal to port A (fixed) | unused | equal to port A (fixed) | No mixed-width ports. |
| `width_byteena_a`, `width_byteena_b` | `1` (fixed), port B unused | `1` (fixed), port B unused | `1` (fixed), port B unused | `1` (fixed), port B unused | `1`, `1` (fixed) | Full-word writes only (no writes at all for ROM; port B writes only in `BIDIR_DUAL_PORT`). |
| `outdata_reg_a` / `outdata_reg_b` | `UNREGISTERED` (fixed) | `UNREGISTERED` (fixed) | `UNREGISTERED` (fixed) | `UNREGISTERED` (fixed, port A) | `UNREGISTERED` (fixed, both) | One-edge latency; an output register would add a cycle. |
| `read_during_write_mode_port_a`, `read_during_write_mode_port_b` | `OLD_DATA` (fixed), port B unused | vendor default, port A is write-only | vendor default, port A is write-only | vendor default, no writes | `OLD_DATA`, `OLD_DATA` (fixed) | Same-port read-first on every writing port. The 25.1std megafunction rule set (`libraries/megafunctions/altsyncram.tdf`, read-only) places no restriction on these two parameters in `BIDIR_DUAL_PORT` mode and the MAX 10 RAM atom (`eda/sim_lib/fiftyfivenm_atoms.v`) realizes `old_data` on either port as its read-before-write (`R+W`) hardware write mode, so the choice is the contract's `OLD_DATA`, not `NEW_DATA_NO_NBE_READ`; the Quartus fit report of the consuming build confirms it. |
| `read_during_write_mode_mixed_ports` | vendor default, no port B | `OLD_DATA` (fixed) | `DONT_CARE` (fixed) | vendor default | `OLD_DATA` (fixed) | Same-clock mixed-port read-first; with two clocks the vendor forces don't-care, which is exactly the collision-undefined contract. |
| `address_reg_b`, `rdcontrol_reg_b` | unused | `CLOCK0` (fixed) | `CLOCK1` (fixed) | unused | `CLOCK0` (fixed) | Port B clocked by `clock0` (single-clock mode) or registered on `clock1` (dual-clock mode). |
| `indata_reg_b`, `wrcontrol_wraddress_reg_b`, `byteena_reg_b` | unused | unused (port B is read-only) | unused | unused | `CLOCK0` (fixed) | Port B's write data, write control and byte-enable registers on the single clock; the rule set requires them equal to `address_reg_b`. |
| `clock_enable_input_*`, `clock_enable_output_*` | `BYPASS` | `BYPASS` | `BYPASS` | `BYPASS` (port A) | `BYPASS` | No clock enables; `clocken*` are tied high and ignored. |
| `init_file` | `UNUSED` | `UNUSED` | `UNUSED` | `INIT_FILE` (the staged `.mif`) | `UNUSED` | Only the ROM has an initialization contract. |
| `init_file_layout` | unused | unused | unused | `PORT_A` (fixed) | unused | The image is the port-A word array. |
| `power_up_uninitialized` | `FALSE` | `FALSE` | `FALSE` | `FALSE` | `FALSE` | Vendor default kept explicit. |

Pin connections: `clock0` carries the single clock (`clk_i`) or the write
clock (`write_clk_i`); `clock1` is tied high except in `n2a_sdp_ram_dc_intel`
where it carries `read_clk_i`; `wren_a`, `address_a`, `data_a` carry the write
port (absent for ROM, where `address_a` carries `address_i`); `address_b` and
`q_b` carry the read port in both `DUAL_PORT` backends and `q_a` carries it in
`SINGLE_PORT` and `ROM`. In `BIDIR_DUAL_PORT` (`n2a_tdp_ram_intel`) both
ports are functional: `wren_a`, `address_a`, `data_a`, `q_a` carry port A
(`a_write_enable_i`, `a_address_i`, `a_write_data_i`, `a_read_data_o`) and
`wren_b`, `address_b`, `data_b`, `q_b` carry port B (`b_write_enable_i`,
`b_address_i`, `b_write_data_i`, `b_read_data_o`). Vendor control inputs that
exist in the mode but are not used are tied to their inactive levels
(`wren_b=0` where port B is read-only, `rden_*=1`, `byteena_*=1`, `aclr*=0`,
`addressstall_*=0`, `clock1=1` where unused). Pins that do not exist in the
mode (see the selection-boundary rules above) are left unconnected, which is
the documented vendor usage and is waived only for the stub lint; for the
true-dual-port backend that is the single output `eccstatus`.

The parameter choices are grounded in two sources, both read-only: the
installed Quartus 25.1std megafunction rule set, which forces
`read_during_write_mode_port_a` away from `OLD_DATA` only outside the Cyclone
III style families and restricts mixed-port modes to `OLD_DATA|DONT_CARE`
there, and the earlier nand2doom fit at `b2a58ae`, whose inferred arrays
Quartus itself parameterized as `SINGLE_PORT`/`OLD_DATA`/`UNREGISTERED`
(icache, `cpu_ram`, bulk staging) and
`DUAL_PORT`/`ADDRESS_REG_B=CLOCK0`/`OUTDATA_REG_B=UNREGISTERED`/
`READ_DURING_WRITE_MODE_MIXED_PORTS=OLD_DATA` (dcache, `scan_ram`), reported
as `Single Clock` with `Old data` on the used relationship. That fit is
evidence that these shapes exist on the device at one-edge latency; it is not
evidence for the explicit backends, which need their own fresh Quartus run.
The dual-clock and ROM shapes are grounded the same way: the vendor rule set
forces mixed-port `DONT_CARE` with two clocks and ROM mode takes a `.mif`,
and the earlier inferred Linux fits were parameterized by Quartus itself as
`DUAL_PORT`/`ADDRESS_REG_B=CLOCK1`/`OUTDATA_REG_B=UNREGISTERED` and `ROM`
with a `.mif`. Their fitted expectation (`Simple Dual Port`, `Dual Clock`,
`Mixed Width RDW Don't care`; `ROM`) and every M9K count are declared per
instance in the Linux [fit acceptance contracts](../../../tools/n2l-quartus/SPEC.md#native-acceptance)
and established only by the first fresh fit of the explicit backends, never
copied from history. The true-dual-port shape is grounded in the same
rule set: `altsyncram.tdf` accepts `BIDIR_DUAL_PORT` with any `OLD_DATA` /
`DONT_CARE` mixed-port value and no constraint on the two same-port values,
requires `wrcontrol_wraddress_reg_b`, `indata_reg_b` and `byteena_reg_b` to
equal `address_reg_b` (all `CLOCK0` here), and the MAX 10 atom implements
same-port `old_data` as read-before-write. No earlier fit of this shape
exists; the first consuming board build (the nand2linux shared host window)
owns its fresh fitter evidence (`True Dual Port`, `Single Clock`, `Old data`
on port A, port B and the mixed relationship, four 16,384 x 8 planes).

## Consumer mapping

Current same-clock consumers and the contract each maps to. Consumer edits
belong to the owning project issue; this table is the API guidance.

| Consumer array | Geometry | Read address | Write enable | Contract instance | Notes |
| --- | --- | --- | --- | --- | --- |
| nand2doom I-cache way data+tag (x2) | 512 x 141 packed `{tag, line}` | `request_set` (= write address) | refill | `n2a_sync_ram` | Packing preserves today's eight M9Ks per way and the fitted `Single Port` / `Port A RDW Old data` mode. Probed by `common_sync_ram_512x141`. |
| nand2doom D-cache way data (x2) | 512 x 128 | `read_set` (maintenance differs) | refill or hit | `n2a_sdp_ram` | Unchanged shape, eight M9Ks each, `Simple Dual Port` / `Mixed Width RDW Old data`. |
| nand2doom D-cache way tag (x2) | 512 x 13 | `read_set` | refill | `n2a_sdp_ram` | One M9K each. |
| nand2doom framebuffer `cpu_ram` (x4) | 16,384 x 8 | `byte_address[15:2]` (= write address) | lane write | `n2a_sync_ram` | 16 M9Ks each, `Single Port` mode preserved. Probed by `common_sync_ram_16384x8`. |
| nand2doom framebuffer `scan_ram` (x4) | 16,384 x 8 | `scan_address[15:2]` | same lane write | `n2a_sdp_ram` | 16 M9Ks each; mixed-port `Old data`. Probed by `common_sdp_ram_16384x8`. |
| nand2doom bulk UART staging | 4096 x 8 | shared | phase-selected | `n2a_sync_ram` (already) | Follows the same Quartus file selection as the other single-port arrays. |
| nand2linux display CPU-side lanes (text and font, 4 lanes each), board memory lanes | 1024 x 8, 4096 x 8 | shared | lane write | `n2a_sync_ram` (already) | Wrappers own masks; the display wrapper owns its held read today. |
| nand2linux display pixel replica lanes (text and font, `g_pixel[*].u_ram`, 4 lanes each) | 1024 x 8 | `pixel_address_i[11:2]` on `pixel_clk_i` | same reset-gated lane write on `clk_i` | `n2a_sdp_ram_dc` ([display MAS](../../nand2linux/history/display/MAS.md)) | Collision-undefined pixel data is the existing contract; the display RAM oracle initializes pixel words before the pixel clock starts. Probed by `common_sdp_ram_dc_1024x8`. |
| nand2linux cached VGA bus lanes (text and font, `g_lane[*].u_bus`, 4 lanes each) | 1024 x 8 | shared, enabled by `rd_en` | `wr_en && lane_wr_en[lane]`, no reset gating | `n2a_sync_ram_held` ([cached MAS](../../nand2linux/platform/MAS.md)) | Hold under stall and OLD data on the bus collision; `rst` qualifies assertions only. Oracle `n2l_vga_ram_contract`. |
| nand2linux cached VGA pixel replicas (text and font, `g_lane[*].u_pix`, 4 lanes each) | 1024 x 8 | `pix_word_idx` on `pix_clk` | same lane write on `clk` | `n2a_sdp_ram_dc` | Explicit replication replaced the inferred three-port array; cached QSF selects the Intel files. |
| nand2linux cached cache arrays (`n2l_cache_array u_ram`: per cache one tag array and four data-way arrays) | `2**CACHE_SET_ADRS_WIDTH` x 100 (tag), x 128 (line) | `rd_address` | `!rst && (clearing_Q1H || wr_en)`, sweep priority | `n2a_sdp_ram` ([cached MAS](../../nand2linux/platform/MAS.md)) | Consumer-owned clear sweep on the write port; oracle `n2l_array_contract`. |
| nand2linux flat boot ROM (`n2l_board_memory u_rom`, aperture `0x10000..0x14000`) | 4096 x 32 | `request_address[13:2]` | none | `n2a_rom` ([fpga MAS](../../nand2linux/fpga/MAS.md)) | Fixed image named by the top-level `BOOT_FILE` parameter; the retained staging writes the exact `.mif` and assigns that parameter. Oracle `n2l_board_memory_contract`. |
| nand2linux shared host window byte planes (`n2l_hostwin g_lane[*].u_plane`, 4 planes) | 16,384 x 8 | port A `host_win_idx` (host), port B `core_win_idx` (core) | port A: host lane write; port B: accepted core lane write | `n2a_tdp_ram` ([hostbridge HAS](../../nand2linux/hostbridge/HAS.md#shared-window-167)) | Both sides read and write; the mailbox protocol keeps the directions in disjoint areas so no same-word double write occurs. The core's Q104H word is held by the consumer while `ready_Q103H` is low. Probed by `common_tdp_ram_16384x8`. |
| nand2linux cached boot ROM (`n2l_boot_rom u_rom`) | 256 x 128 | `pick_idx` | none | `n2a_rom` ([cached MAS](../../nand2linux/platform/MAS.md)) | `BOOT_ROM_HEX_NAME` forwarded from the cached top; `PLUSARG_INIT` selects the `+BOOT_ROM_HEX=<file>` image through `INIT_PLUSARG_FORMAT`; the consumer keeps its data > fill > fetch arbitration around the storage. Oracles `n2l_boot_rom_contract`, `n2l_boot_rom_plusarg`. |

Every Linux array in the consumer inventory now composes one of these
contracts; there is no remaining inferred array in either Linux profile.

Where read and write addresses coincide, the consumer uses `n2a_sync_ram`, so
the explicit backend keeps the fitted `Single Port` topology of the earlier
inferred design; `n2a_sdp_ram` is used only where the read address is
independent. The Doom palette banks, debug queues and FIFOs are resettable
register arrays, not this contract. Quartus RAM-report names of explicit
instances take the form `<consumer>|n2a_sync_ram:<instance>|altsyncram:u_ram|...`
or `<consumer>|n2a_sdp_ram:<instance>|altsyncram:u_ram|...` (and likewise
`n2a_sdp_ram_dc`, `n2a_rom`, `n2a_tdp_ram`, or `n2a_sync_ram_held:<instance>|n2a_sync_ram:u_ram|...`
for the composition); the consumer's fitter gate must match those names and
expect `Single Port` plus `Port A RDW Mode = Old data` for `n2a_sync_ram`
(also inside `n2a_sync_ram_held`) and `Simple Dual Port` plus
`Mixed Width RDW Mode = Old data` for `n2a_sdp_ram`, all `Single Clock`;
`True Dual Port`, `Single Clock`, `Port A RDW Mode = Old data`,
`Port B RDW Mode = Old data` and `Mixed Width RDW Mode = Old data` for
`n2a_tdp_ram`; `Simple Dual Port`, `Dual Clock`, `Mixed Width RDW Mode = Don't care` for
`n2a_sdp_ram_dc`; and `ROM` for `n2a_rom`. The
expected-current total for the Doom mapping above is 166 M9Ks over 15
instances. The historical fitted figure of 162 belongs to the earlier 14-array
design before the 4096x8 bulk staging array existed; it is not evidence for
the explicit backends. A fresh fit of the explicit backends is pending and is
the only source of the fitted count.

## Independent-clock classes

Two distinct contract classes exist for a read port on another clock. They
are not settings of the same-clock modules.

| Class | Collision definition | Suitable consumer | Status |
| --- | --- | --- | --- |
| Collision-undefined dual clock | A same-address overlapping access is **permitted** and the read value is unspecified for that access only; storage stays intact. | The Linux [pixel replicas](../../nand2linux/history/display/MAS.md) | Implemented as [`n2a_sdp_ram_dc`](#independent-clock-read-replica-collision-undefined): `DUAL_PORT` on `CLOCK1` with `DONT_CARE`, which the vendor forces for two clocks. |
| Collision-excluded dual clock | A same-address access overlapping a write is **forbidden** by a specified ownership or CDC protocol and checked by assertions; no value is promised because none may occur. | Ownership-separated storage such as the [Mario dual-port RAM](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram.sv) (one writable port A with a same-port `NEW_DATA` read, a second read port B, masks, held reads, valid/reset behavior) | Not implemented; more than an assertion layer over `n2a_sdp_ram_dc`, deferred until a product consumer exists. |

Promoting the excluded class requires its own contract page section, legal
phase-varied traffic tests, an adverse check of the exclusion protocol, and
the same source-list backend rule. Neither class may be tightened or loosened
into the other silently.

## SDRAM compatibility boundary

Both existing systems transfer 128-bit lines over an x16 device, but their
command sequences and completion interfaces differ. Neither controller is
currently a common implementation.

| Property | Linux cached controller | Doom controller |
| --- | --- | --- |
| Device mode | Sequential BL8, CAS latency two | Sequential BL1, CAS latency two |
| Line transfer | One eight-beat READ or WRITE burst | Eight separately commanded single-beat READs or WRITEs |
| Completion | Read response-valid; writes complete through the existing idle/busy sequencing | One completion response with error status for an accepted read or write |
| Phase and capture | Device clock inverted relative to controller; board read capture is CL-1, distinct from the simulation package profile | Preserve its separate command/CAS capture state sequence and board adapter timing |
| Current board profile | 12.5 MHz SoC/controller, 180-degree SDRAM phase, 25 MHz pixel clock | 25 MHz system/controller profile |

Linux's [cached HAS](../../nand2linux/platform/HAS.md) and
[MAS](../../nand2linux/platform/MAS.md) own its profile, captured request channels,
posted writes, refresh interval/deadline and read-capture selection. Preserve
its existing power-up cycle count rather than recalculating it from a nominal
frequency: the board's 5000 cycles are 400 microseconds at 12.5 MHz. Its
controller initializes with eight refresh commands. Doom's
[memory HAS](../../nand2doom/memory/HAS.md) and
[MAS](../../nand2doom/memory/MAS.md#sdram-controller) own its request acceptance,
response/error behavior, two initialization refreshes, per-beat commands,
precharge and refresh scheduling. Neither profile inherits the other's timing.

A future Linux BL8 extraction may mechanically promote its controller and
package while retaining a thin product wrapper. Doom is not a compatible
consumer merely because its line width matches. A common implementation must
name a real compatible consumer and keep existing port/phase/protocol behavior;
no controller merge or BL1-to-BL8 conversion is authorized by this boundary.

Promotion evidence must preserve request capture and payload stability, write
masks, beat ordering, initialization commands, read-capture phase, refresh
bound/deadline and completion behavior. Use the existing
[Linux cached DV plan](../../nand2linux/platform/DV.md) and
[Doom memory DV plan](../../nand2doom/memory/DV.md) as separate behavioral
obligations. A pin-level model checks command and data phases; a fast line
model alone cannot prove them. Changed FPGA integration additionally needs its
own timing/phase and inference evidence. No new physical activity or validation
run is implied by these requirements.
