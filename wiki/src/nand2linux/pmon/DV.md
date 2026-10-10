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
