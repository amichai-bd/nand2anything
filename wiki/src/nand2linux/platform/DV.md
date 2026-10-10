# nand2linux platform verification

The SoC-level smoke is the [bring-up monitor](../monitor/DV.md)
(`n2l_monitor_smoke`): the same bare-metal image the boot ROM loads on
the board runs its check table on the canonical SoC in Verilator first;
Linux-specific behaviour stays with the Linux image targets below.

## Canonical compiled ILP32 ABI checkpoint

`n2l_canonical_compiled_checkpoint` builds the owned `machine_checkpoint.c`
and `csr.h` with their own compiler options and checkpoint target. Its separate
linker/startup relocate the existing 1 KiB map to SDRAM `0x80000000`: signature
at `+0x300`, initial stack at `+0x400`. Trap scratch registers remain saved on
the real stack; the handler materializes the relocated signature pointer only
after saving it. No precomputed C result replaces execution.

Compilation is a separate qualified, source/tool-pinned, bounded operation,
not part of this simulation. The linked ELF entry, load bytes, symbols, code
limit, empty data/BSS and independent ISA completion are checked before staging.
The simulation accepts only the separately hashed binary. It compares every
retired PC/instruction, RF destination/value, memory address/lane/data, CSR
old/new value and trap against the retained ISA model with an explicit bounded
address map. Exactly one cause-11 ECALL, MRET to trapping PC+4, and FENCE.I are
required. All eight final signature words, including actual trapping PC, are
read through the coherent held host READ after acknowledged halt.

Pre-edge retirement offers must agree with post-edge committed count and rolling
tail; no post-edge offer is substituted. The unchanged C requires old CSR values
and signed multiply/divide/remainder results. Signature-only acceptance is not
allowed. Startup6500 + retained execution4000 +64 possible cold cache-line
transactions at200 each +halt220 +eight bounded200-edge reads and release edges
+16 setup yields25144 cycles, 25MHz/seed85, 120 seconds maximum. Host synthetic
programs test the checker only; compiled execution remains pending until the
separate compiler and behavior gates pass. No Linux boot or physical claim.

The target reuses the exact ordered50-HDL/two-header halt closure and existing
200-subject control; no new diagnostic rule or product RTL change is introduced.

## Host-refusal diagnostic consumer boundaries

The bus host-RAM write outputs are constants, so the PS2 and platform public packed
bundles have no RAM-output scheduling subjects and no exemptions for them. Other public bundles keep their own
field-dependency checks. G2, halt/reset, loader and warm-ROM compositions expose
two unused SoC cache occupancy observations (`icache_any_valid` and
`dcache_any_valid`); the unconditional host-write refusal assertion does not
need them. Only exact file/message pairs admit these observations.
Source/header hashes and target membership bind each separate composition.

Halt and loader controls admit no exemption for consumed package parameters,
the IRQ projection or the dirty-write completion. Halt additionally uses the already-owned PS2/warm timescale, IRQ projection and assertion-history
reset-domain rationale for its own exact hierarchy. Loader's companion keeps
the loader reset hierarchy; normalized comparison to halt changes only this
literal hierarchy and still requires exactly nine VGA-only unused differences
and the one loader PHY timescale difference. No native or physical acceptance
follows from these simulation-only controls.

The ROM-shell wrapper terminates all passive halt-fixture outputs in typed
unused sinks. Five scalar reset/platform/CKE observations are not part of the
ROM oracle; they must be connected, not waived as missing pins. Its own fresh
uncontrolled inventory removes exactly those five missing-pin identities,
leaving227 occurrences/200 identities with no added subject. Shared halt forms
cover199 identities; a two-form ROM-only companion names the exact remaining
`n2l_rom_shell_fixture.u_fixture.u_n2l_soc.rst_func_i` reset-history subject.
The reported asynchronous PS2 storage and synchronous UART epoch-history SVA
retain their functional-reset bindings; no assertion is disabled. The companion
never matches another hierarchy or other target. Complete ordered HDL/header
hashes and exact ROM metadata guard this admission and reject source, budget,
scope, hierarchy, duplicate or missing-control changes. Original uncontrolled
warning exits remain failures/inventory evidence, not lint or behavior PASS.
Other targets' successful inventories cannot admit the ROM wrapper.

## Simulation-only B6 PHY prerequisite

The separate `n2l_uart_b5_framing` target applies the identical512-byte/two-phase
public oracle to five clocks/bit, with its own exact testcase and artifact.
B5 is a simulation-only candidate, never a production baud or overflow proof.
W stress selection of B5 requires actual independently reviewed B5 qualification
and a separate stimulus change. There is no baud sweep or automatic fallback.
For B5, half-period2 gives START atN+4, data bits atN+9..44 in steps of5,
STOP atN+49; physical sample times are99/119ns into each200ns bit for the
same phase pair, with101/81ns remaining margin. STOP completes before the
next start detection atN+52.512 frames require25600 clocks; the common40000
cycle/60second/seed85 bound and12 idle clocks per phase remain unchanged.
Shared host tests reject cross-divisor traces, unsupported periods, duplicate,
missing, reordered/corrupt bytes and early/late results. W's positive OE,
terminal park and no-G requirements are not relaxed by this prerequisite.

`n2l_uart_b6_framing` tests the actual canonical `n2l_uart_phy` public ports
without a fixture, FIFO forcing, private-state reads, CPU or firmware changes.
It qualifies only a possible **simulation stress** divisor of six clocks/bit;
it does not extend the deployed108/25 board profile, host baud admission or
physical timing guarantees. W-overrun stress selection requires this prerequisite
to pass under an independently reviewed grant; framing alone does not prove OE.

At25MHz, seed85, the target sends every byte0..255 as contiguous valid8N1 at
each of two phases, falling-edge+1ns and rising-edge+1ns (20ns apart).
The independent oracle requires exactly512 received bytes in order, no extra
or missing byte, zero public frame-error count on every edge, no unsolicited
TX, and a completion timestamp after the stop-bit begins but no later than
two clocks after frame end. Each phase has12 idle clocks after the final frame
to detect duplicates and require RX idle. No reset separates the two streams.
The bound is40000cycles/60s;512 frames require30720 clocks, plus finite setup
and idle checks. Source registration and host checks are not RTL PASS.

For the static feasibility calculation, N is the first rising edge sampling
the changed physical pin. Meta samples atN, sync atN+1, and the FSM recognizes
the start atN+2. With half-period3, START qualifies atN+5, data bits0..7 at
N+11,17,23,29,35,41,47,53, and STOP/output atN+59. Each decision uses the
old synchronized value, which represents the physical pin sampled two edges
earlier. For falling-edge+1ns and rising-edge+1ns launches, these physical
samples are139ns and159ns into each240ns bit, leaving101ns and81ns before
the next transition. STOP returns to idle before the next frame's falling-edge
detection; the high stop bit followed by the next low start remains observable
through both synchronizer stages. The test's byte/timestamp oracle does not
copy that internal state schedule.

Missing/duplicate/reordered/corrupt receive records, early/late completion,
wrong phase, altered duration and interframe gaps must fail host adversaries.
An eventual composed W experiment must still prove actual positive W-phase OE
and no queued G execution. Faster arrivals alone never establish overflow or
authorize a weaker terminal oracle. No controls are inherited: the exact
one-source closure and two consumed macro headers need uncontrolled inventory
and separately justified diagnostics before behavior qualification.

## Exact 2 Mbaud UART timing prerequisite

### Composed DMA, ROM, OpenSBI and runtime UART boundary

`n2l_boot_dma_rom_uart` is a bounded 12.5 MHz Verilator target for the
production-shaped boot path. Its boot DMA port writes the pinned OpenSBI
`fw_jump.bin` at `0x80200000`, a 2 Mbaud DTB at `0x83ff0000`, and a one-word
kernel loop at `0x80400000` into the actual SDRAM protocol model. The
verified-record release starts the actual DMA boot ROM, then OpenSBI; the
test arms its wire observer while the runtime PHY is drained and idle before
CPU release. The first CPU-owned OpenSBI bytes must decode as CR, LF, `O` at
the pin. The first CR start must see divisor six, and its known edge pattern
must match 500 ns bits rather than the 480 ns divisor-six integer rate. The
test then waits for the kernel entry before directed host MMIO traffic. It
samples the board-rate PHY pin with an independent 500 ns/bit 8N1 decoder
and drives RX from that host timebase.
It requires exact ordered TX and RX bytes, concurrent TX/RX, the 16-entry RX
FIFO boundary and one-byte overflow indication, receive-timeout IIR/IRQ and
clear-on-read, and a separate cold-epoch bad-control-byte handoff that keeps
the CPU held. No production RTL is modified by this target.

The tracked `dv/other/rom_images/n2l_boot_dma_rom_uart.hex` must equal SHA256
`c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c`.
It is reproducible from the repository's boot-loader sources with
`python3 src/nand2linux/tools/n2l_boot_build.py --output workdir/rom-uart-produced`;
the generated `n2l_boot_rom.hex` must match byte for byte. The two larger
runtime inputs are supplied under `N2L_DMA_UART_IMAGES`: `fw_jump.bin`,
264680 bytes/SHA256 `eac2c96b739e8d032789a759a316d3c3104359be5f50a8f23b1c825d944219d6`,
and `nand2linux.dtb`, 3180 bytes/SHA256
`9527278e610c6cacdb414b16e7d3af6363b717add64baf875c3a7d18cc317a3a`.
The test rejects other bytes before simulation. Seed 246, 12 million cycles
and 900 seconds bound the composition. The tiny kernel loop proves handoff
and isolates UART stimulus; this target makes no Linux or physical claim.
The loader lint guard pins this target's exact registry fields, ordered RTL
source closure, boot and loader controls, fixture, companion waiver and ROM
bytes; directed mutations must fail those guards.

The direct Linux tty diagnostic has two native checks before board use:
`test_n2l_uart_qual_guest.py` compiles the RV32 helper source for an inherited
foreground PTY, matching the console daemon's sole ownership of `ttyS0`,
and verifies exact eight-byte credited RX traffic, its final short burst,
32-byte TX and duplex traffic, plus a corrupt input.
Duplex PTY traffic sends four bytes before expecting each matching four-byte
guest response. Its guest-to-host stream maps the seeded bytes to printable
ASCII because the console daemon also mirrors guest output to Linux VT; an
`ESC Z` sequence in arbitrary output causes VT to synthesize keyboard input.
A directed test rejects any guest output before the next host piece,
preventing prequeued 32-byte output from masquerading as receive credit.
Tests check PTY termios restoration.
The guest PTY cannot expose physical UART TX status. The native adapter's
host-unsent count is a scheduling diagnostic, not electrical proof.
`test_n2l_uart_qual.py` drives the real Session shell framing and one-owner
TUI command with independent seeded byte expectations. It checks exact byte
counts, the native adapter's interleaved TX/RX data response and host scheduling count,
short/late faults, a separately read bad ACK stopping the next burst, corrupt guest TX, short native
write, prompt suffix, delayed post-prompt byte and persistent quarantine,
including that a bad RX credit stops after eight bytes,
and rejects invalid job arguments. The native Q test leaves ACK to the host's
separate read and retains exact failed receipt bytes with the first oracle
mismatch, while keeping the guest quarantined.
The native budget test admits Q at 1500 ms, rejects Q above 1500 ms, and
keeps other loader operations capped at 500 ms; the host test checks Q's
separate framed receipt allowance and unchanged RX-only deadline.
These checks have no 2 Mbaud pins, Linux kernel, physical FIFO service or
hardware error counters. The board gate requires three directed traffic
modes, cumulative framing/overrun evidence and a controlled bad-rate recovery.

`n2l_uart_diag` reads the new words at +8 and +12 through both public
16550 access ports, after filling the RX FIFO and dropping a byte. It checks
frame/mux count pass-through, the FIFO-drop increment, stable repeated reads,
ignored writes, LSR.OE independence, retained RBR contents, and reset. It
uses seed104,25MHz,5000-cycle/30-second limits. This is simulated register
behavior, not a measured board loss rate; a later physical Linux test must
sample all three counters before and after traffic and report modulo deltas.

### UART diagnostic constants in exact lint closures

The package declares the read-only UART diagnostic offsets `+8` and `+12`.
A target that compiles the package without the 16550 leaves those two
constants unused. Nine existing exact lint controls admit only the two named
`UNUSEDPARAM` messages in `n2l_pkg.sv`, each in relative and slash-bounded
absolute path form. Every prior directive stays byte-identical and all other
warnings remain fatal. The native extension guard pins those prior bytes,
all four added rows per control, and the precise 39 target memberships;
38 targets compile the package, while `n2l_pipeline_tq` shares one control
without compiling it. One strict Verilator target per control checks that the
new messages are the only required additions.

The source guards follow the current registered memory-controller response,
boot record ROM, registered UART IRQ and diagnostic words, warm DMA owner
handoff, UART mux pacing, and their composed fixture ports. The SDRAM-board
guard includes the two warm rearm targets; the UART mux guard includes its
sustained stream and reset-marker tail targets. The existing one-byte drift
checks still reject source edits. These admissions make no claim about a new
physical image or UART rate qualification.

`n2l_uart_exact_2m` drives the board-policy PHY fixture at 12.5 MHz,
seed 201. It checks FIFO-ready and full-shifter-drain indications around a
contiguous TX burst. A public TX pin carrying sixteen consecutive 0x55 frames exposes
every bit boundary: the 159 observed intervals must repeat 6, 6, 6, 7
clocks with no inserted character gap. An independent host sends all 256
byte values at a 500 ns bit period from each of two clock phases; the RX
byte stream must match exactly, with no frame error. A bad stop bit and a
short false start must each raise an error without publishing a byte. After
both directions drain, the test switches to divisor 25 and back and checks
integer and fractional TX
intervals and a 500 kbaud RX byte. It has a 50,000-cycle bound.

`n2l_uart_exact_2m_16550` programs divisor 6 through public register
writes and requires eight TX bytes with alternating 62/63-cycle output
intervals, seed 202. `n2l_uart_exact_2m_mux` requires the same byte-side
intervals, 64 ordered RX bytes without queue drops, and 250-clock pacing
after a drained switch to divisor 25, seed 203. Their finite bounds are
5,000 and 10,000 cycles respectively. The mux-only fixture has six exact
package UNUSEDPARAM message dispositions, since the full bridge's other
consumers are absent. These simulations establish rate architecture only;
they do not qualify the FT232R, physical board timing, Linux traffic or
the production 2 Mbaud default.

`n2l_uart_exact_2m_16550_stream` uses the public LSR and THR register
interface in a firmware-style poll/write loop. An independent 5000-byte
printable stream must leave the 16550 in exact order at divisor 6, with a
350000-cycle bound, seed 247. This isolates sustained 16550 transmit service;
the board PHY and mux are separately covered and a pass does not prove Linux
execution or physical UART delivery.

`n2l_uart_exact_2m_phy_stream` drives 5000 contiguous 0x55 frames at the
exact 62/63-cycle byte cadence and checks all 50000 start/data/stop pin
transitions, `tx_ready`, and final drain, seed 249 with a 350000-cycle bound.
It catches accumulated pin cadence errors but does not include the 16550 or
mux in the same fixture.

`n2l_uart_exact_2m_phy_duplex_seed` sends 1024 independent host frames at
exact 2 Mbaud, seed 67890, while a separately seeded 1024-byte FPGA TX
producer keeps the PHY busy. It checks every RX byte, overlap through byte
660, zero framing errors, and TX drain within 70000 cycles. The seed and
length reproduce the pattern and range of a physical Linux duplex failure;
this PHY-only check cannot establish 16550 service, PTY forwarding or board
signal integrity.

The physical Linux duplex qualifier must run beyond the short 1 KiB case
with exact byte scoreboards in both directions. Its guest and host command
deadlines scale as `40 s + 40 ms/byte` and `45 s + 40 ms/byte` respectively;
the 8 KiB case therefore tests sustained service without mistaking the old
40-second guest timeout for a UART error. A mismatch records its byte offset
and preserves the guest quarantine. Pin-level simulations cannot establish
this Linux PTY and host-adapter result.

`n2l_uart_exact_2m_mux_stream` feeds 5000 independent bytes at alternating
62/63-cycle intervals into the console mux and checks every output byte and
its drop counter, seed 248 with the same 350000-cycle bound. This isolates
runtime mux capacity under a continuously busy transmitter; it does not
cover serial pin timing or the full CPU-to-UART path.

`n2l_uart_irq_registered` uses the same public 16550 fixture at 12.5 MHz,
seed 245 and a 5,000-cycle bound. It enables the RX FIFO and RDA interrupt,
then checks that a received byte raises external IRQ only at its acceptance
edge and an RBR read clears IRQ only at its edge. The RTL assertion checks
that the registered line matches the current IIR view. This test covers the
UART boundary. `n2l_pipeline_composed` also halts its CPU after the existing
cache/MMIO sequence, enables receive interrupts through the host MMIO port,
and checks that the real PLIC source 1 follows the UART line on the receive
acceptance edge and clears after the RBR pop. All-corner Quartus timing remains
a separate requirement.

### DE2-115 25 MHz clock-derived checks

The [DE2-115 board](../fpga/DE2-115.md) runs the SoC at 25 MHz and keeps every
software- and host-visible rate in 12.5 MHz units through `CLK_SCALE`. The
12.5 MHz (`CLK_SCALE` 1) targets above keep proving the 25-quarter
(6.25-clock) mode; these twins run the DE2-115 parameters at a 40 ns clock against
host models that know only wall-clock time:

- `n2l_uart_exact_2m_25mhz` (seed 301, `EXACT_2M_QUARTERS` 50): sixteen
  contiguous 0x55 frames give exactly 12, 13 alternating bit intervals and a
  2000-clock (80 us) burst; a host at 500 ns bits from two clock phases
  delivers 512 bytes with no frame error; a low stop bit publishes nothing;
  bit_clks 50 is the integer 500 kbaud path (two queued frames: nineteen
  exact 50-clock bit intervals, no inter-frame gap) and the return to 12
  restarts the phase; a seeded 512-byte duplex stream crosses a back-to-back TX burst.
- `n2l_uart_exact_2m_16550_25mhz` (seed 302, prescale 2): the unchanged
  software divisor 6 paces one character every 125 clocks (5 us); divisor
  25 hands the PHY a byte every 501 clocks.
- `n2l_uart_16550_500k_25mhz` (seed 308) runs the cadence test: the
  integer-mode scheduler loads the character time and pops at zero, so
  divisor 25 gives 501 clocks per byte, 10 x 25 x prescale plus a one-clock
  pop. The wire bits stay exact
  (the PHY check above).
- `n2l_uart_exact_2m_mux_25mhz` (seed 303): mux TX pacing at 125 clocks per
  character, a bounded 64-byte RX drain and 500-clock pacing at bit_clks 50.
- `n2l_boot_uart_handoff_25mhz` (seed 305): bit_clks 12 in every state and
  the four-character (500-clock, 20 us) quiet guard before `FAST`.
- `n2l_boot_dma_pin_25mhz` (seed 307): the pin-level boot path at
  `EXACT_2M_QUARTERS` 50 and `CLK_SCALE` 2 with exact 500 ns host bits
  (12/13 clocks) and replies sampled at 12.5 clocks per bit: identification,
  manifest, three CRC-framed writes, verification, readback and `G`/`C`
  release to `cpu_run`, through the board SDRAM device model whose refresh
  deadline is derived from the clock (195 cycles, 160 earliest periodic).
- `n2l_boot_dma_rx_gap_25m` (seed 306): an open W frame with a
  25,000,000-cycle receive gap (one second at 25 MHz, above the former
  24-bit counters) does not fault before the gap and faults at it.
- `n2l_clint_divide` (seed 304, `MTIME_DIVIDE` 2): `mtime` advances once per
  two clocks, a software write replaces the count, and a compare 50 ticks
  ahead fires after about 100 clocks.

Removing the 12/13 alternation fails the PHY interval check; removing the
CLINT divide fails the tick check; reverting the handoff quiet guard to
250 clocks fails the guard check.

## Unsupported host RAM write boundary

`n2l_host_write_rejection` uses the existing public halt fixture at25MHz,
seed85,26500cycles/120seconds. A literal RV32 image initializes a RAM word,
retires LR and leaves64 NOPs before SC. The driver requests debug halt after
LR retirement and requires actual halt acknowledgement plus the public live
reservation witness. No SC may retire until all host checks finish and halt
is released. It records every pre-edge retirement through each committed edge.

All16 byte masks (including zero) must return ERROR for attempted host writes;
each is followed by a coherent READ returning the unchanged value7. Reservation
must remain live before/after every call. Unmapped READ/WRITE are error controls.
After resume, SC must retire with the correct destination and result0, its only
store value27 must become visible to both a hart load and host read. Exact
program order, instructions, memory effects and RF effects reject forged or
missing witnesses. No image load or reset occurs between LR and SC.

RAM READ remains asserted with stable address until its first public response:
the cache host arbiter may defer admission, and the generic host-ready output
does not expose that arbitration. Outstanding host-pending state blocks a
duplicate probe; the driver withdraws before another rising admission edge.
Status/data are captured as a pair both before consumption and after the edge,
not sampled from different phases. WRITE/error requests remain single-cycle.
Host phase samples (at most26500) and retirement records are saved even when
the experiment fails. Initially blocked admission, pre-only/post-only response,
conflicting phase data and no-reoffer host tests exercise the actual driver.
After the final error response, an explicit idle-request edge consumes it while
halt and the live reservation remain asserted. Only a later cycle with idle
response and no SC retirement may release halt. Actual-driver adversaries reject
an immediate release, retained request/response, lost halt/reservation, or early SC.

Host oracle adversaries cover false DONE, mutation, premature/missing SC,
reservation loss, wrong RF destination and missing masks. This is a proposed
bounded behavior gate, not executed proof. No coherent maintenance writer or physical
host path is claimed; board host inputs remain tied off.

Host-idle consumers may reuse behavioral evidence only under an explicit
source-bound constraint: the loader fixture and board tie the entire request
to zero; composed G2 and cold-reset reservation drivers initialize command0
and never issue host transactions. Under that constraint both old/new RAM read
and write enables are zero, mapped/inflight responses are unchanged, and RAM
write payloads are ignored with write-enable0. This is constrained behavioral
equivalence, not byte-identical HDL, renewed diagnostic admission, synthesis
equivalence, or proof for consumers issuing host writes. PS2's packed-field
guard separately requires exact constant-zero host RAM write outputs while
retaining all six other bundles' dependency checks. Source pins of other
targets remain fail-closed until their target-specific qualification is reviewed.

The actual uncontrolled target inventory has227 warning occurrences/200unique
category/file/full-message subjects; its rc1 remains a strict-command failure,
not behavior or clean-lint proof. Only this target admits400exact directives
(relative and slash-bounded absolute forms). Its guard binds all50ordered HDL
sources, both macro headers, control bytes and complete target identity/budget.
Other targets keep their own controls and source guards.

Compared with the cold-reset reservation 225-occurrence inventory, all 225
subjects and multiplicities are identical. Exactly two additional unused SoC
signals appear: `icache_any_valid` and `dcache_any_valid`, connected cache
occupancy outputs. Host writes are always refused and the invariant does not
need occupancy. Neither
signal feeds request admission, cache validity, drain, replacement or memory
effects. Their exact signal-name controls do not permit a new unused consumer.

The unchanged subjects retain exact package definitions/packed projection,
delay-free module timescale, portable SDRAM model blocking bookkeeping and
bounded PLIC ID comparison rationale. The exact
`n2l_halt_fixture.u_n2l_soc.rst_func_i` SYNCASYNCNET subject is PS2 asynchronous
reset (line114) versus UART assertion history `$past(!rst_func_i)` (SoC867),
not functional synchronous data. No assertion is disabled and no reset-domain
safety beyond that source-bound use is claimed. Adversaries reject changes to
any source/header, path/category/message/hierarchy, missing/duplicate rules,
target membership and profile/budget. Fresh sources require new admission.

## Additional observed-overflow phase discriminators

`n2l_loader_w_observed_oe` and `n2l_loader_late_r_observed_oe` reuse the
qualified new ROM, exact loader controls and unchanged public retirement fixture.
Each is separately bounded at seed85,12.5MHz,6Mcycles/300s. Source registration
is not execution: both require independently reviewed, authorized behavior.

The W case explicitly selects the independently qualified four-clock simulation
stress at12.5MHz through the public protocol (not the deployed board115200/500k
profile). The public `test_uart_2m` qualification covers256 unique byte values
distributed over four start phases, with exact received bytes and zero framing
errors; it is not256 bytes at every phase. The separate B5/B6 framing targets
and their5/6-only oracle remain scoped to25MHz. W spaces every header byte by2000
clocks, then sends1024 payload bytes, CRC and queued G+23P continuously. Original
five-clock receipts remain historical inputs, distinct from the corrected stress. Positive
OE must occur in a pinned W payload `rx_byte` call, not header/CRC/status handling.
No rollback is required for stores completed before observed OE. Success is the
positive architectural LSR OE -> sticky store -> terminal park witness; an absent
response alone is never acceptance. Framing errors or missed phase fail.

The late case keeps B25 and waits for1000 actual bytes of a1024-byte R readback
before queuing G+23P. It additionally requires a retired byte load from the last24
addresses and the pinned R transmit caller when OE is observed. This covers late
verification *readback*, not a removed N2A1 certificate phase or the final G LSR
poll. An OE event after the last G poll still has no atomic jump-interlock promise.
Both cases retain every checked terminal retirement and a bounded pre-OE phase
trace. The shared oracle requires exact call instruction/link-register effect,
load address/size/register effect, sticky store and at least64 park commits over
the existing20000-cycle postqueue observation. Wrong caller, early read address,
missing OE, altered load/link effects or any prohibited post-OE effect fail.

No product UART/firmware, ROM artifact, FIFO forcing or CPU pause is introduced.
Original R and normal-protocol obligations remain unchanged. These two targets
share the already qualified HDL closure; their source-only additions do not
authorize silent control rebinding or claim integrated canonical execution.

## G3 board-profile capture boundary

`n2l_sdram_board_capture` and `n2l_sdram_board_wrong_capture` compose the
unchanged canonical controller with a resolved DQ fixture and independent
Python device, not the SV model `n2l_sdram_model`. Both targets use
12.5MHz/80ns, refresh interval62/deadline97, seed102, 20,000 aggregate cycles,
2ms simulated-time and60s wall caps. The package power-up remains5000 cycles:
400us at this clock, not200us. Mode remains CL2/sequential BL4 (0x022).

The first device halfword is driven4ns after device edge n+CL-1; seven distinct
successive 32-bit words follow, with0xdeaddead poison outside the burst. The alternate
schedule drives first data after n+CL. Each controller capture offset must
match exactly its corresponding schedule and demonstrably mismatch the other.
Capture1 is the board configuration; capture2 is a deliberate negative-control
fixture, not an acceptable board substitution. Both fixtures expose only
controller ports and resolved physical pins; no private state or storage
backdoor participates. Write completion is public idle after accepted request,
with no response; reads require exactly one response. The driver samples
request_ready before the accepting edge. Full writes initialize all checked
storage; matching schedules additionally exercise geometry, all16 byte masks,
and public refresh deadlines under traffic and idle.

Host tests validate device timing/poison/masks, malformed schedules, wrong
capture discrimination and the actual driver's80ns clock period. They are not
RTL proof. Both closures use only the board-specific package control below;
strict inventories remain mandatory before behavioral acceptance. Do not
inherit the `n2l_sdram_model` closures' diagnostic exemptions. These gates do not prove
physical setup/hold, PCB timing, native timing closure, analog bus contention,
composed memory-controller arbitration/forwarding or reset cancellation.

### Board-capture exact package diagnostic scope

The original board-capture inventory had302 subjects:295 unused
declarations in `n2l_pkg`, its exact unused `access[67:36,31:0]` helper projection,
and six unused declarations in `n2l_sdram_pkg`. The301 shared subjects have the
same category/file/full message and multiplicity as the controller-only G3
inventory. The30 removed subjects are exclusively27 BLKSEQ sites and three
index/offset projections in the absent SV device model; none is inherited.

The one additional subject is `SDRAM_HALF_ADDR_W=SDRAM_ADDR_W-1`, the SV
model's25-bit halfword-index width. This model is not selected here. The real
controller uses its unchanged26-bit byte address and explicit bank/row/column
slices; the Python pin device forms independent tuple keys. No hardware width
or consumer is missing. `SDRAM_CLOCK_HZ` is profile metadata; the explicit
12.5MHz clock and62/97 counts are checked independently. MC_WB_URGENT,
MC_WB_PTR_W, MC_WB_CNT_W and MC_SLOT_TIMEOUT belong to the uninstantiated memory
controller, not the selected SDRAM sequencer. The295 general package constants
and unused helper projection retain the existing G3 explanation; neither
controller logic nor fixture diagnostics require an exemption.

The original `n2l_sdram_board_lint.v` contained604 exact message/path directives: relative
and slash-bound absolute paths for302 identities, selected only by the two
board-capture targets. It preserves the602 prior package directives verbatim
and adds only the two exact halfword-width directives. No model, product
controller, fixture or category-wide waiver is permitted. Host guards pin the
two fixture/source/header closures, control hash, grammar, exact membership and
prior-rule identity; wider message/path/category or stale source fails closed.
Changed pinned inputs require fresh strict inventory and independent review.

The preceding direct-board admission was **305 subjects /610 directives** per top.
The separate board and wrong-capture raw inventories at
`e7043276157cbf2b1ce3c79ffe6118cce18cd035` have identical full warning JSON
SHA256 `6169c978a34f129973b86cda29c809e6770c34ab39dee62ceb542efb407394d5`;
both exited1 due to warnings, not lint PASS. Each retains298 original
category/path/full-message identities and has precisely the four removed/seven
added package parameters described below. The model-only halfword-width rule
is unchanged. Current guard pins cover both tops separately; no behavioral
re-execution or physical timing claim follows from inventory renewal.

The mailbox package adds ten `UNUSEDPARAM` messages to each
board-capture top, for the same ten mailbox constants named in the G3 direct
disposition below. These SoC/host-window consumers are absent from both
board-capture fixtures. The current board inventory is **315 subjects /630
exact directives** per top, with twenty literal message/path
rules for these constants and no controller or fixture diagnostic. The paired control remains
identical to the current direct-G3 package rules except for its existing
model-only `SDRAM_HALF_ADDR_W` addition. Both board-capture behavioral tests
and the strict host guard require fresh execution; the raw warning
inventories above describe the sources they were captured from.

The MC50 package adds `MC_CLOCK_HZ`, `MC_CPU_CLOCK_RATIO` and
`MC_CONTROLLER_CLOCK_RATIO`. Only the MC50 crossing modules and the SoC/halt
fixture MC clocks consume them, so every board-capture top reports all three
unused. The control lists them as six exact path-paired rows after
`SDRAM_CLOCK_HZ`; the strict board-capture inventory is now 319 diagnostics
per top and the control holds 642 directives. The same three constants are
listed, in the same format and position, only where Verilator reports them:
the direct G3, composed MC G3, loader, warm-consumer and warm-ROM controls
carry all three; the halt, G2-composed, reset-reservation, host-write-rejection,
host-window and monitor controls carry the two ratios, because their fixtures
drive the MC clock from `MC_CLOCK_HZ`. Ratio-one SoC compositions elaborate
the crossing out; `n2l_soc` sinks its unused MC clock and crossing-only
controls in `unused_fast_clocks`, so no SoC signal is waived.

## Physically timed board-clock capture boundary

`n2l_sdram_phase_capture_25mhz` and
`n2l_sdram_phase_in_phase_negative` (`test_sdram_phase.py`, seed 222, 20,000
aggregate cycles, 4 ms simulated-time and 60 s wall caps) compose the
unchanged controller in `n2l_sdram_board_fixture` (capture CL-1; refresh
160/195 at 25 MHz through the fixture parameters) with the
independent public-pin Python device of the
[G3 board-profile boundary](#g3-board-profile-capture-boundary), driven at
physical times instead of a fixed device phase. The driver toggles the
controller clock at the target clock and places the device edge at the board
PLL's c1 phase shift modulo the period, read from the PLL source by
`n2l_pll_facts` (20000 ps on the DE2-115); when the
two edges coincide the device registers the pins of the period that ends
there, as the FPGA clock-to-output exceeds the device hold time. CL2 beat k is
driven 6 ns (tAC) after device edge n+1+k and the bus is poisoned 2.5 ns (tOH)
after the following device edge
([device clock and read capture](MAS.md#sdram-device-clock-and-read-capture)).
The fixture's `dram_clk` (the controller's `~clk`) is not the board's
`DRAM_CLK` and is ignored.

The capture target writes and read back the G3 pattern, geometry and
per-byte masks, then wait three refresh deadlines and check the device's
refresh, burst and response counts. The read-back also proves the
in-burst read precharge at physical times: the device accepts a PRECHARGE at
READ + BL or later and keeps driving the remaining beats, rejects an earlier
one as burst truncation, and the last captured beat is still the line's.
The negative control forces a
whole-period shift at 25 MHz (the #161 DE2-115 PLL, 40000 ps on a 40 ns
period) and requires the first read-back to mismatch; it documents the board
failure mode of #222 (beat 0 lost, poison captured as the last beat) and is
not board timing. The 25 MHz capture target fails against that PLL source
(the #222 mutation evidence) and passes with 20000 ps.
`src/nand2linux/tools/tests/test_n2l_pll_phase.py` (level0) pins the PLL
source to the half-period rule independently of simulation.

## Boot DMA digest primitive

`n2l_boot_dma_crc` checks the CRC32 and CRC128-N2P byte updates through a
public combinational fixture at 12.5 MHz. Python `zlib.crc32` checks the frame
CRC32; a separate polynomial long-division reference checks the 128-bit
digest over empty, nine-byte, line-size and 4 KiB payloads. This covers the
digest primitives only; the framed receiver, stored-SDRAM scan and release
gate require separate composed tests.

`n2l_boot_dma_manifest` compares the admission primitive with the pinned
`memory_map.yaml` oracle: exact bases, length boundaries, overlap attempts,
entry/DTB substitutions and seeded legal/oversized lengths. Its combinational
PASS establishes only manifest validation; it does not prove a framed DMA
transaction or any SDRAM content.

`n2l_boot_dma_write_check` uses seed 230 and an independent pinned-map Python
oracle for first/full/final 4 KiB chunks, wrong role/sequence/generation,
misalignment, zero/oversized lengths, short intermediate chunks, wraparound
and out-of-window extents. It proves the combinational prewrite header gate,
not receiver framing, payload CRC, credit flow or mutation behavior.

`n2l_boot_dma_rx` drives complete host-encoded frames through the byte input,
fills two independent 4 KiB slots before returning a credit, reads selected
buffered bytes through the public RAM port, and checks full/header-short
chunks. It corrupts a payload after encoding to show no frame is exposed on
bad CRC; a full-byte role mutation with recomputed CRC proves high role bits
cannot alias a valid role. Zero length, a third frame without credit and a
UART error fault closed. This is a direct byte-stream unit test, not an exact
2 Mbaud pin test or a stored-SDRAM verification test.

`n2l_boot_dma_writer` composes that receiver with a bounded accepting
controller fixture. A public request scoreboard checks all 256 lines of a
4 KiB chunk, a 19-byte final chunk's full and `0x0007` masked lines,
backpressure before admission, and a commit held until controller busy/idle
and downstream acceptance. A corrupted frame produces no store; SDRAM loss
after one accepted line gives `partial_unknown` and no commit. The controller
fixture models its handshake; actual SDRAM/controller timing and backing
memory still require a separate composed board test.

`n2l_boot_dma_board` runs at the 12.5 MHz board profile through the boot
owner mux and existing controller into an independent BL4/CL2 public-pin Python device, including
initialization and refresh. It transfers a 4096-byte frame and a 19-byte
tail, holds commit until each real write drains, then reads all 258 stored
16-byte lines back through the controller and compares exact bytes. The
masked final line is checked with zero padding. A corrupted frame, a
CRC-correct frame naming an invalid offset, and a malformed zero-length
header each cause no additional SDRAM write; the malformed length faults the
epoch before a store. This is stronger than the accepting-controller
unit fixture but still excludes exact 2 Mbaud pins and CPU release.

`n2l_boot_dma_scan_board` uses the same boot mux, board controller and independent
public-pin device after four CRC-gated frames populate firmware, kernel and
DTB ranges. It checks three actual CRC128-N2P digests against the independent
Python polynomial-division oracle, initially supplies one wrong expected
digest to prove verification stays low, then rescans every range in a new
generation and observes verification. Changing the manifest immediately
removes verified status; a further full scan restores it, and a subsequent
accepted store removes it again. Three scans read 780 real controller lines
within the bounded test. The test does not cover Linux-size payloads, UART
pin timing or the final ROM/CPU release gate.

`n2l_boot_dma_epoch` independently checks pinned manifest admission, two
outstanding chunks, exact role/sequence/address/length ordering, commit
drainage, replacement generation and fail-closed wrong commits. The
`n2l_boot_dma_epoch_board` composed test then removes the testbench-managed
expected sequence: a bad-CRC tail is rejected before store and retried with
the same sequence, two receive slots fill before either commit, the hardware
epoch advances on CRC-accepted frames, all three roles commit in order, and a
stored-SDRAM scan through the owner mux matches independent Python CRC128
results. Every simulated cycle checks that the CPU remains held and the mux
has no fault; reset clears verified status. Replacing the manifest while the
same bytes remain in SDRAM leaves zero current-generation commits; a premature
scan performs no reads and cannot revive the prior verification. This is source-level simulation,
not a pin-level exact 2 Mbaud or physical-image test.

`n2l_boot_dma_manifest_wire` sends contiguous bytes through the version-1
manifest decoder and checks the exact host-encoded layout, CRC acceptance,
complete bad-CRC and wrong-version rejection, gap timeout and UART-error
fault. The autonomous board test sends both `M` and `W` over the same
simulated byte stream; a corrupt replacement `M` revokes the old image and
a later valid `M` allocates a fresh generation. No reply framing or physical
baud transition is claimed by these tests.

The host-only recovery codec checks CRC-protected `m`, `a`, `Q` and `q` layouts,
generation and credit bounds, and matches a drained `q` cursor to the host's
three declared image lengths. It has no serial transport and cannot prove
that hardware emits these replies. The reply-board test composes the
hardware reply path with the writer and `Q`, checks an ACK delayed behind
SDRAM completion and a following NAK, and compares the cumulative cursor.

`n2l_boot_dma_status_wire` checks the standalone nine-byte `Q` parser and
nineteen-byte `q` TX serializer against independently packed bytes and CRC32.
It holds drain conditions low, stalls TX ready, changes live cursor inputs
after the snapshot, and checks CRC, RX-gap, drain and TX-stall failure paths.
Its supplied committed cursor is a fixture input, so this test does not prove
that the real epoch produces the response or that UART pins transmit it.
The older composed epoch-board test sends `Q` while two accepted chunks
await SDRAM commit and models older replies as drained. The reply-board test
sends `M`, two `W` frames (one bad CRC), and `Q` through one byte stream,
then checks ordered `m`, ACK, NAK and `q` bytes against the host codec. It
retries the failed 1-byte chunk, completes the other roles, and scans stored
SDRAM. It holds `m` and both `a` credits until modeled TX drain, blocks
`q` behind the replies, and uses an accelerated fixture TX timeout to prove
that a stalled reply revokes the verified epoch and CPU release. It still
has no UART PHY.

`n2l_boot_dma_replies_wire` independently checks fixed `m` and `a` bytes and
CRC32, two outstanding logical credits, accepted write replies held until
commit, NAK ordering behind an earlier ACK, TX-ready stalls and credit return
only after UART drain. The fixture supplies manifest and write events rather
than receiving UART bytes; the reply-board test joins it to the parser,
writer and `Q` responder with a modeled TX drain signal. Physical drain
behavior remains for UART integration.
The negative half injects excess starts, duplicate in-flight sequence,
unmatched commit and reject events, an incomplete pending frame, blocked TX,
and missing post-byte drain. Each fault suppresses TX and credits until reset.

`n2l_boot_dma_verify_wire` checks the fixed nine-byte `V` request and
70-byte `v` reply against an independent host CRC32 and CRC128 codec. It
checks the encoded write/scan wait counters and nonzero scan duration. It
holds each drain input individually with scan-ready high, verifies no early
scan, checks matched and mismatched
stored digests, withholds scan acknowledgment until TX drain, and injects
bad CRC, wrong generation, missing scan completion, TX-byte stall and
missing final TX drain. The
fixture supplies scan results. The reply-board test additionally sends `V`
through the dispatcher after all ordered writes, checks a 70-byte `v`
against the host's source-image digests, and holds the scan complete until
modeled TX drain. Physical UART pins remain a separate integration gate.

The optional `R/r` diagnostic codec checks a 16-byte CRC-protected request,
declared-role bounds, returned generation/range and CRC32 before exposing
stored bytes. `n2l_boot_dma_handoff_board` reads an unaligned 16-byte kernel
interval across two actual SDRAM lines and the full 4 KiB kernel from the
independent SDRAM pin model after `V`. It checks that verification remains
valid; separate cold-reset epochs reject a bad request CRC and a valid-CRC
out-of-range request before any read. This byte-side test does not establish
serial-pin timing.

`n2l_boot_dma_release_wire` checks the exact `G/g/C` byte frames against the
host codec, waits for TX drain, holds SDRAM idle low during the commit token
to model refresh, then proves no CPU release until the quiet guard and final
controller idle. A bad `C` CRC and unverified epoch remain fail-closed.
After handoff, injected CPU-owned UART bytes and errors must leave the pinned
record valid and unchanged. That fixture only applies cold reset; the new
warm-rearm fixture checks record invalidation across a safe warm boundary.
`n2l_boot_dma_handoff_board` sends `M`, three short `W` frames, `V`, `R`, `G` and
`C` through the composed dispatcher, actual SDRAM controller and independent
pin-level memory model. It checks stored digests, the manifest-pinned boot
record and one-way mux transfer after the final token. This simulation does
not execute the CPU ROM or use physical UART pins; those remain separate
acceptance gates.

`n2l_boot_rom_record` reads the final ROM line before and after a verified
record and compares the first four instruction rows with a fresh RV32IMA
assembly of `boot_dma_start.S`. The ordinary ROM contract remains a separate
compatibility test. `n2l_boot_uart_handoff` checks the byte-side `I`/eight-byte
identification, `B`/`b` exchange, TX drain and 250-clock quiet guard before
granting the engine the link, and that the PHY rate is exact 2 Mbaud
(bit_clks 6) in every state, including after a fault; an unexpected
pre-handoff byte faults until cold reset. The host side of that handoff is
checked on fake-clock ports in `test_n2l_dma_transfer` and
`test_n2l_console_dma`. These tests require both HAS host guards: at least
20 ms from the receipt of the hello to `B`, and from `b` to `M`, bounded
above by one poll step. The timing check must reject two mutants, one with
the guard removed and one with a 1 ms guard. A stray byte in either
window must reach the raw RX log and stop the transaction before the next
write, with no retry or replay. A deadline too short for the guard must stop
before `B`. `n2l_boot_dma_pin` sends the control
exchange and every image frame as serial bits with 6/6/6/7-clock periods
through the production PHY and boot engine.
It pipelines two `W` chunks, checks stored-SDRAM `V` and unaligned `R`, then
completes `G/g/C` and observes the pinned record and one-way DMA owner
transfer. The independent public-pin SDRAM model supplies read data. This
proves that the earlier-reply queue may be empty while the release module's
own `g` occupies the shared TX shifter; the final release still waits for
the PHY to drain. A complete new manifest and otherwise actionable write at
the serial pins yield no byte at the boot engine's passive RX witness, add no
SDRAM reads/writes and leave the pinned record unchanged. This fixture has no
CPU UART: it proves boot-path isolation here, not CPU receipt of those bytes,
CPU ROM execution or board timing.
`n2l_boot_dma_pin_full` sends a complete 4 KiB kernel `W` frame at exact
2 Mbaud after a bad-CRC firmware `W` is rejected without a store. It retries
that uncommitted firmware chunk, completes the remaining ranges, and compares
the hardware's full stored-SDRAM scan with the independent host digest. The
test keeps actual SDRAM refresh and backpressure in the path; it does not
prove board UART signal integrity or longer Linux runtime traffic.
The pin fixture passively counts high-rate cycles with both logical send
credits unavailable, bytes still arriving during that interval, and PHY frame
errors. Logical credits stay zero until the manifest reply drains, so the
cumulative counts include that pre-grant window. The full-chunk test sends
one `W` at a time and never exhausts write credits, so its nonzero counts
are pre-grant only. `n2l_boot_dma_pin` owns the write-stage check. It takes a
baseline after the manifest grant and requires it to stay frozen on the idle
credited link. It then requires a positive delta in both counts while its two
pipelined `W` frames hold both credits, with zero frame errors. These are
credit-flow measurements for this bounded transfer, not UART FIFO headroom or
a board worst-case throughput guarantee.
`n2l_boot_dma_pin_mutation` verifies three stored bytes, then separately sends
a further CRC-valid `W` and an unsupported `Z` byte through serial pins. The
extra `W` must receive a prewrite NAK, and a subsequent `G` must fault; `Z`
must fault directly. Neither may add an SDRAM line command or release CPU. The
fixture uses a fresh cold epoch for each case and does not claim that the
backing bytes themselves were read again after the fault.
`n2l_boot_dma_pin_scan_abort` interrupts the stored-SDRAM scan twice through
the same pins. It loads a 20-line image and sends `V`. Once at least two scan
line reads have issued, it drives a high-rate byte with a low stop bit. The
engine must fault before the scan's last line, with no `v` or any other TX
byte. A later `V`, `G` and `C` must add no SDRAM command, and the test
requires `record_valid=0` and `cpu_run=0` throughout. A second cold epoch then
starts the same scan and applies cold reset mid-scan. A third fresh epoch
writes the whole image and sends `G` and `C` before any `V`. The engine must
fault with no reply, no scan read and no release, and a cold reset follows.
Release comes only from a fourth epoch, after a new manifest, all writes and
a full `V` whose line-read count equals every declared line. The SDRAM model is recreated at
each cold reset, so earlier stored bytes cannot help.
`n2l_boot_dma_pin_fault` drives a malformed high-rate stop bit through the
same PHY. The engine faults before any SDRAM store or read and holds the CPU.
`n2l_boot_dma_pin_bad_digest` loads three known bytes from UART pins with a
CRC-valid manifest whose expected firmware digest is deliberately wrong. The
stored-SDRAM scan reports the actual byte digest but denies verification;
the subsequent boot request faults, leaving the CPU held.
`n2l_boot_dma_pin_host` runs the production Python `Transfer` against the
pin-level fixture, including the single 2 Mbaud host rate request before `I`
(the fixture refuses any other rate), the handoff, manifest, three image
writes, stored-SDRAM verification, commit,
optional exact diagnostic readback of all three images, and drained CPU
release. The test checks the returned wire-byte counts, useful rate, controller
waits, scan duration, and full elapsed time as distinct fields. Its port
schedules serial pin operations on the
simulation clock, so it checks the host byte protocol against the actual RTL
without claiming native COM-port or physical-link qualification. The host
transaction unit test checks exactly one 2 Mbaud rate request, before `I`,
and a 1 ms wait from the received `b` to the first manifest byte, which
outlasts the 250-clock quiet guard. Its fake-clock credit tests give each
`a` reply a distinct delay. With two credits, only the wait with both
credits held and a third `W` ready is a credit wait. The next zero-credit
interval, with nothing left to send, adds only to `zero_credit_seconds`. A wait
with one free credit adds to neither. One credit makes every `a` zero-credit
time, and all but the last are credit waits. `Q/q` recovery counts inside
the wait it resolves, and a pool larger than the image reports all zeros.
Board credit-stall values come from a real load's `dma-boot-pending` event. `n2l_boot_dma_pin_cold_500k` drives a
cold `I` at 25 clocks per bit (a host left at 500 kbaud): the handoff must
reach sticky `FAILED` with no serial reply, no engine grant or engine byte,
no SDRAM line, no record and no CPU release, even when a correct 2 Mbaud `I`
and a valid manifest follow; after cold reset a 2 Mbaud `I`/`B` identifies
normally. The engine `fault` output may mirror the PHY framing count while
the engine is held in reset; the release witnesses carry the check. The
host sequence-space unit test constructs 65,536 one-byte chunks, checks that
sequence `65535` is encodable, and rejects a 65,537th chunk before UART access;
the protocol has no in-generation sequence wrap. This host check does not
exercise a 65,536-frame pin-level transfer.
`n2l_boot_dma_pin_terminal` covers the otherwise unreachable sequence-space
boundary without sending 65,536 frames: after a real manifest and 2 Mbaud
handoff, the test deposits only the epoch's admission and commit cursors at
kernel role, sequence `65535`. The current fixed image windows allow at most
8,720 chunks, so this is an explicitly synthetic state. A CRC-valid full
4 KiB kernel `W` then traverses the real UART pins, receiver, writer and SDRAM
controller; the test checks its ACK and exact backing-SDRAM readback. One
kernel byte remains. A wire `Q` must report the full 32-bit next sequence
`65536`, role kernel and offset 4096. A same-generation `W` with wrapped
sequence zero and that valid next offset must receive a NAK without another
SDRAM write or CPU release. This checks the receiver's terminal guard and
wire-visible cursor, not reachability of that state under production manifest
limits.
selected N2DMA production profile additionally binds the normal TUI load
plan to the matched firmware, kernel and 2 Mbaud DTB bytes, fitted SOF/ROM
hashes and the exact control/image/runtime rates. Host tests must reject a
changed profile or any changed image before writing, while the diagnostic
probe remains separately labeled. A board acceptance record must keep
stored-SDRAM digest/release, later Linux prompt/Sync, valid-rate UART counters
and deliberate bad-rate recovery as distinct observations. The frozen N2L1
500 kbaud tuple remains a separate compatibility and recovery contract.
The pin-level host test is bounded to 200,000 cycles on the simulation clock.
`n2l_boot_dma_warm_rearm` injects a warm-reset pulse at the already safe
functional-reset boundary in the pin-level boot fixture after its first
verified release. It checks that the boot record clears, 2 Mbaud `I/B`
identification must recur with no host rate change, and a different image is
stored and verified before
a second CPU release. A third re-arm then supplies a CRC-valid manifest with a
false expected digest: the stored-SDRAM scan reports the actual digest and
forbids release even though the previous image's bytes remain in SDRAM.
`n2l_boot_dma_warm_incomplete` separately accepts only the firmware chunk
after re-arm, then sends `G`: the engine faults and the CPU and boot record
remain held/invalid.
This fixture has no running CPU or warm supervisor, so
the separate SoC and reset tests must prove the pre-pulse quiescence boundary.
`n2l_boot_dma_rom` separately writes a known instruction through the boot
owner into backing SDRAM, presents the verified record, releases the held
CPU, and observes retirement first in the actual reset ROM and then at the
manifest-pinned firmware entry. Its record/release stimulus is synthetic;
the serial-pin test above exercises the hardware engine.
`n2l_boot_dma_pin_rom` composes those boundaries: real 2 Mbaud `I/B` and
exact 2 Mbaud framed manifest/image/verify/release traffic enters the boot
engine from UART pins, its scan reads stored SDRAM, and the engine's actual
verified record releases the ROM-enabled CPU. It checks no pre-release
retirement, then observes the first ROM retirement followed by the exact
instruction loaded at the firmware entry. It repeats the pin-level verified
image path with a malformed commit token and with a byte pipelined directly
after a valid token; both must fault before CPU release, without a ROM
retirement or an additional SDRAM write. This is a Verilator boundary test;
it does not prove a fitted board or a full Linux boot.

## Boot-only SDRAM owner boundary

The board staging check requires exactly one QSF assignment of
`BOOT_DMA_ENABLE=1`. The fitted top-level parameter report must also read one;
otherwise timing and SOF results describe the UART-loader build, even if DMA RTL
files appear in the source inventory.

`n2l_boot_sdram_mux` is checked directly at 12.5 MHz by
`n2l_boot_sdram_mux`: masked line admission, delayed read response to DMA
only, refresh-busy release wait, CPU-only traffic after release, early release
fault, unaligned request rejection and cold-reset recovery. The test drives
only public request/response ports. `n2l_boot_sdram_board` composes that mux
with the unchanged CL-1 controller and independent public-pin device. It
checks stored 16-byte writes, masked replacement, exact readout, refresh and
the final ownership transfer and repeats the release pulse.
`n2l_boot_sdram_board_abort` and `n2l_boot_sdram_board_read_abort` cold reset
the real controller after accepting a write and a read respectively; both
aborted epochs must return with no stale response or CPU release.
`n2l_boot_dma_soc` composes the actual SoC and
SDRAM model: DMA writes the instruction line at the RAM base without a model
backdoor, reads it back, then releases the CPU. The first retirement must be
the stored instruction at `0x80000000`; no retirement may occur beforehand.
An MMIO warm-reset request after that retirement must quiesce the CPU, re-arm
DMA ownership only at the safe functional-reset boundary, and prevent further
retirement. DMA writes and reads a replacement instruction line through the
real controller; only a second verified release may retire that instruction.
The same composed SoC fixture stalls SDRAM readiness after another safe reset
until `RELEASE_WAIT` faults, then restores readiness and presents a release
pulse. The sticky fault must keep the CPU held without another retirement.
After a new cold epoch, the fixture offers a warm request while a real CPU
fetch is pending and holds the producer-drain witness low. Its pre-commit
timeout must leave SDRAM with the CPU owner and refuse DMA admission.
`n2l_boot_dma_core_reset` closes the separate core-store/boot-UART boundary:
four instructions fetched from DMA-written SDRAM construct the exact reset key
and store it through the CPU MMIO path. The test observes supervisor acceptance,
all warm phases, CPU ownership returning to boot DMA, and the boot PHY/handoff
answering one new 2 Mbaud `I` with the eight-byte 2 Mbaud identity. It also requires
zero boot framing errors. This directed program has no Linux kernel, cache
pressure, running relay or native host-rate transition; those conditions need
separate evidence before explaining a physical warm-reset failure.
The v4 host reset test (2 Mbaud-only DMA fit) must show both native drains,
the 250 ms re-arm guard and one `I` with no host rate change, and needs no
`set_baud`; v4 is refused unless it names the selected production DMA SOF, and
v3 is refused for that SOF. The v3 tests (500 kbaud-control
DMA fits) must withhold the 2 Mbaud to 500 kbaud switch when they have only
the Linux command echo, require the checked helper's complete tty-drained
arming marker before switching, and retain quarantine on missing or extra
bytes. Host fake time must keep the one identity probe behind the 250ms rearm
guard; the actual C helper test must keep the keyed store behind its marker,
tty drain and 10ms downstream UART tail wait. The fresh loader identity
remains the only completion proof.
`n2l_uart_reset_marker_tail` fills the 1024-byte console mux queue behind the
exact 2 Mbaud PHY, samples all 8N1 bytes at `UART_TX`, and asserts that the
complete arming marker and final stop bit have left the pin before a simulated
reset 10ms after the 16550-side drain. This isolates the downstream transmit
bound; the Linux tty driver and guest scheduling still require board evidence.
The dedicated `n2l_boot_dma_warm_rearm` target must also exercise traffic
pending at acceptance, failed quiescence, stale verification and an incomplete
second image. The default-disabled warm-reset tests retain CPU restart.
These are simulation gates, not physical image-integrity or board evidence.

The existing default-disabled loader, warm-reset and board targets remain
separate compatibility gates. A board build must pass warning review and
worst-corner setup/hold timing before any SOF is programmed. A clean
fit without boot DMA misses slow-85C setup by 6.809 ns on a 121-level
path from D-cache `pre_cache_pipe_lu_Q3H.probe` to I-cache
`buf_rank_Q1H[2][1]`; hold slack is positive.
DMA-enabled fit and pin-level tests must still close timing; the baseline
miss is not waived by simulation.

## Composed memory-controller G3 directed boundary

`n2l_mc_g3_directed` composes the actual `n2l_mem_ctrl` with the unchanged
controller/device child `n2l_sdram_g3_fixture`. Only public request, response,
SDRAM handshake and pin signals cross the new thin fixture. No CPU, cached
state inspection, forced ready, unwritten-memory allowance or storage backdoor
is used. This is the 25MHz CL2/capture CL-1/160/195 profile, not the separate board capture
profile. Seed102,20000 cycles (including5000-cycle initialization),60seconds
bound the entire target; a wait additionally fails after400 cycles except the
explicit5100-cycle initialization wait. The original pin oracle is reused
unchanged. The uncontrolled strict inventory is preserved independently;
behavioral acceptance requires the exact disposition below and a separately
granted run. Raw warning-total exit1 is inventory evidence, never lint PASS.

The Python transaction scoreboard owns bytes from admitted public posts, one
pending request per read channel, and an ordered list of undrained masked
writes. It does not use product packing helpers or private implementation state.
Every controller rising edge observes OLD public ready/request/response values;
completion and acceptance are checked before this edge's new request pulses or
posted writes enter the reference. A read completes on the SDRAM response
edge and a write when the controller is ready again or idle; the next grant
is required on that same edge, while a full-line forward requires that no
operation was in flight at the start of the edge. A post on the response edge cannot alter
that response's expected bytes. The independent scoreboard holds the expected
owner and forwarded bytes for one edge after the SDRAM response, then requires
exactly that cache response before the controller is considered drained.
Duplicate/missing/incorrect-owner responses,
rotating-service violations, mutated held ownership, incorrect masks/data and requests
pending longer than6000 cycles fail. Word posts honor both current and preceding
ready headroom; one read/channel is admitted only when that channel is empty.

The directed discriminators are:

- Before initialization, a full-line post first establishes a held write.
  Three younger channel requests complete once in fill/data/fetch order from
  the registered full writeback line before initialization, without physical
  reads. The held write still drains to the device after initialization.
- After a completed write, rotation serves simultaneous fill/data/fetch demand
  before the next write. Two queued entries reach the urgent threshold while
  an older fetch is in flight; at the next write turn both may drain before
  the waiting reads, bounded to two consecutive write grants. Actual public acceptances determine
  whether an operation was consumed, not merely presented or later observed.
- Two younger overlapping masked word posts during an accepted read must
  forward newest bytes into its older raw device result. Untouched bytes remain
  intact; a subsequent read after real drain independently verifies persistence.
- Three real refresh stalls admit a fetch before a younger
  fill. The already-held choice must survive not-ready and complete first;
  the unchanged independent pin oracle checks refresh age and burst ownership.
  A400-cycle idle tail still rejects extra responses or phantom pin activity.

This supplements, not replaces, the existing native write-buffer witness's
FIFO/wrap/headroom/nonoverlap-merge/address assertions. G2 cold cache/dirty burst,
atomic and PTE effects plus halt/drain effects remain their own composed
evidence; they do not prove the per-channel arbitration or forwarding
provenance above. Two additional mandatory source-defined phases extend this
same oracle.
On an actual public write acceptance edge, a legal full-line post replaces the
popped head at the same address; a second case allocates a distinct address.
Both require positive concurrent counters, exact old/new acceptance order and
byte-correct new-data readback after drain. Matching a popped head must allocate
a new entry, not merge into the removed entry.

The fixture's explicit `mc_reset` asserts only the MC's documented synchronous
reset input. It is exercised with a public refresh-held fetch, buffered post,
no accepted downstream operation, and backend not-ready. The SDRAM controller
and device continue normally: the device model has no physical reset pin and
is not artificially reinitialized. Reset discards exactly the old MC owner and
buffer; no stale response or request is permitted. A full public write then
initializes every byte at the same address with different data before a new
data-channel owner reads it. The transaction reference forgets prior memory
expectations; no RAM preservation or rollback is assumed. This is MC ownership
cancellation/reallocation, NOT arbitrary accepted SDRAM-transfer cancellation
or whole-SoC warm-reset proof. Existing drain-before-reset evidence is separate.

The unchanged20,000-cycle/60s watchdog includes one5000-cycle initialization,
not a second device initialization. A conservative total is19,000cycles:
5100initialization +32*400 bounded ordinary waits +1100 stimulus
and idle-tail margin. No added wait exceeds400cycles and no watchdog extension
is authorized for this target. Failure to witness either exact edge or reset
preconditions is a failure, not a skipped phase. The exact current closure
and its diagnostic controls are qualified below.

### Composed memory-controller diagnostic scope

The eight-source MC/SDRAM closure includes `n2l_mc_read_queue.sv` and the
public ready/owner metadata fixture. With Verilator 5.052, the unsuppressed
inventory contains 338 occurrences and 312 unique category/file/message
identities: 310 UNUSEDPARAM occurrences, 27 BLKSEQ occurrences in the device
model, and one UNUSEDSIGNAL occurrence. Every identity matches an existing
exact rule. The queue, MC and fixture introduce no uncovered diagnostic.
An unsuppressed warning exit remains inventory evidence, not a lint pass.

`n2l_mc_g3_lint.v` retains 626 exact directives (#301 pruned the two
`n2l_sdram_model` function-variable pairs that no longer occur), including paired
relative and prefixed paths and alternate supported Verilator wordings. General package
constants have no consumer in this small closure; the model's blocking
command/storage operations retain their existing simulation-only justification.
No category-wide rule or product sequential-logic waiver is added.
The control applies only to `n2l_mc_g3_directed` and `n2l_mc_queued_sdram`, which
have the identical source closure and different public-port stimulus.

`test_mc_g3_lint.py` pins the exact source/header closure, control bytes and
both target memberships. Its negative mutations reject missing/extra sources,
changed hashes, wider file/message patterns, category changes and reordered
controls. Changed inputs require a fresh strict inventory and disposition;
exact pins alone are not behavioral evidence. The independent SDRAM pin oracle
and both composed behavioral targets remain required.

The array behavior target is `n2l_cache_array_contract`, selected
through the project registry `src/nand2linux/cfg/targets.json` (no `--registry`) in the
builder. It uses exact reference n2l_cache_array, two public instances matching
100-bit tag/128-bit data widths and64 rows, seed85,1024clocks,30seconds; its
closure lists the portable common `n2a_sdp_ram` backend that the array now
composes, and the oracle and fixture are unchanged by that composition.
It checks64-row reset/clear readiness, every tag zero, data retention, all-row
read/write and same-edge read-first. No firmware or private-state forcing is
needed. It does not prove cache hit/miss queues,
CPU hold, fencing or native RAM collision mode. The194-warning SoC contract
does not apply to this smaller top; new diagnostics must be reviewed separately.

## Canonical VGA public-pin scanout (G5)

The registry registers nine finite RTL behavior targets below. Acceptance
requires all nine cases plus separately bound bus and RAM evidence; source or
Python checks alone are not behavior evidence.
Each selects one cocotb testcase in
`src.nand2linux.dv.display.test_vga_scanout`, seed85,25MHz pixel/12.5MHz bus,
2M total pixel cycles including setup,120s wall cap,80ms simulated-time bound,
and public_depth1. Clock phases are7ns unless the testcase explicitly says19ns.

| Target | Testcase | Scope |
| --- | --- | --- |
| n2l_vga_scanout | canonical_raster | Two complete real glyph/raster frames, color0xe1 |
| n2l_vga_palette | canonical_palette | Alternate fixed IRGB color0x2d, not exhaustive programmable palette |
| n2l_vga_runtime_disabled | canonical_runtime_disabled | Black RGB with running sync |
| n2l_vga_structural_disabled | canonical_structural_disabled | No scanout instantiated, black/high sync, live MMIO/RAM |
| n2l_vga_color_before7 | canonical_color_before_7 | Held color before boundary, phase7ns |
| n2l_vga_color_after19 | canonical_color_after_19 | Held color after boundary, phase19ns |
| n2l_vga_disable_before19 | canonical_disable_before_19 | Runtime disable before boundary |
| n2l_vga_enable_after7 | canonical_enable_after_7 | Runtime re-enable after boundary |
| n2l_vga_reset_reacquire | canonical_reset_reacquire | Reset blanking/requested defaults, fresh public alignment, retained RAM |

The source closure is the narrow unit lint control, canonical package, common
sync RAM/held-read wrapper/portable dual-clock RAM, canonical VGA RAM/sync/engine/
device and the public-port scanout fixture, in that order. Structural disable
adds only `n2l_vga_scanout_disabled_fixture.sv`, a thin top instantiating the same
fixture with SCANOUT_ENABLE=0; no builder parameter extension is needed.
Its additional disabled-only diagnostic control follows the unit control/package as
described below; enabled source closures are unchanged.
No SoC, SDRAM model, board or Intel RAM enters this closure.

The explicit independent oracle checks800x525 raster,640x480 visible, active-low
HS656..751 and VS490..491,80x30 cells,8x16 glyphs,bit0leftmost and fixed IRGB.
Accepted public MMIO writes initialize both4096-byte RAMs; no checked scanout
writes collide with pixel reads. One public VSYNC falling edge anchors all
subsequent sync and RGB checks; no fitted shift/re-alignment or internal counter
access can conceal relative glyph/sync latency. Held-stable setting writes use
1us before/after output frame start, not an asynchronous aperture guarantee or
an active-state acknowledgement inferred from register readback. This excludes
metastability/MTBF, arbitrary-toggle atomicity, mailbox/epoch semantics,
software coherent snapshots and physical raster claims.

Initial execution is deliberately only `n2l_vga_scanout`, after an independently
reviewed strict no-control lint inventory at the frozen source closure. The
existing `n2l_unit_lint.v` rule body is unchanged: only unused declarations in
the exact canonical package and its exact unused mmio helper projection are
applicable. The SDRAM-package rule is inert because that file is absent. All
fixture/engine/RAM diagnostics remain fatal; no SoC control is inherited.
Adding these nine named consumers requires the exact membership guard in
`test_rtl_paths.py`; `test_vga_g5_registry.py` rejects changed top/testcase/source
closure, widened budgets, wrong seed or missing controls. A future actual
inventory must confirm the pre-existing package explanation; new diagnostics
require specific source fixes/disposition before behavioural execution.

### Structural-disabled exact-message disposition

Only `n2l_vga_structural_disabled` includes
[`n2l_vga_disabled_lint.v`](../../../../src/nand2linux/dv/display/n2l_vga_disabled_lint.v).
The strict disabled closure has283 subjects: the same274 package declarations/
helper projection as the enabled closure, plus nine UNUSEDSIGNAL declarations
in the exact `n2l_vga.sv` file. Each added rule names its complete signal message
and exact relative/slash-bound absolute path; no category-wide product waiver
or enabled-target rule is introduced. Source/fixture hashes and the original
strict identity inventory are mandatory admission inputs.

With SCANOUT_ENABLE=0, `scanout_enable` has no engine consumer although ctrl
remains writable/readable. `text_char_code` and `font_row` are pixel RAM outputs
without the omitted engine; both bus RAM ports remain live. `pix_rst` has no
timing/engine reset consumer; its synchronizer does not drive this branch's
fixed display pins. `pixel_x`, `pixel_y`, `raw_hsync`, `raw_vsync`, `raw_status`
are unused disabled-branch ties, not observations of an active raster. This
branch explicitly ties HS/VS high, RGB black, pixel status/addresses zero.
All registers, geometry, RAM interfaces and bus assertions remain checked.
No fixture/RAM/engine diagnostic is covered. Changes to these pinned consumers
require fresh strict inventory/disposition, even if warning totals match.

The structural-disabled behavior gate must prove fixed high sync/black
RGB over two frame-length intervals and live MMIO/RAM with requested enable1;
it cannot claim two VSYNC frames or actual glyph scanout.

## Composition source checkpoint and fresh gates

`test_soc_cleanup.py` checks complete direct SDRAM aliases, logical-zero
debug/reset coercion, source isolation, prohibited backend
selectors and packet-package nonselection. Public-port and instance
compatibility is checked by elaborating current callers and running the
applicable behavioral gates, rather than token snapshots. The
remaining source guards do not establish four-state simulation or timing evidence.

The composition has a strict, uncontrolled ROM-closure inventory and a narrowed
control proposal below; independent disposition review must precede execution.
Then the smallest behavioral sequence is canonical loader smoke (ROM and
16550 handoff), halt regression (debug/reset/SDRAM drain) and platform-register
regression (host/bus/device responses), under separately granted finite registry
bounds. Recorded extension and full ROM-shell evidence describes the sources
it ran on. Independent review chooses any additional closure required by the
inventory/diff; native fit and board acceptance are separate. Neither a
source-token comparison nor recorded Linux evidence substitutes for those gates.

## PS/2 window contracts

The receive-only PS/2 window's targets (`n2a_ps2_rx_contract*`,
`n2l_ps2_contract*`, `n2l_ps2_bus_contract`, `n2l_ps2_soc_fault`) and their
recorded gates are owned by the [input DV plan](../input/DV.md); none has run
on this integration candidate. `n2l_ps2_soc_fault` shares the halt closure and
its frozen control, which must be re-inventoried before any of the sharing
targets runs again.

## Cached VGA RAM contract

`n2l_vga_ram_contract` (same registry) drives the production
`n2l_vga_ram` directly as its top with the portable common backends,
seed85, at most256 bus clocks at12.5MHz plus a25MHz pixel clock,30seconds.
Its source list begins with the DV-only Verilator control file
[`n2l_unit_lint.v`](../../../../src/nand2linux/dv/other/n2l_unit_lint.v),
which exempts exactly two diagnostics, both confined to the unchanged
`n2l_pkg.sv` compiled after it: `UNUSEDPARAM` for the platform
constants this unit does not reference, and `UNUSEDSIGNAL` only for the
exact subject and bit range `'access'[67:36,31:0]` on the package function
`mmio_read_data_from_word`, which intentionally consumes `byte_en` and the
low `local_addr` bits of its aggregate argument. The control file states
two `-match` strings for that bit range (`Bits of function variable are
not used` on Verilator 5.052, `Bits of signal are not used` on 5.032) so
pinned-profile and apt 5.032 hosts share the same exemption without
widening the bit range. The twenty other n2l Verilator control files that
exempt this subject (the SoC, platform, memory, display, input, hostbridge,
pmon and reset targets' controls) state the same two wordings, each as a
relative/absolute path pair. Every other file, rule and message stays
warning-fatal; the full SoC closure and the cached QSF do not list the
control file. The same control file is first
in `n2l_boot_rom_contract`, `n2l_boot_rom_plusarg`, the memory-controller witness
and the nine explicitly enumerated G5 targets above, and in no other target.
Each exemption is stated with two exact `-file`
patterns, the repository-relative path and the slash-bound absolute suffix,
because the two builder flows hand Verilator different path forms (native
compile: repository-relative; cocotb driver: resolved absolute) and a rule
covering only one form is inert in the other; a single `*src/...` glob is
not used since it would also match `notsrc/...`. `test_rtl_paths.py` pins
the four rules in order, their file and identical message scope, both path
forms (and rejects `notsrc`, other-file and basename leakage), the first
position in exactly the enumerated targets, and rejects widened-file,
widened-message, missing-rule, extra-rule, reordered and single-form
mutations.
`test_vga_ram.py` keeps an independent word memory and held register:
all15 nonzero lane masks with the same-edge enabled read returning the OLD
word and the merged word next, consecutive enabled reads changing every edge,
a disabled read holding across address changes and writes (including to the
held word), re-enable showing the new word one edge later, writes/reads/hold
with `rst` high behaving exactly as with `rst` low, and both boundary words.
On the pixel side it reads all four bytes of nineteen words one pixel edge
after their address: both boundary words, the fifteen words that each
received one distinct lane-masked update (unselected bytes preserved), and
two words whose final value was written while `rst` was high (one by a
same-edge read-first collision); the second half of that sweep runs with
`rst` high on the bus side while bus traffic to an unchecked word continues,
and back-to-back pixel addresses alternate every pixel edge. Checked words
take their final value before the pixel clock starts and are never written
while checked; cross-clock collision masking is owned by the common
`common_sdp_ram_dc_*` targets. The composed `n2l_loader_smoke` closure
lists the same common files but remains blocked under asserted Verilator as
documented in the diagram configuration.

## Cached boot ROM contract

`n2l_boot_rom_contract` (same registry, control file first as above)
drives the production `n2l_boot_rom` through a fixture that sets
`PLUSARG_INIT=0` and `BOOT_ROM_HEX_NAME="n2l_boot_rom_fixture.hex"`;
the tracked 256 x 128 image under `dv/cached/rom_images/` is the target's
declared builder runtime input, so it is staged by bare name into the private
simulator directory and its bytes are compared with the tracked file.
`dv/other/test_boot_rom.py` keeps the parsed image as its oracle: every
requester (fetch, data, fill) alone returns its line with the consumer's
edge timing (`*_hit` is combinational on the request and the ROM window,
the request is captured at E1, and `*_late` with `*_late_line` answer at E2),
simultaneous requests follow the data > fill > fetch priority, addresses
outside the ROM window produce no hit, and reset flushes a captured request.
The common `common_rom_*` targets own the storage contract; this target owns
the arbitration and forwarding around it.

`n2l_boot_rom_plusarg` is the positive plusarg case owed to the common
[ROM plan](../../common/memory/DV.md#synchronous-rom-contract): a native
fixture with `PLUSARG_INIT=1` whose `INIT_PLUSARG_FORMAT` becomes
`BOOT_ROM_HEX=%s`; the scheduled runner supplies `+BOOT_ROM_HEX=<the same
tracked image>` and the fixture checks the first and last rows against
constants that `test_rtl_paths.py` pins to the tracked image's generator.
Without the plusarg the run must end in the `n2a_rom` time-zero fatal.
The fixture free-running clock uses non-blocking `clk <= ~clk` under
`always #40ns` so Verilator 5.032 does not treat it as `%Warning-BLKSEQ`
(5.052 hosts remain compatible). The memory-controller witness fixture uses
the same NBA clock form for the same reason.

## G3 directed SDRAM controller boundary

`n2l_sdram_g3_directed` in the project registry joins the actual canonical
`n2l_sdram_ctrl` to the unchanged strict `n2l_sdram_model` through
[`n2l_sdram_g3_fixture.sv`](../../../../src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv).
It is a controller-only gate: 25 MHz, CL2 with capture CL-1, refresh160/deadline195,
seed102,20,000 cycles and60 seconds. The registry lists the two packages,
controller, device model and fixture, preceded only by the G3-specific
exact-message control below. No SoC or general unit waiver is inherited.

The [Python driver](../../../../src/nand2linux/dv/memory/test_sdram_g3.py)
captures public request/ready immediately before each controller rising edge
and observes commands/DQ after the actual device edge (controller falling
edge). Its [oracle](../../../../src/nand2linux/dv/memory/sdram_g3_oracle.py)
uses accepted request bytes and masks, never model storage or controller state.
It requires the full5000-cycle power-up, PRECHARGE ALL/eight REFRESH/MODE0x022,
all four banks and row/column boundaries, unique four-word lines, all16
individual byte enables plus zero/full/alternating masks, captured payloads
while busy, and exactly one response per read and none per write. Every line
is initialized by actual writes before masked readback. This20-mask matrix
does not enumerate all65,536 masks.

The oracle also owns the [command sequencer](MAS.md#sdram-command-sequencer)
spacing from public pins alone: every column command exactly tRCD (2) after
its ACT, a read's PRECHARGE ALL exactly at READ + BL (inside the burst), a
write's exactly tWR after its last beat, every ACT at least tRP after the
preceding PRECHARGE, and every response exactly READ + (CL - 1) + BL; chained
ACTs follow a read by 8 cycles and a write by 9. A periodic
refresh earlier than the interval is accepted only from interval - 32 and
only in a cycle with no request presented. The continuous-valid stream
therefore also proves capture in a read's response cycle and a write's
precharge cycle. The host oracle tests reject each spacing mutation.

Continuous-valid demand proves refresh arbitration with at least three loaded
due-idle witnesses. Refresh age and ownership derive from public commands;
the model/controller counters only corroborate them. An independent public
age check rejects always-ready behavior, and400 idle cycles detect duplicate
responses/phantom commands. Per-operation250-cycle bounds supplement the
global cap; only the device's initial reset epoch is exercised. Host oracle
rejection tests do not prove HDL behavior.

The same driver steps a shadow of the independent board device
([`sdram_board_device.Device(delay=1)`](../../../../src/nand2linux/dv/memory/sdram_board_device.py),
the [board-profile boundary](#g3-board-profile-capture-boundary)'s schedule)
with the pins it observes after every device edge. Wherever that device drives
a read beat, the resolved DQ must carry the same 32-bit word at the same device
edge; at every other edge outside a write burst DQ must be released. This is the
directed proof that the model's beat 0 leaves at device edge n + CL - 1, the
part's edge ([read capture](MAS.md#sdram-device-clock-and-read-capture)): a
model one edge late or early fails on the first read, independently of the
controller's capture offset.

The fixture also holds a probe `n2l_sdram_model` instance on the same device
clock whose command pins the test scripts directly (`FATAL_TRUNCATE` 0, so a
truncating PRECHARGE is counted instead of ending the simulation). After its
own initialization it runs two reads: its drive must rise exactly at device
edges READ + 1 .. READ + BL, a PRECHARGE at READ + BL must not count and one
at READ + BL - 1 must count once. The truncation rule therefore keys on the
READ edge, not on the launch edge it is derived from.

This controller gate, the independent board match/wrong-capture gates and the
composed MC arbitration, forwarding and pre-initialization ownership gates
are distinct proofs, not
substitutes for one another. Later warm-reset/controller changes need scoped
qualification; composed reset cancellation/reallocation and simultaneous
allocation/pop remain outside the witnessed slice. Positive pad timing is
not controller behavior evidence.

### G3 exact-message lint disposition

[`n2l_sdram_g3_lint.v`](../../../../src/nand2linux/dv/memory/n2l_sdram_g3_lint.v)
is first only in `n2l_sdram_g3_directed`. The original strict five-source frontend at
this controller boundary produced331 subjects:295 UNUSEDPARAM and one exact
helper projection in `n2l_pkg.sv`, five UNUSEDPARAM in `n2l_sdram_pkg.sv`,
and27 BLKSEQ plus three UNUSEDSIGNAL sites in the simulation-only model.
Controller and fixture have no waived diagnostics. The original608 rules named304
distinct full messages in repository-relative and slash-bound absolute path
forms. No category-only rule, `-Wno-fatal`, generic SoC control or wildcard
parameter name is permitted.

The preceding direct-G3 admission was **334 warning occurrences /307 identities /
614 exact directives**, from the uncontrolled frontend at
`e7043276157cbf2b1ce3c79ffe6118cce18cd035`. Raw warning JSON SHA256
`b47e46908e4043ff13fb2f871fe14c7088d6e7f773c1a99862e3deedff73a087`
retains rc1 (warning inventory only), as do the original331 diagnostics.
There are327 unchanged occurrences with identical normalized category,
repository path and full message/multiplicity. No new controller, fixture or
model warning appears; the model and headers are byte-identical.

Both direct-G3 and board inventories remove unused-parameter messages for
`MMIO_PS2_DATA_OFFSET`, `MMIO_PS2_STATUS_OFFSET`, `MMIO_PS2_CONTROL_OFFSET`
and `MMIO_PS2_CONTROL_WR_MASK`: package PS2 decode/access-legality helpers now
use these constants. Their eight obsolete path-form directives are removed.
The seven new messages are unused `N2L_PS2_PLIC_SOURCE`,
`N2L_N2L_WARM_RESET_BASE_ADDR`, `N2L_N2L_WARM_RESET_SIZE_BYTES`,
`N2L_WARM_RESET_CAPABILITY_OFFSET`, `N2L_WARM_RESET_STATUS_OFFSET`,
`N2L_WARM_RESET_REQUEST_OFFSET` and `N2L_WARM_RESET_REQUEST_KEY`.
These generated constants belong to the [input](../input/HAS.md) and
[reset](../reset/HAS.md) MMIO/IRQ contracts, with actual consumers in the
SoC PLIC composition, bus decode and warm supervisor, none instantiated in
these direct-SDRAM tops. Exactly fourteen literal message/path directives
are added, only UNUSEDPARAM in `n2l_pkg.sv`; all other rules are preserved.
Four changed input pins per guard (core package, SDRAM package/controller,
own direct fixture) now bind these actual inventories. Missing/extra rules,
changed covered source or changed target membership still fail closed.
This renewal admits diagnostics only; prior controller/board behavioral
results retain their original executed heads and limitations.

The integrated direct-G3 frontend additionally reports ten `UNUSEDPARAM`
messages for `N2L_MAILBOX_PLIC_SOURCE`, `N2L_MAILBOX_CAPABILITY_OFFSET`,
`N2L_MAILBOX_STATUS_OFFSET`, `N2L_MAILBOX_SEQ_OFFSET`,
`N2L_MAILBOX_ACK_OFFSET`, `N2L_MAILBOX_SIZE_OFFSET`,
`N2L_MAILBOX_OFFSET_OFFSET`, `N2L_MAILBOX_NAME_OFFSET`,
`N2L_MAILBOX_SHA256_OFFSET` and `N2L_MAILBOX_CAPABILITY_VALUE`. These are
generated mailbox IRQ/register constants consumed by the SoC and host-window
integration, which the direct controller fixture does not instantiate. The
current inventory is **344 warning occurrences /317 identities /634 exact
directives**. Exactly twenty additional literal UNUSEDPARAM message/path
directives admit the ten new messages; all prior controls and pinned closure
sources are unchanged. The directed Verilator run retains assertions and
reports zero unsuppressed warnings.

The308 current platform UNUSEDPARAM subjects belong to CPU/CSR/MMIO/cache or
mailbox consumers absent from
this boundary. The five SDRAM-package constants are `SDRAM_CLOCK_HZ`,
`MC_WB_URGENT`, `MC_WB_PTR_W`, `MC_WB_CNT_W` and `MC_SLOT_TIMEOUT`:
documentary profile metadata or memory-controller buffer policy, not
controller behavior. The helper projection `access[67:36,31:0]` is the
intentional byte-enable/local-low-address projection documented for focused
unit targets, with its full message pinned independently here.

The model's27 blocking sites sequence device-edge protocol bookkeeping:
cycle, burst indexes/counts, timestamps, bank-open state, command and event
counters. They intentionally update before subsequent checks in the same
behavioral process; actual read-data/drive publication remains nonblocking.
No product sequential assignment is waived. `index[31:25]` is the halfword
index truncation to25 bits for64MiB. The two `offset[0]` sites are word-aligned
backdoor helper declarations; this G3 test calls neither backdoor. None permits
ignoring wrong pin addresses/data/masks, refresh deadlines or responses. All
model assertions and the independent public-pin oracle remain unchanged.

The tool cannot combine `-lines` with `-match`: one identical model BLKSEQ
message covers27 recorded sites, and the offset message covers two. Controls
therefore require exact source hashes, top/visibility and inventory identity,
not merely equal warning totals. Changed covered source requires a fresh
strict inventory and independent disposition before reuse.
`test_sdram_g3_lint.py` pins control bytes, closure hashes, membership and
negative file/message/category mutations. Strict rc1 stays inventory evidence,
never behavior PASS. A separate zero-diagnostic, assertion-enabled finite run
is required; full G3 remains PENDING.


The [command sequencer](MAS.md#sdram-command-sequencer) change re-pins the
SDRAM package, controller, memory controller, device model and boot-owner mux
in the direct-G3, composed-MC-G3, board and loader guards. A fresh
uncontrolled strict frontend of every composition naming each control
(`--lint-only --Wall --timing --assert`) gives the same uncovered-diagnostic
and unused-rule sets as the base commit, so no rule changes.
## Memory-controller write-buffer witness

The native target allows 180 seconds per build/run command for compilation
on the development host; its directed transaction sequence is unchanged.

`n2l_mem_ctrl_witness` (same registry, control file first) drives only
the public ports of the production `n2l_mem_ctrl`: posted word writes,
the SDRAM request handshake, write completion and reset. It is a native
self-checking fixture; the scheduled runner compiles it once and runs it
five times.

Positive run (no plusarg): legal buffered word writes into all four
write-buffer entries while the SDRAM side is stalled (`sdram_req_ready` low),
the driver never posting while `wr_ready` is low (ready while at most two
entries are buffered: "the buffer takes a write next cycle and the one
after"), FIFO drain with the exact SDRAM byte address of each line, the
merged byte mask, and every enabled byte of the presented line compared (a
halfword post compares only its two enabled bytes), slot wrap and reuse over
eight allocations, a same-line merge that grows the presented entry's mask
and data without allocating, `writes_pending` high while entries are buffered
and low after the drain, and a reset with two buffered entries after which
no request is presented and no write is pending (an external observation,
not proof that every internal bit cleared). It ends with one `PASS` line
reporting nine posts and six drains.

Negative runs (`+WITNESS_SLOT=k`, `k` in 0..3, supplied by the runner): the
tail is brought to slot `k` legally (slot 3 pops the oldest entry first so
the ready contract holds), then one word write whose line is the first line
above the 64 MiB RAM window (byte address `0x8400_0000`) is posted. The
controller's own `mem_ctrl_addr_in_window` assertion must fail exactly once,
at the second rising edge after the entry is captured: the entry is written
at R1, the preponed sample at R2 shows it but `$past` still holds the R1
sample, and at R3 `$past` holds the R2 sample so the property is false. The
fixture measures the clock period and prints the capture edge and the
expected report time in the simulator's own unit; the oracle requires the
assertion's time stamp to equal that value, the identity `n2l_mem_ctrl.sv`
/ scope `<fixture>.dut.mem_ctrl_addr_in_window` / message
`N2A_ASSERT <fixture>.dut.mem_ctrl_addr_in_window.mem_ctrl_addr_in_window failed`,
at most the simulator's companion `Verilog $stop` at the same location, and
no other diagnostic, `FAIL` or `PASS` line. Reaching the fixture's `PASS`
line in a negative run is a false accept. The semantic identity is the
basename, scope and message; the source location is a closure check with
this policy: the assertion line and its companion `$stop` line are equal and
lie inside the macro invocation's source range at the frozen head (the
simulator reports the invocation's closing line, not its opening line). The
first scheduled runner pinned the opening line and therefore rejected an
otherwise exact slot 0; its evidence is kept unamended and a continuation
runner re-evaluated that log under this policy and ran slots 1..3 once.

Limits: the witness proves the window property, the write-buffer ordering,
ready, merge, wrap and external reset behaviour on the public ports. It does
not exercise reads, response merging with buffered bytes, the arbitration
between the three read channels and writes, refresh interaction, post-reset
allocation, an overlapping-byte overwrite merge, simultaneous allocation and
pop, or the SDRAM controller itself; those remain composition (loader smoke)
and later directed-test obligations. It does not read DUT internals.

The assertion it exercises was made elaborable under asserted Verilator by
aliasing the write-buffer entry fields into packed vectors with unconditional
continuous assignments; the property, clock, reset disable, severity and
terms are unchanged and no assertion is disabled.

Unit control file scope: for this target the control file also exempts
`UNUSEDPARAM` in `n2l_sdram_pkg.sv` (exact file, both path forms,
`UNUSEDPARAM` only). The memory-controller unit does not read the SDRAM
device timing and geometry constants that package declares (clock, power-up,
refresh interval and deadline, read capture, tRP/tRCD/tRC/tWR/tMRD, mode
value, bank/row/column/half-address widths); the SDRAM controller unit
consumes them. This is the same unit-scope package principle as the platform
package rule, it is not a waiver for any product file, and `test_rtl_paths.py`
pins the exact rule and rejects a rule widened to `UNUSEDSIGNAL` or pointed at
the controller. The full SoC closures do not list the control file.

## Cached N2L1 composition

### Current composed loader diagnostic and new-ROM admission

The current composed strict inventory contains 218 occurrences: 212 match the
loader controls in `n2l_loader_lint.v` (382 directives) and six are distinct
identities. Equal totals do not imply identical diagnostics. A separate
`n2l_loader_current_lint.v` admits exactly six full-message/file identities in
two path forms (12 directives), selected only by `n2l_loader_smoke`,
`n2l_loader_new_rom_smoke` and `n2l_loader_r_observed_oe`, after
`n2l_loader_lint.v` and before the 50 HDL sources. The OE fixture below is bound
to its own strict inventory; membership alone is not behavior admission.

Four module TIMESCALEMOD subjects are confined to common CDC-bit/PS2 receiver,
n2l PS2 and warm-reset supervisor. These modules have no time delays or queries;
all behavior is clock-edge and explicit cycle-count based. The fifth subject,
SoC externalIRQbits[2:1], is the intentional replacement of external inputs
with internal UART1/PS2slot2. The sixth is only the full loader hierarchy
`n2l_loader_fixture.u_n2l_soc.rst_func_i`: PS2 state uses asynchronous reset
(n2l_ps2:114), while SoC:867 samples `$past(!rst_func_i)` solely to qualify
assertion history by functional epoch. Same SoC clock/reset wiring does not
prove physical reset recovery/removal, board synchronization or timing closure.
No other reset net, hierarchy, unused signal or warning class is exempt.

The reviewed raw inventory SHA is
fd973b68115ace91f20854d1ae0825ad7bbd1c63d993e4a73d1935888aa3b798;
normalized subjects SHA d20acf0b758b202c70d9d06451203bdf4a1269c70c99f7fbb1f9e5cf06bcf1a1.
The closure guard binds the exact50HDL+2headers; membership and hostile
file/message/hierarchy/source/seed/budget tests preserve target isolation.

The new-ROM target selects the independently reviewed1424-byte loader identity
bcaa1b7f777cfef5423c518c4c4b1b55a122e30c40faa70c9c762da995ac3261.
Both test wrappers share one preserved protocol sequence (147 comparisons,
113 TX bytes); the second wrapper requires the 7f97 ROM, never a
silent hash replacement. The shared observer captures combinational Q105 before
its commit edge, with an actual-coroutine post-edge-poison adversary. Original
protocol vectors, signature/DTB/hart/G effects and bounded timing are unchanged.
Both tuples are12.5MHz/6Mcycles/300seconds/seed85, physical-pin UART108→25clocks
per bit and simulation SDRAM CL2 with capture CL-1. New-ROM normal behavior is pending actual run;
it does not cover composed overflow or physical board read timing.

### Composed R-reply observed-OE case (source prepared, execution pending)

`n2l_loader_r_observed_oe` uses the same12.5MHz/6Mcycles/300s/seed85/CL2
composition and qualifiedbcaa ROM. Its fixture only projects additional existing
t_retire fields (instruction,RFwrite/destination/data,read data,byte intent,trap).
The source549d fixture closure was inventoried afresh:218 records, identical
category/path/line/column/full-message multiset and byte-identical raw log to
the reviewed source3e0 inventory above. Normalized subject SHA remains
d20acf0b758b202c70d9d06451203bdf4a1269c70c99f7fbb1f9e5cf06bcf1a1;
new result SHA4b1c7e7445c6ab6cfeef8d9589c2dd7e5e621503138d4bcfa5d4fe44178c0b6b.
The closure digest is renewed without changing either control file. This
source-only diagnostic qualification and normal-protocol PASS do not establish
composed overflow behavior; that actual gate remains pending.

The integrated source13beb loader closure has a fresh uncontrolled inventory
of217 subjects, exactly the preceding218 minus the unused `write_complete`
signal in `n2l_dcache`: the drain predicate now consumes that completion.
No subject is added. The existing two loader controls remain byte-for-byte
unchanged, and the source-closure guard binds the integrated implementation.
This inventory's fatal-warning exit remains inventory-only, not lint PASS or
new behavior evidence; recorded loader executions are bound to the sources they ran on.

Public UART setup uses supported B25,W of the same32-byte guest program,Z1024,
then R1024. After the R ACK it sends a complete validG followed by23 P bytes,
exceeding16-entry RX capacity while the firmware is transmitting. The oracle
requires positive retired OE; absence is failure/insufficient stimulus, never
silence-as-PASS. Only an actual prefix of the R response may escape; queued TX
before observation is allowed, with no NAK2 or complete-reply guarantee.

The exact bin6d68fb67 pins loader_lsr LBU at800000a0/0007c783, stickySB at
800000b8/40f70023 and terminalJAL at800000c0/0000006f. LBU must retire nontrap,
read10000005 with byteintent1 and RFwrite x15. Bus267 extracts and zero-extends
the byte before WB: WB49 and97–99 publish the same value as RFdata andmem_rdata;
do not shift it again. OEbit1 must be set. Require the exact subsequent pinned
instruction sequence, sticky80100400 raw-byte store2, then at least64 terminal
commits and20000cycles beyond both park and queued-send completion. Allpost-OE
commits are observed: leaving that path, RBR/command/divisor writes, G entry,
unexpected memory/RF effects or trap fail. Preedge/correctcommit sampling is
covered by an actual coroutine poison/vanishingvalid host adversary.

Raw TX/RX frame records and all post-OE retirement records are retained with a
finite100000-record cap. W-receive and late-verification overflow remain pending;
no privateFIFO/OE forcing, CPU pause, rollback or atomic-jump guarantee is added.

### Observed-overflow terminal safety

The ROM-only `cfg/rom_shell.json` selects the new1424-byte source7054 loader,
independently reviewed for ELF/packing,257-word BSS initialization (including
the sticky byte) and unchanged jump/fences. This is compile/pack qualification,
not new ROM behavior. Recorded ROM and smoke/residual results remain separate.
No loader profile is shipped: a compile-only artifact never replaces a
qualified SOF/snapshot/QSF/ROM identity, and each approved v2 profile binds the
exact build it names. No hash bypass or implied synthesis/deployment is
permitted.

`src/nand2linux/dv/loader_host/loader_host.c` compiles the actual loader against
scripted MMIO on the host only. The clean P/B/W/R/Z/unknown/G transcript and
memory effects remain exact; injecting OE at every baseline LSR poll must park
before queued G, and a later clear hardware sample must not clear software
state. Host gcc uses `-Wall -Wextra -Werror`, with an aggregate10-second bound.
This does not prove RV32 code generation, ROM fit, UART timing or loss detection.

The target `n2l_uart_observed_overrun` uses `n2l_uart_oe_fixture` and `test_uart_oe.simultaneous_lsr_overflow` to
exercise only public register/RX interfaces: full16-byte FIFO, both LSR arms,
old OE zero/one, same-edge new event, held core readiness, reset priority and
unchanged FIFO contents. Exact tuple: 25MHz, seed85,5000cycles/30seconds.
Source7054 strict inventory has293 unique package-only subjects:292 unused
package constants and one exact `access[67:36,31:0]` helper projection at1660:35.
The existing unit-control directives are unchanged and first in this target;
no UART/fixture diagnostic is exempt. Raw inventory hash is
82eaf188f61a98061718067485b5169f546f78211cacb7a995223b8f2c06588c.
Registry/source closure guards reject other target shapes and source drift.
This scoped diagnostic disposition is not behavior evidence. Focused RTL behavior and rebuilt
ROM public-UART W/R/late-verification overflow cases remain required. Those
cases must witness observed OE before terminal non-dispatch; neither timeout
alone nor dropped/desynchronized commands count as safe-recovery PASS. Preserve
prior non-overflow smoke/residual evidence separately; no rollback/NAK2 promise.

`n2l_loader_smoke` uses the same registry and builder, with seed85,
6,000,000 SoC clocks and300s wall bound (at most2 compile jobs/one simulator).
Its closure is the cached SoC's product sources, including the portable
common memory backends the VGA RAM composes, plus a pin-level model and the
public-port fixture; the registry entry is the authoritative list. Python
owns stimulus/oracles.
[DV provenance](../../../../src/nand2linux/cfg/cached/loader_dv_provenance.json)
binds the exact45c donor TB/model and adaptation. No upstream generator or alternate
runner is imported. The SoC's public retire record is projected to scalar ports;
no cache/MC internal state is forced or observed.

The canonical SoC has no flat RAM, n2l_uart_host_ctrl or packet-UART modules;
it is the board composition. Caches/ROM/SDRAM stay enabled. The pin model runs the board's
READ_CAPTURE=CL-1 with retained160/195 refresh; board62/97 refresh and physical
read timing remain separate obligations. Actual SoC clock80ns gives12.5MHz, pixel clock40ns gives
25MHz; connecting the previously undriven donor pixel input is fixture-only and
does not establish raster behavior. Private simulation cwd must contain the
hash-bound production `n2l_boot_rom.hex` before process launch. No ROM rebuild,
plusarg override or shared cwd file is permitted by this plan.

Checks preserve the donor banner/P identity,108-to25-divisor old-rate B ACK,
32-byte instruction W/R with independent CRC, bad CRC/length/unknown NAK1/3/4,
64-byte Z/full R+CRC, and G entry plus retired signature/a1-DTB/a0-hart stores.
PHY framing, initialized SDRAM and no stray replies must also pass. The B wait
is the donor deterministic216-cycle guard, not physical host50ms pacing proof.
Per-byte receive400,000 and post-G200,000-cycle limits remain in addition to
the whole-test cap. Negative frames are complete deliberate test transactions;
continuation is not an operator retry policy or a claim that bad W rolled back.

R proves CPU-visible/cache-coherent bytes; retirement does not prove backing
SDRAM persistence. This smoke witnesses one written program becoming executable,
not every dirty eviction, stale-I replacement, coherence/atomic/TLB case,
partial-frame recovery, board phase, Linux, throughput or display capture.
Compile retains assertions and `--Wall`. The loader-only disposition below
gates execution; no broader allowance applies.

### Current loader-only exact diagnostic disposition

The uncontrolled frontend has 218 sites/191 unique full-message
subjects:101UNUSEDPARAM,45TIMESCALEMOD,44UNUSEDSIGNAL,27BLKSEQ,1CMPCONST.
Full normalized file/line/column/category/message/multiplicity comparison to
the reviewed composition/G2 inventory yields 217 shared sites, nine fewer disabled
VGA signals and one additional UART PHY TIMESCALEMOD. All shared HDL/header hashes
are identical. The loader enables scanout, so scanout_enable,text_char_code,
font_row,pix_rst,pixel_x,pixel_y,raw_hsync,raw_vsync,raw_status are consumed;
no exceptions exist for them.

The new exactsite n2l_uart_phy.sv:20:8 reports the module's missing timescale.
Its timing is entirely driven by clk edges and captured bit_clks counters;
there are no procedural delays or time queries/literals. The fixture declares
1ns/1ps and Python supplies explicit ns/cycle timing. This exact exception
does not alter baud semantics or suppress other PHY diagnostics. Shared
sites keep the composition inventory's exact rationale: absent-consumer constants, ignored field
projections, constant comparison, edge-driven timescales and model immediate
bookkeeping before checks; all27model blocking sites remain inventoried.

[`n2l_loader_lint.v`](../../../../src/nand2linux/dv/fpga/n2l_loader_lint.v)
contains382directives (191subjects times repository-relative/slash-bound
absolute paths), selected first ONLY by n2l_loader_smoke. No file/category
waiver, wildcard inside message, assertion suppression or nonfatal flag is
permitted. [`test_loader_lint.py`](../../../../src/nand2linux/tools/tests/test_loader_lint.py)
pins controlSHA5fa84b7d7553f680763980abdc0c8101a86300db50a82f7bcb363c29dc19bfaa
and ordered46HDL/two-header closure
f8a5a6f18a1fba6a2b270e015206e188de432971f7747ca264ae9bea3f84be27,
as well as top/visibility/clock/seed/budgets and scope-mutation negatives.
Strict resultSHAecda1947e69e26041f99502939c067cd02ef38c27135d3aa9205c1e17eef416c
and subjectsSHA722f1c1507c1becc445448d744319dc142b95467823f7cc9b535ef759d290a4f
remain fatal inventory evidence, not behaviorPASS. Changed covered source
requires fresh inventory/review, never blind digest replacement.

Behavior requires separately reviewed private staging of the unchanged8448B
ROM7f97b71e2d58dccc295c51a1c1e0bc913bd0057f473a8bc1d10e56f0149c1a77,
finite normal-builder execution and zero diagnostics. The smoke does NOT
cover W receive overrun, R/verify overrun, P residualRX, lateverify overrun or
B prequeued residualRX. Separate residual-P/B and qualified-new-ROM
R-transmit observed-OE/queued-G witnesses exist; W-receive and
late-verification overflow are not covered. These phase witnesses are not
execution of every later changed closure. There is no N2A1
certificate/poison interface.

This is the verification owner for [HAS](HAS.md) and [MAS](MAS.md).

1. Check per-file source identities, notices, explicit path-only adaptations,
   complete QSF/include closure, disjoint profile source lists and board
   parameters. Retain the physical/latest comparison with no unlisted fixes.
2. Schedule the smallest asserted Verilator elaboration of the complete cached
   SoC, with ROM/SDRAM/VGA enabled and external 12.5/25 MHz clocks. Vendor
   PLL implementation is native-only. Treat diagnostics as failures; no broad
   warning waiver is inherited. At most two compile jobs and one simulator.
3. Focused behavior must cover cache hit/miss/refill/eviction/byte stores,
   I/D visibility and fence.i, page-table retry/TLB, atomics/reservations,
   uncached MMIO/side effects, posted writes/forwarding, refresh and board SDRAM
   phase, plus public VGA raster/text/font and UART loader handoff. Transfer or
   adapt only relevant reference tests; do not claim coverage before execution.
4. Build destination N2L1 ROM/OpenSBI/DTB/Linux/rootfs with pinned inputs and
   inspect linked addresses, cache-fence handoff, driver/font/config/initramfs.
   Test host full-readback/no-G-after-failure separately from firmware's weaker
   error contract. Actual build/transfer sizes determine finite physical caps.
5. Fresh exact-source Quartus fit, all-corner timing, clock/CDC/RAM and strict
   warning review precede physical scheduling. Reference asynchronous pixel
   constraints and RAM semantics require explicit review, not a blanket waiver.
6. Root alone schedules physical load/boot/commands and the bounded actual
   text-memory readout defined by [MAS](MAS.md#text-memory-measurement), plus
   webcam evidence. Check all 2400 cell values, word byte order if applicable,
   raw extraction offsets, finite terminal disposition and source/boot identity.
   Font readout, RGB reconstruction and new capture-kernel deployment are not
   required by the text-only outcome. Intermediate boot/display success alone
   is not complete platform acceptance.

Revalidate interfaces actually changed; no optional A/B performance experiment
or unrelated cold regression is a prerequisite. Every compiled target, seed,
cap and fresh output path needs its scheduled immutable execution closure.

## Halt/resume redirect regression

`n2l_halt_regression` (same registry and builder, seed 85, 2,000,000
SoC clocks, 300 s wall bound, one simulator) runs the retained
`halt_checks.py` oracle on `n2l_halt_fixture`, a DV-only public-port
adapter of the unchanged `n2l_soc` over `n2l_sdram_model` with the
caches, memory controller and SDRAM controller in the exercised closure.
The shared fixture also carries narrowly scoped read-only warm-reset
acceptance/live-phase and first-retirement observations. Their hierarchy
bindings and edge semantics belong to the [reset DV plan](../reset/DV.md);
the halt oracle does not consume those observations. No product state is
forced and Python continues to use fixture public ports only. The ROM wrapper
connects passive typed sinks for these additional outputs; this does not
extend the ROM oracle's acceptance scope.
Its contract is: the independent reviewer's reproducer with its exact post-edge
request timing, the thirteen redirect kinds with zero/one/two instructions
after the triggering store and three request delays (117 variants), the
whole defined retirement-effect sequence compared with an uninterrupted
baseline, no retirement and a frozen retire count during the seven
acknowledged-halt cycles, the pre-commit-edge sampling and retire-count check
of every event, and the sole `0x600d0060` signature. It adds three cache
programs to the matrix (27 variants, 144 in total) and one explicit
placement run per program, separate from the matrix: the request is issued
at the falling edge after the instruction before the `place` label retires,
so the labelled access is in the pipeline when the request arrives, and the
SDRAM model's public command record (count, type and line offset of every
READ/WRITE burst, sampled once per clock after the device edge) must show
the exact expected burst inside its window, else the run fails as
"placement not reached". `miss-load` and `miss-use` load a dedicated data
line of known words that sits 256 zero bytes away from any code on both
sides, so no instruction fetch or prefetch reaches it; a READ of exactly that
line is required while the request waits for acknowledgement (the record
cannot tell instruction from data reads, the address separation does).
`drain` (five stores into one set with explicit bases) requires, between the
request and the release, the fill READ of the fifth store's line and a WRITE
of one of the four dirty candidate lines of that set (the victim depends on
the replacement state and is recorded); it holds beyond the seven cycles,
bounded, until both are seen. A recorded WRITE is the model accepting the
burst's column command: it proves the eviction's service was initiated
inside the window, not that all four beats completed or that the memory
was drained; the gate proves overlap and architectural effects, not
whole-memory drain completion. Windows are disjoint on the oracle's samples:
the command sampled in the request cycle was registered before the request
and lies outside; `pending` ends at the acknowledgement sample; `held` runs
to the release. The classifier is pure Python (`halt_placement.py`) with
adversarial unit tests for wrong line, wrong type, before-request,
request-edge, after-release and missed-sample cases. The placement runs also
compare their effect sequence with the uninterrupted baseline. Matrix traffic
alone is not treated as overlap evidence.

Every case reloads its program under SoC reset, so every case restarts the
SDRAM power-up. The retained cycle bounds (500, 100, 200) are extended by one
fixed start-up allowance (the package's power-up length plus 1500 cycles for
the initialization refreshes, the mode word and the first misses), and the
reproducer's 20-cycle acknowledgement bound by a 200-cycle memory-service
allowance that fails explicitly when exceeded; the request-delay and hold
semantics are cycle-relative and unchanged.
Composition: the canonical SDRAM backend (host writes do not preload SDRAM,
so the image is written
into the model through its backdoor by the fixture's image-load port; the
host port stays exposed for reads and status; the image grammar is the
driver's word hex, every token validated and the word index range-checked
before it becomes a byte offset), `BOOT_ROM_ENABLE = 0` (the
programs link at the RAM base the 4 KiB overlay would intercept; the overlay
is the boot ROM contract's and the loader smoke's obligation),
`VGA_ENABLE = 0` (scan-out not generated; the VGA window's registers and RAMs
remain instantiated), the package's 25 MHz SDRAM profile and CL2 with the package capture CL-1.
The fixture declares its own time unit and precision (1 ns / 1 ps) for its
clock and sampling delays; its closure's diagnostic inventory is separate
from the loader smoke's and is not inherited. The
model's protocol state is reset through its DV-only `reinitialize()` under
SoC reset before each load (the part has no reset pin; without it the
restarted power-up meets an initialized device owing a refresh); no timing
check is relaxed and storage persists across loads as the flat RAM's did.
Required inputs: the `riscv64-unknown-elf` toolchain; `compile_program`
checks only the gcc version (13.2.0) and resolves objcopy and nm from PATH,
so the scheduled supervisor records and validates the three resolved tool
identities (the existing toolchain, no install or rebuild). The test is not
toolchain-free.

The target's source list begins with the target-local control file
`n2l_halt_lint.v`:
224 reviewed rule/file/full-message exceptions covering exactly the 251
diagnostics of this closure's strict lint at the frozen head, valid only
against hash-identical sources; the Linux extensions target below compiles
the identical source list and shares the file, as do platform registers and
the preloaded shell. The ROM-shell target has a separately scoped disposition
below; loader smoke, board and other targets inherit none of these rules.

Limits: this is the halt-drain redirect port's gate (the selected fetch
applies an advancing redirect while new fetches are stopped, the selected
control suppresses branch redirects during a hold, and
`n2l_ctrl_redirect_consumes_slot` holds), not whole-core coverage; the
board SDRAM profile, the boot ROM overlay, the packet host, the flat RAM and
the remaining platform tests are outside it. The SoC's open Verilator
diagnostic disposition applies to this closure exactly as to the loader
smoke: the compile retains assertions and `--Wall`; for this target the
disposition is the reviewed control file above, and a PASS
is claimed only for a head whose covered sources are hash-identical to it.

## Linux extensions on the canonical SoC

`n2l_linux_extensions` (same registry and builder, seed 85, 300 s wall
bound, one simulator) runs the retained atomics, privilege and Sv32 oracle
unchanged on `n2l_halt_fixture`: the shared coroutine
`linux_extensions_vectors` in
[`test_linux_extensions.py`](../../../../src/nand2linux/dv/platform/test_linux_extensions.py)
executes exactly 25 compiled programs (one LR/SC plus every word AMO bundle
with the signed/unsigned boundary, three misaligned or illegal atomic traps,
one M/S/U delegation program, one legal WFI, five U-mode privilege negatives,
six S-mode TSR/TW/TVM and CSR-privilege negatives, one Sv32 megapage
translation with a load page fault, and seven PTE/permission faults) with
byte-identical assembly, the sole `0x600d0060` signature store and the exact
trap-cause sequence per program. Each program has a 20000-cycle bound; the
wrapper passes a start-up allowance that extends every program's bound, because each
program reloads under reset and restarts the SDRAM power-up. The allowance is
the package's power-up length plus 1500 cycles, read from the owning package
and failing closed when absent. The whole-test cycle budget is derived, not
tuned: 25 programs times the per-program bound plus the allowance plus 8 load
edges, which the registry's `max_cycles` must equal and the test asserts
before running; a mismatch is a configuration error, never a reason to widen
a bound after a failure. The test asserts that exactly 25 programs executed,
so a skipped loop cannot pass. `test_linux_extensions_vectors.py` pins the 25
program bodies and trap tuples offline and `test_rtl_paths.py` pins the budget
derivation and the shared closure.

Composition and limits are those of the halt fixture (canonical SDRAM image load
through the model backdoor, ROM overlay off, scan-out off, 25 MHz SDRAM
profile, CL2 model with capture CL-1, pinned toolchain), plus: the programs address only
canonical RAM at 0x8000_0000 and its page tables at 0x8000_4c00, so no
relocation is involved; MMU walks and atomics run through the data cache and
memory controller, which is the point of the port; the host helper is not
used. This target is the canonical evidence for the LR/SC, AMO, privilege and
Sv32 acceptance rows. Its closure is the halt target's, so one
strict no-control inventory and one regenerated control cover both.

## G2 directed cache event source gate

### Composed atomic/cache request ownership

`n2l_g2_composed` adds one literal RV32IMA image on the unchanged halt/SDRAM
composition. Its thin `n2l_g2_composed_fixture` wrapper connects all child ports
explicitly and exposes passive source-hierarchy taps at the actual CPU/cache
boundary. It adds no product state, forcing, alternate memory backend or
compiler step.25MHz,seed85,26500cycles/120s are the existing per-image allowance;
the observer runs at most26490edges plus bounded image/reset initialization.

The observer samples stable public taps and the pending retirement before each
host rising edge, then checks the committed retirement counter after that edge.
Cache acceptance is the real data-cache core issue AND cache-ready handshake,
not a retirement count or SDRAM write count. Ordinary requests carry their
Q103H instruction PC; atomic requests carry the held Q102H PC. Cache-readiness,
memory-hold and atomic-start are captured separately. The first cold AMO must
show at least one lookup-not-ready cycle without atomic issue, then one start
after readiness and exactly one read/write pair. The old seven and new sixteen
must appear in architectural result and later load respectively.

Two byte-identical stores to the same initialized address have distinct PCs,
with a retired marker and taken redirect between them. Each must accept and
retire once; their final readback alone cannot prove multiplicity. The branch
must actually redirect while data-cache busy is asserted; absent overlap is a
failed witness, not permission to call an idle redirect equivalent. The skipped
poison store must never accept or retire. Full instruction words/PCs, exact
ten accepted cache transactions, data masks/payloads, load results and one pass
signature are checked. A subsequent LR followed by an ordinary store to a
different line must produce the actual reservation-clear event and nonzero SC
failure with no write, following the canonical MAS policy rather than a new
coherence requirement.

Host adversaries reject missing/duplicate/misowned requests and retirements,
changed data/masks, early atomic start, missing cold wait or busy overlap, false
SC success, poison retirement and stale opcode/data. Strict frontend inventory
and independent exact-subject disposition are required before behavior; this
new target starts with no inherited warning control. The existing halt
fixture, product RTL, older targets and their evidence are unchanged. This
does not prove arbitrary backend stalls, two-image reset reservation behavior,
external-agent coherence or all G2 obligations.

### Two-image architectural cold-reset reservation

`n2l_reset_reservation` uses the unchanged `n2l_halt_fixture` and existing
image loader with two literal RV32IMA images, no compiler or product changes.
Each image is bounded by the existing26500-cycle allowance; total53000cycles,
120seconds,25MHz,seed85. Both images initialize the same aligned RAM word to7;
no RAM persistence or reset rollback is assumed.

The first image retires only LUI, ADDI and LR, returning7 and leaving a live
reservation. There is no pass-signature store, CSR/trap, or later ordinary
store that could clear the reservation before reset. The passive existing
`warm_live[0]` fixture output must show the reservation at that boundary.
The normal image loader asserts architectural cold reset for two actual clock
edges, not debug-PC restart. At each post-edge sample, cold and functional
reset must both be high, reservation low, and committed retirement count/tail
zero. Released state must remain clear before the new execution begins.

The second prefix contains only LUI/ADDI before its first SC: no new LR,
store or CSR instruction can substitute for reset invalidation. That SC must
return nonzero and have no memory effect. Fresh LR must then read7, fresh SC
must succeed once with27, and a subsequent software load must return27. The
complete per-epoch PC/instruction sequence, register destinations/results,
memory-effect addresses/masks and exactly one successful SC store are checked.
Register destinations are derived from the exact instruction encoding, never
inferred from matching data alone.

Retirement is sampled before a rising edge and qualified by the committed
counter after it; host fake-clock tests reject observing a replacement
post-edge offer or a missing commit. Other adversaries reject absent prior
reservation, absent/reset-only-PC boundaries, stale count/tail/reservation,
SC success across reset, changed destinations/payloads and extra/missing
retirements. The target initially has no inherited controls: unchanged source
closure must receive independent diagnostic admission before behavior.

This is architectural cold-reset reservation qualification, not software
warm REQUEST, boot-ROM restart, preservation of dirty RAM, a physical reset,
arbitrary external-agent coherence or full atomic/reset acceptance. Those
remain distinct obligations; the owning reset HAS keeps its full end state.

The source-only first slice is
[`test_g2_cache_events.py`](../../../../src/nand2linux/dv/platform/test_g2_cache_events.py).
Its target `n2l_g2_cache_events` selects `canonical_cache_events`,
seed85,25MHz,50000total clocks/120seconds for two reset images. Each image
has at most25000 clocks including reset/image loading and SDRAM startup.
It uses the halt fixture's canonical cached SoC/SDRAM closure without the
old hash-scoped lint control for strict inventory, then adds only the exact
control disposition below for behavior. Registration and source/compiler
readiness are not an executed behavioral acceptance result.

The fixture exposes read-only copies of actual SoC SDRAM pins. The independent
[`event oracle`](../../../../src/nand2linux/dv/platform/g2_events.py) reconstructs
bank/row/column and checks every column-event index; dirty completion requires
all four32-bit beats, all four byte masks and subsequent PRECHARGE, not just a
WRITE command. The two
[`programs`](../../../../src/nand2linux/dv/platform/g2_programs.py) require:

- Cold and warm address-qualified loads; all four byte-store lanes, both
  halfword positions, signed/unsigned loads and exact retired store effects.
  Every named load requires an actual register write, valid read effect,
  exact effective address and unshifted access-size mask, not just a matching
  payload. Retire mask is1/3/15 for byte/half/word and store data is raw rs2;
  the LS adapter shifts mask/data onto word lanes separately. Actual lane
  merging is checked through load results and all four SDRAM DQ/DQM beats.
- Four dirty same-set lines and a fifth allocation, an observed candidate
  victim's exact BL4 data, and external refill before its correct re-read.
  The posted write buffer may drain after the allocation load retires: each
  candidate witness is bounded after the fourth store and before its own
  named reload retirement. All four data/DQM beats must complete, followed
  by PRECHARGE and a same-line external READ before that checked reload.
  At least one such witness is mandatory; all observed qualifying bursts are
  checked and retained. This does not impose drain-before-allocation ordering.
- Exactly two actual UART byte strobes in architectural order and scratch
  store effective address/size/raw data followed by checked readback. This is not a
  whole-memory drain-before-MMIO requirement.
- Cold atomic-target refill before AMO retirement, AMO old/new effects and
  LR/SC readback; independent cold root-PTE, leaf-PTE and translated-data
  READs in order, using MPRV/S data translation with physical M-mode code.

No software setup store warms atomic/PTE lines. Retire records are sampled
before their commit edge and checked against the public retirement count.
Programs, ELF, binary, compiler diagnostics and public witnesses remain in
separate per-image output directories. G2 opts into fatal compiler diagnostics
through the existing compile helper; retained program bodies/oracles and
compiler flags remain unchanged. Compiler execution needs its separately
scheduled pinned gcc13.2.0/objcopy/nm closure; source tests do not compile.

Canonical integration uses the composition's 199-identity/398-directive control body.
Independent review of strict G2 and ROM inventories confirms
each complete 226-subject multiset equals the composition inventory including category, normalized
source path, line, column, full message and multiplicity. No added subject or
control rule is authorized. The source/header digests are
G2 `372537385f73de4e012ddabab5aba1f33199de8b478fc39a67e750e3c486fb46`
and ROM `7a4c83e8de7e3570303975792023c7e2a8a568eca1c1f39e73a35c0c949bf6db`.
The scope-comment-only control hash is
`d8645e1ec8988a743e723db89719ed34f61f0d6b2f88c61b2a15be8d8e1b9ef4`;
its398-directive body remains `5169a2a8ba5541d28247aa39bc5c48aeb3fec81955696e2ef23b16632004dfdb`.
Strict rc1 is inventory evidence, not a warning-clean or behavioral PASS.
Isolated two-image behavior on other sources does not qualify these
bytes; a subsequently authorized behavior build must emit zero diagnostics.

Retained inventory result SHA256 bindings: G2
`dec78e624ecc2d39df70de88344c2b98db20cd271230f391fc6a63b0f1932a45`,
ROM after sink correction
`dbe85ca1443cb5233daad8a3977ea5e5a0b2dee9df4e6666f7605eca1b4e2a62`.
The rejected initial ROM234-subject result remains preserved as
`d6732b6e7ec277f7ccc00367dcb4d92c0c107c57b45498796a209a3afd592f78`:
its eight PINCONNECTEMPTY diagnostics were corrected in source, not waived.

The ROM wrapper binds all eight passive observations to correctly typed
`unused_*` sink signals, not empty port connections or lint exceptions.
Its independent fresh inventory supports the ROM digest above; the disabled
G2 run alone would not authorize rebinding the ROM guard.

This gate does not prove a hidden cache-ready cycle, TLB hit from absent SDRAM
traffic, arbitrary atomic waits, MMU flush/redirect cancellation, physical board read timing,
or completeG2. Canonical atomic admission warms the line before its fixed
sequence; canonical MMU cancels/retries on `pte_retry`, not `backend_wait`.
Precise miss/cancellation composition is a separate obligation. Simulation remains
the CL2/capture CL-1/160/195 profile, not the board's62/97 refresh.

## Platform register paths on the canonical SoC

### Canonical MMU cancellation epoch subgate

`n2l_mmu_epoch` composes only the unchanged canonical package, MMU and its
two TLBs behind a public-port fixture:25MHz,seed102,800cycles,60s. No removed
`backend_wait` interface is reinstated. Retry cancels a walk; it does not
delay an accepted backend transaction. The caller withholds fresh walk grants
until it is ready to retry. A data walk is started the way a replayed
load/store miss starts it (`replay_walk_req` with its virtual address), and
the answer is read from the Q103 D-TLB port the re-execution uses.

At each of the root-response and leaf-response boundaries, data walks test
retry/flush/cold reset; fetch walks also test redirect. `flush_fill` also
invalidates one cycle later, in the stale PTE's decode cycle. That is the
cycle its fill, its level-0 read or its recorded fault would land
([TLB invalidation](MAS.md#tlb-invalidation)), so none of them may appear. Pointer/old-valid
root responses and old-valid/invalid leaf responses are driven on the cancel
edge and again afterward. A returned PTE is registered in its response
cycle and decoded in the next one, so the level-0 read is offered, and a
fresh leaf answers, one cycle after the response. The oracle requires no canceled translation,
fault or TLB-ready indication, then reissues the same VA and root with a
different leaf PA. Both fresh PTE addresses must be observed, and only the
fresh translation may answer. Held successful answers survive two cycles
of changing response data without a new PTE request. Each scenario starts
from a fresh reset; the 36 cases take 746 cycles, leaving 54 cycles of
guard margin.

Inputs settle while clock low; request offers are sampled before the rising
acceptance edge and outputs after its NBA updates. Flush/retry withdraw the
request. A fetch redirect may still issue a harmless same-cycle PTE read;
that read is witnessed rather than forbidden, but must never fill or report a
canceled result/fault. At a response boundary no read is offered (the
next level is issued from the registered PTE a cycle later), so the matrix
witnesses none. Cold reset uses synchronous reset priority, not a
combinational request-suppression claim. The test uses no hierarchy taps or
generated simulator internals.

Fill-history assertions observe committed non-reset fills: a combinational
fill offer sampled with synchronous reset does not populate the TLB because
reset wins the storage flops. `disable iff(rst)` at the checking edge does not
erase `$past` sampled during reset. Therefore subsequent-fill obligations use
`$past(!rst && fill_lands)` and the parent's corresponding
`dtlb_fill_Q102H`/`itlb_fill_Q100H` predicates; ordinary non-reset fill
consequents are unchanged.
The reset-cancellation stimulus and all 36 expected epoch outcomes stay intact.

The target alone admits `dv/memory/n2l_mmu_epoch_lint.v`:592 exact directives,
relative and slash-bounded absolute path forms for296 independently reviewed
subjects at c60f5f08102735d285f343ba9edbf840eaac31dc. The uncontrolled frontend
remains rc1/inventory-only, not lint PASS (raw SHA256
77d2c027f23d4ef924cff1c20e38936cae01e91504c17ede4aab7125b97703ef;
subjects d663cc6ec88c2e6ab166138821c40ef0a45c19e0bd9d92ff2fa98487297c2838).
291 package UNUSEDPARAM declarations are outside this focused translation
closure; package `access[67:36,31:0]` omits redundant high-address/write-data
bits. MMU `csr_mmu_Q102H[28]` enable belongs to caller admission; fetch enable
remains consumed. `itlb_Q100H[8]` and `dtlb_Q102H[8]` megapage flags are already
applied by the TLB's resolved PPN composition. TLB `selected[48:29]` VPN has
already participated in lookup matching before selection. No fixture diagnostic
is waived. Product, assertions, Wall and the public oracle remain unchanged.
Host guard `tools/tests/test_mmu_epoch_lint.py` binds ordered four HDL files and
both headers, exact control bytes, target-only membership and path/message/rule
adversaries. Any source/control drift requires new review before use. Behavior
still requires independent runner review and a launch grant.
It is not a cache/CPU
stale-instruction or duplicate-store proof, arbitrary backend-latency claim,
maintenance reservation contract, or complete G2.

### Selective TLB invalidation

`n2l_tlb_inval` (25 MHz, seed 323, 3200 cycles, 60 s) drives one `n2l_tlb`
through `dv/ls/n2l_tlb_inval_fixture.sv`. The fixture flattens the
request, fill and lookup records to scalar ports and reads no internal
state. It lists its own control `dv/ls/n2l_tlb_inval_lint.v` first: the
package's unused constants, its `access` helper fields, and the TLB's
`selected[48:29]` VPN, the same three subjects the unit and epoch controls
exempt. No other diagnostic is exempt. It checks the
[TLB invalidation](MAS.md#tlb-invalidation) contract:

- **Directed.** Each case states its expected hits explicitly:
  - `sfence.vma x0, x0` drops global entries too;
  - `sfence.vma rs1, x0` drops the 4 KiB page or the covering megapage,
    G or not, keeps the neighbours, and drops nothing for an unmapped
    page;
  - `sfence.vma x0, rs2` and the `satp` write keep exactly the G entries,
    including a global megapage;
  - `sfence.vma rs1, rs2` keeps a covering G entry and drops a covering
    non-G one;
  - the request cycle answers a miss even for an entry it keeps (the T+1
    cycle of the registered request), and the next cycle hits again;
  - a request in a fill's cycle wins, so the fill is lost;
  - capacity: `TLB_ENTRIES` (16) distinct pages all hit, each further fill
    evicts the round-robin victim in entry order, and an invalidated slot is
    refilled before the round-robin victim.
- **Scoreboard.** A seeded random stream over a small page space mixes
  overlapping fills, megapages, G entries, every request form and
  same-cycle request/fill pairs. It is checked every cycle against
  `dv/ls/tlb_model.py` (hit, PPN, megapage, flags), sized from
`n2l_pkg::TLB_ENTRIES`. Replacement is
  modeled exactly, so an over-invalidation is a scoreboard miss, not only
  a performance loss.
- **Mutations.** The test proves the stream separates the model from its
  two rejected variants (no address match, no G filter).
  `python3 -m src.nand2linux.dv.ls.tlb_mutants` rebuilds the target
  against one-site mutants of `n2l_tlb.sv`, each of which must fail:
  - the address match removed;
  - the address match never true;
  - the G filter removed;
  - the request-cycle lookup mask removed.

  The unmutated source must pass. Run each build behind the host budget
  gate.

The walk race is covered by `n2l_mmu_epoch`'s `flush`/`flush_fill` cases.
The core-level invariants are `n2l_mmu` assertions: no walk start and no
fill while a request is pending, no D-TLB lookup then, no back-to-back
requests, and both TLBs masked. `n2l_ctrl_sfence_refetches` checks that a
fence or a `satp` write raises the request and a `satp` read does not.
Linux level0/level1 and `n2l_linux_shell` carry the architectural check
against Spike.

### Canonical VGA bus boundary

`n2l_vga_bus_contract` uses the actual `n2l_bus` and
`n2l_vga(SCANOUT_ENABLE=0)` with the common portable bus/replica RAMs. The
thin `dv/display/n2l_vga_bus_fixture.sv` exposes public request/response ports
and scalar projections of the VGA request; it neither reads private state nor
substitutes a fake VGA reply. Other mapped windows use distinct decode-only
response sentinels. No CPU, DISPLAY mode or new product interface is
introduced. Bus and inactive pixel composition run at25MHz, seed85, bounded
by2000cycles/60s; the directed schedule requires219cycles,101core reads,
90core writes,7nonreset held edges,4reset edges and4host operations.

The oracle initializes each tested text/font word and independently merges
bytes. It covers first/last RAM words, every nonzero lane mask, each byte
position, aligned halfwords, signed/unsigned extension, control/color masks,
read-only/reserved words and text/font/control isolation. Q102H decode rejects
outside-window addresses without issuing an illegal core request; host probes
of the two adjacent unmapped words return ERROR. Host raw-word read and
positioned byte write occur only with core idle, preserving the existing
single-port collision prohibition at the peripheral. Concurrent requests are
covered separately by `n2l_vga_host_arbitration` on the same real bus/RAM
fixture (seed85, 2000-cycle/60s bound): a core write takes priority over a host
read of a different word, no false completion is allowed, and the retained
host request returns its own word on admission. Core reads, same-address
write/read, stalled requests, and a held core response are also checked. The
previous-word witness uses distinct `7END` and `R28|` words; neither can be
substituted for the other.

An accepted TEXT read holds while three initialized, distinct FONT words are
offered for writing with ready low; only the last may change on release. All
three are read back, so premature writes to the held-only words cannot be hidden
by the final accepted write. A captured signed
byte read then holds despite changing live width, signedness and destination
window. Reset withdraws the producer and clears the held response/context;
fresh TEXT/FONT reads prove already accepted RAM values were not rolled back,
and a new write/read establishes new response ownership. RAM contents are not
required to clear: common RAM reset only qualifies assertions. This does not
claim reset combinationally gates a live accepted RAM write.

Raw pre-edge public request fields and post-edge response fields are recorded
separately in a bounded219-edge JSON trace. Host adversaries reject wrong
window, word index, byte mask/data, signed result, missing/changed response and
RAM reset fabrication, and exercise the actual driver's held-request accounting.
The target-local `n2l_vga_bus_lint.v` admits only the 291 observed strict
subjects:271 unused package constants, one package access projection, one
bus host-access projection, nine structurally disabled VGA pixel signals and
nine fixture packed-vector scheduler aliases. All ten HDL sources and both
macro headers, exact rule bytes, source order, target membership and budget are
guarded by `test_vga_bus_lint.py`. The same real bus/RAM closure is also
explicitly admitted for `n2l_vga_host_arbitration` and
`n2l_hostbridge_contention`; no other target inherits these controls.

The package declarations have no consumers in this bus/storage closure;
`access[67:36,31:0]` and `host_access[67:36]` are unused shaping fields, not
discarded bus payload. The nine VGA messages match the existing scanout-disabled
disposition: pixel-only consumers are structurally absent while real MMIO/RAM
behavior remains. This is not enabled-raster diagnostic acceptance.

The nine exact fixture aliases are `vga_req`, `warm_req`, `plic_req`,
`clint_req`, `host_warm`, `host_plic`, `host_clint`, `host_ram`, and `host_vga`.
Each raw UNOPTFLAT trace is packed-vector to ASSIGNW to the same vector. At bit
level, bus request decode/command determines `wr_en`, which determines only
`lane_wr_en` with independently positioned byte enables. Address and write-data
fields derive from external request inputs; no lane or response feeds request
decode. The field graph is acyclic for both core and host. Scalar observation
does not remove this scheduling artifact. The control binds each complete
message and fixture path, never the UNOPTFLAT class or an arbitrary net.
Adverse guards reject reverse field dependency, scanout-enable change, any
source/header drift, widened/added/duplicated rules and target drift.

The original strict rc1 remains inventory-only (raw log SHA256
`cc88dbe3c9c34f9351971c4ad52339b48fd7ef0e6c92715d5ca4bb06c2b0f052`);
behavior execution and independent evidence reconciliation remain necessary. This
fills only the bus/RAM-response portion of the platform checks, not CPU software keyboard/text
delivery, pixel/frame-boundary G5, a physical display, or all checkpoint ports.
G5 evidence is retained rather than repeating a raster campaign.

### Canonical atomic public boundary

`n2l_atomic_boundary` instantiates only canonical package/atomic RTL and the
thin `dv/memory/n2l_atomic_boundary_fixture.sv`. At25MHz, seed85, it is bounded
by2000cycles/60s. No compiler, preload image, backend-wait adapter, hierarchy
tap or product change is required. The target admits only the exact atomic-only
diagnostic control below; behavior still requires independently reviewed runner
and firstmate grant.

The21 local completion cases check ADD, LR, successful SC and consumed-reservation
SC with0/1/7 extra DONE-hold edges; live operand/address changes cannot replace
captured ownership. Every pre-edge fixed-memory request is counted and checked
for command, physical address, word mask, signedness and write data. Every
completion checks old value or zero/nonzero SC result plus exact virtual-address
effect. Read request data, which is not consumed, is not a fabricated invariant.
An accepted read at E returns after E+1 and is consumed by MODIFY at E+2.
The response model delays the data through that alignment edge, and the test
requires no request or completion during the intervening wait; no arbitrary
memory latency is injected into the local interface.

Explicit reservation cases cover clear between LR/SC, younger LR creation
winning simultaneous older-clear, reset after LR, and fresh operations after
reset at before-READ, after-READ/before-WRITE and after-accepted-WRITE boundaries.
Reset uses two active synchronous edges; memory is not cleared and an accepted
write remains. A fresh different-address operation must complete with no old
request or completion. Reset-release single-pulse timing, CPU cache-miss wait,
maintenance/other-agent coherence, architectural retirement and whole-platform
reset are separate obligations, not inferred from this local port test.

Host adversaries exercise duplicated/missing/reordered effects, wrong address,
mask/data/command, stale result/effect/reset ownership, nonzero SC failure values
other than1, and the actual driver's pre-edge observation versus changed
post-edge requests. The registered ceiling is independently checked. This
target does not close all G2 obligations.

The uncontrolled three-source inventory at253e186 is preserved as rc1,297
warnings, not lint PASS: raw SHA256
971c7be4193a56f6b5da27a8be27335ad6eaeaf84293088f3b763b5b115c244f,
subjects72080d43f74d807f6009ad011f595d451749adf4e947d828299869f3b58f376b,
result1320134d73969fb4e2670ffdf39876266b67265ca2996567dc01b24735d47db1.
Only this target selects `dv/memory/n2l_atomic_boundary_lint.v`:614 exact
relative/slash-bounded absolute path/full-message directives for306 package
UNUSEDPARAM declarations and one package UNUSEDSIGNAL projection. No atomic or
fixture diagnostic is waived. The ten exact `N2L_MAILBOX_*` constants
(PLIC source, capability value, and eight register offsets) are unused because
this isolated atomic top contains no mailbox or interrupt controller. Their
existing MMU-target dispositions are applied by exact name and package path;
this does not suppress a warning category. The guard requires these ten rules
to match the MMU inventory and rejects missing, duplicated or widened rules.

Relative to the reviewed MMU inventory, six package constants now unused are
SV32_VPN1_MSB/LSB (page-walk split), SV32_PTE_V_BIT (PTE validity),
SV32_PPN_UNREACHABLE_LSB (physical PPN bounds/address construction), SV32_VPN0_W
(page matching/composition), and TLB_ENTRIES (capacity). Their MMU/TLB consumers
are absent from this atomic closure, not deleted from the product. Conversely
RV_SC_FAILURE_CODE is used here and is not suppressed; the four MMU/TLB signal
controls are not imported. All other subjects and multiplicities match the
reviewed package subset. The shared access[67:36,31:0] function projection uses
only byte enables and low address bits for read extraction; write data and
redundant address bits do not contribute. Host guards bind exact control bytes,
all three HDL files/two macro headers, target membership/top/seed/clock/limits,
and reject source drift or added/reordered/widened controls. A later diagnostic
must receive its own source attribution, not automatic category admission.

`n2l_platform_registers` (same registry, builder, closure, control
file, top, seed 85 and 300 s wall bound as the two targets above) runs the
non-halt half of `platform_smoke` on
`n2l_halt_fixture`: the shared coroutine `platform_register_checks` in
[`test_linux_platform.py`](../../../../src/nand2linux/dv/platform/test_linux_platform.py)
loads the four-word forwarding program, requires the first three retirements
to be exactly `x1 = 7`, `x2 = 16`, `x3 = 23` at `0x8000_0000/4/8` with no
trap, asserts halt acknowledgement within 800 ns from the resident loop, then
drives ten public host operations: the unmapped read at `0x4000_0000` returns
the error status, CLINT `msip` writes 1, reads back 1 and is cleared, two
`mtime` reads 400 ns apart differ by at least 10 (the canonical CLINT counts
SoC clocks also while the core is halted), a byte write of `0x5a` to the 16550
scratch register at `0x1000_0007` reads back in lane 3 of the aligned word,
and PLIC priority 3 for source 1 at `0x0c00_0004` reads back 3. Every value,
address, mask and threshold is fixed by the oracle. The
halt/resume portion is not repeated: it is
[`n2l_halt_regression`](#haltresume-redirect-regression).

The first fetch bound is 100 cycles plus the
start-up allowance (the package's power-up length plus 1500 cycles, read from
the owning package and failing closed when absent), because the program's
first fetch misses the instruction cache after the SDRAM power-up. The
whole-test cycle budget is derived, not tuned: allowance + 100 + 20 (800 ns)
+ 10 (400 ns) + 10 host operations x 3 cycles + 8 load and initialization
cycles (100 ns of `initialize` plus at most 3 clocks of `load_hex` edges), which
the registry's `max_cycles` must equal and the test asserts before running.
The executable `platform_register_checks` oracle owns the expected values,
addresses, masks and timing checks; `n2l_platform_registers` runs them against
public RTL ports. `test_rtl_paths.py` independently checks the budget derivation
and shared closure. An AST copy of the executable assertions is not additional
behavioral coverage. This
target is the canonical evidence for the forwarding, bus-error, CLINT, PLIC
and 16550 register-path rows; interrupt delivery, PLIC claim/complete, 16550
FIFO/LSR/IER and `mtimecmp` comparison are outside it.

## Canonical preloaded filesystem shell

`n2l_linux_shell` uses the existing `n2l_halt_fixture` and its identical
ordered RTL/control closure. The fixture runs at 25 MHz, enables caches and
the pin-level SDRAM model (CL2), disables the ROM overlay and VGA scan-out,
and preloads RAM while reset is asserted. This is a software compatibility
subgate, not ROM-to-Linux boot or physical timing evidence.

The shared `shell_checks` coroutine retains the original UART stimulus and
[`shell_oracle.py`](../../../../src/nand2linux/dv/platform/shell_oracle.py)
transcript checks: ordered boot markers and all seven filesystem commands,
13 total checkpoints, exact replies and final prompt. Public `rx_valid/rx_byte`
drive the SoC's console injection ports and UART16550; console TX events drive
the fixture's registered count/byte collector. No new fixture or serial PHY
is required.

The caller must set `N2L_SHELL_IMAGES` to an absolute directory containing
`manifest.json`, `memory.hex` and `nand2linux.dtb`. Before reset is released,
[`shell_image.py`](../../../../src/nand2linux/dv/platform/shell_image.py)
requires exact hashes from [the image contract](../../../../src/nand2linux/cfg/shell_image.json),
manifest clock/image agreement and decoded DTB compatibility. Missing, altered,
symlinked files and malformed or incompatible DTBs fail closed. The memory
hash binds the embedded DTB and all software bytes; the external DTB must
match the same pinned assembly.

The assembled image set contains the 16-byte reset stub at
0x80000000, OpenSBI at 0x80200000, kernel/initramfs at 0x80400000 and DTB at
0x83ff0000, all inside 64 MiB RAM. Its RV32IMA/Sv32, CLINT/PLIC/UART addresses,
UART interrupt source 1 and 25 MHz timer/UART reference match this fixture.
The fixture's UART divisor prescale is 16 and TX drains through public byte
events. The board's 12.5 MHz CLINT and 200 MHz UART-reference DTB is incompatible
with this fixture and must not be substituted. Package constants describing
the board clock do not change the fixture's actual clock-driven CLINT.
No kernel/rootfs rebuild is part of this subgate; the image set is produced once
by [`shell_assemble.py`](../../../../src/nand2linux/dv/platform/shell_assemble.py) and pinned.

The canonical preload subgate has a finite budget of 300,000,000 cycles and
2100 wall seconds, seed 85. It requires the complete transcript;
the canonical run may finish before its cap. No retry or automatic extension
is permitted, and a cap failure remains a failure.

Budget rationale: the pinned image, assembled by `shell_assemble.py` from the
offline Buildroot/OpenSBI rebuild, frees 5636 KiB of init memory after
poisoning it with 0xcc. Measured on the base RTL (`1a14309`) with this image,
the freeing marker arrives at 169,953,000 cycles, the first shell prompt at
236,909,000 and the prompt after the fourth command at 266,258,030; commands
take 2.1M–10.4M cycles each. The same image on the pending-store RTL reaches
the freeing marker at 164,047,000 cycles. Completing the remaining three short
commands is expected near 280M cycles, inside the 300,000,000-cycle functional
cap. The cap is a functional bound: exhausting it fails and is diagnosed, not
extended. The 2100-second registry wall bound is a recommendation sized for an
unloaded host (about 10M simulated cycles per minute); a loaded host may need
`--timeout-seconds`, as the [build SPEC](../../../tools/build/SPEC.md#wall-clock-bounds-are-recommendations)
describes.

The wrapper asserts registry/image clock and cycle-budget agreement. The
event-driven collector and 1000-cycle watchdog retain raw UART text, ordered
marker stamps, image manifest, final cycle/retire counts and assertion status
in `linux-shell.uart.log` and `linux-shell.json`.

Both this subgate and actual **N2L1 ROM/loader-to-Linux handoff** are required.
UART/ROM, reset, PS/2 and cache drain changes require scoped qualification of affected behavior; neither an
automatic repeat of the long boot nor automatic equivalence is implied.
`n2l_loader_smoke` remains required boot/protocol coverage, but its small
payload plus a separate ROM-disabled shell PASS cannot prove that integrated
handoff. The integrated handoff route keeps the real ROM enabled, retains the
checked firmware/kernel/DTB payload and uses the N2L1 entry protocol before
observing the actual Linux transcript. Its fixture clock/UART reference and
DTB must agree; the 25 MHz preload artifact is not a board-image substitute.
Concretely, preload the checked firmware/kernel/DTB into SDRAM, reset through
the real ROM, then send the existing N2L1 `G` command with entry 0x80200000
and DTB 0x83ff0000. Require its ACK and public retirement into OpenSBI before
the complete Linux shell transcript. The loader's existing jump supplies
`a0 = mhartid`, `a1 = dtb` and executes `fence; fence.i`. The ROM overlay
must stay enabled, hiding the reset stub; the model's preload does not prove
bulk UART transport. The halt fixture defaults to ROM off; the separate
`n2l_rom_shell_fixture` selects ROM on for `n2l_linux_rom_shell`. Source
readiness of a changed composition is not handoff execution evidence. Any
new full ROM-to-shell run needs independent review and a separate resource grant.

### Canonical ROM-to-Linux shell gate

`n2l_linux_rom_shell` reuses the halt fixture's 25 MHz clock, canonical cached
SoC, CL2 SDRAM model, public retirement record and byte-event console. It changes
only the ROM composition parameter; product RTL and software images stay
unchanged. The real N2L1 ROM overlay stays enabled throughout the test, including
Linux execution. The default ROM-disabled shell and retained 12.5 MHz
bit-serial `n2l_loader_smoke` remain independent required coverage.

The [ROM contract](../../../../src/nand2linux/cfg/rom_shell.json) binds the
existing producer's ELF, binary and line-packed hex. Validation checks packing,
ELF entry/executable bytes, and the six actual jump instructions. The recorded
producer manifest names the paths of its producer build; reuse is not a claim
of a current producer rebuild. The CRC workspace at `0x80100000..0x80100400`
and stack at `0x8010f000..0x80110000` do not overlap the checked OpenSBI, kernel
or DTB payloads. The pinned Linux DTB must reserve `0x80000000..0x80001000`
as `no-map`, with the expected address/size cells and empty `ranges` property.

Before simulator elaboration the supervising runner must stage the exact
`n2l_boot_rom.hex` into its private test directory under that basename. It must
hash-pin that file and `N2L_ROM_INPUTS` (the absolute existing artifact directory),
as well as the unchanged `N2L_SHELL_IMAGES` inputs. The test checks the staged
bytes against the bound producer input and rechecks all inputs before PASS.
There is no runtime firmware build, implicit image discovery or regeneration.
The new top does not blindly inherit the ROM-disabled halt closure's lint
approval: the separately scoped exact-message disposition below owns its
control. Source/Python readiness and strict inventory capture alone do not
grant a controlled long run; independent disposition review remains mandatory.

The loader initially programs its board-reference divisor 108. This target
does **not** model that baud: it uses `SIM_FAST_TX=1`, `DIVISOR_PRESCALE=16`
and byte-event RX. After the exact ROM banner, stimulus sends existing command
`B` with divisor 13, requires ACK and public `console_bit_clks=208`, then sends
`G` with little-endian entry `0x80200000` and DTB `0x83ff0000`. This reconciles
the UART divisor for the checked 25 MHz Linux DTB without modifying the ROM.
It proves no physical 115200-baud timing or bulk UART payload transport.

The bounded observer begins at reset release, requires the first retirement
to be the pinned ROM reset instruction, and records only that event plus the
six jump instructions and first OpenSBI retirement. After G is armed it requires
consecutive retirement counts for the exact `mv t0,a0; mv a1,a1; fence; fence.i;
csrr a0,mhartid; jr t0` sequence. Actual public register writes must establish
`t0=entry`, `a1=DTB`, `a0=0`; absent writes, traps, count gaps, wrong instructions
or target fail. Invalid retirement cycles are not interpreted as instructions.
The per-cycle observer stops at OpenSBI, retains at most seven jump records,
and has a 6M-cycle subphase bound inside the whole-run limit.
Sampling binds an actual committed record: the fixed25MHz fixture releases
reset at a falling edge; the observer captures public valid/record1ns before
the next rising edge, then reads the counter and retire-tail after that edge.
It requires the observed count to advance by exactly the captured valid bit
and the tail's newest PC/instruction to equal the captured record. The
post-edge combinational WB record belongs to the next Q105 instruction and
must not be paired with the previous instruction's count. Reset, missed
counts, unexpected cycle advance or tail mismatch fail; the first committed
ROM instruction must still have actual count1, never an inferred correction.

The shared shell driver initializes/loads once and starts raw UART collection
before the image load releases reset and before the preparation callback.
The callback requires the exact banner,
B ACK and G ACK prefix and the public handoff witness. It returns only the
checked prefix length: raw `linux-shell.uart.log` preserves every protocol byte;
the unchanged Linux oracle receives every subsequent byte, including any
OpenSBI output collected before the callback returns. No reset or second
preload occurs after G. The full original 13-checkpoint transcript remains
mandatory. `linux-shell.rom.json` preserves handoff and failure evidence;
`linux-shell.json` is written only after transcript and final input checks.

The target has seed 85 and provisional planning bounds of 300M total cycles
and 2100 seconds aggregate, including ROM preparation. These reuse the measured
preload planning budget above, not a demonstrated ROM-shell completion bound;
read back the preload result and margin before granting the integrated run.
A short handoff-only experiment cannot substitute for this full gate. Python tests exercise actual asynchronous preparation/observation with fake
public ports, exact prefix slicing, artifact rejection, and unchanged oracle
fault rejection; they do not constitute HDL execution.

### ROM-enabled exact-message lint disposition

The ROM-enabled top is scoped to199 exact rule/file/full-message exceptions
(398 relative/absolute-path directives) in `n2l_halt_lint.v`. This is the
accepted wider control narrowed by 50 directives, not expanded scope.
`test_rtl_paths.py` lists the five existing consumers plus qualified G2, original four
identical closures, and ROM top/source order/25MHz/seed85/public-depth1. The
ROM source/header digest is
`7a4c83e8de7e3570303975792023c7e2a8a568eca1c1f39e73a35c0c949bf6db`;
control body SHA256 is
`5169a2a8ba5541d28247aa39bc5c48aeb3fec81955696e2ef23b16632004dfdb`.
Covered-source/top/visibility changes require fresh strict inventory and
independent review, never merely a digest update to pass a test.

### Composition strict inventory and exact delta

The uncontrolled ROM frontend uses Verilator 5.052,
`--lint-only --timing --assert --Wall --no-public-flat-rw --public-depth 1`.
Its 226 warnings/199 unique identities are the exact multiset subset of the
wider ROM 251/224 inventory. Path normalization removes only the
verified worktree-root prefix; identity retains rule, repository file and full
message, and comparison retains every multiplicity. There are zero added
identities and no surviving count changes. Each of the 25 absent subjects occurred once:

| Absent subjects | Exact source reason |
| --- | --- |
| 8 packet-package UNUSEDPARAM | `UART_CTRL_CRC16_INIT`, `UART_CTRL_CRC16_XOR_OUT`, `UART_CTRL_CRC_BYTES`, `UART_CTRL_MAX_BURST_WORDS`, `UART_CTRL_PACKET_BYTES`, `UART_CTRL_REQ_SOF`, `UART_CTRL_RESP_SOF`, `UART_CTRL_VERSION`: the package is not in the closure. |
| 1 packet-package TIMESCALEMOD | The same package is not in the closure. |
| 2 SoC UNUSEDPARAM | `RAM_UNWRITTEN_WORD` and `UART_CLKS_PER_BIT` are not SoC parameters. |
| 5 SoC UNUSEDSIGNAL projections | `flat_data_line_req[27:0]`, `flat_fetch_line_req[27:0]`, `flat_fill_line_req[27:0]`, `flat_wr_line_req[155:0]`, `flat_wr_req_Q103H[69,67:0]`: the inactive records do not exist. |
| 9 SoC UNUSEDSIGNAL | `uart_application_input_req`, `uart_application_input_resp`, `uart_crc_error_count`, `uart_frame_error_count`, `uart_host_req`, `uart_host_req_valid`, `uart_host_resp`, `uart_mmio_req`, `uart_mmio_resp`: no packet-only declarations/assignments exist. |

Every directive is byte-identical to its form in the wider control; only the
25 pairs above are absent. Strict rc1 with its sole terminal
`Exiting due to 226 warning(s)` remains an inventory result, not warning-clean
lint or behavioral PASS. The proposal requires independent review before any
controlled execution.

The rationale groups for the remaining subjects:

| Subjects | Applicability and limit |
| --- | --- |
| 101 UNUSEDPARAM | Unchanged common platform/cache/SDRAM package constants retain other real consumers. No packet-package or dead SoC parameter rule remains. |
| 53 UNUSEDSIGNAL | Unchanged record projections/status outputs and unused UART-loader RX port; unused status does not prove SDRAM drain/completion. Model halfword geometry, word-aligned preload and VGA-disabled nine outputs remain the same; this does not prove display behavior. |
| 27 BLKSEQ |24 SDRAM-model sequencing sites and three command-event observation assignments (`event_count`, `event_write`, `event_offset`) in that same model are unchanged. No product sequential assignment is covered. |
| 44 TIMESCALEMOD |Same remaining units inherit fixture timing; ROM wrapper/halt fixture explicitly declare1ns/1ps. No board timing claim. |
| 1 CMPCONST |Unchanged PLIC range term at N_SRC=7; neither source count nor comparison width changed. |

The shared original four targets have the identical underlying halt closure;
the ROM wrapper adds no new rule. This source relationship does not substitute
for their scoped behavior runs. Loader smoke, native QSF and unit targets
do not select this control. No global `-Wno-fatal`,
category/file-wide waiver or new target coverage is introduced. Active ROM
handoff, caches/SDRAM and external host/debug behavior remain independent gates.

Example (simulation still requires a scheduled resource grant):

```sh
N2L_SHELL_IMAGES=/absolute/path/to/checked/images N2L_SHELL_VMLINUX=/absolute/path/to/pinned/vmlinux python3 tools/build/build.py test n2l_linux_shell
```

### Sparse memory-fill diagnostic

The canonical shell wrapper additionally requires `N2L_SHELL_VMLINUX`, an
absolute path to the exact kernel ELF paired with the checked Image. The
[diagnostic contract](../../../../src/nand2linux/cfg/memset_probe.json) pins
the whole ELF and the 272 bytes of `__memset` at virtual PC 0xc02be020
(ELF file offset 0x2bf020). The input must match the kernel Image component
hash in the already checked assembly manifest. No compiler, disassembler,
kernel rebuild or device access runs as part of the diagnostic.

[`memset_probe.py`](../../../../src/nand2linux/dv/platform/memset_probe.py)
uses only the public retirement record/count and cycle ports. Every million
cycles it searches a fixed window of at most 256 additional cycles, including
when no instruction retires at its first edge. The first observed PC within the
pinned function starts capture without extending that window. The final search
starts at cycle 299,999,743 and ends no later than 299,999,999; a separate
terminal snapshot retains no continuity with it. There are at most 300 probes
and 77,100 potential cycle
observations, plus the terminal snapshot. There is no Python callback on
every retirement outside those windows. Fixed rings retain the last 16
windows (at most 257 events each) and 64 probes, with discard counters.

Every window starts with unknown incoming registers and caller. Within a
window, only actually observed public register writes establish values.
This sparse-window state remains separate from the fixture's continuous
shadow below; it never inherits values from that shadow.
Entry and return are labelled only for observed pinned instructions; a
return target requires its next consecutive retirement. Retirement-count
gaps, traps and departures without an observed return break attribution.
No call identity or register reconstruction crosses a gap. The data records
actual public store addresses, data and masks; these addresses are not
substituted for the architectural pointer. An observed `t0 += 128` records
the prior pointer only if known, the modular comparison and any wrap. Wrap
is not evidence of bounded forward progress. End bounds remain unknown
until the corresponding retired `a3` write is observed. Sampling may miss
an entire call, entry, end-bound setup or return; missing evidence is never
fabricated.

The DV-only [`n2l_memset_shadow`](../../../../src/nand2linux/dv/platform/n2l_memset_shadow.sv)
continuously observes every public committed RF write in the halt fixture,
retaining six 32-bit registers (ra, t0, a0-a3) and six known bits. Reset clears
known bits; invalid retirement, no RF write and x0 cannot establish a value.
Zero data is a known value. The public RF fields and architectural RF request
share the writeback enable/index/data; this is not a hierarchy tap or a Python
per-cycle trace. All snapshots use the fixture's posedge/count convention.
The last pinned entry instruction records PRE-commit ra/a0/a1/a2 and their
known bits. The last aligned, non-trapping in-range retirement records its
POST-commit register state, PC, cycle and retirement count. Terminal state is
reported separately. Range constants must match the checked ELF; entry also
requires its pinned instruction word. These fixed-size observations expose
actual bounds/call arguments when known; they do not assert that an old entry
snapshot belongs to the latest call or that a raw a3 is always an end bound.
The standalone `n2l_memset_shadow` target drives adversarial synthetic commits
within 128 cycles/30 seconds, including same-edge pre/post snapshots, zero
data, invalid retirement, no RF write, x0, range boundaries, traps and reset.

`linux-shell.memset.json` is emitted on both success and failure, with
image/ELF/code identity, raw windows, counters, terminal cycle/retirement
count, continuous-shadow snapshots and shell outcome. It is diagnostic evidence
only. The transcript oracle, product RTL and software image remain unchanged;
the canonical 300M-cycle/2100-second budget above applies. No diagnostic
observation turns a failed shell into a pass.
Pure Python synthetic tests cover exact observations, gaps, missing call
boundaries, pointer wrap/wrong increments, duplicate events, code mismatch,
fixed ring bounds, final sampling and invalid input bindings.

## Warm-reset supervisor block

The standalone `n2l_warm_reset_contract` unit target, the composed
`n2l_warm_reset_soc` target (halt-regression closure) and the model suite are
owned by the [reset DV plan](../reset/DV.md). Every canonical SoC closure lists
`src/nand2linux/rtl/other/n2l_warm_reset.sv` before `n2l_soc.sv`.

## Evidence boundary

Product changes keep their relevant verification obligations. The
array and loader smoke do not exhaust the cache/TLB/atomic/ordering cases in
item 3; Linux boot is composition evidence, not an exhaustive unit oracle.
Review must explicitly map source/reference, scoped simulation and
native/physical evidence to those obligations and record any accepted scope
disposition. Do not silently remove required tests or label unrun coverage PASS.
For unchanged consumed bytes, bind original execution SHAs to the final head;
a documentation-only head change does not imply that old tests were rerun.

### n2l_g2_composed exact diagnostic admission

This target alone lists `n2l_g2_composed_lint.v` first.
The uncontrolled frontend has 225 occurrences (198 unique category/file/full-message
identities): 96 UNUSEDPARAM, 52 UNUSEDSIGNAL, 48 TIMESCALEMOD, 27 BLKSEQ,
one CMPCONST and one SYNCASYNCNET. The 396 directives cover each exact identity
in relative and slash-bound absolute path forms, not a diagnostic class or
unrelated target. The source/header and exact registry guard is
`src/nand2linux/tools/tests/test_g2_composed_lint.py`.
Any source, hierarchy, clock, public visibility or target change needs renewed
attribution; the uncontrolled rc1 inventory remains a failure record, not lint
or behavioral acceptance.

The package constants and unused projections belong to the shared canonical
composition; the unused VGA scan signals are the intentional scan-disabled
fixture, not a disabled software RAM path. TIMESCALEMOD sites contain no
simulation delays or time queries: the fixture owns the 25 MHz event clock.
The SDRAM simulation model's 27 BLKSEQ sites use ordered blocking updates of
its edge-local behavioral storage and command bookkeeping; they are not
synthesizable product state. The PLIC CMPCONST is the existing bounded source-ID
comparison for seven sources. These are the unchanged halt-closure subjects,
not new width, latch, driver or data-path errors.

SYNCASYNCNET is bound only to
`n2l_g2_composed_fixture.u_platform.u_n2l_soc.rst_func_i`
in `rtl/other/n2l_soc.sv`. Functional reset is the existing positive-active
`rst || warm_rst`; the fixture drives cold reset on defined clock phases.
The separate board composition synchronizes reset release, but is not this
target's physical timing proof. The asynchronous consumer is PS2 reset;
the reported synchronous consumer is the SoC UART assertion's
`$past(!rst_func_i)` history at `n2l_soc.sv:867`. The halt fixture separately
captures reset in passive pre-NBA `warm_drain_sample`; neither assertion
history nor that diagnostic feeds functional reset or data-path control.
This disposition does not establish physical
recovery/removal timing, reset CDC correctness beyond the pinned composition,
or warm/board reset acceptance. No assertion is disabled.

The wrapper has typed passive sinks for all 53 unused child outputs; PINCONNECTEMPTY is not admitted. The wrapper-qualified reset name is the only subject difference from the existing 225-occurrence halt inventory.

### n2l_reset_reservation exact diagnostic admission

This target alone lists `n2l_reset_reservation_lint.v` first.
The uncontrolled frontend has 225 occurrences (198 unique category/file/full-message
identities): 96 UNUSEDPARAM, 52 UNUSEDSIGNAL, 48 TIMESCALEMOD, 27 BLKSEQ,
one CMPCONST and one SYNCASYNCNET. The 396 directives cover each exact identity
in relative and slash-bound absolute path forms, not a diagnostic class or
unrelated target. The source/header and exact registry guard is
`src/nand2linux/tools/tests/test_reset_reservation_lint.py`.
Any source, hierarchy, clock, public visibility or target change needs renewed
attribution; the uncontrolled rc1 inventory remains a failure record, not lint
or behavioral acceptance.

The package constants and unused projections belong to the shared canonical
composition; the unused VGA scan signals are the intentional scan-disabled
fixture, not a disabled software RAM path. TIMESCALEMOD sites contain no
simulation delays or time queries: the fixture owns the 25 MHz event clock.
The SDRAM simulation model's 27 BLKSEQ sites use ordered blocking updates of
its edge-local behavioral storage and command bookkeeping; they are not
synthesizable product state. The PLIC CMPCONST is the existing bounded source-ID
comparison for seven sources. These are the unchanged halt-closure subjects,
not new width, latch, driver or data-path errors.

SYNCASYNCNET is bound only to
`n2l_halt_fixture.u_n2l_soc.rst_func_i`
in `rtl/other/n2l_soc.sv`. Functional reset is the existing positive-active
`rst || warm_rst`; the fixture drives cold reset on defined clock phases.
The separate board composition synchronizes reset release, but is not this
target's physical timing proof. The asynchronous consumer is PS2 reset;
the reported synchronous consumer is the SoC UART assertion's
`$past(!rst_func_i)` history at `n2l_soc.sv:867`. The halt fixture separately
captures reset in passive pre-NBA `warm_drain_sample`; neither assertion
history nor that diagnostic feeds functional reset or data-path control.
This disposition does not establish physical
recovery/removal timing, reset CDC correctness beyond the pinned composition,
or warm/board reset acceptance. No assertion is disabled.

The entire normalized occurrence multiset matches the existing 225-occurrence halt inventory. This separate target-local control does not broaden the older halt control or its target membership.
## Canonical literal RV32I program

`n2l_canonical_baremetal` checks a twelve-word bare-metal program property.
It uses the existing canonical
halt fixture, ROM disabled, SDRAM code0x80000000/data0x80001000/signature0x80001004.
Only the original first ADDI data-base instruction becomes LUI x7,0x80001;
the other eleven words are identical. The oracle relocates the retained full
Observation tuple and preserves arithmetic, taken poison skip/not-taken branch,
RF destination/value, load/store address/data/mask, exactly three memory effects
and signature0x24. Eleven instructions retire; poison at code+28 must not.
No compiler or product change is involved. A side-effect-free JAL guard follows
the twelve words solely while acknowledged debug halt drains.

The observer samples the complete public retirement offer before its consuming
edge and checks both committed count and shifted PC/instruction tail afterward.
It rejects traps, CSR effects, wrong privilege and every defined RF/memory
payload. Subsequent PCs preserve each modeled next-PC transition. After the
terminal store, only the guard may retire before halt acknowledgement. A held
public READ obtains the signature through the data-cache adapter; DONE and data
are captured together before the consuming edge, not guessed after two cycles.
No host write, cache bypass or private implementation inspection supplies the
signature. This proves coherent CPU-visible storage, not backing SDRAM writeout.

The bounded allowance is6500 clocks for first retirement (5000 power-up plus1500
initialization/miss allowance),128 retained execution clocks plus four200-clock
cache-line allowances (three code lines and one data line),220 halt clocks,
200 held-read clocks and16 loading/edge overhead:7864 clocks total,25MHz,
seed85/120s. Each phase fails independently on exhaustion. Host adversaries
reject payload/destination/PC mutations, missing/duplicate effects, wrong
signature/status, stale count/tail and post-edge sampling.
It does not supply the separate machine-vector, compiled ABI or CPU PS/2/VGA
software-consumer evidence.

Diagnostic admission reuses `n2l_halt_lint.v`, without another control file:
the top, ordered50 HDL files, two headers and frontend options equal the
qualified halt/reset composition. Its227 warning occurrences/200 identities
match the existing400 path-form directives exactly. Only this additional
target membership is admitted. A focused
guard binds the shared inventory source hashes and control bytes plus this
oracle's complete metadata,7864-cycle/120-second/seed85 limits. Source/header,
ordering, control, top and frontend-option drift invalidate reuse. No changed
ROM wrapper, different composition or physical result inherits this admission.

## Canonical machine-vector arithmetic slice

`n2l_canonical_m_vectors` checks the arithmetic subset of the
`test_machine_checkpoint::machine_vectors` set: all49 pairs from its seven boundary
operands and32 deterministic random pairs at seed85; every pair executes all
eight RV32M functions and MUL with destination x0. The original ten-pair batch
construction, load-immediate words and terminating JAL are unchanged. Nine
batches execute729 M operations, including81 x0 suppression checks.

Code starts at0x80000000 on the canonical halt fixture with ROM disabled. This
slice has no data, stack, CSR or trap-handler addresses. The unchanged retained
`Machine` supplies the full expected Observation tuple; only PC/next-PC fields
are relocated. Ordered retired PCs/instructions, RF write-enable/destination/
data, absence of memory/CSR/trap effects and M privilege are mandatory. Public
pre-edge offers must match post-edge committed count and the full shifted tail.
Only the terminating side-effect-free JAL may retire during acknowledged halt
drain. No host RAM write, compiler, private CPU forcing or product change is
needed; reset image loading is the existing fixture contract.

The finite25MHz target uses seed85,149110 cycles and120 seconds. Each batch
allows6500 startup clocks, the retained1500+34*9*pair-count execution allowance,
another200 clocks per16-byte code line for cold misses,220 halt clocks and16
load/phase clocks. These are watchdog allowances, not assumed latency witnesses;
each phase fails on exhaustion. Strict source-closure admission and bounded
behavior evidence are bound to the sources they ran on; they are not a
later-head execution claim.

This target reuses the qualified halt control, like the literal program
target: identical top, ordered50 HDL files, two headers and frontend options
match the actual227-occurrence/200-identity halt/reset inventory. No duplicate
control or new exception is added. The shared guard binds both complete
target metadata sets independently (149110/120s/85 for this matrix), existing
inventory source hashes and control bytes. Altered sources, frontend options,
ordering, hierarchy or limits invalidate admission. The arithmetic matrix has
its own executed evidence; the literal-program run is not its substitute.

Separate targets cover the other machine-vector groups: six CSR forms including counter write-suppression and WARL,
precise alignment/access/illegal traps and MRET alignment, and both modified-code
FENCE.I encodings. Their canonical address and counter-epoch ports are separate
from this arithmetic slice; no coverage is inferred from module presence or
arithmetic success.

## Canonical CSR/counter/WARL vectors

`n2l_canonical_csr_vectors` checks the CSR-only portion of
`test_machine_checkpoint.machine_vectors`: eighteen form/operand programs (six
CSR forms, operands 0/3/31 and destination/source aliasing), the combined
counter/WARL program, one encoded-zero MISA-read program, six fixed-WARL MISA
write-form programs and four MPP programs. All thirty instruction sequences,
including their terminal JAL, are word-identical to the vector source. The
execution/expected-PC base is `0x80000000`. No data, stack or trap
address is used in this slice. Natural instruction-cache misses remain real.
Arithmetic,
precise traps, MRET alignment, self-modifying FENCE.I and compiled ABI remain
separate obligations, not claims inferred from CSR retirement.

The oracle reuses the `Machine` ISA/WARL model, including fixed
`misa=0x40141101`, encoded-zero write suppression (distinct from a nonzero
register holding zero), MPP=2 legalization, mstatus masks/SD, mtvec bit1 clear
and four-byte mepc alignment. Every public defined PC/instruction, RF result,
CSR valid/write/address/old value and written new value is checked, with
zero memory effect/trap and M privilege. Checks also cover rd=x0 suppression;
the subsequent CSR readback checks the landed value.

Counter time is never learned from a DUT CSR response. Each image has a
witnessed synchronous reset edge and zero cycle/count/tail, then the first
live edge is sampled without skipping the loader's reset-deasserting falling
edge. The public fixture cycle must progress by exactly one on every sampled
commit edge. A reference epoch starts mcycle/minstret at zero, advances mcycle
on every live clock, and advances minstret only on successful retirement.
Writing either half of a counter preserves the other half and suppresses that
counter's increment on the writer's commit; the other counter still advances.
The epoch retains full 64-bit snapshots, including carry and explicit writes.

These CSR-only programs bind the Q102 execute sample to Q105 commit by
accepted identity and pipeline advance. Before the accepting edge E, the
observer snapshots the independent counter epoch on the qualified Q102 CSR
request, with its PC and instruction. Passive fixture observations supply
request qualification and stage advance; no expected value comes from a DUT
CSR response. The retained thirty legal cases have no enabled interrupts;
the observer rejects a trap or IRQ rather than inferring a committed CSR
effect from a raw request. Noncounter CSR semantics remain checked in program
order by the independent ISA model.

The external association tracks the accepted identity and snapshot through
Q103, Q104 and Q105, advancing only on `ma_ctrl.ready_Q103H` (`!pipe_hold`).
Acceptance places the record in Q103 after E; the next two advancing edges
place it in Q104 and Q105, and the following advancing edge consumes its
retirement. With no holds this is E+3; elapsed wall-clock cycles are not a
substitute for the advance sequence. Each counter retirement must match the
queued Q105 PC/instruction. Counter acceptance also requires all older Q103,
Q104 and Q105 instructions to have drained. The reference epoch continues
on every live edge, including holds, while counter writes land only at commit
with the increment priority specified above. The retained `Machine` API's
snapshot+2 compensates only for that model's internal subtraction of two; it
does not describe hardware latency. Source references are the `n2l_ctrl`
counter hazard and hold contracts, `n2l_exe` Q103 CSR trace capture,
`n2l_ma` Q104 capture and `n2l_cpu` Q105 capture.

The sampler captures public Q105 before the rising edge, then checks committed
count and the complete shifted tail after it. Saved records include cycle,
count and tail pairs. Halt drains only the final side-effect-free JAL, with
the same oracle; acknowledged halt cannot retire. Reset observations and exact
per-case records/summaries are written to `canonical-csr-vectors.json` even on
failure. No store/signature or private CSR state substitutes for these effects.

Each case has 6500 startup clocks, retained 1500 execution clocks plus 200 per
four-word instruction-cache line, 220 halt clocks and 16 load/reset edges.
The exact thirty-case sum is **260480 clocks**, at 25MHz, seed85, 120 seconds.
Startup, execution and halt bounds fail independently; the aggregate cocotb
watchdog includes reset/load overhead. No budget is inferred from a successful
host model check.

The target adds only one explicit membership to the existing halt control.
Its top, ordered fifty HDL files, two headers and frontend equal the qualified
literal/halt closure; existing 227-occurrence/200-subject/400-directive
qualification is bound by the same source/control guard, with new exact target
metadata and mutation tests. No control body, product RTL, assertions or warning
flags change. This source preparation still requires independent admission
review and a separately scheduled behavior run. Host tests preserve all thirty
old sequences and reject wrong CSR/RF/memory/trap values, changed counter
timing, missing/duplicate epoch clocks, wrong carry/write priority, and
post-edge sampling or a skipped first live edge.

### Canonical precise-trap, MRET and modified-code vectors

`n2l_canonical_trap_vectors` runs 25 trap/MRET/FENCE.I images
without changing product RTL or the fixture. Code starts
at `0x80000000`, the trap handler at `0x80000200`, modified code at
`0x80000100`, and data at `0x80001000`. Access-fault probes use unmapped
`0x40000000`; alignment probes use valid RAM plus two bytes. Fault, resume and
guard addresses are derived after relocation, including expanded constant
loads, rather than fixed low-address instruction indices.

The matrix requires illegal/system/CSR traps, load/store alignment and access
faults, branch/JAL/JALR alignment, instruction access fault, both ECALL interrupt
enable states, MEPC/MRET alignment, and both FENCE.I encodings. Every
retirement is checked in order against the existing `Machine` decoder, including
defined RF, CSR, memory, trap and privilege effects. Handler reads must expose
the precise fault PC/cause/value and status; MRET must resume at the computed
address. Each modified-code case requires its store, fence retirement and newly
written instruction result. These cases do not claim eviction of a previously
warmed stale instruction-cache line: the programs do not warm it.

`Machine` gains only an opt-in contiguous address policy and bounded sparse
storage. Its default is the 0..1023 byte memory and base
decoder. Host checks execute all 64 machine-vector images against the
default model, comparing each observation and full architectural state.
The canonical policy has no MMIO behavior; its unmapped probe is checked against
the platform package apertures. Sparse storage permits at most 1024 populated
words and does not allocate on reads of untouched memory.

The runtime reuses the canonical pre-edge retirement sampler with committed
count/full-tail checks. It rejects missing, duplicated, reordered or poisoned
effects, checks the stop instruction, then permits only the side-effect-free
guard loop while halting. Seed 85, 25 MHz, a 120-second wall cap and a derived
362700-cycle aggregate bound cover all 25 separately reset images: each allows
16 load edges, 6500 startup cycles, `1500 + 200*ceil(words/4)` execution cycles
and 220 halt cycles. Source admission uses the identical canonical literal/M
ordered closure and exact target metadata, without new warning exceptions.
CSR/counter and compiled-ABI acceptance have their own executed evidence and
are not supplied by these cases. The separate CPU PS/2/VGA consumer is owned
by [input DV](../input/DV.md#cpu-software-consumer-n2l_software_console); it is
not Linux-driver, raster or physical evidence.

## Branch prediction

`n2l_branch_predict` (on demand, not in a level) checks the
[branch prediction](MAS.md#branch-prediction) contract on the cached SoC over
the halt closure. It runs eleven bare-metal M-mode programs
(`branch_predict_vectors.py`).

**Oracle.** Every retirement is checked in order against the `Machine`
reference: RF, CSR, memory, trap and privilege effects. The reference is
extended only with the M-mode satp CSR and with `sfence.vma`, which has no
architectural effect without translation.

**Cases.** Each program trains predictions, then breaks them:

| Case | What it exercises |
| --- | --- |
| `loop-back-edge` | Trained backward branch (timing witness below) |
| `direction` | Alternating branch: both direction-mispredict forms |
| `calls-ras-overflow` | Recursion 12 deep (more than the 8-entry RAS), twice |
| `jalr-target` | A `jalr` call alternating between two routines: target mispredicts |
| `btb-alias` | A transfer at the same BTB index with another tag, and a never-taken branch exactly 4 MiB away with the same index and partial tag |
| `smc-fence-i` | A trained taken branch rewritten into an `addi`, then into a branch to another target, each with `fence.i` and no BTB clear: the decode stale-entry refetch and a stale target |
| `satp-sfence-loop` | satp writes and `sfence.vma` inside a trained loop: no BTB clear |
| `stale-btb-different-target` | A trained `beq x0, x0, t1` rewritten (store + `fence.i`) into `beq x0, x0, t2`: its BTB entry is still valid, so the first new execution is predicted to the stale target and the Q102H target check recovers it |
| `stale-btb-non-transfer` | The same trained branch rewritten into an `addi`: the still-valid entry predicts a non-transfer, and decode refetches its successor |
| `stale-btb-illegal-branch-encoding` | The same trained branch rewritten into the reserved branch encoding `0x00002063` (funct3 = 2). Fetch classifies by opcode and keeps the prediction, decode marks the word illegal, and Q102H takes exactly one illegal-instruction trap per execution (mepc = the word, mtval = the encoding) and squashes the predicted path; 8 traps |
| `trap-and-faulting-predicted-target` | A `jalr` that first trains the BTB with an unmapped target (one fetch access fault), then jumps validly so the stale prediction fetches the unmapped page on the wrong path and must not trap; plus an `ecall` per iteration (7 traps in all) |

**Timing witness.** In `loop-back-edge`, every back edge after the eighth
retires in the cycle right after its branch: a fetch-stage prediction costs
no bubble.

**Mutations (recorded in the PR, not committed).**

- BTB disabled: the timing witness fails, because a back edge costs 3 cycles.
- Q102H target check ignored (a predicted-taken transfer counts as hit
  whatever its target): `stale-btb-different-target` retires the stale path
  and fails.
- Decode stale-entry refetch removed: `stale-btb-non-transfer` reaches Q102H
  with a predicted-taken non-transfer, and the predicted-slot assertion stops
  it.

Each mutation shows that its case really meets a valid, stale BTB entry.

**Performance.** The predictor's effect is measured by the #221 tiers; the
`bpred.*` counters count fetch and decode predictions, stale-entry refetches,
and resolved transfers by outcome.

## Interrupt acceptance

The [acceptance rule](MAS.md#interrupt-acceptance) has two simulation targets
and a pure-Python oracle; neither changes product RTL or fixtures of other
targets.

`n2l_interrupt_take` runs four compiled programs on the canonical halt/SDRAM
fixture, public ports only (seed 85, 25 MHz, at most 400000 cycles per
program, 1.6 M aggregate):

| Program | Stimulus | Required |
| --- | --- | --- |
| `edges` | Own CLINT MSIP stores, `mstatus.MIE`/`mie` enables with MSIP pending, `mip` reads right after a CLINT store, MSIP before a faulting load, a misaligned store, a divide, a RAM store, a CSR write, an AMO, a branch; `wfi` with MIE set and clear; UART THRE through PLIC source 1 raised by an IER store and by a PLIC enable store | The exact (pc, cause) sequence: each interrupt on the stated instruction (the successor of a CSR enable, of an AMO or `wfi`; for a CLINT/PLIC store the first instruction reaching Q102 after the store left Q103, i.e. its successor when the store waited for the data cache, else the next one; the second instruction after a UART store), the faulting instruction re-executed and faulting after `mret`, the store and CSR write performed once |
| `m_storm` | A machine kernel (loads, far write-allocate stores, mul/div, branches, CSR, AMO, fence, every eighth iteration an access fault and misaligned load/store) twice: interrupts off, then a self-re-arming timer (100..163-cycle xorshift deltas) plus testbench MSIP host writes at seeded 60..700-cycle gaps | Equal checksums, twice the first pass's fault count, at least 8 timer interrupts, MSIP and another cause taken |
| `s_sv32` | An S-mode Sv32 kernel over sixteen 4 KiB pages (D-TLB thrash and walks), delegated load page faults, a delegated SSIP the machine timer handler raises, SIE toggles, machine timer interrupts from S | Equal checksums, the exact SSI on the successor of `csrsi sip`, the delegated fault count, at least 4 SSIs |
| `plic_uart` | 24 UART RX bytes at seeded 300..1500-cycle gaps through PLIC source 1 (claim, drain, complete in the handler) under a kernel with MIE toggles | Every byte in order, no zero claim |

Every program stores the pass signature exactly once, and every handler
counts an interrupt whose `mip` bit is clear at entry as spurious; none is
allowed. `interrupt_take_oracle.check_trace` replays each retire trace,
tracking privilege, `mstatus`, `mie`, `mideleg` and `medeleg` from committed
CSR writes, traps and xRETs, and requires of every interrupt that it was
enabled and deliverable for the interrupted instruction's architectural
state, that the instruction left no register or memory effect and is not an
lr/sc/AMO or `wfi`, and that the handler's xRET returns to it. Across the
programs interrupts must land on loads, stores, mul/div, branches, ALU and
CSR instructions. `interrupt-take.json` records per-program cycles and each
trap's retire cycle for comparison with another revision.
`test_interrupt_take_oracle` checks that the oracle accepts a legal trace and
rejects each violation class.

`n2l_irq_core` runs the core on an ideal 64 KiB memory
(`n2l_irq_core_fixture`) whose data-cache readiness and timer/external lines
the test drives per cycle; a CLINT-style write-through MSIP word and a
registered device-line word emulate both device classes; read-only taps
expose the control decision. Scenarios:

- a timer interrupt raised while a load waits for the data cache (ready low)
  is accepted while it still waits, with no lookup in that cycle, and the
  load re-executes once;
- an SSI made deliverable by `csrsi sstatus` is accepted on the next load in
  Q102 (its D-TLB lookup, which would miss, happens only in Q103), with no
  walk request; after `sret` the load misses in Q103, is replayed, walks and
  hits; a timer interrupt raised while the replayed load walks is not
  accepted until the walk ends;
- an MSIP store interrupts the second instruction after it (none is taken
  while the store is unverified in Q103), a device-line store also the
  second, `mip` reads right after an MSIP store see it (the CSR read waits),
  and both waits occur; no acceptance coincides with a replay;
- a line raised in an ALU stream is accepted one edge after it is sampled;
- the combinational-cone check (static timing proxy): in every cycle of an
  S-mode Sv32 kernel whose load addresses come from the previous load's data,
  with timer interrupts raised every 41 cycles, the test perturbs between
  clock edges the Q105 load word (page, megapage and misalignment bits of
  the Q102 address), the platform access check (which decides the Q103 late
  verdict), the data-cache readiness and both interrupt lines. `irq_take` and
  the redirect into the fetch must not change under any perturbation, nor
  the Q101/Q102 stall under any but the cache readiness, while the
  perturbations must change the Q102 address, the Q103 verdict and the
  cache-wait tap in at least 8 cycles each and at least 8 acceptance cycles
  must be probed. Perturbations are undone before the next edge.

## Data-side VIPT and late faults

The [late verdict, replay and guard](MAS.md#data-side-vipt-and-late-faults)
have three simulation targets. `n2l_vipt_core` and `n2l_vipt_random` run on
`n2l_irq_core_fixture` (the real `n2l_cpu` over an ideal 64 KiB memory),
whose counters record the memory-side effects (accepted RAM writes, writes
to a CLINT-style MSIP word, pops of a read-sensitive source word) and whose
taps expose the Q103 verdict, the replay kill and the issued request.

`n2l_vipt_core` (seed 85, 25 MHz) runs one S-mode Sv32 program with a
logging trap handler and requires the exact (pc, cause, mtval) of every
trap and the `sscratch` value at each trap entry:

- synonyms: a store through one virtual page and a back-to-back load of the
  same physical word through another;
- load/store page faults (invalid PTE, read-only page, U page from S),
  load/store access faults (a frame outside memory), misaligned load and
  store, and a misaligned `jalr` target (carried to Q103);
- the guard: a `csrw sscratch` right behind a faulting load must not commit
  before the trap;
- MMIO gating: a store through a read-only mapping of the MSIP word never
  writes it; source-word pops equal the retired loads that name it, after a
  D-TLB miss replay and never for a misaligned load;
- a D-TLB-thrashing loop over twelve pages with a checksum;
- `sfence.vma` after a PTE update, and an older load right before an
  `sfence.vma`;
- atomics: amoadd and lr/sc on a page first touched by the atomic, an AMO on
  a read-only page (15), a misaligned AMO (6), lr on an invalid page (13);
- before translation is enabled, Bare/M amoadd, lr, sc and amoswap to an
  unmapped address directly behind an ordinary RAM load/store each take
  their own access fault (5/7, mtval = their address) and issue nothing,
  and a RAM amoadd directly behind a faulting load succeeds: the atomic's
  platform check never takes the older Q103 access's verdict.

The fixture counters must equal the retire trace's stores, MSIP writes and
source loads, and the trace passes `interrupt_take_oracle.check_trace`.

`n2l_vipt_random` draws, per seed (`VIPT_SEEDS`, default 1..4, each logged),
a page table of 24 virtual pages over six physical frames (synonyms, random
R/W/U/A/D, invalid, reserved W-without-R and access-faulting entries) and a
160-op straight-line S-mode program: loads and stores of every width,
amoadd/amoswap, lr/sc pairs, PTE remaps with `sfence.vma`, a `csrw
sscratch` directly behind a load, and multiplies, at aligned or misaligned
addresses. The pure-Python `vipt_random_model` executes the same ops with
this core's Sv32 rules and predicts every trap (with the `sscratch` value at
its entry), load value and store. The test requires the trap sequence and
each logged (cause, mtval, pc, sscratch), each non-trapping op to retire
once with the predicted value or store, the accepted RAM writes to equal
the retired stores, and the trace to pass the oracle.

`n2l_vipt_ipc` runs one program on the canonical halt/SDRAM fixture and
reports, per section, the cycles between the retirement of its first and
last instruction (`vipt-ipc.json`): cache-hit loads/stores, a CSR read behind
a load and behind a store, a multiply behind a load, AMOs, lr/sc, MMIO
stores, translated hits, a sixteen-page D-TLB-thrashing loop and trapped
misaligned loads. Each section checks its result. The same program runs on
any revision, so the sections compare revisions directly.

Mutations confirm that the tests see the risk centers: issuing a replayed
access (the Q103 gate off), ignoring the replay record's fault, and dropping
the guard each fail `n2l_vipt_core` and `n2l_vipt_random` (seeds 1..4),
also with every named RTL assertion compiled out. Answering a Bare/M
atomic in its capture cycle (checking the port while an older load owns
it) fails `n2l_vipt_core` (an unmapped request reaches the fixture) and
`cpu_xs_answer_owns_check_port`.

## Atomic instruction encodings

`n2l_atomic_encoding_vectors` is one additive compiled-image target on the
canonical halt/SDRAM fixture. It covers atomic rd=x0 and aq/rl bits, which
the extension bundle does not exercise.

The single straight-line image tests all four aq/rl encodings for LR, SC and
AMO operations. Each group starts from an explicit store of7: LR to x0 must
establish a reservation; SC to x10 writes9; LR observes9; SC to x0 writes11
and consumes the reservation; repeated SC returns nonzero with no memory
effect. AMOADD to x0 changes11 to16. Signed MAX with -1 retains16 whereas
unsigned MAX changes it to0xffffffff, with old-value and intervening load
checks. Four distinct words and a fifth completion signature99 are read
through the coherent public host READ path after acknowledged halt.

Every instruction's PC and encoding, RF enable/destination/value (portable
nonzero failed-SC result), memory direction/address/mask/value, lack of trap
and CSR effects, and machine privilege are checked against explicit ISA
golden effects. Pre-edge retirement and post-edge count/tail checks use the
existing canonical sampler. A guard loop is the only permitted halt-drain
retirement. Partial observations are retained even on failure.

Compilation is a separately authorized bounded step: static ELF32 RISC-V at
0x80000000, one executable load, exact linked labels and byte-for-byte
independent expected instructions. HDL DV never launches a compiler and
requires the qualified binary plus SHA256. Seed85,25MHz,19741 total cycles:
16 setup +6500 startup +12000 execution +220 halt +5*(200+1) coherent-read
edges; wall limit120s. The16-edge setup component explicitly includes the
unobserved initialization Timer100ns, at most three40ns load-handshake
periods and one40ns first-sample alignment period (less than260ns versus
640ns reserved). Writing the host hex file consumes no simulation clock;
the fixture image-load handshake is unchanged and not proportional to image
length. The execution allowance conservatively covers fewer
than128 instructions and32 code/data cold transactions at200 edges plus
instruction/atomic sequencing; it is an admission bound, not a performance
claim. No new physical, coherence, arbitrary-latency or multi-hart ordering
claim is made. Pure host mutations check each expected field, missing and
duplicate retirements, x0 effects, image identity and final readback.

## N2L1 UART-loader 500000 baud source checks

The current-source loader preparation compiles and pins the ROM used by
`n2l_loader_new_rom_smoke`, observed-OE tests and warm-reset ROM consumers.
The first banner and P run at25 clocks/bit on the12.5MHz board fixture.
The smoke explicitly selects B108, verifies P at115200 and returns via B25
before full W/R/Z/CRC and G; warm-ROM checks cover repeated
reset, first banner, P and cleared PHY state. Source instruction anchors
remain checked. Recorded ROM and shell-image evidence pins do not serve as
proof of this baud.

Host tests cover no-switch 500000 load/entry, explicit 115200 handoff,
actual native owner startup selection, matched runtime admission, equal-rate
reset attestation, and rejection of stale DTB and cross-policy ROM binding.
These simulation/native checks do not establish physical UART, VGA/keyboard,
Quartus timing or transfer performance.


### Bulk mailbox loader closure admission

The standalone console `/mailbox-hello` host diagnostic uses the fake packet
bridge and mailbox daemon model to prove one HELLO SEQ commit, exact response
identity/epoch/status/capability and hash, cleared pending STATUS, and a checked
unowned bridge release. Focused negative cases cover daemon readiness refusal
before claim, malformed reply, changed epoch and failed release. Every
post-commit failure retains the guard and forbids replay; these host tests do
not constitute physical 2 Mbaud mailbox qualification. The ACK register is
core-only, so the host checks its observable response and pending-status
consequence rather than claiming a direct ACK read.

The loader closure digest is
`04d26eeccc9b5222dd5b9c5bfc0b0cb2638bb7daa8a4f041643a14a5ab493c80`;
it includes `n2l_hostbridge_pkg.sv`, `n2l_uart_mux.sv`, `n2l_hostbridge.sv`
and `n2l_soc.sv`. The ordered source/header membership, assertion-history normalization, top,
visibility, clock, seed, budgets and both lint controls remain unchanged.

Fresh Verilator 5.052 `--lint-only --timing --assert --Wall
--no-public-flat-rw --public-depth 1 --top-module n2l_loader_fixture` inventories,
without either control file, contain 221 diagnostics:
54 TIMESCALEMOD, 27 BLKSEQ, 44 UNUSEDSIGNAL, 94 UNUSEDPARAM, one CMPCONST and one
SYNCASYNCNET. The strict run exits 1 and remains inventory evidence. Adding
the target-selected controls produces exit 0 with no diagnostics. No waiver or
nonfatal option is used. The exact-control, source-selection and mutation
tests bind the closure; behavior still requires the asserted loader/reset regressions.


## Bounded CPU arithmetic verification

`n2l_muldiv_fast` uses the standard Python build entry point and the
simulation-only `dv/performance/n2l_cpu_perf_fixture.sv`. Its independently
addressable instance of the product `n2l_muldiv` checks all eight M operations
against Python arbitrary-precision arithmetic. Eight signed/unsigned boundary
values form 512 operation/operand combinations; another 256 deterministic
random combinations use seed 101. Checks cover high halves, INT_MIN, overflow,
division by zero, remainder signs, held DONE while live operands change,
consumption, RUN and held-DONE reset cancellation, and a request held across
reset. Live operands and operation are changed during RUN as well as DONE.
Multiplication must complete after two
edges including admission; division/remainder retain 33. The test has a
40,000-cycle and 60-second wall bound and asserts product RTL invariants.

The fixture also composes the actual `n2l_cpu` with combinational instruction
RAM and a registered data response. It uses documented ready/response and
retirement interfaces; the direct unit test holds that CPU in reset. This
small shared composition allows the same build closure to support arithmetic
and short compiled workload checks without SDRAM initialization or Linux.
It provides no cache, operating-system or physical-board performance evidence.

The canonical core lint dispositions remain those in `n2l_halt_lint.v`.
The CPU-only closure omits peripherals, so `n2l_cpu_perf_lint.v` additionally
names exactly 58 unused platform constants in `n2l_pkg`; each rule matches the
exact constant message and source file in relative and absolute form. These
constants configure absent VGA/CLINT/UART/boot/host/warm-reset infrastructure
and do not affect the CPU arithmetic datapath. No warning category is disabled.
New or changed warning subjects require diagnosis and a reviewed disposition.

```
python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json test n2l_muldiv_fast
```


`n2l_donut_cpu` compiles two repository-owned geometry slices: the current
`sw/demos/donut.c` renderer and the verification-only `donut_baseline.c`
snapshot whose header records its source revision. Extraction stops at the
render function, excluding terminal output, HUD, signals and sleep. It retains
all 256 ring samples at tube angles 0, 86, 172 and pose 37, 91: 768 points. The
production renderer's density and geometry are unchanged. Host builds must
match all 2400 output bytes, then real RV32IM CPU execution must produce the
independently calculated FNV-1a32 digest `3c07bae3`.

The fixture's retiring start/stop marker stores delimit render initialization
and arithmetic; startup/prologue before the first marker and digest calculation
after the second are excluded. Hardware counters record cycles, retired
instructions, each dynamic M opcode, and multiply/divide request wait cycles.
The test asserts two wait cycles per multiply and 33 per divide/remainder.
Reports `programs.json` and `donut-cpu.json` include source/binary hashes,
compiler command/version, output digest, operation counts, IPC and simulation
wall time. These are whole-core results with ideal memory, not Linux IPC,
full-frame timing, terminal speed, or FPGA resource/timing evidence. Convert
cycles using the product 12.5 MHz clock only; the 40 ns simulation clock does not
change product clocks.

Preparation uses the host C compiler and RV32 GCC/objcopy with freestanding
`-Os`, no libc, and libgcc only for the frozen baseline's 64-bit division.
Every generated source, executable and log remains in the target test output
under `workdir/`. Each compiler command has a 20-second timeout, each program
has a 2,000,000-cycle bound, and the complete target has a 4,000,000-cycle and
60-second wall bound. `N2L_RISCV_GCC`, `N2L_RISCV_OBJCOPY` and `CC` select
installed tools; optional `N2L_DONUT_SOURCE` selects an explicit source snapshot
for comparison before integration, with its hash recorded. Normal regression
uses the tracked production source without an override.

```
python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json test n2l_donut_cpu
```

The new targets are automatically included by the composed build registry;
`test_perf_lint` pins their exact source/control closure separately from the
full-platform halt targets. Existing warm-reset/ROM/G2/host-write source guards
retain their diagnostic controls and update only the multiplier contribution
to their source digests. Instruction-level validation also runs
`n2l_canonical_m_vectors` (architectural records for 729 M instructions,
including destination x0) and `n2l_halt_regression` (144 halt/resume and
redirect/cache placements with architectural equivalence). The compiled
renderer adds real dependent arithmetic, branches and load/store consumers.

## UART transmit throughput and boundaries

`n2l_uart_tx_sustained` drives 6000 distinctive bytes at exactly one byte per
ten bit periods for divisors 0, 1, 2 and 25. An independent Python 8N1 pin
sampler checks every byte, full start/stop bits, exact frame spacing and final
drain. This exceeds the FIFO slack that can mask an extra idle clock.
`n2l_uart_tx_boundaries` covers an empty-FIFO input at stop completion,
full-FIFO simultaneous input/reload rejection, divisor capture across queued
frames and synchronous reset at the reload boundary with fresh transmission
after reset. These tests cover TX; the existing B5/B6 tests retain RX ownership.
The clock is the default 25 MHz simulation scheduler; divisor 25 corresponds
to the product's 500 kbaud only at its specified 12.5 MHz board clock.

## Performance counters

The [PMON contract](../pmon/HAS.md), [implementation](../pmon/MAS.md) and
[verification plan](../pmon/DV.md) own standard programmable counter behavior.

## Six-stage and selected-line array verification

The [pipeline edge contract](MAS.md#pipeline-and-selected-array-edges) requires
independent observation of accepted requests, tag and selected data enables,
Q105 result and the ending retirement edge. The focused
`dv/cache/test_selected_cache.py` exercises four distinct way sentinels, no
data read on a miss, adjacent masked stores/read forwarding, dirty victim
data and refill visibility through `n2l_cache_pipe_wrap`. Its isolated top
excludes the TQ and adapters: the exact unused package geometry/request-class
constants are listed in `n2l_selected_cache_lint.v`; no functional warning is
waived. The common enabled SDP oracle independently checks disabled output
hold, independent write enable and OLD_DATA on a same-address collision.

### Cache geometry coverage

The [cache geometry](MAS.md#cache-geometry) is a parameter of each side. The
cache targets build each side's product geometry: the I-cache 64 KiB (512
sets x 8 ways) and the D-cache 16 KiB (256 sets x 4 ways, tag = Sv32 physical
page number).

Small eviction-pressure profiles override one side's set width to 6 (64 sets,
4 KiB) through the builder's `parameters` field, so that side reaches eviction
pressure quickly with the same oracle. No product configuration uses them.

- **D side.** The issue-175 store-miss, forwarding and D-cache/MC targets (for
  example `n2l_four_store_misses`, `n2l_tq_forwarding_contract`,
  `n2l_dcache_mc_composed`) set the fixture's `DCACHE_SET_ADRS_WIDTH`.
- **I side.** `n2l_pipeline_icache_set_pressure` fetches ways + 1 lines that
  share one set, in forward, reverse and interleaved rounds, at the product
  geometry. It checks four things:
  - every line refills, and at least one refill repeats;
  - every fill's victim way matches an independent tree-PLRU model of the set
    (`TreePlru` in the geometry oracle), driven by the observed data-array
    hits and fills;
  - after a fence.i `invalidate` every line refills again;
  - the first refetch costs no more than the cold miss plus four cycles (a
    tag sweep would add one cycle per set).

  The same case runs at other I geometries:

  | Target | I sets x ways | Size |
  | --- | --- | --- |
  | `n2l_pipeline_icache_small` | 64 x 4 | 4 KiB |
  | `n2l_pipeline_icache_large` | 1024 x 4 | 64 KiB, 16 KiB per way: a large physically indexed geometry is accepted |
  | `n2l_pipeline_icache_8way` | 64 x 8 | 8 KiB |
  | `n2l_pipeline_icache_64k8` | 512 x 8 | 64 KiB, the D2 product candidate |

  `n2l_pipeline_icache_sequential_stream` fetches every word of 16 cold
  consecutive lines. With the speculative credit returned at line delivery
  (LH1), at most two lines are demand-looked-up; the rest arrive through the
  next-line prefetch. The previous INSTALL-held credit demand-missed all 16.
- **Non-default D way count.** `n2l_selected_cache_8way` and
  `n2l_pipeline_tq_8way` (256 sets x 8 ways) and
  `n2l_tq_forwarding_contract_8way` (64 sets x 8 ways) set
  `DCACHE_WAY_WIDTH` 3. The selected-cache, pipeline-TQ and TQ-forwarding
  oracles take the way count from the fixture: way-derived stimulus (one line
  per way, ways + 1 conflict lines) and `{set, way}` data addresses. The
  selected-cache test also uses an independent MRU bit-flip model of the set,
  which must name the dirty line as the fill victim.

Fixtures export the configured set and way widths on constant ports. The
[geometry oracle](../../../../src/nand2linux/dv/cache/cache_geometry.py)
derives set index, tag, tag-entry layout and `{set, way}` data address from
them and the specification, per side (the page rule only for the D side),
never from RTL slices. `test_selected_cache.py` also
checks that the tag sweep finishes exactly after one cycle per set, that ways
one way-size apart share a set, and, at the highest set, that flipping the
lowest tag bit or the highest set bit misses without a data read while each
line installs at its geometry-derived data address. The cache pipe rejects a
D set count whose way exceeds one 4 KiB page at elaboration:
`n2l_selected_cache_dcache_page_negative` builds the D-side wrap with
`DCACHE_SET_ADRS_WIDTH` 9. Its exact fatal witness is
`g_dcache_way_fits_page` (registered in `cfg/regression.json`). Both geometries'
unused pipe-field widths are listed in the pmon cache and G2 lint controls.

The cache pipe test does not prove TQ admission/merge, CPU holds or physical
RAM mapping. Full-cache comparison DV must prove all byte masks, pending-store
merges/refill and read/probe order against an external byte-memory oracle.
CPU comparison must preserve binaries and measurement boundaries and separate
RAM admission scheduling from accepted-hit latency. Directed CPU obligations
include Q103/Q104 load dependencies and all three bypass sources; CSR counter
drain through Q105; ordinary/special-owner transitions; older hit/younger miss
admission; held fill release; destructive MMIO reads with held context; real
Decode flush/fault/translation timing; and halt/reset without duplicate retire.

### Eight-line fetch-buffer and admission verification

Use public accepted cache requests and qualified fetch addresses to track owner
identities independently. Observe the RAM `line_req.valid` capture (a lookup
miss goes straight to RAM; there is no D-cache probe), then associate each
response with its retained owner. Cover eight retained loop lines, a ninth-line LRU victim, current-line
protection under hold, simultaneous fill/use, consumption-only one-ahead progress,
page/RAM limits, demand promotion before and on admission, and fence during every
owed state. Compare matched workloads that differ only in response delay of an
already-admitted speculative line to measure causal demand delay; report ordinary
wait overlap separately. Check reservation before tag lookup, transfer on miss,
exactly-once return and final array-effect drain. Existing selected-array tests
continue to own two-read-edge service and full-line OLD_DATA forwarding. These
are simulation obligations; no physical memory packing/power claim follows.

`n2l_pipeline_fetch_ahead` uses the real I adapter/cache/TQ and addressed byte
memory. It warms both future L1 lines, independently evicts their retained
residency, and requires two one-cycle ahead deliveries with no repeated demand
lookup. Cold extra misses must release each owner/TQ credit, make no additional
MC read and permit a different demand. Matching demand at Q2, at Q3 MISS and
after the cancelled answer distinguishes promotion from re-admission, with
exact data, line counts and full drain. Page-end/RAM-end, wrong-path redirect,
fence during extra lookup and a returning normal fill competing with a consumed
ahead transfer all require concrete witnesses. Each consumed slot must survive arbitration independently, including two
back-to-back ahead consumptions during a normal fill, in either slot order.
Both transfers must insert and remain one-cycle retained hits after a window
change/redirect; the same counterexample rejects the prior single-transfer
window guard. Seed101, 10000 clocks and 90s adapter
bound apply; these are simulation witnesses, not measured Linux gain.

`n2l_icache_cancel` drives the public I cache/TQ cancellation input directly.
One older miss remains owed while a second answer is cancelled; only the
second credit returns. A merged older-line lookup preserves its existing
entry, the late fill returns the full independently addressed line, and a
subsequent lookup reuses the released credit. `n2l_icache_cancel_hit_negative`
deliberately cancels a real L1 HIT and must fail only the canonical
`icache_tq_cancel_answering_miss` assertion. Generic failure or timeout cannot
qualify this negative. The narrow `n2l_fetch_negative.py` adapter retains the
canonical `$error` severity and requires its exact file, hierarchy, message and
matching `$stop` line, a successful compile, intentional test failure and no
warnings/other RTL diagnostics or owned process leftovers. Its unit mutation
checks reject mismatched names/lines, unrelated errors, warnings, `$fatal`,
compile failure, successful test, startup/refusal code2, signals and timeout/cancellation.
Each invocation uses a fresh child build/test directory and replaces its
qualification result with false before any producer starts. Only compile0 /
intentional test1 with this invocation's canonical witness may qualify. The
permanent startup control preserves a stale canonical log, actually compiles
and invokes an unknown test target, and requires refusal2 with no current
witness and rejected qualification. The shared expected
`$fatal` classifier is unchanged. Existing D-cache/TQ tests retain inactive I cancellation.
The composed dirty-code/fence test includes two no-op instructions before the
fence in its cold landing line, allowing an original consumption-triggered
memory-prefetch to remain owed when the fence reaches Execute. It still
requires an original tag6/ahead-false speculative owner and that same owner's
terminal full-line array write within the fence-to-sweep window; a cancelled
extra plus an unrelated demand fill cannot substitute for that witness.
Nested owner fields are copied at each observed edge so subsequent lifecycle
updates cannot change the recorded fence-time classification. Permanent
oracle negatives reject that substitution and mismatched/out-of-window effects. Its owner ledger separately tracks hit-only cancellation without
removing an unrelated owner or accepting duplicate completion.

## Pending-store concurrency verification (issue 175)

The [target contract](MAS.md#pending-store-concurrency-contract-issue-175)
is implemented through five serialized milestones in
[issue 175](https://github.com/amichai-bd/nand2anything/issues/175). New feature
witnesses are explicit opt-in targets until implemented; they are ordinary
asserting tests, not skipped or expected-failure tests. An initial failure is
useful baseline evidence only if its diagnostic identifies the intended missing
behavior. Syntax errors, warnings, unrelated assertions and timeouts are not
substitutes for that evidence.

| Requirement | Smallest target / boundary | Initial witness and later gate |
| --- | --- | --- |
| Four pending store misses | `n2l_four_store_misses`, CPU-facing D adapter | Withhold responses for 512 clocks, admit and retire four distinct stores within 16 admission clocks each. Before the first fill, require a warm unrelated hit, covered byte/halfword/word reads and a same-line byte store at quota. A fifth-line demand must stall then return its own data as older stores progress. In a second phase, a fifth distinct store must hold Q105 until an older fill installs, then resume. Check exact physical fill addresses/counts and all stored words; bound the complete test to 4,000 cycles. `STORE_CONCURRENCY` identifies serialization. |
| Dirty replacement and randomized bytes | `n2l_dirty_store_pressure`, CPU-facing D adapter | Fill four dirty ways, withhold writeback credit, accept four same-set store misses and return their fills. Require no writeback or premature drain during 80 held cycles; buffered load remains usable. Release credit, require four dirty replacements, evict/reload all eight lines and check every byte. Then run 128 seeded masked operations without per-operation drain, with 1–9 cycle memory delays, comparing loads and final full-line contents to independent architectural bytes. Evidence includes seed, complete random stimulus and public transactions. |
| Fill installation progress | `n2l_tq_forwarding_contract`, public cache/TQ | Offer a warm store every cycle across a cold fill return. Require observable backpressure and exactly one fill write within six cycles of return (three eligible competing lookups plus pipeline latency), then independently read both lines. Also return four old fills with installation credit withheld, release credit and continuously offer new cold misses to other sets for 64 cycles; every old set must install before the bound, with final data checked. This detects both core-priority and low-entry-reuse starvation. |
| Early byte coverage | `n2l_tq_forward_byte`, cache/TQ | Store lane 1, load only lane 1, require one response within eight clocks while fill latency is 80. |
| Early halfword coverage | `n2l_tq_forward_halfword`, cache/TQ | Store/load lanes 2–3; other word bytes remain unknown. |
| Early word coverage | `n2l_tq_forward_word`, cache/TQ | Store/load all four word lanes, without waiting for other line words. |
| Entry survives early load | All three TQ targets | Drain original fill, require no duplicate response, then read full installed word/line against independent byte memory. |
| Coverage and response ownership | `n2l_tq_forwarding_contract`, cache/TQ | All four word offsets with byte, aligned halfword and word masks; incomplete-coverage negatives; overlapping older stores; sequential early loads; younger-store snapshot isolation; verified Q2 overlap with fill arrival, fill-ready state and installation's data write. Require one fill and no duplicate response after drain; force early-answered dirty lines through eviction and full-line reload. |
| Load mask and extraction | `n2l_load_byte_mask`, production bus | All legal byte/halfword/word offsets, signed and unsigned extraction, positioned read mask, held response metadata and no read obligation for stores. |
| Forwarded response held by CPU | `n2l_forwarded_hold`, CPU-facing D adapter, concurrency gate | Admit a load to an older store's line as soon as ready; require its response before the sole cold-line fill, hold Q105 while varying inactive younger-store payloads with read/write enables clear, preserve the word through installation and consumption, then verify no duplicate fill or unintended store. Public memory timing establishes forwarding coverage; the accepted store supplies expected data. The serial adapter cannot exercise this path before installation; this witness requires the concurrent admission change. The Q105 hold here is a harness hold of an answered read; the retained-word register must carry the word, and no core lookup is in Q2 under it (`dcache_foreign_hold_with_lookup`). |
| MC pending-read ownership | `n2l_mc_read_queue_5`, `_2`, queue public ports | Fill capacity and refuse overflow; promote a pending line without changing its ID; remove a retained owner after current priority changes; accept replacement on the same full-queue removal edge. Five hundred seeded mixed insert/remove/promote cycles compare all candidates and occupancy to an independent request list, with positive coverage for full capacity, concurrent changes, nonfront removal and oldest-store selection after two demand grants. This component gate does not prove MC/cache integration. |
| I adapter queued ownership | `n2l_icache_mc_owners`, public adapter ports | Retain an older prefetch response while a new demand reaches RAM admission; stall the new offer, require stable ID/address, then return the newer demand first and check instruction data. Drain both retained owners without duplicate reads. Also stall a bypass fetch, redirect the PC, then accept and return both addresses: the older response must not serve the new PC. |
| D adapter fill ownership | `n2l_dcache_fill_owners`, public adapter ports | Withhold memory acceptance while admitting four stores, an early covered load and one blocking load miss. Require a stable held ID/address, no premature acceptance, preserved promotion, five distinct accepted IDs, and reverse-order returns. The blocking demand must finish before all older store fills; drain and independently read all stored words. This controlled-memory test is separate from composed MC/SDRAM verification. |
| Composed cache/MC byte correctness | `n2l_dcache_mc_composed`, real D adapter/TQ and MC | Hold the physical backend while four stores and one blocking load are accepted into MC; require five distinct live owners and an early covered load. Reject D-cache or MC drain while any accepted fill remains; reject MC drain while a device operation is active. Release service, check blocked-load data, then force conflicting dirty replacements and read evicted lines back. The backend stores physical bytes independently of the architectural store oracle; every masked writeback byte and loaded word is checked. |
| Full WB plus dirty load | `n2l_dcache_mc_full_wb`, same composition | Prime four dirty ways, use a DV-only posted-line source to establish four occupied MC write entries while the device is stalled, then issue a conflicting CPU load. Prove no service during the stall and no write credit, release the device, require five writes (four setup entries plus the real dirty victim), one load read, correct data and eventual drain. Read back all original dirty words. This setup proves progress from a legal full state; it does not claim that the cache alone generated the setup traffic. |
| fence.i D-cache clean | `n2l_dcache_fence_clean`, same composition | **Fence A.** Prime four dirty ways of one set, 20 further dirty lines and 8 clean lines. Stall the device with a store miss waiting in its merge buffer and four occupied MC write entries, then pulse the clean. For 60 cycles it stays busy, holds the core and issues nothing. After release, the fill installs before the first clean. The sweep visits every set in order, stalls on write-buffer credit and resumes, and SDRAM receives exactly the four setup entries plus every dirty line once. The flat byte scoreboard checks every written byte, and every dirty line then hits with no refill. **Fence B.** With an empty buffer, the four re-dirtied ways of one set issue on four consecutive cycles, for one lookup per set plus three repeats. A host read arrives while a stopped store-miss fill keeps DRAIN open, so it becomes issuable exactly when DRAIN ends. It must be answered once, after the last clean, with the stored word. Restoring the old final-DRAIN host admission fails `dcache_tq_clean_alone`. **Fence C.** Nothing is dirty: exactly one lookup per set on consecutive cycles, and no write. RTL assertions check that a clean never changes valid, tag or replacement state, that owed write-backs never exceed the free entries, that nothing else enters the cache during the sweep, that no host read enters during a clean, and that no fetch reaches memory while the clean is busy once the I-cache is quiet. |
| Queued MC with real SDRAM pins | `n2l_mc_queued_sdram`, real MC/controller/model | Before initialization, three full-WB responses must return without physical reads. Initialize all device bytes with public writes, then run sixteen groups of D5/I2/aux1 requests with pending demand promotion. Check IDs, line data, finite response latency, exact physical read/write counts, and the independent pin oracle's initialization, bank/row, burst data/masks and refresh timing. Require eight live owners, at least three refreshes while reads wait, no unwritten reads and exact drain. |
| MC queued ownership | `n2l_mc_queued_owners`, MC public ports | Fill D5/I2/aux1 with the backend stalled, refuse an extra D request, promote a queued demand without replacing the held device request, accept another D owner while the first is active, and check nine exact owner/ID/data responses and physical addresses. Assert quiesce with a held request: that request must complete, the other eight owners must remain queued without new device selection, and releasing quiesce must resume service. Check that `drained` stays low through the final registered reply. |
| MC read-class service | `n2l_mc_bounded_read_classes`, MC public ports | Replenish D requests while I and auxiliary requests wait. Each waiting class must receive service within eight opportunities after the previously held operation. Check all 29 accepted reads against independently generated line data, exact IDs and exactly-once responses. This read-only witness does not establish write-urgency or refresh bounds. |
| Partial WB ordering | `n2l_mc_partial_write_order`, MC public ports | Hold a read before a partial post, overlay only registered bytes at response capture, merge a younger byte on that edge, then pop the write while allocating a younger same-line byte. A subsequent read must wait for the in-flight write and combine physically committed bytes with the retained newer byte. Check exact masks/data for two READs, two WRITEs and exactly two correctly identified responses. |
| Mixed MC class service | `n2l_mc_mixed_classes`, MC public ports | Sustain 20 D, 20 I and 20 auxiliary reads plus 24 full-line writes. Independently track accepted owners, queued classes and posted data; check all 84 physical operations and 60 responses, eight-opportunity class bounds, and at most two consecutive writes while reads wait. Require coverage of two consecutive urgent writes. Initial and recurring backend pauses test handshake stability; actual SDRAM refresh remains a separate composed-model gate. |
| Complete WB forwarding | `n2l_mc_full_writeback_forward`, MC public ports | For each fill/data/fetch channel, post a full line with backend acceptance held low; the matching read returns within 12 clocks to exactly its owner. Two cases post a younger line update on the response capture edge: require the old immutable response and updated eventual write. Release backend and require exactly one physical operation, the retained write with exact address/data. |
| Existing admission and merging | `n2l_dcache_tq_admission` | Preserve Q2 admission, fill/merge ordering and registered request cone; update size-specific assumptions only with coverage preserved. |

The FAST MC withholds a read on a registered forwarding match and revalidates
only the forward capture ([MAS](MAS.md#writeback-forwarding-and-bounded-arbitration)).
`n2l_mc_cross_forward_capacity`, `n2l_mc_cross_forward_channels`,
`n2l_mc_cross_device_forward`, `n2l_mc_cross_merge_hold` and
`n2l_mc_cross_fill_capacity` keep their exact owner/ID/data and reservation
oracles: no read is both forwarded and presented, held reads stay presented,
and a stale match costs at most one MC cycle without loss or duplication.

The D-cache demand-promotion hint is registered for one CPU cycle
([MAS](MAS.md#memory-queues-and-line-completion)). `n2l_dcache_fill_owners`,
`n2l_dcache_tq_admission` and the D-cache/MC compositions
(`n2l_dcache_mc_composed`, `n2l_dcache_mc_full_wb`) keep their exact
ownership, ID and data oracles: promotion must still be preserved and a
blocking demand must still finish before older store fills, with priority
taking effect one CPU cycle later. The MC50 composed warm/data case and the
virtual-source edge oracles compare the CPU and MC promotion at the shared
edge, so both sides observe the same registered hint.

The TQ witness uses public request/response records and the existing independent
byte-memory model; it does not inspect TQ internals to determine the expected
load. For an early response the oracle compares requested bytes only, because
unrequested buffer bytes need not be populated. After installation, readback
still checks the entire word and line. Byte/sign extraction is separately
owned by the bus; its focused target drives the production bus without a CPU.
CPU-level cases remain part of integration acceptance. Timing witnesses must
prove the intended accepted-request and fill-return overlap, not only eventual
data correctness. These targets are coverage obligations; their presence does
not establish a passing result, which is recorded in the issue ledger.

The adapter witness counts actual accepted requests before any response is
possible. Readback alone cannot pass its concurrency condition. The fifth-demand
and fifth-store phases check load capacity and store retirement backpressure. MC coverage adds all
traffic classes, partial-overlay cases, wraparound, simultaneous pop/merge,
response contention and fairness in milestone 4, before the SDRAM model or CPU
is introduced. Existing write-only MC witness is not evidence for these reads.

Targets use seed 175, 25 MHz, 64-set cache geometry where applicable and finite
cycle/wall bounds declared in the project registry. The cycle limits include
initialization and completion; simulation tests print request/address/mask,
cycle and the recent transaction tail. JSON evidence is written under the
runner's output directory. Wave capture is opt-in for an exact failing replay.
Actual compile/run durations are recorded in the issue; the target timeout is
not a claimed runtime. Geometry compatibility includes the 256-set product
configuration before final acceptance.

The validation ladder is Python syntax/build-plan checks, original-head unit
baseline, intended feature failures, corrected unit cases, composed memory
subsystem, targeted CPU ordering/maintenance, then bounded Linux simulation.
No full-system simulation is used to diagnose an unresolved unit failure. The
WSL build host has no heavy lock: execution batches run in parallel there and
are bounded by their timeouts. Board-host coordination is unchanged; a live
board-host holder is not interrupted or bypassed. Each milestone's evidence
and remote commit SHA are recorded before the next milestone starts.


### Store-miss cycle/IPC comparison

`dv/performance/store_miss_program.py` defines five deterministic RV32 images
for the cached SoC: cold zeroing, independent compute between cold stores,
store-to-load forwarding, a warm-source/cold-destination copy, and a resident
control. The control and forwarding cases execute identical measured loop
instructions; only the control warms destination lines before measurement.
`test_store_miss_program.py` decodes all five programs independently through
`Machine` at 4, 16 and 32 lines, checking termination, ROI instruction counts,
load/store counts, address sequences and final memory bytes.

The `n2l_store_miss_soc` target executes those images on the real cached SoC
at25MHz, seed175, with a200000-cycle/600-second bound. Architectural retirement
and commit-tail checks reuse the independent Machine and canonical checking
helpers. Cycles start at the last setup instruction retirement and end at the
last loop retirement, including the first store stall; the retired-instruction
count contains only loop instructions. Report both ROI cycles/IPC and the
subsequent drain interval:
posted-store retirement alone does not prove completed fills. A terminal
self-jump prevents younger data traffic. Halt and require both D-cache and MC
drain before coherent host readback of every destination word. Initial register
setup, optional source/control warm-up and readback are outside the ROI.
Compare identical image/data, clock, cache geometry and model timing on issue
base and candidate. Record all five results, including neutral or regressing
cases, and attribute stalls/traffic before claiming latency overlap. These
program checks establish workload correctness only; they provide no measured
IPC result and do not replace the separate Linux compatibility workload.


Compare completed reports with
`python3 -m src.nand2linux.dv.performance.store_miss_compare BASE.json CANDIDATE.json`.
The comparator replays each full architectural stream through the independent
interpreter and requires all five kernels in order, exact generated image and
instruction hashes, all destination readback words, identical test conditions,
and cycle/IPC arithmetic consistent with the observed retirement boundaries.
The halt fixture also exposes twelve existing PMON events through passive
`perf_events` ports. `dv/performance/store_miss_events.py` owns their bit order:
fetch wait, data hold, data admission hold, I queue blocked, D fill blocked,
D read miss, D write miss, D refill, D writeback, MC backpressure, MC read
service and pending writes. Sample at the same pre-edge phase as retirement.
Cumulative differences count `(start, end]` for both ROI and through-drain
intervals. These events can overlap and must not be summed as total stall
cycles or treated as proof of a single causal bottleneck. Report every event
on both revisions alongside pin-model traffic; reject missing counters,
noninteger/out-of-bound counts and counts that disappear during drain.
No architectural counter ABI or product control changes are required.

Reports bind exact SDRAM package/controller/device-model source hashes; changed
timing sources or missing source identities invalidate a comparison. The target
explicitly fixes the cache set-index width to8 rather than relying on a default.
It reports every kernel's cycle/IPC changes and through-drain cost, including
regressions. `test_store_miss_compare.py` uses explicitly synthetic fixtures to
reject changed conditions, incomplete/duplicated instructions, wrong register
or memory values, altered images, invalid boundaries and impossible traffic
counts. Synthetic report tests are not RTL measurement evidence.


### Pending stores across a precise fault

`n2l_pending_stores_fault` issues four cold stores before an illegal instruction.
Its handler reads all four stored words and an unchanged sentinel targeted by a
younger poison store. The independent interpreter checks precise retirement,
trap cause, CSR effects and memory values. The accepted CPU memory-operation
stream must contain exactly the four older stores and five handler loads; the
poison store must neither be accepted nor retire. Accepted older stores must
also match their exact data and byte enables.

Passive fixture outputs expose accepted D-cache fill IDs, returned IDs and
cache/MC drain status. The test requires an actual trap acceptance while at
least one accepted store-line fill remains unreturned. A run without this
overlap fails, even if the architectural values match. Owner IDs cannot be
reused before return; completion requires halt, both drains and no outstanding
observed owner. After that drain, coherent host reads check all twenty words
in the five affected lines, including untouched words and the poison sentinel.
This catches installation corruption that the handler could miss by receiving
early-forwarded data. The execution/drain phase is bounded at 24000 cycles;
each host read has a 256-cycle bound plus command release, keeping the whole
test within 30000 cycles. Failure evidence retains the fill accept/return
history, post-drain readback, retirement, accepted requests and the
overlap observations and pending-owner state in `store-fault-soc.json`. The target uses 25 MHz, seed 175
and a 30000-cycle/600-second bound. Host program checks establish stimulus
correctness only; a passing RTL run is required for concurrency evidence.

### Maintenance, atomics, translation and halt behind pending stores

`n2l_pending_stores_maint` uses the same fixture outputs on the real cached
SoC ([`store_maint_program.py`](../../../../src/nand2linux/dv/performance/store_maint_program.py),
[`test_store_maint_soc.py`](../../../../src/nand2linux/dv/performance/test_store_maint_soc.py)).
Each phase places its cold stores and the ordered operation in one
instruction line, because an intervening I miss would let every store fill
return first. While the operation is in execute, the test requires an
accepted, unreturned fill of one of that phase's own store lines:

| Phase | Operation | Architectural check |
| --- | --- | --- |
| `fence_i` | Stores to two data lines and to the first word of an already-executed routine, then `FENCE.I` | The routine returns the patched value (77), not the original (1). |
| `atomic` | Two stores, `AMOADD.W` to a third cold line, `LR.W` on a line whose store fill is owed, `SC.W`, `LW` | AMO old value, LR value, SC success and the SC data. |
| `translate` | Stores to a data line, the new frame's word and the cached Sv32 leaf PTE, then `SFENCE.VMA` and an MPRV (MPP=S) load of the same virtual address | The load returns the new frame's word. |
| halt | Three cold stores share the stop loop's line; the test asserts `halt` | At least one of their fills is still owed when the first coherent host read is issued. |

After halt, coherent host reads check every touched word (untouched words of
each affected line, both PTEs, both frames and the patched code). The first
read is issued while fills are still owed; the host port waits for pending
fills to install before answering, so it must return the stored bytes rather
than stale memory. All words are read again after both drains. Every retirement is
checked against `store_maint_program.Oracle`: the shared `Machine` plus the A,
`satp`, `SFENCE.VMA` and MPRV-load subset this program uses (the record's
address view of MPRV loads is not compared). The accepted store bytes at each
store PC are exact. `test_store_maint_program.py` checks I-line placement,
oracle results and that removing the PTE or patch store changes the observed
result. The target runs at 25 MHz, seed 175, with a 30000-cycle bound;
failure evidence is in `store-maint-soc.json`.

Warm reset with a pending store fill is covered by
`n2l_warm_reset_soc_stalls` (reset [DV](../reset/DV.md)): its dirty-eviction
phase requires an accepted, unreturned D fill owner and a queued MC writeback
at the actual request acceptance.

## x32 SDRAM interface coverage

The fixed 25 MHz x32 controller uses CL2/BL4, four DQM lanes, bank byte bits
`[25:24]`, row `[23:12]` (device A12 zero), column `[11:2]`, and byte lane
`[1:0]`. The G3 directed controller and composed MC pin oracle independently
check boundary columns/rows in every bank, distinct 32-bit beat placement,
all sixteen individual byte enables and alternating/full/zero masks. The
Python board-pin device observes four 32-bit beats with four masks; its
physically timed phase targets retain the correct half-period and delayed
phase/capture negative controls. Host oracle mutation checks retain beat,
mask, geometry and early-precharge rejection.

The model's halfword storage/backdoor and boot images remain compatible.
Boot-DMA pin, stored-image digest, queued MC, warm-reset and Linux-shell
oracles cover the widened compositions. The performance monitor derives bus
occupancy beats from `SDRAM_BURST_BEATS`, which is also part of the report's
source identity. Fast and Standard A/B compare IPC and fetch/fill latency at
the committed source; Quartus closure and physical boot/digest/donut evidence
remain separate acceptance gates.

## 100 MHz controller and IO verification

Issue #361 retains the 25 MHz MC, boot owner, CPU, cache/TQ and peripheral
contracts. The independent Python device derives -7 timing bounds in
nanoseconds and checks actual pins at the device acceptance edge, rather
than inferring commands from controller state. `n2l_sdram_fast_io` covers
all banks, row/column boundaries and all sixteen line byte lanes under load
and refresh. `n2l_sdram_fast_crossing` adds registered 4:1 request/credit/hold
views, warm intent at optional-refresh age, REINIT, and off-edge cold assertion
while a READ is in flight. It checks immediate safe IO/OE, no stale response,
CPU-synchronized release and phase startup before a new transaction.

`sdram_io_window.py` keeps the external ISSI/board [1.7,7.0] ns budget
separate from pad-to-D [1.4,4.0] ns propagation. These outward bounds cover
all 384 input transitions of fitted `09de996` (32 DQ pins, rise/fall, three
corners, setup/hold). Measured pad-to-D is [1.453,3.594] ns; FF-inclusive
TimeQuest data delay is [1.565,3.834] ns. The earlier assumed [2,5] ns
interval is superseded, not relabeled as measured evidence.

Beat zero is valid by READ +28 ns and beat one can change at READ +30.1 ns;
nominal capture remains +30 ns and line transfer +40 ns. Terminal FF timing
and clock-network/skew/uncertainty terms are checked separately: setup
terminal upper 0.250 ns, hold terminal lower 0.110 ns, signed setup clock
correction lower -1.010 ns and hold correction lower +0.190 ns. Their combined
setup guard is 1.260 ns and signed hold guard is -0.300 ns. Thus conservative
setup/hold margins are 0.740/0.400 ns, without any hold multicycle. Positive
terminal hold timing is not pad propagation; the signed hold guard accounts
for the actual timing-check aperture and clock relationship.

Reproduce the fit-envelope qualification with:

```sh
python3 -B -m src.nand2linux.tools.n2l_sdram_input_budget \
  --dq workdir/n2l-361-gate1/dq-delays.json \
  --timing workdir/n2l-361-gate1/timing-audit.json \
  --measured 09de996ec0263dbd6d13833800181fbca11c34e4 \
  --out workdir/evidence/fitted-input-envelope-proof.json
python3 -B -m unittest src.nand2linux.dv.memory.test_sdram_io_window \
  src.nand2linux.tools.tests.test_sdram_input_budget
```

The checker visits every pin/transition/corner/check, requires unchanged
13 ns setup and true next-beat 3 ns hold relationships, and verifies separate
pad, terminal and clock bounds. It rejects missing transitions, source/clock
drift, inconsistent terminal decomposition, hold relaxation, timing failure
and unconstrained paths. Register/clock corrections are derived from actual
STA slack and the independently reported data delay; their observed ranges
are setup[-1.001,-0.662] ns and hold[0.192,0.281] ns. They include skew,
uncertainty and pessimism removal rather than being added to the pad path.
Keeping the old max 5 ns would give conservative setup -0.260 ns and cannot
qualify; max 4 ns retains 0.406 ns over measured propagation maximum.

The Python pin campaign independently schedules latest validity and earliest
next-beat transition. Early capture, late/wrong-beat capture, insufficient
minimum propagation, wrong phase and excessive maximum propagation must
fail. At min 1.4 ns the next transition is 100 ps after nominal capture; the
cold assertion case suspends that obsolete read window only while reset is
asserted, preserving the exact clock phase and safe-output checks. Poison
before valid alone is insufficient. Future physical fits must requalify the
bounds; this proof does not independently declare the board gate accepted.

`n2l_boot_dma_fast_pin` runs the full serial manifest, CRC, stored-image
readback and release over the physical pin oracle, including the upper-chip
masked tail. Its device-edge-relative earliest transition is external1700 ps
plus shared `PAD_MIN_PS` (3100 ps); latest validity is external7000 ps plus
shared `PAD_MAX_PS` (11000 ps). The independent controller pin oracle uses
these same propagation bounds relative to its controller edge; device startup
phase is a separate quantity. `n2l_boot_dma_fast_soc` covers DMA read/write, first CPU retire,
warm reload, late engine readiness, and held drain witness. Warm host writes
are issued only after platform readiness, as required by the supervisor;
a stream of new instruction lines provides pending traffic after the cache
initialization sweeps. Legacy clock-profile campaigns remain separate.

The simulation-only SV device uses an automatic task frame for every delayed
beat. Its fast input delay exceeds the 10 ns beat period, so shared delayed
NBA temporaries cannot carry the transport values: each scheduled beat must
retain its own value until publication. Its 12 ns publication delay is a
digital functional stress, not the fitted physical propagation envelope.
Python pin timing remains independent of that composed model.

### Exact reset/SVA diagnostic admission

`n2l_sdram_fast_lint.v` is dedicated to #361. It admits only the exact
SYNCASYNCNET subjects and declaration paths recorded in its source. #362 adds
one subject per FAST SoC fixture family (`n2l_perf_fixture`,
`n2l_boot_dma_soc_fixture`, `n2l_halt_fixture`): the CPU-registered
`u_mc_crossing.response_reset`, which asynchronously resets the 421 response
FFs and disables the canonical assertions, as in the focused
`n2l_mc_response_reset` control. Relative
and absolute-path spellings name the same declarations. Existing controls
remain unchanged. Controller/IO/crossing state asserts reset asynchronously;
concurrent assertions observe that same reset in `disable iff`, preserving
the canonical assertion inclusion, sampling and severity. CPU release is
synchronized; the related fast domain retains the next-edge release timing
check. Fixture protocol/model uses of the external reset are synchronous
observations, while its release synchronizer asserts asynchronously.

Strict inventories are collected for every affected composition without the
new admission control, alongside controlled compile results. A controlled
compile is a qualified PASS with its admitted warning inventory; it is not
an uncontrolled zero-warning PASS. Admission guards bind control bytes,
source closure and target parameters, and reject a different reset subject,
changed declaration path, broadened match or unqualified composition.

`n2l_sdram_fast_capture_early` and `_late` run the unchanged physical pin
oracle against CAPTURE2/4 RTL profiles and require incorrect beat data. The
`n2l_sdram_fast_hold_negative` campaign keeps CAPTURE3 and maximum arrival
unchanged while reducing internal minimum propagation to1 ns: next-beat
change is0.3 ns before capture and the oracle rejects the line. These negative
budgets do not claim the placed hardware has that propagation.

The fast fixture's DV-only peer faults exercise an unowned response and two
reinit completions before aligned delivery. They deliberately trip the
unchanged `cross_response_owner` and `cross_reinit_overrun` concurrent
assertions. `n2l_memory_negative.py` accepts only the exact named $error/stop
pair with successful compilation and the observed nonzero test status;
warning, timeout, build failure or a different error cannot qualify. It
preserves severity and remains separate from the shared expected-$fatal
oracle. `n2l_sdram_crossing_stale_credit` withdraws fast peer readiness after
credit publication, proving one mailbox admission, stable retained payload,
no second credit, and one physical operation after readiness returns.

For structural checks, run the host compile gate before the bounded command:

```sh
setsid --wait timeout --signal=TERM --kill-after=10s 90s python3 -B src/nand2linux/tools/n2l_memory_crossing.py --elaborate --netlist workdir/memory-netlist.json --out workdir/memory-crossings.json
python3 -B -m unittest src.nand2linux.tools.tests.test_memory_crossing src.nand2linux.tools.tests.test_memory_negative src.nand2linux.tools.tests.test_sdram_fast_lint
```

The flattened AST lists every conservative product register pair, excluding
DV observation registers. It verifies registered request/next-edge sources,
request qualification through controller state capture and IO decode,
aligned hold writes, all fast-to-slow sources, CPU-domain MC state and exact
nonempty SDC collection membership. Request taint uses a least fixed point
so a dependency cycle cannot hide a raw request. Negative checks remove
qualifiers or hold enables, inject a bypass/new source, move the MC clock,
broaden source collections or add forbidden hold/clock-wide exceptions.
This structural check does not replace TimeQuest recovery/hold/setup or
actual post-fit register membership/IOE placement reports.

The device oracle checks power-up as a datasheet minimum (200 us), not an
exact cycle equality. The legacy programmed-profile witness separately
requires its first PRE at5000 cycles: at12.5 MHz that conservative profile
waits400 us, while the fast profile requires PRE at20000 fast cycles/200 us.

`n2l_sdram_crossing_held_view_error` places the first completion exactly at
an aligned hold load and the second at the next fast edge, before CPU
consumption. The pending hold view as well as the fast accumulator must
reject that second pulse. A pulse at the actual delivery edge can replace
the consumed view. Nominal warm STATUS polls check reset at their issue edge;
functional reset cancels the old bus epoch, while a poll completed entirely
in quiesce must still return ERROR.

### Fixed8+2 retained rank and consumer verification

The independent line-identity `BufferModel` in
[`pipeline_fetch_retention.py`](../../../../src/nand2linux/dv/performance/pipeline_fetch_retention.py)
owns the recency oracle used by the policy, ahead and redirect tests. It keeps
an ordered list of line identities and a FIFO of owed consumed offers, without
using RTL ranks or touch controls to calculate expected recency. Each observed
insertion must choose the first invalid slot or exact eligible LRU victim;
the existing redirect probe checks every valid next-state rank against list
position. Public instruction data, demand traffic and owner/TQ credit checks
remain separate. Pure oracle negatives reject a wrong victim, first-invalid tie
priority, reordered owed transfer, cold-as-MRU ranks and missing validity.

The full eight-slot ahead scenarios consume both offers in each order while a normal
fill owns insertion, then consume a retained line on the first transfer edge.
A warmed third next line also makes the original memory-prefetch answer as an
L1 hit while an earlier consumption remains owed; that selected hit owns
insertion, and each owed transfer must still complete.
The newer retained touch must win after the second owed transfer; all consumed
lines must remain available after a context redirect without a new demand.
Selected answers, Q2/Q3/after-answer promotion, cancellation, fence/reset and
context tests retain their existing independent data and ownership oracles.
The small and large set-pressure targets use nine unique congruent lines to
exceed both fixed-eight retention and L1 associativity. They explicitly require
a one-edge retained reuse before pressure, real repeated refill traffic under
pressure, every public PLRU victim/data assertion, and full post-fence refill.

The loader W receive-overflow stress uses the public integer PHY at four clocks
per bit with the unchanged 12.5 MHz consumer clock. `n2l_uart_exact_2m` additionally
qualifies 256 unique byte values distributed over four start phases at that integer rate,
checking exact received bytes and zero framing errors. The W header remains
spaced; payload, CRC, queued G, actual W/RX observed-OE phase, architectural
sticky-store/terminal path, no queued G execution and no framing error remain
strict. The original five-clock stimulus can fail to cause OE when fetch service
is faster; absence of OE establishes no after-OE behavior. Original five-clock
and corrected four-clock receipts are distinct inputs, never equivalence evidence.

## MC100 cache boundary verification

The source contract is [memory-clock crossing rules](../platform/memory-clock-domain.md#crossing-rules).
`n2l_mc_read_queue_2_registered` and `n2l_mc_read_queue_5_registered` reuse the
independent queue oracle for registered next-state candidates, promotion,
non-front removal, simultaneous enqueue/take, bounded demand bypass and reset.
`n2l_mc_cross_forward_capacity` and `n2l_mc_cross_fill_capacity` drive the public
CPU ports of the real MC/crossing composition. A held WRITE under backend
refresh-like backpressure, two full buffered lines and two queued same-channel
reads must deliver both exact IDs/payloads in order at distinct CPU edges,
retain both writes, and then drain. The checker compares CPU valid/published
ready to the actual qualified MC accept on every phase; inactive phases must
have no take, promotion or posted-write pulse. The ungated forwarding mutant
must fail the exact overrun assertion, never an unrelated error or timeout.

`n2l_mc_related_clock_contract` independently measures CPU/memory edge times,
reset release and the final-fast-phase indication in the FAST_MEMORY boot
fixture. Both clocks use one HDL schedule. Python observes exported CPU clocks
in a defined settled phase, drives before sampling and never adds a clock
driver in the fast profile. `n2l_mc_related_clock_negative` requires the oracle
to reject a wrong-phase clock mutant. Legacy profiles retain their external
CPU clock and original periods. Composed boot DMA, warm rearm/reset and stall
fault tests remain mandatory, as do pin-envelope and full stock-shell oracles.

MC transaction telemetry is exact on fast edges; cycle/occupancy banks and
latency timestamps remain in CPU units. End-to-end latency observes held CPU
responses. `n2l_perf_directed` independently compares pin commands, physical
MC grants and executed cache/translation programs. Final scoped regression,
seed221 Fast/Standard A/B and stock shell use a frozen measured source after
consolidated source review. Fit and board proof retain actual source/SOF
identity and the unrelaxed next-beat hold budget; simulation is separate.

The step(c) `n2l_mc_cross_preinit` public-port test admits fetch/fill IDs and a
serial auxiliary pulse before engine initialization, checks common-edge logical
takes, retains their addresses, and checks exactly one CPU-sampled payload per
owner after readiness. A separate preinit auxiliary is cold-aborted off the common
edge and must produce no later physical take or completion. Drain stays false
while logical or crossing work remains. `n2l_mc_cross_preinit_lost_negative` gates
away that serial pulse in the fixture and requires the independent shared-edge
checker to reject the missing take. `n2l_mc_cross_physical_negative` deliberately
asserts backend ready before initialization and must trip the concurrent ERROR
`mem_ctrl_physical_take_initialized`; raw failure is qualified only by the exact
assertion identity and matching stop, never by a generic nonzero exit.

The word-credit test records Q102's pre-edge advertised credit, the corresponding
Q103 post, and physical write address/mask/selected bytes in order. Unselected
bytes of a partial write are outside the payload contract. It requires all four
posted writes to reach SDRAM once and the complete composition to drain.

`n2l_mc_related_reset_boundaries` checks asynchronous cold abort at an off-edge
time, then shared CPU/memory reset release 1 ps before, after, and at a settled
coincident CPU edge. It checks the two actual CPU synchronizer edges, immediate
abort, no early release, and continued CPU functional hold before verified boot
ownership. The fixture's asynchronous reset models the button/PLL-lock-loss
abort class; it does not claim measured analog PLL recovery or physical
recovery/removal timing. Those remain all-corner timing gates.

`n2l_mc_cross_forward_channels` enqueues fetch/fill/serial auxiliary together at
the same common edge against two distinct full live WB lines and a refresh-held
WRITE. It checks immutable stalled device payload, independent return channels,
exact CPU-sampled IDs/data once per channel, subsequent WB write order/data/mask
and complete drain. It complements the two same-channel F0/F1 capacity witness;
it cannot substitute for forwarding/device overlap or phase-boundary tests.

Virtual simulation producers are qualified with actual-port halt/ack/resume,
MMIO read/write/error and asynchronous cold-abort checks. The off-phase negative
changes a real raw halt input at a falling edge; the short-held negative clears
a valid registered halt launch after only 5 ns. Only the exact source checker
exception qualifies these negatives, not a generic nonzero simulation exit.
Independent pre-edge retirement/response and commit scoreboards retain their
sampling points. All direct and dynamic driver/clear/reset paths are audited;
one adapter owns ordinary halt/host updates. Original falling-phase stimulus
and protected-base evidence retain their original identity. Matched performance
comparisons must bind the same qualified stimulus and initial state/phase, with
any baseline refresh recorded explicitly rather than relabelling old results.

The four `n2l_mc_virtual_*` targets use the performance SoC composition with
the halt, performance and fast-memory controls in that order. Their admission
binds the exact virtual-source Python module, individual oracle, parameters,
seed and cycle bound; they are not aliases of the legacy halt peer. The shared
fast-memory admission manifest covers their ordered source/header closure and
the three related-clock fixture targets, preserving each control's exact
file, reset subject, assertion sampling and severity.

Every canonical FAST SoC source list includes `n2l_memory_phase.sv` and
`n2l_mc_sdram_crossing.sv` after their owning SDRAM package. The admission
manifest binds these actual module sources and their header closure; a missing
module is a frontend failure. Ratio1 compositions elaborate out both instances.
Ratio1 source lists name `n2l_mc_crossing.sv` but not these two FAST-only
modules; the board QSF lists all three, so the QSF-only set names the two
FAST-only modules beside `n2l_sdram_crossing.sv`.

`n2l_mc_virtual_held_fill` holds backend backpressure by forcing the
controller `request_ready` and the crossing's registered
`status_q.fill_ready` low. Forcing the registered status bit, rather than
the combinational hold view, keeps Verilator from merging that whole view
into one forced net and reporting false CPU/D-cache feedback (UNOPTFLAT).
After release the bit stays low until the next view update: a conservative
stale denial that the TQ and crossing observe identically.

The FAST_MEMORY boot-DMA fixture uses the same phase-qualified Python source
model for its warm-command port, observing the exported common-schedule CPU
clock. It has no extra HDL warm-command transport register. Its DMA load,
verification, first retirement, committed warm ownership return, reload and
warm-failure recurrences retain their existing oracles. The ratio1 fixture
retains its external clock and original warm-command stimulus timing. The
virtual-source trace labels the warm launch/clear edges explicitly; AST reports
must retain this port as an external virtual source, rather than inventing a
physical CPU register for timing exceptions.


## MC50 bounded feasibility

The [controlling target](memory-clock-domain.md#mc50-feasibility) is
CPU/cache/TQ25, MC/owner50, controller/IO/device100. The first public-port
composition uses existing MC/crossing RTL, one MC arbitration register stage,
a related2:1 phase predictor, the MC50 request register and the new
controller-return accumulator/held view. Its oracle requires every physical
take to follow exactly one earlier MC handoff, occur at the first ready
controller edge after it, and carry the handed-off packet. The
`n2l_mc50_phase_negative` mutant drives the controller from the live,
unregistered request and must be rejected as an early, unhanded or repeated
take. The owner fixture accepts a take on any controller edge and lets a
handed-off request issue under quiesce. The HDL common schedule drives all clocks;
Python launches complete virtual CPU fields at rising+1ps, holds a full CPU
period, and samples one ps before each controller edge. The backend launches
abstract registered controller outputs at its prior edge+1ps. Neither model
qualifies primary-input/PLL skew or real SDRAM-pin timings.

`n2l_mc50_feasibility` checks measured40/20/10ns periods, actual CPU take versus
MC enqueue, actual MC take versus physical capture, queue admission before
engine readiness, all three response-channel IDs/payloads, off/on-alignment
10ns returns with an independently predicted held-view delivery edge, selected
WB bytes after a legal preaccept posted merge, exactly-once completion and drain.
`n2l_mc50_phase_negative` introduces an actual off-phase physical valid;
`n2l_mc50_pulse_negative` drops an actual controller return. Each must be
rejected by its specific independent protocol oracle; timeout or a generic
failure does not qualify a negative. Further reset-release/PLL-lock-loss,
warm-safe ageing, forwarding-capacity, physical pin-model and boot-DMA checks
remain separate mandatory gates before MC50 acceptance.

The focused closure adds only these exact SYNCASYNCNET subjects in
`n2l_mc50_lint.v`, each confined to its owning source and this fixture hierarchy:

| Owning RTL | Exact subject | Diagnostic disposition |
| --- | --- | --- |
| `n2l_mc_sdram_crossing.sv` | `n2l_mc50_feasibility_fixture.u_engine_crossing.rst` | Async reset of read-active/pending/held macros; the reported sync use is concurrent ERROR `disable iff(rst)` |
| `n2l_memory_phase.sv` | `n2l_mc50_feasibility_fixture.u_engine_crossing.u_phase.rst` | Async reset of phase macros; sync use is concurrent ERROR `memory_phase_prediction` reset disable |
| `n2l_memory_phase.sv` | `n2l_mc50_feasibility_fixture.u_cpu_mc_phase.rst` | Same phase reset semantics in the CPU-to-MC instance |

Each exact subject was warning-fatal in the initial receipt. These assertions
retain canonical inclusion, pre-edge sampling, ERROR severity and cold reset;
no assertion/reset behavior was rewritten to avoid the warning. The diagnostic
identifies intentional assertion reset sampling, not a new synchronous reset
register. No other warning or hierarchy is waived. Synthesis/native warnings
and actual reset setup/hold/recovery/removal are independently inventoried;
this DV control grants no timing exception. The protected base inherited
#365/#381/#203/#383 failures remain explicit and unmodified.


The real warm recurrence composition has four separately inventoried
SYNCASYNCNET reset subjects in `n2l_mc50_warm_lint.v`:
`n2l_mc50_warm_fixture.u_boundary.rst` (`n2l_mc_sdram_crossing.sv`),
`n2l_mc50_warm_fixture.u_boundary.u_phase.rst` (`n2l_memory_phase.sv`),
`n2l_mc50_warm_fixture.u_ctrl.rst` (`n2l_sdram_ctrl.sv`), and
`n2l_mc50_warm_fixture.u_mailbox.rst` (`n2l_sdram_crossing.sv`). Each warning's
reported synchronous use is the unchanged canonical concurrent ERROR reset
disable; asynchronous use is its canonical cold-reset macro. Controls name
only those actual source/hierarchy subjects. Empty-pin warnings in the initial
fixture were fixed by explicit observed/unused projections, not waived. Final
composed source identities must be reconstructed; these controls do not exempt
other callers, weaken assertions, prove reset recovery or qualify SDC.


The owner fixture independently binds actual `n2l_boot_sdram_mux.dma_write_complete`
and pending/owner/drain flags to physically accepted writes and the abstract
backend's completion, including two serialized writes, one held read, aligned
verified release, committed warm rearm and off-MC-edge cold abort. It adds four
exact SYNCASYNCNET subjects in `n2l_mc50_owner_lint.v`:
`n2l_mc50_owner_fixture.u_boundary.rst` (`n2l_mc_sdram_crossing.sv`),
`n2l_mc50_owner_fixture.u_boundary.u_phase.rst` (`n2l_memory_phase.sv`),
`n2l_mc50_owner_fixture.u_mailbox.rst` (`n2l_sdram_crossing.sv`) and
`n2l_mc50_owner_fixture.u_cpu_phase.rst` (`n2l_memory_phase.sv`). Every initial
warning reported async canonical reset and concurrent ERROR assertion reset
sampling; controls preserve inclusion, severity and sampling and name only
these actual source/hierarchy subjects. Physical reset/STA remains separate.

MC and boot WRITE completion must not consume a stale preaccept idle
publication. Aligned idle publishes `ctrl_idle && !physical_take`; combined
cache/owner drain includes controller-boundary held/read/pulse/engine occupancy.
The data fixture observes actual MC `write_done`, inflight-WRITE ownership and
combined drain versus accepted backend writes, and checks a simultaneous
posted word/new-WB-head removal produces the old accepted full mask followed
by the retained partial mask, with exact selected bytes and eventual progress.
No extra state/arbitration stage or request snapshot implements this fix.

### MC50 parked-empty drain qualification

The [owning drain/status contract](MAS.md#mc50-target-boundary-and-safety-control)
distinguishes operational IDLE, transient registered controller100 safe
permission and application-empty status decoded from actual registered SAFE_HOLD. The composed CPU25/MC50/controller100 proof must retain the canonical
warm-commit ERROR and complete boot handoff, readback, warm REINIT and aligned
owner rearm. Check pre-edge old values separately from settled publications;
accepting SAFE_HOLD drain must not turn a newly published credit into same-edge
CPU consumption. Near mandatory refresh, exercise the latest legal sampled
offer and its next alignment opportunity, retaining margin10 and checking
actual controller phase/age/pin commands at physical commit.

An independent occupancy oracle tracks presented requests, accepted reads,
undelivered controller responses and held CPU/MC responses. Deliberately stale
parked credit must not claim drained for each occupied class; a false busy/owed
drain claim must be rejected by this oracle even if an implementation predicate
would assert it. Reuse physical accepted-WRITE/backend-completion checking to
prove that operational idle and write_done/boot DMA completion remain unchanged.
The latest-offer fixture must include the REAL n2l_mc_crossing CPU drain-view
register, check pre-edge reset_commit against that OLD published drain, and
observe offer withdrawal while parked_empty stays valid. It must reject stale
or occupied commit using independent controller phase/age/ownership checks.
Cold abort and WAIT/REFRESH/REINIT phases exclude parked_empty; mandatory
refresh leaves SAFE_HOLD for WAIT after its command edge. A bare parked
flag or transient offer cannot serve as persistent idle. Native rawCLOCK50 phase, reset and
allcorner endpoint timing remain separate obligations.

MC50 warm-rearm status sampling retains CPU PRE-edge checks. Start the deadline
at the first CPU PRE observation of supervisor READY; permit at most ONE CPU
period for aligned boot-status visibility, derived from the registered warm
control and old-value aligned boot view. Require CPU-run low, functional reset
held, DMA-drained high, no fault, idle/ready coherence, DMA owner with no pending
operation and no residual epoch/release control by that deadline. Throughout
the visibility interval require no early CPU release, unsolicited response or
physical operation. A delayed or missing publication mutant must fail exactly
at this next-CPU-PRE deadline; an early release mutant must fail immediately.
Keep initial accepted-DMA exact-once read/write scoreboards, the40000 functional
budget and every canonical assertion. Settled reads explain publications but
never replace the CPU PRE acceptance/status oracle.

### Response-bank clock ownership verification

The [CPU response-bank contract](memory-clock-domain.md#cpu-response-bank-ownership)
requires the same pre-edge response bytes/ID/address and CPU-cycle delivery
before and after response-only ownership changes. Focused crossing checks cover
pending/live return phases, channel reservations retained through actual CPU
delivery, old credit, held occupancy and phase negatives. Composed warm/data,
latest legal offer and occupied-return cases retain canonical assertions and
functional bounds. Functional reset producers are registered CPU levels held
through a CPU edge (SoC functional_control_q; direct fixture constant0), while
cold assertion may abort off-edge. Native proof separately covers MC-to-CPU
response capture and CPU-to-MC old-valid hold with actual skew; simulation
common edges cannot prove physical hold or reset recovery/removal.

`n2l_mc_response_reset` drives the functional source through a CPU FF and checks
all 421 public response bits, masked status/credits, old delivery, registered
release and off-edge cold abort. Its stale-publication negative must fail the
independent zero oracle. The fixture-specific `response_reset` SYNCASYNCNET
control covers only the approved asynchronous FF reset and canonical assertion
disable alias; inclusion, sampling and ERROR severity stay unchanged. Every
new functional recovery/removal pair remains a native timing obligation.

FAST pin equivalence covers all sequencer phases and same-edge capture points,
including write PRECHARGE's NOP bank update, MODE's initialization mask, all
accepted WRITE beats and immutable payload, live pre-accept posted merges,
read, refresh, quiesce/REINIT and cold abort. The independent pin device oracle
retains the accepted command timestamps and both pad setup/next-beat hold
envelopes. Normal CPU response publication and controller capture latency must
remain unchanged; no extra request or pin stage is admitted.
