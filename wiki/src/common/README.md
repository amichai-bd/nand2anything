# Common RTL inventory and promotion contract

## Purpose and authority

This page owns the cross-project decision about which migrated RTL concepts
belong in `src/common/`, which remain project-owned, and which require more
evidence before promotion. It is an inventory and implementation plan, not an
RTL specification. An accepted common block receives its own HAS and MAS in
the implementation issue named below; those pages then own its interface and
microarchitecture.

The repository [ownership map](../../ownership.md),
[RTL BKM](../../bkm/bkm_rtl.md), and [wiki BKM](../../bkm/bkm_wiki.md) remain
authoritative. In particular, a common block needs a project-neutral contract,
a named real consumer, and common behavior tests. Project address maps, pixel
policy, packet protocols, memory images, and board pins stay in project
wrappers.

Every migration must search this page and the implemented `src/common/`
contracts before adding a local duplicate. An `Accepted common` row means the
named implementation issue may create the contract; it does not authorize
copying reference RTL.

## Reference snapshots and reuse authority

The inventory was made from clean local checkouts at these exact revisions.
Remote URLs identify the durable source; local filesystem locations are not
part of the contract.

| Reference | Revision | License and provenance finding | Permitted use in nand2anything |
| --- | --- | --- | --- |
| owner-authored Game Boy baseline | `21614b96fdd7ff0fa101c13a504ba15c533adf34` | No repository-root license was present. Most candidate files have no SPDX declaration. `src/rtl/storage/n2m_sdram_ctrl.sv` and its package explicitly use the adjacent MIT license, SHA-256 `16de8866e862560fdf969e5ef613b621f81c78a36eacbf82fd8aa549aaa1d80a`. | Use behavior and interfaces as migration evidence. Independently rewrite unlicensed candidates. A later issue may adapt the specifically MIT-licensed SDRAM files only if it records the notice, exact source hashes, compatibility, and verification. |
| owner-authored Linux baseline | `e8084fb072bef2ffcdcd374b76db0ee9195e82be` | No repository-root license was present. `src/rtl/mafia/` is an explicit MIT subtree derived from `FPGA-MAFIA/fpga_mafia` revision `0939fe7586f472942f64003c26048e1bf37e5c85`; its retained license has SHA-256 `16de8866e862560fdf969e5ef613b621f81c78a36eacbf82fd8aa549aaa1d80a`. Other candidate files have no applicable license declaration. | Independently rewrite unlicensed candidates. A later issue may adapt selected Mafia RTL with its MIT notice and provenance manifest, but only after the destination contract and focused tests exist. |

For this page, **copy** means retaining substantially identical source,
**adapt** means deriving implementation from licensed source while preserving
the required notice and provenance, and **rewrite** means implementing the
nand2anything specification independently. Public readability or common
authorship does not substitute for an explicit reuse license. No direct copy is
approved by this inventory.

## Canonical common paths

Synthesizable modules and headers live directly in `src/common/rtl/`.
Python tests and simulation fixtures live in `src/common/dv/<block>/`.
Shared FPGA adapters and software belong in `src/common/fpga/` and
`src/common/sw/` only when a real shared consumer exists. Wiki block ownership
stays here. Public module interfaces and macro argument order are stable.

## Canonical foundation decisions

### Assertion and sequential macros

The sequential API lives at `src/common/rtl/macros.vh`; the assertion API
lives at `src/common/rtl/assertion_macros.vh`. The sequential header includes
the assertion header to preserve the existing combined API. The prefix is `N2A_`; migrated
legacy `N2M_` and cached-Linux names do not become parallel common vocabularies.

The accepted assertion surface is:

| Macro | Contract |
| --- | --- |
| `N2A_ASSERT(NAME, CLK, RESET, PROPERTY)` | Concurrent property sampled on `CLK`, disabled while active-high `RESET` is asserted; `$fatal` terminates the Verilator test with a nonzero result. Omitted under `SYNTHESIS`. |
| `N2A_ASSERT_NO_RESET(NAME, CLK, PROPERTY)` | The same without a reset-disable condition; only for behavior meaningful from the first sampled edge. |
| `N2A_ASSERT_NEVER(NAME, CLK, RESET, CONDITION)` / `N2A_ASSERT_KNOWN(NAME, CLK, RESET, SIGNAL)` | Negation and `!$isunknown` through `N2A_ASSERT`. `KNOWN` is documentation only under two-state Verilator; Python checks still reject wrong values. |
| `N2A_ASSERT_PROPERTY(NAME, CLK, RESET, PROPERTY)` / `_NO_RESET(NAME, CLK, PROPERTY)` | Concurrent property with the default failure action (message, continue). Omitted under `SYNTHESIS`. |
| `N2A_ASSERT_AFTER_RESET(NAME, CLK, RESET, PROPERTY)` | Fatal concurrent property armed one `CLK` edge after asynchronous `RESET` releases, through the declared `NAME_armed_q` support flop. Omitted under `SYNTHESIS`. |
| `N2A_ASSERT_HISTORY_RST(TYPE, NAME, NEXT, CLK, RESET)` | Declares one simulation-only support register `TYPE NAME` updated by the inline expression `NEXT` through `N2A_DFF_RST`; only assertions may read it. Omitted under `SYNTHESIS`. |
| `N2A_ASSERT_ERROR(NAME, CLK, RESET, PROPERTY)`, `_NO_RESET`, `_NEVER`, `_KNOWN` | Concurrent property with `$error("N2A_ASSERT %m.%s failed", NAME)`; simulation continues. Disabled only by `N2A_DISABLE_ASSERTIONS`, never by `SYNTHESIS`. |
| `N2A_ASSERT_ERROR_STABLE_WHEN(NAME, CLK, RESET, HOLD, SIGNAL)` | Error-severity `$stable(SIGNAL)` one cycle after `HOLD`, through the declared `NAME_held_prev` flop; see the [clock/reset HAS](clock_reset/HAS.md#linux-assertion-history-form). |
| `N2A_ASSERT_CLOCKED(CLK, RESET, CONDITION)`, `_FATAL(CLK, RESET, CONDITION, MESSAGE)`, `_ERROR(CLK, RESET, CONDITION, MESSAGE)` | Immediate assertion evaluated with active-region values at `posedge CLK` while `!(RESET)` (default action, `$fatal(1, MESSAGE)`, or `$error(MESSAGE)`). Omitted under `SYNTHESIS`. |
| `N2A_ASSERT_CLOCKED_WHEN(CLK, RESET, GUARD, CONDITION)`, `_FATAL_WHEN`, `_ERROR_WHEN` | The same with a real nested `if (GUARD)` branch (four-state exact). |
| `N2A_ASSERT_CLOCKED_ARST(CLK, RESET, CONDITION)`, `_ARST_WHEN`, `_ARST_FATAL`, `_ARST_FATAL_WHEN` | The clocked forms for an asynchronous-reset domain: event control `posedge CLK or posedge RESET`, body in the `else` of a positive `if (RESET)` exactly like the original processes, so the check runs at clock edges when reset is not asserted and a four-state X reset takes the else branch as the original did. |
| `N2A_ASSERT_CLOCKED_FATAL_UNGUARDED`, `_ERROR_UNGUARDED`, `_FATAL_WHEN_UNGUARDED`, `_ERROR_WHEN_UNGUARDED`, `_ARST_FATAL_UNGUARDED`, `_ARST_FATAL_WHEN_UNGUARDED` | Identical bodies that stay present under `SYNTHESIS`, for checks that were never synthesis-guarded. |
| `N2A_ASSERT_PARAM(LABEL, CONDITION, MESSAGE)` | Module-scope elaboration check: `generate if (!(CONDITION)) begin : LABEL initial $fatal(1, MESSAGE); end endgenerate`, always present. |
| `N2A_ASSERT_INITIAL(CONDITION)` | Time-zero default-action immediate assertion, omitted under `SYNTHESIS`. |

Choosing a form never changes the original inclusion, sampling class, or
severity; the [RTL BKM](../../bkm/bkm_rtl.md#assertions) maps each original
shape to its form. `N2A_ASSERT_IMMEDIATE*` and `N2A_COMPAT_ASSERT*` are
transition-only forms owned by the
[clock/reset HAS](clock_reset/HAS.md#transition-only-forms).

Registers are blocking next-state logic plus exactly one of these forms; each
expands to one state-owning `always_ff` and never hides a clock-domain
crossing:

| Macro | Required expansion |
| --- | --- |
| `N2A_DFF(Q, D, CLK)` | One positive-edge assignment. |
| `N2A_DFF_EN(Q, D, CLK, ENABLE)` | The same assignment guarded by a clock enable. |
| `N2A_DFF_RST(Q, D, CLK, RESET)` | Active-high synchronous reset to `'0`, otherwise assign `D`. |
| `N2A_DFF_RST_VAL(Q, D, CLK, RESET, VALUE)` | Active-high synchronous reset to the explicit `VALUE`. |
| `N2A_DFF_RST_EN(Q, D, CLK, ENABLE, RESET, VALUE)` | Reset priority, then enable, with an explicit reset value. |
| `N2A_DFF_ARST_VAL(Q, D, CLK, RESET, VALUE)` | Active-high asynchronous assertion for state whose owning spec requires it; synchronous forms remain the default. |
| `N2A_DFF_ARST_EN(Q, D, CLK, ENABLE, RESET, VALUE)` | Asynchronous reset priority, then enable. |
| `N2A_DFF_ARRAY_EN(MEM, NEXT_MEM, CLK, ENABLE)` | Register array: every element `$low..$high` copied from `NEXT_MEM` under `ENABLE`. Never a RAM. |
| `N2A_DFF_ARRAY_RST_EN(MEM, NEXT_MEM, CLK, ENABLE, RESET)` | Synchronous reset clears every element to `'0` with priority over the enabled copy. |
| `N2A_DFF_ARRAY_RST_RANGE(MEM, NEXT_MEM, CLK, RESET, LOW, HIGH)` | Enable-less explicit-bound array: reset sweeps `LOW..HIGH` to `'0`, otherwise every element is captured each edge (no constant-enable expression). |
| `N2A_DFF_ARRAY_EN_RANGE(MEM, NEXT_MEM, CLK, ENABLE, LOW, HIGH)` / `N2A_DFF_ARRAY_RST_EN_RANGE(MEM, NEXT_MEM, CLK, ENABLE, RESET, LOW, HIGH)` | The same bodies with caller-named element bounds, for an array that is an indexed slice of a larger array (one bank of `x[0:1][0:255]`): synthesis rejects `$low`/`$high` on an indexed expression. |
| `N2A_MEM_WRITE(MEM, CLK, WRITE_ENABLE, ADDRESS, DATA)` | Memory write port: one indexed word per edge, no reset. |
| `N2A_MEM_WRITE_LANES(MEM, CLK, WRITE_ENABLE, ADDRESS, DATA, LANE_ENABLE, LANE_WIDTH)` | Lane-masked memory write port; lane `l` covers bits `[l*LANE_WIDTH +: LANE_WIDTH]`. |
| `N2A_MEM_READ(Q, MEM, CLK, ADDRESS)` / `N2A_MEM_READ_EN(Q, MEM, CLK, READ_ENABLE, ADDRESS)` | Registered memory read port every edge, or holding when the read enable is low. |
| `N2A_MEM_WRITE_ARST_GATED(MEM, CLK, RESET, WRITE_ENABLE, ADDRESS, DATA)` | Memory write port in an asynchronous-reset domain: event control `posedge CLK or posedge RESET`, empty positive reset branch, write in the `else` when `WRITE_ENABLE`; storage is never cleared. Keeps the reset net asynchronous-only for that module. |
| `N2A_MEM_WRITE_RST(MEM, CLK, WRITE_ENABLE, ADDRESS, DATA, RESET)` | Register file: synchronous reset sweeps every element to `'0` with priority over the indexed write. Not an inferred RAM. |
| `N2A_MEM_INIT_FILE(MEM, FILE)` | Behavioral initialization `initial $readmemh(FILE, MEM)`, present in simulation and synthesis (initialized memory inference). A functional contract of the owning block, never a diagnostic; adds no reset. |
| `N2A_MEM_INIT_PLUSARG(MEM, PLUSARG_FORMAT, PATH_BITS, MESSAGE)` | Declares `MEM_init_path` of `PATH_BITS` bits; at time zero `$readmemh` from the `+FORMAT` value, else `$fatal(1, MESSAGE)`. Unguarded; used only inside a parameter-selected simulation branch. |
| `N2A_PLUSARG_INT(VAR, FORMAT, DEFAULT)` | Time-zero integer knob: `VAR = DEFAULT`, overwritten when the plusarg is present. Unguarded. |
| `N2A_PLUSARG_CHOICE2(VAR, FORMAT, DEFAULT, KEY_A, VALUE_A, KEY_B, VALUE_B, MESSAGE)` | Time-zero two-choice string knob through a macro-owned automatic task (`VAR_plusarg_read`, task-local `string`): absent selects `DEFAULT`, `KEY_A`/`KEY_B` select their values, anything else `$fatal(1, MESSAGE, value)`. Unguarded. |

Read and write ports of one array are separate processes; nonblocking
semantics make a same-edge same-address collision read-first (old data), the
conventional inferred simple-dual-port shape. The argument order above is
normative. Generated clocks, synchronizer chains, multi-register protocols,
and whole-memory next-state copies remain explicit RTL or a memory-backend
contract. `N2A_NBA` and `N2A_COMPAT_DFF*` are transition-only and are style
violations at product call sites.

### Explicit reset and CDC modules

Issue #7 owns two structurally visible modules under
`src/common/rtl/`:

- `n2a_reset_sync` accepts an active-high asynchronous reset and one destination
  clock, asserts its output asynchronously, and releases it only after at least
  two destination-clock edges. Its stage chain and Intel/portable synchronizer
  attributes remain visible in the module. Each destination clock domain gets
  a separate instance; PLL-lock qualification and power-up delays stay in the
  project or board wrapper.
- `n2a_cdc_bit_sync` accepts one asynchronous level and one destination clock
  and publishes the level after at least two explicit stages. It is for a
  stable single-bit level only. It is not valid for pulses, correlated buses,
  Gray-code counters, request/acknowledge protocols, or reset release.

Both modules reject fewer than two stages and define their reset output value.
Their first stage is never consumed functionally. UART RX and PS/2 receivers
may instantiate the bit synchronizer, but their sampling and edge-detection
logic remains visible in the protocol module. Frame ownership, FIFO pointers,
multi-bit state, and event transfer require an explicit handshake, toggle,
Gray-code, or dual-clock-memory contract. No macro may instantiate or disguise
either synchronizer.

Clock enables remain local data-path control using an explicit `if (enable)`
or the limited macro above. Fabric-generated clocks are not a common idiom.

The implemented interface, structure, and verification ownership now live in
the [clock/reset HAS](clock_reset/HAS.md), [MAS](clock_reset/MAS.md), and
[DV plan](clock_reset/DV.md).

The portable one-clock RAM implementation is owned by the
[memory HAS](memory/HAS.md), [MAS](memory/MAS.md), and
[DV plan](memory/DV.md). The sibling simple-dual-port, independent-clock
collision-undefined and initialized-ROM contracts, the held-read
composition, and the Intel backend selection boundary are owned by the
[shared memory contracts](memory/SHARED_CONTRACTS.md). None of them changes
the project-owned memory classes listed below.

The promoted RV32 integer register file is owned by the
[RISC-V HAS](riscv/HAS.md), [MAS](riscv/MAS.md), and
[DV plan](riscv/DV.md). It is independently implemented and shared by
nand2doom and nand2linux; other CPU blocks are not implicitly common.

The reusable 8-N-1 byte transport is owned by the
[UART HAS](uart/HAS.md), [MAS](uart/MAS.md), and [DV plan](uart/DV.md).
Packet, loader, console, FIFO, and address-map policy remains project-owned.

## Current memory and SDRAM sharing boundary

The [owning common memory boundary](memory/SHARED_CONTRACTS.md) records the
#90 prospective portable/Intel contract classes and the incompatible Linux BL8
and Doom BL1 profiles. It supersedes earlier promotion prerequisites below for
this scoped integration; it does not authorize controller replacement or claim
a shared SDRAM implementation. Existing product behavior remains authoritative.

## Candidate classification

| Area | Evidence and interface differences | Named consumers | Decision, action, and owner |
| --- | --- | --- | --- |
| Assertion/register vocabulary | Both references have the same five basic single-register shapes, but nand2mario also has asynchronous/power-up forms and uses `$fatal`; owner-authored Linux baseline has array-loop macros and uses `$error`. Assertion-history and synthesis-disable behavior differ. | All migrations, especially nand2mario #39 and nand2linux #40; nand2doom core/integration #29 and #36. | **Accepted common, rewrite** the bounded vocabulary above in #7. Do not migrate initialization, memory loops, or CDC macros. |
| Reset synchronization | `n2m_reset_control` combines board reset, PLL reset/delay, lock qualification, and separate system/pixel release. `rv_button_reset_sync` is a small two-stage active-high reset synchronizer instantiated per DE10-Lite domain. | nand2mario clocking/FPGA wrappers (#39), nand2doom platform and system (#28, #36), nand2linux platform (#40), plus common UART/VGA. | **Accepted common, rewrite** only reset synchronization in #7. Keep PLL delays, lock policy, and board polarity in project wrappers. |
| Stable asynchronous levels | nand2mario embeds two-stage chains in button, UART, reset, and frame-control RTL. owner-authored Linux baseline embeds them in UART RX, PS/2 RX, joystick, and reset RTL. Some signals are levels; others participate in protocols. | Common UART #8, PS/2 path #34, project input/board wrappers #39/#40. | **Accepted common, rewrite** the scalar level synchronizer in #7. Protocol crossings and debounce remain explicit/project-owned. |
| Portable single-port synchronous RAM | nand2mario's wrapper is dual-port, optional dual-clock, byte-enabled, vendor-selected, and has valid strobes. owner-authored Linux baseline memories include combinational instruction reads, registered data reads, host ports, sparse simulation storage, byte lanes, and cache reset sweeps. None exactly matches the small common contract. | Initial CPU/storage smokes in nand2tetris, nand2mario #39, nand2doom caches #30, and nand2linux #40. | **Common contract implemented:** `n2a_sync_ram` with a portable backend and an explicit Intel MAX 10 M9K backend selected only by the source list; see the [shared memory contracts](memory/SHARED_CONTRACTS.md). Project wrappers own address maps, images, extra ports, byte lanes, and latency adaptation. |
| Dual-port, dual-clock, and framebuffer RAM | `n2m_intel_ram` selects `altsyncram` versus a Verilator double and serves the triple-buffer frame bridge. owner-authored Linux baseline has separate Quartus IMEM/DMEM/VGA primitives. Collision, initialization, lane, and latency contracts differ materially. | nand2mario video/memory #39; nand2doom caches/memory/video #30-#32; nand2linux FPGA/memory #40. | **Same-clock class implemented, dual-clock deferred:** `n2a_sdp_ram` (independent read address, read-first, one edge) with portable and Intel backends is owned by the [shared memory contracts](memory/SHARED_CONTRACTS.md); its named consumers are the nand2doom D-cache and framebuffer scan banks. Independent-clock storage stays project-owned until a dedicated contract distinguishes collision-excluded from collision-undefined use. Vendor primitives enter only through that shared backend boundary. |
| SDRAM controller and arbitration | nand2mario has a specifically MIT-licensed controller; owner-authored Linux baseline's Mafia SDRAM/controller path is MIT but substantially adapted around cache-line requests. Geometry, burst, refresh, arbitration, and requester contracts differ. | nand2doom memory #31; later nand2mario/nand2linux migration decisions #39/#40. | **Project-owned; adapt with provenance**. #31 defines the nand2doom contract and may adapt the nand2mario MIT controller while retaining its notice; the owner-authored Linux baseline Mafia controller is behavior evidence unless #31 separately selects and records its MIT lineage. A later common promotion requires a second compatible consumer. |
| UART 8-N-1 byte PHY | nand2mario uses `CLOCK_HZ`/`BAUD` fractional phase accumulation and `byte_valid`/`byte_ready`. owner-authored Linux baseline `uart_ctrl` uses integer `CLKS_PER_BIT` counters and `rx_valid`/`tx_ready`. Both synchronize RX, sample mid-start, send LSB first, and report stop-bit error. | nand2mario debug/loader #39, nand2doom debug #33, nand2linux console/debug #40. | **Accepted common, rewrite** TX and RX in #8 with the #8 ready/busy/valid byte contract and 25 MHz/115200 default. Keep packet and register protocols outside the PHY. |
| UART packet, loader, debug, and 16550 | nand2mario layers packet validation, memory load, snapshot, and SDRAM commands over its PHY. owner-authored Linux baseline has a typed host-control packet bridge plus a separate simulation-oriented 16550 register/FIFO device. Address maps, checksums, halt policy, and host memory interfaces differ. | nand2doom debug #33 and runtime loader #35; nand2mario #39; nand2linux #40. | **Project-owned; rewrite above the common PHY** because these files lack applicable reuse licenses. #33 owns nand2doom peek/poke. #35 consumes that protocol; it does not create another transport. |
| VGA raster timing | `n2m_vga_scan` hard-codes 640x480, Game Boy 160x144 triple scaling/centering, grayscale generation, RAM latency, and swap boundary. `rv_vga_sync_gen` owns only 640x480 counters/sync/status but takes constants and record types from `rv_pkg`. | nand2mario display #39, nand2doom framebuffer #32, nand2linux display #40. | **Common contract implemented:** `n2a_vga_timing` owns parameterized counters, visible/sync outputs, coordinates, and line/frame events. Scaling, palettes, pixel formats, latency, and package record types stay in project wrappers. |
| Framebuffer and frame CDC | nand2mario transfers triple-buffer ownership across system/pixel domains and stores 2-bit shades in dual-clock RAM. owner-authored Linux baseline uses text/font memories. nand2doom explicitly requires an 8bpp indexed framebuffer. | nand2mario #39, nand2doom #32/#36, nand2linux #40. | **Project-owned; independently rewrite**. Do not generalize pixel format or ownership. #32 reuses only common VGA timing; any later shared frame-transfer contract needs its own issue and CDC proof. |
| PS/2 receiver | owner-authored Linux baseline's unlicensed receiver synchronizes clock/data, detects the synchronized falling edge, checks start/data/parity/stop, and feeds a buffered decoder. nand2mario has no matching PS/2 block. Doom needs a smaller event boundary. | nand2doom input #34; possible nand2linux consumer selected by #40. | **Conditional common, independent rewrite** in #34 only if its HAS defines a scan-code/frame receiver usable by both consumers. Doom key mapping and buffering remain project-owned. Otherwise keep the receiver in nand2doom and revisit after #40. |
| Buttons, joystick, and debounce | nand2mario synchronizes a four-bit active-low button vector and qualifies stability; owner-authored Linux baseline has per-button DE10-Lite joystick logic and ADC-facing policy. Polarity, sampling, debounce duration, and board routing differ. | nand2mario and nand2linux FPGA wrappers #39/#40; future nand2doom board integration after #36. | **Board/project-owned; independently rewrite**. Reuse the scalar synchronizer where valid; do not promote board polarity or debounce policy yet. |
| Board clocks, PLLs, memories, and pin adapters | Both references contain DE10-Lite tops, PLL/reset wrappers, `altsyncram` adapters, and pin/policy bindings. Their generated clocks, memory shapes, and peripherals differ. | All eventual FPGA project tops. | **Project-owned FPGA adapters; independently rewrite** around common functional RTL. Quartus parameters, pins, PLL lock policy, and physical evidence never define the common simulation contract. |

## Representative source fingerprints

These fingerprints make the decisions above reproducible without turning this
page into the per-file manifests owned by #39 and #40.

| Reference path | SHA-256 | Inventory use |
| --- | --- | --- |
| nand2mario `src/rtl/common/macros.svh` | `d9de388a1ed49dcf7085f6816b77054a91e0645c59da2da65daf718acf3de5f8` | Macro comparison; rewrite. |
| nand2mario `src/rtl/clocking/n2m_reset_control.sv` | `8bc1db7da3367397506331a8ebe9c420d614fb59e53d5f552c7b9fbd71289be7` | Reset/PLL decomposition; rewrite common reset portion. |
| nand2mario `src/rtl/common/n2m_intel_ram.sv` | `5e736ff7dc387a4e824bb59c55e97bcda8b7f89e601f2fefd6cb06f60b6e36a8` | Multi-port/vendor memory comparison; do not copy. |
| nand2mario `src/rtl/uart/n2m_uart_rx.sv` | `e4755354b7e150fee31d925ac11d8afc4c50ca36d6b2a8a2084914d4487bec25` | Fractional UART RX behavior; rewrite. |
| nand2mario `src/rtl/uart/n2m_uart_tx.sv` | `690ee3a7061819257e34013709fcad6c491be4d972c86a0e5ba124f54253d440` | Fractional UART TX behavior; rewrite. |
| nand2mario `src/rtl/vga/n2m_vga_scan.sv` | `c95201b849f4dd09792eb8730b451e3005fcd57e07877963d9e5a20c6bdb3c2c` | Timing versus pixel-policy split; rewrite timing. |
| nand2mario `src/rtl/vga/n2m_frame_bridge.sv` | `66e8679d0f17e1701967229d79e007ded10c27187b52dddbeaadb3ed0ce2fef3` | Project-specific frame CDC evidence; do not promote. |
| nand2mario `src/rtl/storage/n2m_sdram_ctrl.sv` | `3180497b6542c323e236e23f1a2ccdf6822239ebb99ffa50cdd1ba37176c7f86` | MIT-licensed SDRAM option; project-owned pending #31. |
| owner-authored Linux baseline `src/rtl/common/macros.svh` | `df33ed4a05abe62ee36ec3c915aebc982bbeb98cfc5e3d91fe22ad056a2b4b8a` | Macro comparison; rewrite. |
| owner-authored Linux baseline `src/fpga/rv_cpu/de10_lite/rv_button_reset_sync.sv` | `4c040f0b3c2bd125e2763aa89c4f3ce2be860c268b344e38befd9a3e16fef866` | Reset synchronizer shape; rewrite. |
| owner-authored Linux baseline `src/rtl/rv_cpu/n2l_ram.sv` | `df7ea4638232670636fae5e2fe7a438692675c2700f38da63f4e5f6107a1c8bd` | Sparse simulation RAM; nand2linux-owned. |
| owner-authored Linux baseline `src/rtl/rv_cpu/rv_dmem_ram.sv` | `7cacbb3f0a2be0c0e0e8c91f3548f9f8803120b6218e5262ad76231785307ebf` | Byte lanes/host/vendor wrapper; project-owned. |
| owner-authored Linux baseline `src/rtl/uart_ctrl/uart_ctrl_rx.sv` | `1c0940a9bf0565883a5d3e50505545c72905d48946ca39141fb0c8f0d4f7b5d5` | Integer-divider UART RX behavior; rewrite. |
| owner-authored Linux baseline `src/rtl/uart_ctrl/uart_ctrl_tx.sv` | `e5f5402c166faf095df1112a364ecd0d3d4d6cf2f3a7f8c1427626497bdc0be5` | Integer-divider UART TX behavior; rewrite. |
| owner-authored Linux baseline `src/rtl/rv_cpu/rv_vga_subsystem/rv_vga_sync_gen.sv` | `0e228b99b53aabc4b32db76de482cacaa7ae4c51c2d5c669441bcbfeffcd16a9` | Raster-only boundary; rewrite. |
| owner-authored Linux baseline `src/rtl/ps2_keyboard/ps2_keyboard_rx.sv` | `8779806819d542ec5475df5da24f7a1fbcbecc4e5bb194233b7b9810c8f80957` | PS/2 concept evidence; unlicensed, rewrite only. |
| owner-authored Linux baseline `src/rtl/mafia/memory/mafia_array.sv` | `312b2f8f56979598f3bc8f658cf99aeb66c594563345c58faedb72f3054d3b03` | MIT cache-array reference; not the #20 RAM contract. |
| owner-authored Linux baseline `src/rtl/rv_cpu/rv_uart_host_ctrl.sv` | `46c8603999529d342d461fd2c4b879aa5bdd69f03113cf8895fab433a007b9c8` | Project debug policy; do not promote. |

## Ordered issue use

1. #7 implements and specifies the canonical macros, reset synchronizer, and
   scalar level synchronizer. It must prove asynchronous assertion,
   destination-clock release, stage visibility, parameter rejection, and one
   assertion failure under Verilator.
2. #20 implements only the portable one-clock RAM. It does not absorb the
   dual-port, dual-clock, byte-lane, sparse, cache, or vendor wrappers listed
   here.
3. #8 and #9 build the common UART byte PHY and VGA raster timing on #7. Their
   project-neutral interfaces replace both reference vocabularies rather than
   preserving either one.
4. #28 consumes these ownership decisions in the nand2doom architecture. #29
   uses the macro/reset foundation; #30 uses only approved memory primitives;
   #31 owns SDRAM/controller policy; #32 reuses VGA timing; #33 reuses the UART
   PHY; #34 owns PS/2 and its conditional promotion; #35 consumes the debug
   transport; #36 proves the integrated boundaries; #37 applies the same
   provenance rule to engine and asset inputs.
5. #39 and #40 produce the detailed per-file nand2mario and nand2linux
   manifests. Each row in those manifests names the common replacement or
   gives a concrete compatibility reason to remain project-owned.

If an implementation issue finds that a proposed common interface would
change a consumer's observable behavior, it keeps a thin compatibility wrapper
or updates the owning specification and tests. It never forks a second common
contract silently.
