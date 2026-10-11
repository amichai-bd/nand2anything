# PMON verification

The [HAS](HAS.md) is the oracle for counter semantics and producer acceptance.
The [software contract](SOFTWARE.md) owns coherent SBI/Linux group boundaries,
RV32 reads, error handling and perf measurement APIs.
All generated logs and result XML live beneath the worktree `workdir/`.
Focused tests use Verilator assertions, Python/cocotb, seed 101 (MMU seed 102),
25 MHz simulation clock and explicit cycle/wall bounds. This clock is not the
current physical 12.5 MHz profile. No simulation result proves physical timing.

| Layer | Independent checks |
| --- | --- |
| CSR bank | Every selector with one-hot and unrelated-bit stimulation, all four slots, held and consecutive events, overlaps, invalid selectors, masks, RMW, reset, carry/wrap, per-counter half-write priority, old-control stop/resume edge and coherent stopped group reads |
| Discovery/permission | OpenSBI write/read/restore discovery including absent slots, full-width halves, M/S/U aliases, permission denial, read-only writes and absent optional-extension CSRs |
| Real core | Known instruction stream and retirement trace; precise fixed counting and CSR ordering; programmable nontrap retirement semantics, accepted redirects/holds, five refused data admissions, atomic result, synchronous trap and timer interrupt |
| Caches | Cold/warm demand requests, accepted misses/refills, dirty writeback, held requests, prefetch and I/D distinction; public-traffic I-owner pressure with TQ occupancy, legal-zero legacy queue event and returned instruction checks; D-fill refusal with two ready-admitted cold stores, token-only refusal negatives, exact public fill/return identities and fixed-latency counts, plus independent stored-data/untouched-word reads; no ready-low-as-fill oracle |
| MMU | Known root/leaf responses, logical access once across two PTE retries, hit after fill, flush/new epoch, fault and redirected fetch restart |
| Memory controller | Per-owner accepted requests, refusal cycles, in-flight read service and pending writes through public handshakes |

Bank target `n2l_pmon_csr` and MMU target `n2l_pmon_mmu` use the shared builder,
with `--workdir workdir/pmon/build` before `test <target>` and explicit
`--verilator` for the installed executable. Producer tests exercise actual RTL
observation outputs. A synthetic event-bank test alone does not prove wiring or
cache/TLB event meaning. Existing canonical CSR/trap, MMU epoch, G2 cache,
memory-controller, ideal-memory performance and SoC consumer regressions remain
required at the final exact source. Record exact commands, seed, source SHA,
warning applicability, duration and result; do not replace these checks with
recorded source hashes of other sources.

CSR-only compilation omits CPU/cache/peripheral consumers of package constants;
its exact file/message UNUSEDPARAM dispositions are safe because those constants
have no consumer in this composition. The CSR uses only retirement trap/write
fields, leaving payload fields unused; the shared MMIO helper omits unrelated
request fields. The target-local lint file lists those exact unused diagnostics;
width, latch, connectivity, ordering and assertion warnings remain fatal.

The direct cache fixtures bind the actual late-response platform memory contract
(`ram_resp_same_cycle=0`). Exposing that configuration as an unconstrained input
created a flattened packed-vector combinational warning; fixing the fixture
contract removes it without a warning waiver. Their exact unused package/field
dispositions describe omitted CPU/peripheral and opposite-cache consumers.
MMU and memory-controller lint files also enumerate the ten unused mailbox
constants introduced in the baseline package; no mailbox exists in those fixtures.

PMON core and cache targets use their own exact composition lint controls; they
do not acquire membership in the existing performance or full-platform halt
control scopes. The I-wrapper unused fields are the same exact dispositions
as the existing halt composition. `n2l_pmon_control` exercises control producers;
`n2l_pmon_icache_queue` checks that legal two-owner admission leaves at least
two TQ entries free and that legacy ICACHE_QUEUE_BLOCKED stays zero. It separately
retains owner-credit refusal observations and verifies returned instructions.
The earlier positive TQ-pressure witness belongs to the preserved baseline; it
is not reachable through the current two-owner policy. Do not force internal
occupancy or relabel owner pressure as the TQ event.

`n2l_pmon_dcache_fill` counts known fill-refused RAM demand cycles through
early miss, requested, outstanding and buffered phases. It exercises qualified
PTE and atomic-warm lookups during that backlog and checks idle, non-RAM, bypass,
initialization and pure warm-match-only refusal as negatives. Overlapping fill
causes count once per sampled edge. The test checks cached store data separately
from the event count. With concurrent stores, an ordinary lookup after the
miss-response edge is an explicit ready-high/event-zero case despite the
outstanding fill. Under [back-to-back admission](../platform/MAS.md#back-to-back-admission)
the two edges before the fill request (the store in Q103, then its quota-safe
miss in Q104) also admit and count nothing. PTE/atomic lookups supply the positive sustained refusal
cases. Each 12-cycle fill episode has ten counted edges; two episodes total
20. These expected counts come from scheduled request classes and public
fill timing, not from reading ready-low or the event itself.

The cache driver compares IFETCH_WAIT and DATA_HOLD on every active edge with
public fetch request/ready and data-hold outputs, respectively. Cold requests
must exercise positive duration; warm and idle traffic check the zero cases.

WALK_ACTIVE must include each PTE response-alignment wait edge. The retry
sequence checks a root retry, leaf retry and successful two-level walk as
separate attempts, including both wait states and the decode cycle after
each registered PTE where visited (3 + 6 + 7 = 16 active cycles). Count
active cycles independently from PTE retry occurrences and logical TLB
misses; IDLE is the negative case.


The `n2l_pmon_icache_queue` campaign retains its 3000 seeded redirected demands,
variable one-to-nine-edge memory delays and independent returned-word checks.
Under the two lifetime-owner bound, it requires event 27 to stay exactly zero
and the four-entry TQ to retain at least two free entries. The accepted-identity
ledger independently limits live owners to two and original speculation to one.
A separate required witness records an unrelated public demand waiting while
two pre-edge owners remain reserved, with no new cache acceptance; this is
owner-credit pressure, not event 27. Full traces retain terminal-edge ownership
and channel transitions.

## Donut Linux counter policy

`test_donut_metrics` compiles the actual single-file source with a mocked syscall
boundary. It requires CPU0/all-task selection, zero privilege exclusions, pinned
exclusive grouping, exact `perf.h` embedding, ratio-of-sums and previous-completed-
frame display. Negative cases cover missing capability, EACCES, partial group
allocation, ENABLE/DISABLE failure, short/duplicate-ID reads, multiplexed/zero
samples and revoked health/access; descriptors close once and no further
measurement or raw-CSR fallback occurs. Timing failures remain independent.

`n2l_donut_check.py` is the bounded integration check. It uses the existing
`n2l_perf_linux` Verilator composition and an unchanged qualified shell snapshot.
It validates the image/phase/workload identity, full index membership, memory
hash, state metadata, generated restore-stub bytes and architectural continuity.
A separate restored pre-PMU window observes the real `CSRWI scounteren,2`
retirement at pinned Linux PC `0xc01fc8a0`, requires supervisor privilege and
no trap, and checks the before/after enable/inhibit masks. The main check
finishes the canonical shell oracle, then transfers two SDK-built
single-source ELFs through the public UART as compressed base64 and checks their
SHA256 in the guest. It never patches the snapshot, rootfs, kernel or firmware.
The decoder starts before the payload, consuming canonical lines of at most
240 base64 characters; a final newline and one VEOF end only that reader.
The sustained sender derives its minimum byte spacing from the restored divisor
and framing and checks the fixture's live bit period: divisor 14 times prescale
16 gives 224 clocks/bit, and 8N1 gives 2,240 clocks/character at the default
25 MHz. It mirrors `n2l_pkg::uart16550_char_bits_of`; the short shell gate's
1,000-cycle injection interval is insufficient for sustained uploads. After
every injected byte it reads the documented side-effect-free UART diagnostic
word (+8) and rejects the first RX-drop or PHY-frame-error change. It honors
XOFF/XON and fails after a 20M-cycle uninterrupted pause or the whole-guest
limit (200M cycles by default). `--max-cycles` accepts a positive decimal integer
up to 400M; `--timeout` is independently bounded to 1..21,600 seconds, default
7,200. The selected limits are recorded, never extended during a run. Progress
is logged every 1,024 transmitted bytes, at flow-control arrivals, and every 5M
cycles while waiting for a command. Guest terminal mode remains canonical with software input
flow control enabled and is restored on success. No large shell heredoc is
buffered. Native PTY tests hold the decoder while filling 3,856 of 4,096 input
bytes, explicitly emit TCIOFF/TCION at fixture watermarks, and require sender
pause/resume, exact decoded SHA, shell prompt after EOF, malformed-input failure,
wrong-SHA rejection and a missing-XON timeout. This host protocol proof is
separate from actual guest UART/hash and privilege evidence.
The `uart_transport` testcase uses this same sender for bounded deterministic
raw `cat` and base64 controls. It checks restored continuity, exact guest byte
counts and SHA256, and records transmitted hashes/counts, line/EOF boundaries,
modeled flow-control arrival cycles and diagnostic counters even on failure.
Its 384-byte source creates 407 gzip bytes; larger controls span the 4 KiB TTY
watermark. Transport controls do not claim the Donut or privilege assertions.
The 4,608-byte source control on `ad6222de` passed raw 6,202-byte and decoded
4,631-byte wc/SHA checks in 66,597,956 cycles with zero RX/PHY errors. It required
no XOFF/XON; repeated forced-pause coverage remains the separate native PTY test.
A prior 1,000-cycle control lost an RX FIFO byte before base64 was involved;
that failure and the earlier truncated full upload remain failed evidence.

```sh
python3 -m unittest src.nand2linux.tools.tests.test_terminal_demos \
  src.nand2linux.tools.tests.test_donut_metrics \
  src.nand2linux.tools.tests.test_donut_renderer \
  src.nand2linux.tools.tests.test_donut_check \
  src.nand2linux.tools.tests.test_donut_uart
MAKEFLAGS='OPT_FAST=-O3' python3 src/nand2linux/tools/n2l_donut_check.py \
  --sdk <qualified-adapter-manifest.json> --snapshots <qualified-snapshots> \
  --images <qualified-shell-images> --vmlinux <matching-vmlinux> \
  --out workdir/donut-linux --seed 212 --max-cycles 400000000 --timeout 21600
```

The full-proof budget uses the unchanged two ELF payloads (39,499 UART bytes
including EOF, 88.48M minimum character cycles) and measured control costs:
8.14M setup, 20.74M base64 receiver/transfer for 6,203 transmitted bytes, and
3.78M byte-count/SHA check. Conservatively scaling the whole receiver cost to
both payloads budgets about 133M cycles, including fixed costs more than twice;
reserve 40M for two decompress/chmod/SHA commands and 80M for the remaining
shell, policy and probe work. Five full-density renders are budgeted at 100M:
the existing 768-point isolated-core current-renderer sample (231,083 cycles on
the original divider) projects about 49.3M for five 32,768-point frames, doubled
for pose, Linux and memory effects. This is a planning projection, not measured
Linux render performance. The resulting roughly 353M estimate has 47M margin
within the explicit 400M cap. At the control's observed throughput the cap is
about five hours, within the independent six-hour wall bound. The final receipt
must report actual costs and failures; neither bound is a success criterion.

The guest run requires two numeric HUD IPC observations from actual Donut after
its initial `N/A` frame. `counter_access.c` separately catches SIGILL for all
four cycle/instret halves and both counter-enable CSRs. A child process drops to
UID/GID65534, confirms CPU0 perf is denied by Linux, and executes Donut again,
which must render `N/A` without error. Pre/post architectural captures require
`mcounteren=0x7f`, `scounteren=0x2`, `mcountinhibit=0x7d`; the user-access and perf
permission sysctls and coherent health flag must stay unchanged. No other work
is intentionally run concurrently in the guest. The three normal frames have
no added sleep; output is redirected to a guest file and only HUD lines are
returned to keep UART cost bounded. Geometry/frame/output invariants remain
owned by the native terminal/renderer suites.

A matching stamped simulator may be reused with `--build-dir`; mismatch is
refused. SDK and image recovery require their verified retained artifacts.
The result records build source/ELF/SDK hashes, upload checks, restore and policy
evidence, displayed IPC, cycles, wall time and peak RSS. These are simulation
results, not a physical-board or whole-image requalification claim.

### Source-qualified runtime-capture integration

The current performance build qualification explicitly admits both counter
entrypoints and their selected DV modules through its authoritative runtime
closure. An arbitrary script below `workdir/` is not a qualified caller: do
not hide its `__main__`, retrofit a stamp, or validate only a different CLI in
a subprocess. A changed closure requires a fresh normal build qualification.

A successful full Donut checker exports `capture241-manifest.json`, binding
the accepted result, exact ELF identities and authentic memory/state/console
capture. Failed or incomplete runs do not export an accepted runtime manifest.
`n2l_counter_integration.py` consumes that manifest with an explicit expected
SHA256, requires both original stages to have passed at clean source, verifies
all capture/input hashes and exact current ELF-source identity, and invokes
the unchanged current `check_build` guard. It is a separate source-bound
integration check, never a relabelled full-upload result or calibration window.
It writes a new restore stub through the existing architectural restore API;
it does not edit captured memory/state or a qualified calibration index.
Both full-upload and restored-integration SHA commands print an explicit
leading newline. An interactive prompt may finish after the command reply's
starting offset; without the delimiter it would prefix the first digest.
The parser remains anchored to complete digest/path lines and rejects missing,
duplicate, wrong-path or wrong-value hashes. Native tests reproduce the actual
late-prompt transcript and exercise the shared command through a real host shell.

```sh
python3 src/nand2linux/tools/n2l_counter_integration.py \
  --accepted-run <completed-full-run> \
  --capture-manifest <completed-full-run>/capture241-manifest.json \
  --manifest-sha256 <verified-manifest-SHA256> --build-dir <current-qualified-model> \
  --out workdir/counter-integration --seed 212
```

Capture241 precedes the full run's final policy readback and terminal-mode
restoration. The saved shell variable `n2l_tty` still owns the original mode;
the restored terminal is canonical/no-echo/IXOFF. The integration checker
preserves that variable, checks all three named policy values and both guest
ELF hashes, reruns the six-CSR probe and three root Donut frames (one initial
N/A and two positive numeric observations), then the dropped-UID probe and two
N/A frames. It repeats both guest hashes, all policy values and the raw-CSR
denials, restores the original saved TTY mode with `stty -g` readback, and
captures final masks. Existing restore continuity, public UART pacing/error
checks and finite flow-control waits remain required. All input/source/model
identities are rechecked after the run, and drift is a failed receipt.

The fixed default and maximum bounds are 120M modeled cycles and 7,200 wall
seconds; positive smaller overrides are supported and recorded. No upload is
repeated. This budget reserves about twice the observed 60.1M-cycle original
post-upload region for the five frames and added file/TTY checks; it is a
safety bound, not claimed new-source performance. Native admission tests reject
failed/dirty/incomplete proof, changed files or source, altered masks/policy,
capture provenance mismatch and unexpected filenames.
