# DE10-Lite verification plan

> **Retained board page (#73 cacheless implementation): historical, verification-only (#102).** The canonical DE10-Lite board composition of the single `n2l_` implementation is owned by [`platform/HAS.md`](../platform/HAS.md), [`platform/MAS.md`](../platform/MAS.md) and [`platform/DV.md`](../platform/DV.md); the contracts below are kept for the retained oracles under `src/nand2linux/dv/retained/` and their obligation rows in `src/nand2linux/cfg/consolidation_map.json`. No native or physical acceptance of the canonical board is implied here.

The cacheless targets and fixtures named below are historical and retired at
C4, not current runnable instructions. The consolidation map records their
scoped executed successors. This page preserves the original contracts and
does not reattribute old execution or physical evidence to current sources.

Every new focused target is asserted, warning-clean, at most 2 million clocks
and 120 seconds. At most two compiler jobs and one simulator may run. The
firstmate schedules shell/Quartus/physical work separately.

`n2l_loader_display` is a focused public UART discriminator with the production
ROM (12,500,000-cycle timeout) and matching ELF, without a firmware rebuild.
Its DV-only wrapper enables DISPLAY on the unchanged board system, with aligned
12.5 MHz SoC and 25 MHz pixel clocks. Three simulation reset sessions send only
P/B25/P. B starts after the complete initial identity stop bit with zero delay,
one nominal control character, or 1 ms; initial RX phases differ and 115200
framing uses fractional bit boundaries rather than exactly 108 SoC clocks.
The old-rate ACK must precede a 10 ms guard and a 500 kbaud P identity.
Archive public RX/TX edges and unique ELF-attributed retired command/parameter
reads, drain LCR/divisor accesses and error paths. Require two parameter pops,
three command pops and three completed drain register sequences per session,
without OE, timeout, trap, jump or SDRAM payload traffic. The aggregate remains
seed85, two million SoC clocks/120 seconds, two compile jobs and one simulator.
This isolates digital product composition; it neither models Windows/USB
reconfiguration nor identifies a physical NAK02 cause. The existing loader
target retains its DISPLAY=0, shortened-timeout/deep-protocol scope.

The owner-approved board profile is12.5 MHz: board/SDRAM target metadata and
pin-model clock periods must agree, while fixed-memory/core compatibility
fixtures retain25 MHz. PLL structural checks require divide-by-four and a
40000 ps SDRAM phase; portable divider DV checks80 ns periods/40 ns phase.
Board ROM/DTB manifests bind12.5 MHz,12500000-cycle production timeout and
108/25 UART divisors. Board DT uses12500000 timebase/200000000 UART clock;
the original flat template and its25 MHz software image remain unchanged.

Loader overrun verification preserves an old-ROM public-pin R-reply/queued-G
negative, then requires corrected recovery without handoff or extra SDRAM
writes, rejection of G before and after clean P, fresh certificates and a
positive final handoff. Existing five parser negatives remain in that run.
Separate P/B/G/V late-event cases use compiled production C with scripted MMIO
as complementary control-flow evidence. The generated workdir copy substitutes
UART reads/writes, the cycle counter and terminal park exits; production has no
test hooks. This harness does not prove pin timing. Public-pin timing records
must bound the empty-FIFO capacity of short final-drain windows before any
late-event wire coverage is deemed unreachable; earlier R overflow is not
labelled as late G/B coverage.

The short-V diagnostic uses 52 verified bytes, queues 15 bytes during V,
waits for the public V ACK, then sends two more unpaced bytes. FIFO depth16
leaves exactly one slot after the header has been consumed. Exact-ELF public
retirement attribution must uniquely prove certificate store < ACK < first
OE observation < certificate invalidation, with no next command pop between
certificate and OE. This excludes a queued P as the cause of invalidation.
Record header/body pops, every RX frame, ACK and attributed store cycles;
arrival-minus-retirement occupancy is an explicitly labelled estimate, not
an internal FIFO probe. Require one V command pop and twelve body pops before
ACK, accounting for the 15-byte residue. It then
requires no residue dispatch, rejected G, quiet recovery and newly verified
handoff. A separate 256-byte V case requires NAK before certificate install;
the two timing cases are not interchangeable. P-reply injection pre-fills the
FIFO without overflow during R, then overflows it after P begins replying.
Record firmware ELF/source identity with public retirement PCs to attribute
certificate install/invalidation and the OE branch, rather than reading
hidden firmware variables.

B's public-pin case pre-fills sixteen RX bytes behind R, sends two additional
frames after B's command-byte read retires, waits for public ACK, then sends
the remaining six. Exact-ELF attribution requires both parameter pops before
ACK and accounts for fifteen residual bytes (16 + 2 arrivals - 3 pops).
Record every frame, pop, ACK, LSR read, OE observation, invalidation and park;
arrival-minus-retirement occupancy is an estimate, not an internal FIFO probe.
Require ACK < OE observation < invalidation < explicit uncertain-reply park,
no following command pop, no inlined divisor entry/store after B dispatch, no
reply to another P and no new SDRAM write. Public G ACK-to-payload and B
ACK-to-new-rate-confirmation measurements bound only initially empty FIFO
windows. They do not prove that arbitrary prequeued G/B traffic cannot cause
late OE. Direct late-G fault injection remains complementary C/MMIO evidence;
the public R-to-queued-G case proves the separate stale-certificate failure.

The atomic wait unit covers all nine AMOs at three independent READ/MODIFY/
completion wait lengths, sign-boundary and equality operands, and exact read/
write counts. The CPU blocking test reuses the independently asserted ISA/AMO
vectors; the fixed extensions test preserves wait-inactive negatives. ADD-only
wait evidence is not the every-AMO matrix.

The complementary C harness is explicitly launched (never by Python discovery):

```text
python3 src/nand2linux/dv/fpga/run_loader_mmio.py --run --output workdir/issue73/mmio-fresh
```

It requires a fresh output, bounds each serial GCC invocation at 30 seconds and
each of eleven cases at 5 seconds, and records original/generated source hashes,
substitution counts, commands and logs. Cases cover clean G/B; P pre-dispatch
and reply faults; B pre-ACK, post-ACK and final guard faults; G post-ACK and
final guard faults; V pre-certificate and post-ACK faults. A terminal park is
converted to a harness exit solely so its poisoned state/divisor can be checked.
For G/B final guards, the scripted UART records a clean trailing drain LSR read
after the divisor-derived guard interval, then injects OE on the next LSR read.
The read-order witness must show no prior OE and the old control divisor.
Two generated negative controls replace only the respective final fresh status
call with cached flags. G must fail the missing-read witness; B must fail when
it changes divisor before observing the fault. Their sources, compiler commands,
expected assertion failures and hashes are retained separately. This verifies
control-flow sensitivity, not physical UART event reachability.

| Boundary | Required public-port oracle |
| --- | --- |
| CPU/blocking adapter | Distinct identical stores; byte/halfword lanes; concurrent I/D ownership; delayed completion and held data; same/different-address redirect, debug-PC reset, halt/drain and reset cancellation. Cancel before acceptance, in flight, and coincident with response; next-epoch request held across late completion; accepted D stores survive I cancellation exactly once. |
| AMO/LRSC | Every AMO operator against independent arithmetic; LR/SC success/failure, reservation invalidation and load/store latency; no stale operand or duplicate store. |
| Sv32 | Two-level and megapage walks with separate delays at each PTE; permission/access faults; redirect while walking; no retry livelock or stale PTE. |
| Load-use | Immediate arithmetic, branch and store consumers of delayed loads; signed byte/halfword and lane boundaries. |
| SDRAM pins | 2500-clock startup, eight refreshes, BL8/CL2 MRS, row/bank boundaries, all eight nonrepeating beats, every byte mask, refresh deadlines under contention, reset cancellation. |
| Read phase | Board model drives first beat at device n+CL-1; correct CL-1 controller passes. Wrong capture must mismatch a nonrepeating pattern. Separately label historical one-cycle-late model with CL capture. |
| ROM/loader | Reset executes synchronous ROM before SDRAM ready with local stack; public UART loads original payload, independently reads bytes, rejects CRC/truncation/ranges, poisons G, and verifies handoff signature. |
| Board memory ROM (`n2l_board_memory_contract`) | Public-port oracle over the production `n2l_board_memory` with the tracked common `rom_4096x32.hex` as its declared runtime input: directed ROM addresses (first, last and nonconsecutive interior words, not all 4096) against the parsed image with the documented response edge contract, a request held while busy is not re-accepted, workspace lanes read back, reset flushes an in-flight request, and the ROM answers before SDRAM initialization completes. |
| Host/structural | Source/pin/clock closure; correct 12.5 MHz board timebase/divisors; help/dry-run/unit and output confinement; no hardware access. |
| Native acceptance | **Retired (#102 R0):** the retained contract `cfg/fit_acceptance.json` was removed with the retained Quartus profile (never built here); `n2l_fit_accept.py` accepts only the single implementation's contract [`cfg/cached/fit_acceptance.json`](../../../../src/nand2linux/cfg/fit_acceptance.json) and refuses the `retained` selector. Historical statement of the retired contract: 21 explicit M9K RAM rows / 48 M9Ks, map parameter sets, five exact clocks, 45 `sta.summary` tuples, per-pad SDRAM/pixel paths and 32 same-index frame-Gray pairs at three corners, applied SDC values, clock transfers, the four documented `check_timing` subjects, zero UCP/ignored, and mandatory snapshot/run-record provenance. Unit tests use synthetic report fixtures rendered from the contract plus adversaries; historical reports are not acceptance. |
| DMA-enabled native fit | The current [fit contract](../../../../src/nand2linux/cfg/fit_acceptance.json) requires `BOOT_DMA_ENABLE=1` in the staged QSF and mapped top, all 33 exact RAM rows / 113 M9Ks (including the DMA payload RAM), and the boot-owner removal source at every corner. The acceptor must still reject wrong geometry, map parameters, top parameter, reset paths, timing, generated-header binding, snapshot and owned phase/report provenance. The synthetic fixture and adversaries exercise these gates; the completed compile without a contemporaneous owned run record is not a native PASS. |

Retain #60 fixed-memory privileged, atomic and halt regressions. Reuse evidence
only for unchanged inputs; required shell rerun is 200M clocks/1800 seconds
and must be scheduled. Record exact-head commands, versions, seeds and logs
in the MR. No simulation result is a Quartus or physical PASS.

Focused atomic/MMU unit fixtures include `n2l_pkg` through
`n2l_unit_package.sv`. Only UNUSEDPARAM on that package's unused CPU/device
constant declarations is exempt: a unit intentionally consumes a subset of
the full platform package. Unit RTL, ports, state and all other diagnostics
remain warning-fatal. Full CPU targets compile the ordinary package directly.

The board-system reset port and its board-top DRAM_CS_N alias have a scoped
SYNCASYNCNET exception: the board
synchronizes deassertion to this clock; CPU state consumes it synchronously,
while the common RX synchronizer also uses asynchronous assertion. These are
intentional compatible reset consumers, not an unsynchronized data crossing.

`n2l_sdram_phase` uses the board-default CL-1 capture and checks both device
models. `n2l_sdram_historical` is a DV-only wrapper selecting CL capture: it
must match the delayed historical model and mismatch the board model on the
same nonrepeating eight-beat pattern. The historical wrapper is excluded from
the synthesis source list. This two-by-two comparison makes a model's extra
cycle visible rather than using it to bless an incorrect physical offset.

## Reproduction

With the pinned GCC, binutils, DTC and Verilator on PATH, prepare the original
test payload and shortened-timeout ROM entirely from this checkout:

```text
python3 src/nand2linux/tools/n2l_boot.py --build --test-payload --timeout-cycles 25000 --output workdir/cocotb/n2l_loader/test
python3 tools/build/build.py test n2l_loader
python3 tools/build/build.py test n2l_blocking_cpu
python3 tools/build/build.py test n2l_atomic_wait
python3 tools/build/build.py test n2l_mmu_wait
python3 tools/build/build.py test n2l_sdram_phase
python3 tools/build/build.py test n2l_sdram_historical
python3 -m unittest discover -s src/nand2linux/tools/tests
```

Select an installed Verilator explicitly with `--verilator` if needed. No
software or HDL preparation command reads the donor checkout. Archive each
run's source/ROM manifest, logs and XML before rerunning the same target.
The ordinary boot build without DV options produces the distinct production
ROM for separately scheduled synthesis; the shortened timeout is never board
evidence.
