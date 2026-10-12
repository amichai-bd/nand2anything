# Hardware performance monitoring verification

<!-- wiki-budget: the Donut Linux checks carry exact transport, budget and policy contracts that have no other owner -->

## Strategy

The [HAS](HAS.md) is the oracle. Focused Verilator/cocotb tests run producer
RTL through public outputs (seed 101, MMU 102, 25 MHz, explicit cycle and wall
bounds); a synthetic bank test alone never proves wiring. Logs and XML stay
under the worktree `workdir/`. Build with
`python3 tools/build/build.py --workdir workdir/pmon/build test <target> --verilator <verilator>`.
Canonical CSR/trap, MMU epoch, G2 cache, memory-controller, ideal-memory
performance and SoC consumer regressions stay required at the final source;
record commands, seed, source SHA, warnings, duration and result.

## Test map

| Requirement | Layer | Target or test | Checks |
| --- | --- | --- | --- |
| PM-R2, PM-R3 | CSR bank | `n2l_pmon_csr` | Every selector one-hot plus unrelated bits, four slots, held/consecutive events, overlap, invalid selectors, masks, RMW, reset, carry/wrap, half-write priority, old-control edges, coherent stopped reads |
| PM-R1 | Discovery | `n2l_pmon_csr` | OpenSBI write/read/restore discovery including absent slots, full-width halves, M/S/U aliases, denial, read-only writes, absent optional CSRs |
| PM-R4 | Real core | `n2l_pmon_control` | Known stream and retirement trace; fixed counting and CSR ordering; programmable INSTRET, redirects/holds, five refused data admissions, atomic, synchronous trap, timer interrupt |
| PM-R4 | Caches | cache targets, `n2l_pmon_icache_queue`, `n2l_pmon_dcache_fill` | See [cache events](#cache-events) |
| PM-R4 | MMU | `n2l_pmon_mmu` | Known root/leaf responses, one logical access across two retries, hit after fill, flush/new epoch, fault, redirected fetch |
| PM-R4 | Memory controller | memory-controller fixture | Per-owner accepts, refusal cycles, in-flight read service, pending writes via public handshakes |
| PM-R5, PM-R6 | Patches | `test_pmon_patches` | See [Linux qualification](#linux-qualification) |
| PM-R5 | Guest | `pmon-qualify`, [Donut checks](#donut-linux-counter-policy) | Guest behaviour |

## Cache events

- IFETCH_WAIT and DATA_HOLD are compared each active edge with public fetch
  request/ready and data-hold outputs; cold requests give positive duration,
  warm and idle zero.
- `n2l_pmon_icache_queue`: 3000 seeded redirected demands with 1–9-edge memory
  delays and independent returned-word checks; event 27 stays exactly zero and
  the four-entry TQ keeps two free entries; the accepted-identity ledger limits
  live owners to two and original speculation to one. A required witness shows
  an unrelated demand waiting while two owners are reserved with no new
  acceptance (owner pressure, not event 27). Internal occupancy is never forced.
- `n2l_pmon_dcache_fill` counts refused RAM demand cycles through early miss,
  requested, outstanding and buffered phases, with PTE and atomic-warm lookups
  as positives and idle, non-RAM, bypass, initialization and pure warm-match
  refusal as negatives; overlaps count once. An ordinary lookup after the
  miss-response edge is ready-high/event-zero, and under
  [back-to-back admission](../platform/MAS.md#back-to-back-admission) the two
  edges before the fill request count nothing. Each 12-cycle episode has ten
  counted edges, two episodes 20, derived from scheduled request classes and
  public fill timing. Stored data is checked separately.
- WALK_ACTIVE includes both PTE response-alignment waits and the decode cycle
  after each registered PTE: root retry, leaf retry and a successful walk give
  3 + 6 + 7 = 16 active cycles, counted independently of retries and misses.

## Lint dispositions

Each PMON target has its own exact control
(`src/nand2linux/dv/pmon/n2l_pmon_{csr,core,cache}_lint.v`, plus MMU and
memory-controller files), outside the performance and halt scopes. CSR-only
compilation lists exact UNUSEDPARAM/unused-field diagnostics for package
constants and retirement/MMIO fields with no consumer there. Cache fixtures
bind `ram_resp_same_cycle=0` as a contract instead of an input (removing a
flattened-vector warning without a waiver). MMU and memory-controller controls
list the ten unused mailbox constants. Width, latch, connectivity, ordering
and assertion warnings stay fatal.

## Linux qualification

`python3 -m unittest src.nand2linux.tools.tests.test_pmon_patches` applies the
patches to retained upstream inputs and compiles extracted functions against
mocked CSR/SBI boundaries: stopped initial writes, single mask edges,
invalid-group no mutation, partial allocation rollback, preparation failure,
unrelated counters preserved, delta ≥ 2^32, 64-bit wrap, live low-half carry,
helper cleanup and exclusion fields (evidence under `workdir/pmon/`). Real
patched builds and review precede any physical campaign.

[`qualify.c`](../../../../src/nand2linux/sw/pmon/qualify.c), built with the
pinned SDK (`-D_GNU_SOURCE -O2 -static`), runs only by the firstmate:
`pmon-qualify [loops]`, default 250000 child iterations, range 10000..1000000,
120 s alarm. It checks all six excludes, sampling, invalid/high-bit IDs, a
five-raw group allocation failure, and fork/pipe trials of a known
two-instruction loop in task and CPU mode twice: fixed cycle/instret equal raw
1/2, disabled reads unchanged, resumed regions nonempty, CPU counts at least the
child's instructions, raw 13/21 selectable. Comparisons are observations, not
attribution proof.

## Donut Linux counter policy

`test_donut_metrics` compiles the single-file source with a mocked syscall
boundary: CPU0/all-task scope, zero exclusions, pinned exclusive group, exact
`perf.h` embedding, ratio of sums and previous-frame display; negatives for
missing capability, EACCES, partial allocation, ENABLE/DISABLE failure,
short/duplicate-ID reads, multiplexed/zero samples and revoked health close
descriptors once with no further measurement or CSR fallback.

`n2l_donut_check.py` runs the `n2l_perf_linux` Verilator composition from an
unchanged qualified shell snapshot, never patching snapshot, rootfs, kernel or
firmware. It validates image/phase/workload identity, index membership, memory
hash, state metadata, restore-stub bytes and continuity. A restored pre-PMU
window observes the real `CSRWI scounteren,2` retirement at Linux PC
`0xc01fc8a0` in supervisor mode without trap, with before/after masks.

**Upload.** Two SDK-built ELFs go through the public UART as compressed base64
(lines ≤ 240 characters; a final newline and one VEOF end the reader) and are
SHA256-checked in the guest. Byte spacing derives from the restored divisor and
framing and is checked against the live bit period: divisor 14 × prescale 16 =
224 clocks/bit, 2,240 clocks per 8N1 character at 25 MHz (mirrors
`n2l_pkg::uart16550_char_bits_of`; the shell gate's 1,000-cycle spacing is
insufficient). After each byte the UART diagnostic word (+8) is read and the
first RX-drop or frame-error change fails. XOFF/XON is honoured; a 20M-cycle
pause or the guest limit fails. `--max-cycles` is a positive integer ≤ 400M
(default 200M); `--timeout` 1..21,600 s (default 7,200); limits are recorded,
never extended. Progress logs every 1,024 bytes, at flow-control events and
every 5M waiting cycles. The guest TTY stays canonical with IXOFF and is
restored. Native PTY tests fill 3,856 of 4,096 input bytes, emit TCIOFF/TCION
at watermarks and require pause/resume, exact SHA, prompt after EOF, and
rejection of malformed input, wrong SHA and a missing XON.

The `uart_transport` testcase uses the same sender for raw `cat` and base64
controls with exact byte counts and SHA256 (384-byte source → 407 gzip bytes;
larger ones span the 4 KiB watermark). On `ad6222de` the 4,608-byte control
passed raw 6,202-byte and decoded 4,631-byte checks in 66,597,956 cycles with
zero errors and no XOFF.

**Guest run.** Two numeric HUD IPC values after the initial `N/A` frame;
`counter_access.c` catches SIGILL for all four cycle/instret halves and both
enable CSRs; a child at UID/GID 65534 is denied CPU0 perf and Donut renders
`N/A`; captures before and after require `mcounteren=0x7f`, `scounteren=0x2`,
`mcountinhibit=0x7d` with unchanged sysctls and health flag. Output goes to a
guest file; only HUD lines return.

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

**Budget (planning, not success criteria).** 39,499 UART bytes (88.48M minimum
character cycles); measured setup 8.14M, receiver/transfer 20.74M for 6,203
bytes, count/SHA 3.78M; scaled receiver about 133M; 40M for two
decompress/chmod/SHA; 80M for shell, policy and probes; 100M for five
32,768-point frames (768-point sample 231,083 cycles projects 49.3M, doubled):
about 353M within 400M, about five hours within the six-hour wall bound. A
matching stamped simulator may be reused with `--build-dir`. The result
records source/ELF/SDK hashes, upload checks, restore and policy evidence, IPC,
cycles, wall time and peak RSS.

### Source-qualified runtime-capture integration

The performance build qualification admits both counter entrypoints and their
DV modules through its runtime closure; arbitrary `workdir/` scripts are not
qualified callers, and a changed closure needs fresh qualification. A
successful Donut check exports `capture241-manifest.json` (result, ELF
identities, memory/state/console capture); failed runs export none.

```sh
python3 src/nand2linux/tools/n2l_counter_integration.py \
  --accepted-run <completed-full-run> \
  --capture-manifest <completed-full-run>/capture241-manifest.json \
  --manifest-sha256 <verified-manifest-SHA256> --build-dir <current-qualified-model> \
  --out workdir/counter-integration --seed 212
```

It requires both original stages passed at clean source, verifies all hashes
and current ELF-source identity, runs `check_build`, and writes a new restore
stub through the restore API without editing captures. Capture241 precedes the
final policy readback, so the restored TTY is canonical/no-echo/IXOFF with
`n2l_tty` holding the original mode. The checker checks policy values and ELF
hashes, reruns the six-CSR probe, three root frames (one `N/A`, two numeric),
the dropped-UID probe and two `N/A` frames, repeats hashes, policy and CSR
denials, restores the TTY with `stty -g` readback and captures final masks;
identity drift fails. SHA commands print a leading newline so a late prompt
cannot prefix a digest; the parser rejects missing, duplicate, wrong-path or
wrong-value lines (native tests replay the late-prompt transcript). Bounds:
120M cycles and 7,200 s by default and maximum (about twice the 60.1M-cycle
original post-upload region). Native admission tests reject failed, dirty or
incomplete proof, changed files or source, altered masks/policy, provenance
mismatch and unexpected filenames.
