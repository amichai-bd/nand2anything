# UART host bridge — verification

Owner of the verification contract for [the bridge core](HAS.md).
Verilator is the only simulator; tests are cocotb 2.1.0 through the shared
builder (`python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json
--workdir workdir/<slot> test <target> --verilator <pinned Verilator 5.052>`).

## Unit contract — `n2l_hostbridge_contract` and `_paced`

Fixture `src/nand2linux/dv/hostbridge/n2l_hostbridge_fixture.sv`: the product
`n2l_uart_mux` and `n2l_hostbridge` around a host-port model that answers
like `n2l_bus` (DONE with the word the next cycle for a whole-word read with
zero write data inside the 4 KiB `vga_text` window, ERROR for anything
else) over a 1024-word image the test preloads. Parameter `PACED` selects the mux pacing:
`n2l_hostbridge_contract` runs FAST (one byte per clock, `char_clks = 1`);
`n2l_hostbridge_contract_paced` wraps the same fixture in
`n2l_hostbridge_paced_fixture.sv` with `PACED = 1` (`bit_clks = 2`, 20 clocks
per byte), which exercises the TX pacing, the gated queue drain and the
candidate timeout at character rate. Test `test_hostbridge.py`
(`hostbridge_contract`, seed 161, 80 ns clock, 1ns/1ps; lint control
`n2l_hostbridge_lint.v` first in both targets' source lists) reads
`char_clks_o` once and scales every character-time wait by it (only the lease
timeout is counted in clocks). It drives only the public ports and checks, in
order:

1. Console bytes pass both ways before any claim with no escape and no loss;
   a legacy stream `A5 A5 31 32` is returned to the console unchanged after
   the candidate timeout.
2. READ before a claim is `BUSY`; PING claims (token visible, PING facts
   `[16]` set); a second token is `BUSY` with `[17]` set; a refresh is OK.
3. Owned console TX escapes both `0xA5` and `0x5A` as `0xA5 <byte>` (checked
   on the raw wire) and the splitter collapses them.
4. READ returns the exact image word and echoes the address; misaligned →
   `MISALIGNED_ADDR`; window end and RAM → `DECODE_MISS`; `byte_en 0x3` →
   `ILLEGAL_BYTE_EN`; WRITE into VGA text → `READ_ONLY_WRITE`; HALT →
   `DECODE_MISS`; opcode `0x55` → `UNKNOWN_OPCODE`.
   Shared window and mailbox (the fixture's host model forwards both
   windows to the product `n2l_hostwin`): a full-word WRITE lands and echoes,
   READ returns it, a `byte_en 0x3` WRITE merges its lanes, four words at
   the window end READ_BURST back exactly, a burst running past the window
   end → `DECODE_MISS`, WRITE into VGA text or RAM → `READ_ONLY_WRITE`,
   `byte_en 0` → `ILLEGAL_BYTE_EN`, misaligned → `MISALIGNED_ADDR`; the
   mailbox reads CAPABILITY `0x4d420100`, takes SIZE/OFFSET/NAME/SHA256,
   the SEQ write raises `mailbox_irq_o` and STATUS reads 1, a six-word
   READ_BURST returns CAPABILITY/STATUS/SEQ/ACK/SIZE/OFFSET.
5. A flipped data byte → no response and all 16 bytes on the console in
   order; version 2 with a valid CRC → `UNSUPPORTED_VERSION`; the owner is
   unchanged either way.
6. READ_BURST of 16 words with console bytes sent during the response: the
   payload equals the image and its CRC verifies; the console text arrives
   intact after the block; a burst crossing the window end → `DECODE_MISS`;
   17 words → `MALFORMED`.
7. Unsupported opcode 0x20 with byte enables 1/3/7/F and malformed 5 returns
   UNKNOWN_OPCODE with zero data. No UART injection interface exists.
8. A 9-byte candidate is flushed to the console after the timeout; the next
   console byte passes. Console text back to back with a valid PING (`ab`,
   packet, `cd`, no gaps): only `abcd` reaches the console, in order, the
   PING is answered and `con_rx_dropped` stays 0 (the gated queue's rewind).
9. Release by the owner clears the token; a new claim; after 2000 idle
   clocks a foreign claim attempt is `BUSY` with `[17]` and a foreign `data 0`
   PING is OK with `[17]`, neither refreshing the lease nor releasing; 2400
   more clocks (4400 since the owner's last packet, fixture
   `TOKEN_TIMEOUT_CYCLES = 4000`) lapse the token; READ is `BUSY` again;
   `con_tx_dropped` stays 0.
10. Queue rate and stall: 160 wire bytes one clock faster than the character
    time all reach the console in order with `con_rx_dropped = 0`; 80 bytes
    back to back (paced: 20× the drain rate) fill the 64-entry queue, the
    excess is counted in `con_rx_dropped`, the delivered bytes are an
    in-order subsequence of the burst (at least 64) and the next byte still
    passes (no stall at a full drainable queue).
11. Escape integrity: eight owned `Z`s followed at once by a PING: the text
    arrives as eight `Z`s (no split escape) and the PING is answered.

Codec unit tests in the same module pin the CRC check value (`0x29B1`), the
request layout, the response parser, the splitter's escape rule (`A5 A5` →
`A5`, `A5 5A` → `5A` while escaped) and the scancode packing (`python3 -B -W error -m unittest
src.nand2linux.dv.hostbridge.test_hostbridge`).

## Integration evidence

- The bridge compiles into every `n2l_soc` target; `n2l_host_write_rejection`
  (full SoC, halt fixture) and `n2l_ps2_bus_contract` (PS/2 window with the
  inject port tied off) pass unchanged.
- `n2l_hostwin_soc` (full SoC under the halt fixture, hart spinning in
  halt, the external host port as the actor, `test_hostwin_soc.py`, seed 167):
  a host WRITE into the window lands and reads back with byte lanes, the last
  word is reachable and the byte past the window is ERROR, RAM writes stay
  ERROR for masks `F/1/0`, the mailbox reads its capability, a commit raises
  PLIC source 3 (read back through the PLIC pending word by the host), the
  registers read what the host wrote, and a host write to ACK changes
  nothing. Then the hart is released on a 14-word program (`rv32_words`):
  it spins on STATUS until the commit, stores a word into the window, loads
  the host's word and echoes it to the next word, writes SIZE (ignored: not
  the core's word) and writes the SEQ it read to ACK; the host then reads the
  core's word and the echo, STATUS 0, PLIC pending 0 and SIZE unchanged —
  the core write port, the core read of a host write, the core ACK and the
  ignored core write in one pass.
- `python3 tools/style/rtl_style.py check --project nand2linux` reports zero
  violations (macro-only state, no module-local functions).
- Quartus fit of the whole SoC with the bridge: timing met at the board clocks
  ([warning contract](../fpga/QUARTUS_WARNINGS.md)).
- Board acceptance: `PING` answered from a
  running Linux with the console still usable; a full VGA frame read equals
  the screen; an injected `ls\n` executes in the Linux shell.
- For the selected exact 2 Mbaud runtime session, repeat bridge
  claim/frame/key/release and Files mailbox browse, one checked host-to-FPGA
  copy and one FPGA-to-host copy. Compare source and returned SHA256 and byte
  counts, record operation time and any timeout/overrun, then resync the same
  owner. Exercise failed framing and uncertain-write recovery. Read the PHY
  frame-error and FIFO/mux-drop counters before valid traffic, afterward and
  after a separately labeled wrong-rate test. A deliberate bad-rate framing
  count is expected; unexplained valid-rate deltas fail. The production
  `/dma-load` plan must bind the committed N2DMA profile, reject mismatched
  image hashes and profile mutation before transport I/O, and preserve the
  frozen N2L1 profile as an explicit rollback choice.
- The native relay regression checks its `/dev/ttyS0` baud admission at
  `B115200`, `B500000`, `B2000000` and an unsupported baud. Physical relay
  acceptance requires a newly built guest binary, a checked matching SHA256,
  a 2 Mbaud Linux shell, and a clean workbench READY/STOP handoff; a host plan
  alone does not establish relay support.
- The v4 warm-reset host test binds a 2 Mbaud Linux session and reviewed
  helper/deployment for the selected 2 Mbaud-only DMA SOF to one request, no
  host rate change and exactly one 2 Mbaud `I`/`N2DMA\x01\x02\n` exchange.
  The retained v3 test (earlier fits) keeps its same-owner 500 kbaud
  transition before the one `I`. Wrong rates or identifier,
  late baud change and uncertain request retain quarantine with no retry.
  A delayed exact prefix of the Linux request echo after the baud change must
  be drained without a second request; an unrelated byte must retain quarantine
  and prevent `I`.
  A physical reset pass additionally requires the exact helper loaded, a
  reviewed deployment attestation and a fresh post-reset DMA/Linux reload;
  cold JTAG recovery alone does not qualify v3 warm reset.
- The checked-shell receiver PTY test exercises a full 384-byte raw record
  and verifies that a signal reaps the background reader before tty restore.
  The bounded reader uses a saved tty descriptor and a 15-second file-size
  poll. The reader and each poll child are reaped before terminal restore.
  The host allows up to 300 seconds for final guest decode, SHA256 and
  publication after END, still within the 2700-second whole-run deadline.
  Board evidence must show ACKs and final SHA256 publication; a local PTY
  pass alone is insufficient.

## Limits

The unit fixture models the host port, not the real `n2l_bus`; the SoC-level
targets prove the composition compiles and does not disturb the existing
contracts, and the board session proves the wire behaviour. The paced target
runs at `bit_clks = 2` (20 clocks per byte), not the board's 217 clocks at
115200; the pacing logic is the same, only the constant differs.

## Guest file publication checks

Native `test_n2l_hostd` checks byte/digest assembly, no-replace conflicts with
files and symlinks, distinct concurrent temporaries, reserved leftovers,
ordinary `.part` preservation, ENOSPC cleanup and the 256-KiB cap.
`test_linux_software` checks the fresh-boot rw/ro,noexec mount order, same-store
startup checks and non-UART daemon logging. `test_software` checks the complete
recipe pin. The guest artifact review must verify kernel/config/SDK provenance
and exact rootfs embedding in Image; native success is not physical evidence.

The bounded physical campaign uses the TUI to send data and a compiled ELF,
verifies publication and byte-identical downloads, refuses a repeated name,
checks readonly /host and resumes bridge VGA/keyboard only after clean relay
handback. Record exact final payload/source identities and ownership evidence.


## Mailbox Files guest verification

`python3 -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_mailbox`
drives length-prefixed records through the real native C guardian and existing
isolated filesystem worker. Python's existing N2LV file/child codecs are the
independent inner-wire oracle; Python `struct` and `hashlib` check outer
identity, bounds and digest. Coverage includes:

- Empty and 256-KiB files, four-credit uploads/downloads, final hash, stat,
  preview/list, directory creation/removal and deletion.
- No-follow refusal, no-replace conflicts, retarget, failed seal and cancel;
  verbose helper output draining and exit-status-based replacement.
- Exact duplicate CHUNK/PUBLISH without duplicate effects, malformed whole
  batches before dispatch, stale epoch/transaction and wrong nonce, clean
  close/restart and worker loss retaining uncertainty.
- Startup entropy EAGAIN/EINTR/zero/hard-error handling, strong blocking flags,
  no readiness before a valid epoch, atomic0600 PID/start-ticks/epoch record
  and cleanup; missing Inbox creation plus symlink, wrong mode/owner and
  non-directory refusal without modifying unexpected objects.
- Ledger capacity, read-only discovery without allocation and continued
  admission of recorded nonces at capacity.
- Exact driver ABI paths using fake MMIO: independent exclusive opens,
  private user-copy validation, stale replies, ownerclose redelivery, legacy
  ACK refusal for RPC, response writes before ACK and balanced IRQ masking.

Run `test_n2l_hostd`, `test_linux_software`, `test_software` and the existing
native live/workbench relay regressions for shared source compatibility.
The [Linux build procedure](LINUX.md#rebuilding-the-image) supplies a separate
RV32 source qualification; native tests do not execute target artifacts.
Kernel scheduling, hardware IRQs, daemon mount admission and final image
operation require the separately authorized physical campaign.

## Hardware bulk contract

`n2l_hostbridge_contract` and its paced variant exercise negotiated version2
16/256/1024-byte window transfers, full64-word reads/writes, end-of-window and
crossing/unaligned/zero/65-word rejection, rejected-header recovery, CRC failure,
truncation and reset-only late-payload quarantine. Existing version1 and legacy
console behavior remains in the same contract. The native Windows helper test
checks single-write bridge delivery separately from paced relay delivery.
These are simulation/native evidence, never physical or synthesis acceptance.


## Shared-window probe — `n2l_hostbridge_window_probe`

The console [shared-window probe](../../../tools/n2l-console/SPEC.md#shared-window-probe)
runs unmodified in a cocotb bridge thread: Session, BridgeMemory and Exchange.
Its transport passes every packet to the FAST `n2l_hostbridge_fixture` wire and
returns the wire output, so the product mux, bridge and `n2l_hostwin` receive
the probe's exact packet sequence. Seed 208 is also the probe seed. The run
fits in 400,000 cycles and 300 s; the measured run is about 34,000 probe
cycles and a few seconds.

- An independent token preloads a 4 KiB background at window offset `0xF000`
  and releases.
- The probe saves the range, then writes and reads back the pattern. The
  WRITE_BURST payloads the RTL received (CRC-checked) must equal the test's own
  SPEC oracle pattern followed by the background, and the pattern digest must
  match.
- The probe restores the range and releases. A fresh token rereads the exact
  background and SEQ 0.
- A host SEQ commit makes the mailbox pending. The next probe must refuse with
  only claim, three register reads and release: no window traffic, the guard
  cleared and the Session healthy.
- No console bytes or drops occur.

Wall-clock host packet deadlines are widened in simulation. The RTL lease and
bulk-payload timeouts remain in force.

Host tests in `src/nand2linux/tools/tests/test_n2l_window_probe.py` use the
wire-level PacketBridge fake with an independent pattern oracle. They cover:

- exact pattern write, readback and restore (32 WRITE_BURST, 48 READ_BURST, no
  single-word WRITE);
- range, alignment and seed refusals before any packet;
- non-idle Linux, mismatched or unsupported owner baud, and mailbox pending or
  capability refusals;
- a pattern mismatch that faults with no restore;
- a failed restore that faults;
- a lost write completion that is never replayed;
- a mailbox commit during the probe;
- a deadline after a write;
- an unproven final release after the writes;
- controller command, refusal and fault handling.

Every post-write failure keeps the guard, which holds the saved bytes. These are
simulation and host evidence, not a physical window or UART qualification.

## Mailbox block verification

Native tests exercise16/256/1024/4096/65399/65400/65401/66560 bytes in both
directions, exact hashes, one worker event per block, a separate terminal read
digest, full256KiB reuse, cancellation before the first block and after a
consumed block, worker loss, epoch changes and existing Files/CLI operations.
The native driver test accepts65536+12 response bytes and rejects one-over-bound
before MMIO. Host tests assert65525-byte maximum response layout, block bounds,
one outstanding credit, delayed receipts with immutable600s deadline and exact
hardware transaction counts (two write phases and one read per256-byte chunk).
`test_n2l_mailbox_batch` compares native `P` sequences with one packet per
exchange for empty, 1000-byte and 33,632-byte CHUNK requests, with and without
pending polls. It requires identical packet bytes and memory writes, bounded
sequence size and count, the exact accepted prefix and no later packet after a
refused burst or descriptor write, no replay after a lost commit reply,
phase/batch deadlines under a fake clock, and adapter reply-code rejection.
`workdir/mailbox/native/block-timing.json` records small and boundary native
setup/payload timings; these are diagnostics, not UART/FPGA throughput claims.

## Mailbox v3 verification

[`test_n2l_mailbox_v3.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_v3.py)
drives the real guest C service through an independent Python record oracle,
not the production host client. It covers:

- v3 HELLO/OPEN; v2 HELLO on the same daemon; unknown-version and wrong-session
  version refusal; and a v2-only daemon (the current sources compiled with
  `-DN2L_MAILBOX_MAX_VERSION=2`, default 4, so the daemon refuses newer record
  versions exactly like an older daemon), which must answer a v3 HELLO with a
  bare version-2 MALFORMED and then accept one v2 HELLO, OPEN, a full v2 copy
  and a clean CLOSE;
- credit-2 CHUNK and NEXT pipelining, with wait 0 answering while credit
  remains and wait 1 answering at the first ready event;
- whole-batch refusal before dispatch (`applied` = 0, no worker write, then
  latched UNCERTAIN): a valid receipt plus three CHUNKs exceeding credit 2
  (the receipt does not apply either), a CHUNK behind two unreceipted slots,
  and a valid child receipt followed by a receipt for a captured but
  untransmitted file event;
- lost or duplicate responses: exact redelivery returns the cached response
  with no second write; a replayed request ID, a guessed receipt for an untransmitted event and
  reordered IDs fail closed;
- setup and publish chains, conflict with RETARGET>PUBLISH, and a failed SEAL
  failing the rest of its chain without publication; MODE>PUBLISH and PUBLISH
  without a SEAL both fail with EINVAL and publish nothing;
- accepted-prefix accounting: a frame refused at dispatch at index 3 (after a
  setup chain) and at index 1 (after a receipt) reports `applied` = k, the
  prefix ran exactly once, nothing after it ran, and the session is UNCERTAIN;
- zero-length, 1-byte, block-boundary and exactly 1 MiB (the limit) files up
  and back byte-exact, a BEGIN of 1 MiB + 1 refused before dispatch, and the
  bounded idle hold;
- record counts per 33,632-byte and 1 MiB copy, printed as native diagnostics.

`SlowGuestV3Tests` in
[`test_n2l_mailbox_native.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_native.py)
runs the production v3 host client against the real C guest on a virtual clock.
A deterministic model delays status clear and response visibility as the
board does. It uses 32 ms per 256-byte window burst, and 0.1 s plus 80 µs
per request and response byte after SEQ. A waiting EXCHANGE adds the 1000 ms
hold. These values reproduce the board's measured donut and full-block timings.
A two-and-a-bit-block file (two full CHUNKs and two full NEXT events, each
needing more than 5 s of guest time) must go up and back byte-exact. A guest
four times slower than the host's per-byte allowance must fail closed with
"response timeout; outcome unresolved". That test also requires no repeated
SEQ and no later window write. The model covers guest record processing
only; the native worker runs at host speed. The physical 1 MiB copy up and
back below is the acceptance for full v3 blocks.

`SlowHashV3Tests` and `SlowerHashV3Tests` in the same file cover the worker's
hash deadlines. They build the native guest with the host-test seams: its
worker clock runs 50 times faster than real time, and the identity rehash
sleeps to match the board's measured rate of about 56 µs per byte. The
production v3 client runs the board's 1 MiB Copy: optional destination STAT
(setup chain), its CANCEL, the upload setup chain, the 17 CHUNKs, final
receipts, and the SEAL>MODE>PUBLISH chain. Whether a CHUNK's event is back
before the host builds its next record is a race between host and guest
worker, so the exact interleaving of bare CHUNK and receipt+CHUNK records is
one valid schedule, not a guarantee. The board's run showed two bare CHUNKs
and then receipt+CHUNK throughout. The tests assert only what holds on every
valid schedule (`assert_copy_order`), and the polls between records are not
compared:

- the setup prefix exactly, each step's final receipt alone;
- every CHUNK sent exactly once, the first with nothing to receipt yet;
- never more than the credit of 2 CHUNK records without an intervening
  receipt, and no receipt alone before the last CHUNK;
- after the last CHUNK only receipts, then exactly one publish chain, then
  only receipts.

`CopyOrderOracleTests` feeds the oracle the board's schedule and other valid
schedules, which pass. It also feeds it broken ones, which must each fail: a
duplicated or dropped CHUNK, a credit overflow, a receipt before any event, a
missing final receipt, a receipt alone mid-stream, a missing or second
publish chain, and setup out of order. At the board rate, all four
rehashes (SEAL, MODE and PUBLISH twice) must fit their size-scaled deadlines,
and the file must go up and back byte-exact. The fixed 55 s deadline failed
this test with the board's status 7. At four times the board rate, SEAL
misses even the scaled deadline. The chain's receipt must then fail with
"status 7; 1 leading frames applied", publish nothing, repeat no SEQ, and
write nothing afterwards. The record order before it obeys the same
invariants, with exactly one receipt after the chain.

`OneCpuV3Tests` and `OneCpuSlowerV3Tests` in the same file cover the
worker's CHUNK and NEXT deadlines
([scheduling](FILES.md#scheduling-and-limits)). They run the same 1 MiB
Copy order on one emulated guest CPU. The native daemon and its forked worker
are pinned to one host CPU. A block costs the worker 56 µs of CPU per byte,
and a record costs the daemon 80 µs of CPU per request and response byte.
A hold competes for the CPU instead of sleeping. The daemon, the worker
supervision and the host all read one clock
([`mailbox_native_clock.h`](../../../../src/nand2linux/sw/hostd/mailbox_native_clock.h),
which the host loads as a library). That clock runs 50 times real time, minus
the time other processes ran on the pinned CPU and held the pair back:

- foreign run time is the CPU's run time from `/proc/schedstat`, less the
  daemon's and the worker's own (`/proc/<pid>/schedstat`, plus reaped workers'
  `cutime`/`cstime`);
- the subtraction is capped at the longest run delay of a pair task, so
  foreign time while the pair is idle is not taken and the model's time keeps
  flowing while the guest waits for the host;
- both terms are taken over the same reading interval and the intervals are
  summed. Foreign time from an idle interval therefore never offsets the
  pair's self-contention later. The daemon reads the clock at least every
  10 ms (its poll loop and holds), and the host every 0.5 ms while it waits,
  so the intervals stay short. Each side accumulates from its own readings of
  the shared baseline.

Without that correction, a busy shared host stretched every guest and host
deadline 50 times. A slowed guest stays slow, because the pair's own CPU and
its contention with itself still count. `OneCpuClockArithmeticTests` checks the
correction over injected readings:

- the pair busy with no foreign time;
- the pair idle while a hog holds the CPU;
- foreign time beyond the run delay;
- the pair's own run time growing, which must never be taken;
- a partly idle CPU;
- sequential readings: 100 ns of foreign time while the pair is idle, then the
  pair alone for 100 ns with 50 ns of self-wait, must charge the second
  interval the full 100. A mixed trajectory includes a new worker whose delay
  starts at 0.

Counting the pair's own run time as foreign, dropping the cap, or capping the
cumulative totals instead of each interval fails it. A
missing `/proc` fact fails the test, and a clock that stops advancing fails
after 30 s; the clock never falls back to plain wall time. The host sees 32 ms per 256-byte
window burst on the same clock. The last full upload block then
shares the CPU with the final short record and its holding polls, as on the
board. Under the fixed 5 s deadline this test failed like the board: 15
CHUNK events OK, then the last full CHUNK UNKNOWN with `ECANCELED` in phase
NONE, then a receipt with status 7 and `applied` 1. In some failing runs a
second UNKNOWN (`EPIPE`) follows for the queued final CHUNK. That is still
fail-closed, with status 7 and no replay. A fixed 5 s NEXT, and also a NEXT
term of only 100 µs per byte, failed the download in most runs. With the
per-byte terms, the record order must obey the same invariants. All 17
CHUNK events must be OK, and the file must go up and back
byte-exact. The host-test guest reports each streaming kind's worst worker
elapsed time against its deadline, which must stay below 75%. Over 20
consecutive runs the worst CHUNK was 52% and the worst NEXT 65%. At four
times the board block cost, a single full block misses its scaled deadline
even with the CPU to itself. It must fail closed as UNKNOWN with
`ECANCELED`, with status 7, no repeated SEQ, and no later window write. The
test copies one block on purpose. A second CHUNK record races the first
block's expiry. Arriving after it, that record meets the halted adapter
and is refused whole: PROTOCOL, `applied` 0, no event delivered. That is a
specified fail-closed outcome
([failure and uncertainty outcomes](FILES.md#failure-and-uncertainty-outcomes)).
`ExpiredAdmissionV3Tests` and `ExpiredAdmissionV4Tests` cover it without the
race. While the worker is busy with the first CHUNK, the harness kills the
worker (SIGUSR1), and the test waits for it to be reaped before the second
CHUNK record goes out. The record must be refused whole, with no CHUNK event
delivered, nothing published, no repeated SEQ and no later window write.

The existing v2 native, host and relay adapter tests
([`wire_test.c`](../../../../src/nand2linux/sw/workbench/wire_test.c) through
`n2l_workbench_guest_test`) must still pass unchanged. Physical acceptance on
the rebuilt image, in both TUI and CLI mode: DMA load, Linux at 2 Mbaud, the
donut Copy and a 1 MiB file up and back byte-exact, with per-phase times split
into wire, host and guest.

## Mailbox v4 verification

This section covers the xxHash32 digests of
[version 4](FILES.md#version-4-xxhash32-digests). Every v2 and v3 test above
must still pass, with the v3 oracle treating version 5 as the unknown version.

### Digest implementations

[`test_n2l_digest.py`](../../../../src/nand2linux/tools/tests/test_n2l_digest.py)
anchors both xxHash32 implementations:

- the published seed-0 answers for `""`, `"a"` and `"abc"`, and the `xxhash`
  package when it is installed;
- stripe-path answers that do not need that package: the board-computed
  `02bdd06a` (1 MiB) and `a7b1f59e` (256 KiB) of the benchmark pattern, on the
  host and in the guest at every alignment and split;
- the guest [`digest.c`](../../../../src/nand2linux/sw/workbench/digest.c),
  through [`digest_test.c`](../../../../src/nand2linux/sw/workbench/digest_test.c),
  against the host [`n2l_digest.py`](../../../../src/nand2linux/tools/n2l_digest.py):
  19 lengths from 0 bytes to 256 KiB + 3 (random data, fixed seed
  `0x4e324c31`, printed), every word misalignment 0..3 and 12 update splits
  (1 byte to 65,400). The SHA-256 selection through the same interface is
  checked too.

Ten guest mutants and six host mutants must each be detected. They cover
constants, rotations, the aligned and byte lane loads, the stripe carry, the
length and tail handling, the avalanche, and the field byte order.

### Real C guest through the v3 oracle

[`test_n2l_mailbox_v4.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_v4.py)
drives the real guest C service through the record oracle of the v3 tests.

- **Negotiation and HELLO.**
  - v4, v3 and v2 HELLOs each receive their exact capability, and version 5
    receives the bare v2 MALFORMED.
  - A v4 HELLO carrying an xxHash32 digest is MALFORMED: HELLO stays SHA-256.
- **Record digests.** A v4 EXCHANGE is MALFORMED, with no temporary file
  created, when it carries:
  - a SHA-256 digest;
  - an xxHash32 value with one flipped bit;
  - a nonzero byte in bytes 36..63;
  - a body bit flipped after digesting.

  Each digest covers the transaction actually sent. A correctly digested
  empty EXCHANGE is OK in the same sequence, and the same setup chain then
  succeeds. This kills a daemon that compares only the 4 value bytes.
- **Round trips.** Files of zero bytes, 1 byte, one block, one block + 1 and
  exactly 1 MiB go up and back byte-exact. The terminal NEXT event carries
  xxHash32.
- **Corruption detection.** Each of these gives SEAL EBADMSG, then EINVAL for
  MODE and PUBLISH, publishes nothing, and CANCEL cleans up:
  - a flipped bit;
  - truncation (BEGIN length shorter than the digested bytes);
  - two whole chunks swapped at consistent offsets;
  - a zeroed block.

  A v4 BEGIN digest with a nonzero byte 4..31 makes its whole batch MALFORMED.
- **Per-session digest.** A v3 session on the v4 daemon keeps SHA-256:
  - its SHA-256 upload publishes;
  - an xxHash32 BEGIN fails SEAL with EBADMSG;
  - a BEGIN digest equal to the true SHA-256 only in bytes 0..3 also fails SEAL
    with EBADMSG, so SEAL compares all 32 bytes.
- **Descriptor digest.** The harness runs with `N2L_MAILBOX_TEST_DESCRIPTOR=1`,
  checking the descriptor with the daemon's own `mq_descriptor_digest`, as
  `hostd.c` does. A SHA-256 descriptor on a v4 EXCHANGE ends the harness with
  no response (exit 9).
- **Host mutant.** A host xxHash32 off by one bit gets a MALFORMED OPEN from
  the guest, after its SHA-256 HELLO succeeded, and the host is left unresolved.
- **Older daemons.** The production host client negotiates against a v3-only
  and a v2-only daemon, each built from the current sources with the
  compile-time cap `-DN2L_MAILBOX_MAX_VERSION=3` or `=2` (default 4); a capped
  daemon refuses newer record versions exactly like an older daemon (MALFORMED
  in a version-2 bare response). It must send exactly the HELLOs 4, 3 (then 2)
  and one OPEN, and reach capability v3 or v2. The v3 daemon also serves a v3 upload
  after refusing the v4 HELLO.

### Scripted host daemons

[`test_n2l_mailbox_v4_host.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_v4_host.py)
uses scripted daemons.

- **Fallback.** Each daemon generation gets its version with one committed
  transaction per HELLO.
- **Fail closed after one HELLO.** Each of these fails closed after exactly
  one HELLO:
  - a v4 MALFORMED;
  - a v3 capability;
  - a v4 capability without `digest=xxh32`;
  - a v3 MALFORMED;
  - no response.
- **Digests.**
  - Record and descriptor digests are xxHash32 except for HELLO.
  - The guard's `mailbox_request_sha256` stays SHA-256.
  - A flipped response digest byte, or a SHA-256 digest on a v4 OPEN
    response, is a digest mismatch.
- **Stream terminal.** A download terminal accepts only the session digest
  and keeps the host SHA-256.

### Present-check probe

The console's already-present check chooses `n2l-hostd --check` only from
Session proof of a Files v4 guest (console
[SPEC](../../../tools/n2l-console/SPEC.md#textual-console-app-dashboard-styling)).
It never probes the guest binary.

**Why the tests exist.** On image v3-009 the earlier probe grepped
`/usr/bin/n2l-hostd` directly. BusyBox `grep` ends a line at each NUL byte and
allocates per line, which is 16,052 lines before the literal. That overran the
25 s exec, while `n2l-hostd --check` itself returned at once. Stripping NULs
first still took 12 s on the board.

**The tests.**

- `BusyboxProbeTests` in
  [`test_n2l_build_run.py`](../../../../src/nand2linux/tools/tests/test_n2l_build_run.py)
  builds the guest's own BusyBox `grep` and `tr` from the pinned source. The
  old probe must exceed 20,000 allocator calls. Neither typed check line may
  read the hostd binary, and each must stay under 5,000 (both measure 0). The
  v4 line typed into an interactive shell on a PTY must return with the
  check's stdin off the terminal.
- The same class runs the v4 line in the built BusyBox ash, the guest shell,
  with a PTY stdin and the guest's 1,024 fd limit. It must reach
  `--check NAME SIZE` with stdin off the terminal. The pre-CRC-03 line must
  reproduce the board's `dup2(…,SIZE): Bad file descriptor`, a control that
  runs every time.
- `test_n2l_guided_build` and `test_n2l_mailbox_host` cover the check choice
  and the proof's lifetime.

**Mutants.** Each must fail these tests:

- no `</dev/null`;
- the binary grep restored;
- the check chosen without proof;
- a v2 or v3 proof selecting the hostd check;
- the proof kept across guest replacement or another Session;
- the DMA load, warm reset or loader no longer ending the proof;
- no space before `</dev/null` (only ash sees it);
- a stale proof after a failed interval;
- no proof recorded at a checked close.

### Native production client

`NativeMailboxV4Tests` in
[`test_n2l_mailbox_native.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_native.py)
reruns every native v2/v3 Files case through the production v4 client. It also
checks:

- the xxHash32 record digests of every post-HELLO record in both directions;
- the xxHash32 descriptor that the harness checked;
- the upload and download receipts: host `sha256`, the `check` value and
  `verified_by` `guest-xxh32`.

The console Copy engine must carry `check` and `verified_by` into every
receipt. The [Files workspace pilot tests](../../../../src/nand2linux/tools/tests/test_n2l_files_workspace_ui.py)
check this for three receipt directions: to the FPGA, a verified replace
readback, and to the host through the frozen snapshot.

### Timing model

The v4 cost model is `V4_*` in the same file. Its costs are the
[board-derived v4 costs](FILES.md#deadlines), from the 1 MiB board benchmark:

- 19.3 µs per byte for a rehash;
- 46.8 µs of daemon CPU per record byte;
- 39.4 µs of worker CPU per block byte.

Tests:

- **`SlowHashV4Tests`.** The 1 MiB board-order copy fits the v4 hash deadlines
  and goes up and back byte-exact.
- **`SlowerHashV4Tests`.** At 6 times that rate (121.4 s per rehash), SEAL
  misses its v4 deadline of 96.9 s (55 s + 40 µs/B) and fails closed with
  status 7. With the v3 term restored (159.9 s), the same guest publishes and
  the test fails, so it tracks the v4 term.
- **`OneCpuV4Tests`.** The one-CPU copy must keep the worst streaming worker
  below 75% of its deadline. Over 6 consecutive runs:
  - worst CHUNK 3.90–4.25 s of 11.54 s, at most 37%;
  - worst NEXT 6.2–7.7 s of 18.08 s, at most 43%;
  - against the v3 model's 52% and 65%.
- **`OneCpuSlowerV4Tests`.** At 6 times the block cost (236 µs/B, 15.5 s per
  full block), a block misses the unchanged CHUNK deadline and fails closed.

These are native models. Board acceptance on the refreshed image covers:

- the donut new and repeat Copy;
- a 1 MiB round trip;
- the present check.

They are compared with run12, run13 and `1mib-counters-v3-008`.


## Bounded VGA frame streaming verification

The same FAST and PACED contract targets call `frame_contract` after the legacy
and bulk checks, retaining their independent known-memory oracle. Literal frame
opcodes/statuses pin the wire contract independently of host codec additions;
the existing splitter verifies every header and payload CRC. Public fixture
ports model TX backpressure and memory ERROR without Verilator internal access.
Directed coverage includes:

- Capability bit 19 and all fixed FRAME admission fields, no read on rejection.
- Exactly 600 words / 2400 bytes, nine 64-word chunks plus one 24-word chunk,
  stable identity and sequence, ordered addresses and an explicit DONE header.
- Unsupported input during a chunk header, explicit UNKNOWN_OPCODE, one-slot
  overflow, overflowing version-2 WRITE_BURST followed by an unsupported command,
  unsupported version, BUSY bulk write and subsequent mux recovery,
  wrong-identity cancellation, and no command bytes in console.
- Repeated unsupported input with one outstanding request cannot starve a frame.
  All nine nonfinal chunks alternate with rejection replies; the final chunk
  and single DONE precede the tenth pending rejection. The frame finishes
  within 7000 FAST or 70000 PACED clocks. A second case cancels after three
  rejections, checks one CANCELLED and ownership release with no second terminal.
  Keyboard acceptance/backpressure coverage belongs to [input DV](../input/DV.md).
- Escaped console output preserved across chunks. Guest writes to the last
  chunk after the first has completed are visible, proving progressive capture.
- Cancel and release arriving during both header and payload; complete current
  chunk, matching ACK and CANCELLED, correct ownership disposition. Cancel in
  the final chunk, during DONE, and while idle returns identity-echoing
  MALFORMED after exactly one DONE; cancellation after expiry returns BUSY.
- Lease expiry with modeled TX stalls during header and payload; complete only
  the begun chunk then BUSY, no new memory completions. Memory error after one successful
  chunk terminates with identity and no DONE.

Assertions bound staging word indices and frame offset and forbid memory writes
while a frame is active. Tests use fixed data and finite cycle deadlines.
These RTL tests use the splitter without a readout predicate, so every header
and payload CRC stays strict. Host tolerance of readout link loss (owner
decision) is verified offline by `src/nand2linux/tools/tests/test_n2l_bridge_readout_loss.py`
against a lossy fake link; see the console SPEC for its checks.
These tests establish simulated byte-interface behavior, not USB latency,
Quartus fit/timing, atomic snapshots or physical display fidelity. The firstmate
qualifies exact source/image bindings, synthesis and the physical 100-frame
latency/input/Files campaign separately.


## Exact-rate runtime queue occupancy

`n2l_hostbridge_occupancy_2m` composes the product mux, bridge, host-window
model and 16550 at the board's 12.5 MHz clock with divisor 6 and alternating
62/63-clock character periods. A simulation-only wrapper observes the actual
mux RX 64-byte queue, mux console TX 1024-byte FIFO and 16550 RX/TX 16-byte
FIFOs once per cycle. These count probes do not control the polled guest
service, which uses public LSR/RBR/THR registers; they are absent from the
product RTL, MMIO map and fitted image.

Seed 205 sends a CRC-checked 2400-byte VGA FRAME while 256 independent
host-to-guest console bytes arrive at the exact-average wire rate and the
guest emits 256 other bytes. The host response splitter checks all 600
independently generated words, ten ordered chunks and DONE; the guest and
host console scoreboards compare every byte. The guest deliberately delays
its first RX reads until eight host characters arrive, and the fixture stalls
the active bridge response for eight character times while UART TX continues.
The test requires zero mux RX/TX and 16550 RX drops, logs each peak/capacity,
and finishes within 400,000 cycles. The measured seed-205 peaks are mux RX
15/64, mux TX 254/1024, 16550 RX 9/16 and 16550 TX 8/16 with zero drops.
The `FRAME` block is the source of console-TX backpressure in this test.

These are **simulation** occupancy measurements for this finite traffic and
service schedule. They do not establish a board queue high-water mark, USB
latency, Linux scheduler worst case, physical VGA output or an absence of
overrun under arbitrary traffic. Physical diagnostics currently expose drops
and framing errors, not queue occupancy; the final-source physical protocol
matrix remains a separate acceptance requirement.

## Injected RX faults during a frame stream

`n2l_hostbridge_rx_faults_2m` (fixture `n2l_hostbridge_rx_fault_fixture.sv`,
test `test_hostbridge_rx_faults.py`, seed 206, 300,000 cycles) runs at
12.5 MHz with divisor 6. The host drives the serial pin at exactly 500 ns per
bit into the product `n2l_uart_phy`. The PHY feeds the bridge fixture: the
product mux, bridge and `n2l_hostwin`. The product 16550 receives the PHY
frame-error count, as it does in `n2l_soc`. The only private probe is the
fixture's host-port write strobe, used to count memory writes. Expected
bytes, words and counts come from the test's own stimulus.

After a claim, the test starts a FRAME and injects two faults before the
frame's DONE:

1. **Framing error.** One `0xA5` character with a low stop bit is followed
   at once by a valid version-1 WRITE to the shared window. The PHY must drop
   the faulted character and count one frame error. The WRITE then remains a
   clean candidate and is answered `BUSY` while the frame is active.
2. **RX overrun.** The guest stops reading while 24 console characters
   arrive. The 16550 must keep the first 16, count 8 drops and set
   `LSR.OE`. A refresh PING during the overrun must still be answered.

The test then requires all of the following:

- **Bounded terminal outcome:** all ten ordered, CRC-checked chunks equal
  the image, and DONE arrives within the cycle bound.
- **No memory write:** the write strobe count is zero through the whole
  fault phase.
- **Clean console:**
  - `OE` is reported once and clears on the LSR read.
  - The guest receives exactly the first 16 flood bytes, then later host
    text intact.
  - No faulted or packet byte reaches the guest.
  - Owned guest output, including `0xA5` and `0x5A`, reaches the host
    splitter exactly.
  - The mux RX and TX drop counters stay zero.
- **Re-claimable bridge:**
  - The token releases and a new token claims.
  - A 16-word READ_BURST returns the image.
  - One WRITE lands, which proves the write probe observes real writes, and
    reads back.
  - The diagnostic word stays at one frame error and eight RX drops.

Two mutants must fail this target: a PHY that accepts a low stop bit, and a
16550 that never sets `OE` on a full-FIFO drop. This is simulation evidence
for the byte and pin interface only. It is not USB, Linux driver or board
behaviour.

## Real VGA contention during streaming

`n2l_hostbridge_contention` composes the product mux and bridge with the actual
bus/VGA/common RAM closure from `n2l_vga_bus_fixture`. It runs at12.5MHz,
seed161, within30000cycles/300s. Core writes occupy five of every nine cycles,
rewriting a known visible cell while 600 unique words are captured. The oracle
requires all ten CRC-checked chunks and DONE with exact sequence, identity,
address, count and data; accepted addresses must be exactly the600 ascending
word addresses, with no loss or duplication. Blocked requests retain their
address and at least100 blocked cycles must occur. Permanent core contention
must return one bounded MEMORY_ERROR without a partial chunk or accepted read,
then allow an explicit ownership release. This complements the public bus
collision/held-response test in [platform DV](../platform/DV.md).
