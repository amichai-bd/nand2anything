# Common synchronous RAM verification plan

This plan covers the `n2a_sync_ram` contract, the `n2a_sdp_ram` and
`n2a_tdp_ram` contracts owned by the [shared contracts page](SHARED_CONTRACTS.md),
and the backend selection boundary between their portable and Intel files.

## Strategy

The `common_sync_ram` cocotb target drives only public ports at 25 MHz. An
independent Python dictionary represents initialized words. The scoreboard
computes each registered read from the pre-edge model, then applies an enabled
write, so it derives directly from the HAS cycle contract rather than the RTL
array implementation.

The test is deterministic with seed 20, has an explicit cycle budget and wall
timeout, leaves waves off by default, and keeps all generated output under
`workdir/` through the common builder.

## Behavioral coverage

| Requirement | Check |
| --- | --- |
| Minimum address | Write and read address zero with pattern `0xa5a55a5a`. |
| Maximum address | Write and read address `DEPTH-1` with pattern `0x5a5aa5a5`. |
| Independent storage | Write another address, return to address zero, and compare against the dictionary. |
| Overwrite | Replace address zero and observe the new word on a following read. |
| Read-first collision | On the overwrite edge, require the old word at `read_data_o`. |
| Data patterns | Exercise complementary, mixed-zero/one, and overwrite patterns within `DATA_WIDTH`. |
| Bounds | Complete within 16 cycles and a 20 microsecond cocotb timeout. |

The test never treats uninitialized memory or the startup output as known.

## Configuration failures

The four native targets below independently instantiate zero data width,
too-small and non-power-of-two depths, and an address-width mismatch. Each
warnings-fatal Verilator binary probe must compile and then return nonzero with
the matching `n2a_sync_ram` diagnostic at time zero.

| Target | Invalid configuration | Required diagnostic |
| --- | --- | --- |
| `common_sync_ram_invalid_data_width` | `DATA_WIDTH=0` | `DATA_WIDTH must be at least 1` |
| `common_sync_ram_invalid_min_depth` | `DEPTH=1` | `DEPTH must be a power of two and at least 2` |
| `common_sync_ram_invalid_depth` | `DEPTH=3` | `DEPTH must be a power of two and at least 2` |
| `common_sync_ram_invalid_addr_width` | `DEPTH=8`, `ADDR_WIDTH=2` | `ADDR_WIDTH must equal $clog2(DEPTH)` |

These negative probes write their build products below `workdir/`; they are
kept separate from the single positive regression target so an intentional
failure cannot be mistaken for a failing product test.

## Simple-dual-port contract

`common_sdp_ram` drives only the public ports of `n2a_sdp_ram` at 25 MHz with
seed 21 and a 24-cycle budget under a 40 microsecond cocotb timeout. The
Python dictionary oracle applies the SHARED_CONTRACTS cycle model: sample the
pre-edge word at the read address, then apply an enabled write. Widths come
from the ports, so the identical testcase runs on the geometry fixtures.

| Requirement | Check |
| --- | --- |
| Initialized reads | Write addresses 0, `DEPTH-1` and 1 while reading elsewhere, then read each back with lane-distinct patterns. |
| Independent addresses | Four consecutive registered reads of different words, one per edge. |
| Distinct-address write | A write beside a read of another address neither disturbs that read nor is lost. |
| Read-first collision | Same-edge same-address write of a word differing in every bit returns the complete old word; the next read returns the new word. |
| Disabled write | `write_enable_i` low leaves storage unchanged whatever the write address and data. |
| No hold | Alternating read addresses change the output on every edge. |
| Stable address | A constant read address keeps reporting its stored word across edges while unrelated writes proceed. |

| Target | Backend and geometry |
| --- | --- |
| `common_sdp_ram` | portable, default 256 x 32 |
| `common_sdp_ram_16384x8` | portable, nand2doom framebuffer bank geometry |
| `common_sdp_ram_512x141` | portable, nand2doom packed I-cache way geometry |
| `common_sdp_ram_intel_stub` | `n2a_sdp_ram_intel.sv` driven through the DV `altsyncram` port stub, default geometry |
| `common_sync_ram_intel_stub` | `n2a_sync_ram_intel.sv` through the same stub, using `sync_ram_contract` |
| `common_sync_ram_asic` | `n2a_sync_ram_asic.sv`, behavioral soft memory, default geometry, `sync_ram_contract` |
| `common_sync_ram_512x141` | portable `n2a_sync_ram`, nand2doom packed I-cache way geometry, `sync_ram_contract` |
| `common_sync_ram_16384x8` | portable `n2a_sync_ram`, nand2doom framebuffer CPU bank geometry, `sync_ram_contract` |

The `*_intel_stub` targets prove only that the Intel wrappers lint
warning-clean, wire the contract ports to the intended vendor ports, and
request a parameter set the stub accepts. They prove nothing about the Intel
primitive's semantics or mapping: the stub implements the contract's
read-first semantics by construction, so passing it is not an equivalence
claim between the portable and Intel backends. Only Quartus fitter evidence
establishes the vendor behavior.

Any change to an Intel wrapper's pin set or parameters reruns both `*_intel_stub`
targets and the source test before a fresh Quartus fit; the stub accepts
unconnected mode-inapplicable pins because the wrappers waive `PINMISSING`
only around the vendor instance.

Negative targets `common_sdp_ram_invalid_data_width`, `common_sdp_ram_invalid_depth`
and `common_sdp_ram_invalid_addr_width` mirror the single-port probes with
`n2a_sdp_ram` diagnostics.

## True-dual-port contract

`common_tdp_ram` drives only the public ports of `n2a_tdp_ram` at 25 MHz with
seed 22 and a 26-cycle budget under a 40 microsecond cocotb timeout
(`test_tdp_ram.py`, testcase `tdp_ram_contract`). The Python dictionary
oracle applies the SHARED_CONTRACTS cycle model per port: sample the pre-edge
word at each port's address, then apply the enabled writes of both ports. The
test never drives two enabled writes to one address on one edge (the contract
forbids it and defines no winner). Widths come from the ports, so the
identical testcase runs on the geometry fixture and the Intel wrapper.

| Requirement | Check |
| --- | --- |
| Initialized reads | Port A writes addresses 0, `DEPTH-1` and 1 while port B reads elsewhere and, once known, sees those words unchanged. |
| Cross-port reads | Four edges on which both ports read different initialized words, one word per port per edge. |
| Same-port read-first, port A | An A write of a word differing in every bit returns the old word on `a_read_data_o` that edge; both ports read the new word next edge; B's same-edge read of another address is undisturbed. |
| Same-port read-first, port B | The same on port B with A reading another address. |
| Mixed-port read-first | A writes X while B reads X (old word on B and on A), then B writes Y while A reads Y (old word on A and on B); the next reads return the new words. |
| Disabled writes | Both write enables low leave storage unchanged whatever the write addresses and data. |
| Two distinct writes | Both ports write different addresses on one edge; each lands and each port's same-edge output is its own old word; each port then reads the other's word. |
| No hold, stable address | Alternating addresses change both outputs every edge; a constant A address keeps reporting its stored word while B writes elsewhere. |

| Target | Backend and geometry |
| --- | --- |
| `common_tdp_ram` | portable, default 256 x 32 |
| `common_tdp_ram_16384x8` | portable, nand2linux shared host window byte-plane geometry |
| `common_tdp_ram_intel_stub` | `n2a_tdp_ram_intel.sv` driven through the DV `altsyncram` port stub (its `BIDIR_DUAL_PORT` shape), default geometry |

Negative targets `common_tdp_ram_invalid_data_width`, `common_tdp_ram_invalid_depth`
and `common_tdp_ram_invalid_addr_width` mirror the simple-dual-port probes
with `n2a_tdp_ram` diagnostics; their oracles are in `negative_oracles.json`.
The consumer-level integration is `n2l_hostwin_soc` and
`n2l_hostbridge_contract` ([hostbridge DV](../../nand2linux/hostbridge/DV.md)).

## Independent-clock collision-undefined contract

`test_sdp_ram_dc.py` drives `n2a_sdp_ram_dc` with a 25 MHz write clock and a
read clock from a fixed table, one testcase per relationship: `aligned`
(40 ns, same phase), `half` (80 ns), `fast` (34 ns; gcd 2 ns, so the read
edge walks through twenty phases against the write edge) and `offset`
(40 ns, read edges 13 ns late). Seed 22; `DV_MAX_CYCLES` = 64 bounds the read
edges; 60 microsecond cocotb timeout.

Oracle and masking policy: a Python history of (write edge time, value) per
address. Every read is sampled as a raw simulator value at its read edge and
evaluated only after two write periods have passed, so the write history
around it is complete. A read whose edge lies within one write-clock period
of a write to the same address is **masked**: the value is never converted
or compared, because the contract makes it unspecified and Verilator's
resolution is an artifact. The window is a conservative test policy owned by
this plan, not a contract or timing bound. Unmasked reads must equal the last
write before the edge. The test fails unless checked reads are at least 75%
of all reads and at least 32, and the read-edge times must lie on the
predicted grid so the collision writer's targeting is validated.

| Requirement | Check |
| --- | --- |
| Write then read on every relationship | Four words written, settled, each read twice. |
| Distinct-address write beside a read | A concurrent read of another address is unaffected and the write lands. |
| Burst while reading | Eight consecutive-address writes while one address is read on every read edge: stable. |
| Deliberate overlap | A reader consumes every read edge of one address while `collide_write` lands a write at a write edge inside the window of a read edge (found from the predicted grid, up to eight write periods); at least one read is masked, post-window reads and a further read return the new word, neighbours are unaffected. |
| No hold | Six alternating reads with differing words change the output every edge. |
| Disabled write | `write_enable_i` low leaves storage unchanged. |
| Final readback | Every written word, including the burst addresses, reads back. |

| Target | Backend and geometry |
| --- | --- |
| `common_sdp_ram_dc_aligned`, `_half`, `_fast`, `_offset` | portable, default 256 x 32, one relationship each |
| `common_sdp_ram_dc_1024x8` | portable, nand2linux pixel replica lane geometry, `fast` |
| `common_sdp_ram_dc_intel_stub` | `n2a_sdp_ram_dc_intel.sv` through the DV stub, `aligned` |
| `common_sdp_ram_dc_invalid_depth`, `_invalid_data_width`, `_invalid_addr_width` | native negatives with `n2a_sdp_ram_dc` diagnostics |

Explicit non-goal: no CDC, metastability or clock-ordering claim.

## Held-read composition

`test_sync_ram_held.py` (seed 23, 40 cycles, 40 microseconds) drives
`n2a_sync_ram_held` at 25 MHz. Oracle: a memory dictionary plus a held
register; at edge N the expected output is the pre-edge word at the address
when `read_enable_i` is high, else the previous expected output, and an
enabled write lands after the sample. Nothing is compared until the first
enabled read has completed.

| Requirement | Check |
| --- | --- |
| Enabled reads | Three initialized words, one edge each. |
| Hold | Five disabled edges with changing address and write traffic, plus a write to the frozen address: output frozen. |
| Re-enable | The new word appears one edge later (no added latency). |
| Enabled collision | Same-edge same-address enabled read plus write returns the OLD word; the next enabled read the new one. |
| Disabled collision | Disabled read plus same-address write leaves the output; the following enabled read returns the new word. |
| Toggling | `read_enable_i` alternating every edge over changing addresses. |
| Readback | Every traffic word reads back. |

Targets: `common_sync_ram_held` (portable inner RAM), `common_sync_ram_held_1024x8`
(Linux CPU-side lane geometry), `common_sync_ram_held_intel_stub` (composition
over `n2a_sync_ram_intel.sv` through the DV stub), and the native negative
`common_sync_ram_held_invalid_depth` with the wrapper's own diagnostic.

## Synchronous ROM contract

`test_rom.py` (seed 24, 48 cycles, 40 microseconds) selects the committed
image for the port geometry (`rom_images/rom_16x8.hex` or
`rom_images/rom_4096x32.hex`, generated by `tools/build/rom_image.py`
`fixture_image` with a non-zero last word) and parses it under the exact
image rule as the oracle. The fixture names the image by bare file name; the
target's `runtime_inputs` entry makes `build.py test` stage the tracked file
into the simulator directory, and the test first proves the staged bytes
equal the tracked file and that `runtime_inputs.json` names that source.

| Requirement | Check |
| --- | --- |
| Full sweep (16 x 8) | Every address once in a stride order, one edge each. |
| Sparse sweep (4096 x 32) | Corners, middle, a fixed odd word and sixteen seeded addresses. |
| Back-to-back | Address changes every edge follow one edge later. |
| Constant address | The word is stable across edges. |
| Startup | Output before the first edge is not sampled. |

| Target | Backend and image |
| --- | --- |
| `common_rom_16x8`, `common_rom_4096x32` | portable, committed images |
| `common_rom_intel_stub` | `n2a_rom_intel.sv` through the DV stub, which `$readmemh`-loads the same hex |
| `common_rom_invalid_depth`, `common_rom_invalid_data_width` | native negatives |
| `common_rom_missing_plusarg` | native: `INIT_PLUSARG_FORMAT` set, no plusarg given, fatal at time zero |

The positive plusarg-selected image case is a consumer target, not a common
one: the builder has no per-target plusarg field, so the Linux cached boot ROM
fixture `n2l_cached_boot_rom_plusarg` ([cached DV](../../nand2linux/platform/DV.md#cached-boot-rom-contract))
runs natively with `+BOOT_ROM_HEX=<tracked image>` supplied by the scheduled
runner and checks the first and last rows against constants pinned to that
image. Here only the missing-plusarg negative exists.

Source-only image tests in
[`tools/build/tests/test_rom_image.py`](../../../../tools/build/tests/test_rom_image.py)
pin the completeness rule (line-numbered fail-closed cases including
`DEPTH ± 1` lines, `@` records, short/long lines, `x`/`z`/`_`, comments,
blanks, CRLF, missing final newline, 1-bit and 13-bit widths with high-bit
rejection), deterministic version-stamped `.mif` output with exact header and
entries, round trip of the committed images and of a 128 x 256 cached-line
image with full-width sentinels, the staging record (hashes, converter
version and source hash, line count), a fail-closed `.mif` parser, and that
the committed fixtures equal the generator output.

## Adverse stub probes

Seven native targets `common_altsyncram_stub_reject_*` instantiate the DV
stub directly with a forbidden shape (two-clock `OLD_DATA`, dual-clock
`rdcontrol_reg_b` on `CLOCK0`, single-clock `DONT_CARE`, ROM without an
image, initialized RAM, a port-A clock enable, `power_up_uninitialized`
`TRUE`) and must exit nonzero with the stub's diagnostic at time zero. They
list no product RTL. The stub's `BIDIR_DUAL_PORT` rules (both same-port
modes `OLD_DATA`, mixed-port `OLD_DATA`, every port-B register on `CLOCK0`,
full-word port-B writes) are pinned by the source test's message list and
exercised positively by `common_tdp_ram_intel_stub`.

## Negative target oracles

A native negative target passes only when all of these hold, never on a
bare nonzero exit: the compile exited 0 with no `%Error` or `%Warning` and
produced the builder's exact executable; the simulator exited nonzero; its
output holds exactly one `%Fatal` line, and that line parses to the listed
RTL or stub basename, the exact hierarchical scope
`<fixture>.dut.<generate label>` (Verilator 5 prints a native `$fatal`
hierarchy without a `TOP.` prefix; the held composition adds its inner
instance) and the exact message; the only permitted `%Error` line is
Verilator's single companion `%Error: <file>:<line>: Verilog $stop` whose
basename and line equal the matched fatal's; the fixture's own `forbid`
fallback ("... was accepted") is absent; no `%Warning` appears; and the run
did not time out. Any additional, unrelated or unparseable fatal or error
fails the target. The per-target identities live in
[`negative_oracles.json`](../../../../src/common/dv/memory/negative_oracles.json)
as `any_of` lists (one identity, except the held wrapper whose inner RAM
rejects the same geometry and either initial may end the simulation);
`test_memory_backends.py` requires an entry for every common memory native
target, requires each identity's RTL to be a listed source declaring that
label and message and `forbid` to be in the fixture, rejects mangled
declarations, requires every fixture
to set `DATA_WIDTH` explicitly to the width of its connected data ports (so
a lint diagnostic cannot preempt the parameter assertion), and requires the
ROM negative fixtures to load images of exactly their clamped implementation
geometry (`rom_invalid_depth_3x8.hex`, `rom_invalid_data_width_16x1.hex`) so
no image-loading diagnostic can stand in for the label. Negative targets
that have never been executed keep that status until a supervised run
records the oracle verdict; a syntax error that happens to exit nonzero is
not a pass.

## Backend boundary unit test

`python3 -m unittest src/common/dv/memory/test_memory_backends.py` needs no
simulator. It requires each pair of backend files to define one module name
with identical public ports and contract parameters, requires
`n2a_sync_ram_asic.sv` to match the portable port list, contract parameters,
and read-first macros without an `` `ifdef ``, pins the exact
`altsyncram` parameter table and the exact pin connections and tie levels per
Intel file (and checks that wrong-clock, wrong-tie and mixed-RDW mutations are
detected; for the true-dual-port backend also the two same-port modes and the
functional `wren_b`/`data_b` pins), keeps per-contract forbidden literals, forbids `ifdef` in backend
files including the ASIC file, checks the held composition is backend-neutral and the ROM backends
share their image selectors, forbids both backends of a pair, more than one
`n2a_sync_ram` backend, the ASIC file in a Quartus list, or the DV stub in
any Verilator target or Quartus source list (the Linux checked-in QSF and the
Doom configuration), requires the stub only in `*_intel_stub` and
`common_altsyncram_stub_reject_*` targets, requires a `.mif` staging entry for
any Quartus configuration that lists `n2a_rom_intel.sv`, and requires the
committed ROM images to be tracked despite the global `*.hex` ignore rule.

## Limits

Portable RTL simulation and the stub targets establish cycle behavior and
wiring, not a particular FPGA RAM primitive, mode or resource count. A
consuming FPGA issue owns fresh Quartus fitter evidence for the explicit Intel
backends: mode, clocking (`Single Clock` or `Dual Clock`), `Old data` or
`Don't care` on the used relationship, `ROM` with the staged image, depth,
width and M9K count per instance. Colliding dual-clock values, byte lanes,
image production and project address errors are outside these contracts.

## Enabled SDP sibling contract

The [enabled same-clock SDP contract](SHARED_CONTRACTS.md#enabled-simple-dual-port-same-clock-ram)
owns independent read/write enables and read-first collision semantics for the
Linux cache tag and single line-wide data arrays. The portable and Intel-stub
`enabled_sdp_contract` oracle initializes distinct 128-bit patterns, toggles
addresses while disabled, writes the last-read address while disabled, and
checks enabled same-address OLD_DATA and subsequent read visibility. The
always-enabled SDP consumers retain their existing oracle and interface.
