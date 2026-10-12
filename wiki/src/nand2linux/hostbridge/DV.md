# UART host bridge verification

<!-- wiki-budget: covers the bridge RTL, Files v2/v3/v4 native models and the console probe; every test list is a requirement-to-test map -->

## Strategy

Verilator 5.052 and cocotb 2.1.0 through the shared builder:
`python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json --workdir workdir/<slot> test <target> --verilator <verilator>`.
Tests drive public ports only and score against independent oracles (image
words, Python codecs, `struct`/`hashlib`). The guest C service, worker and
driver run natively through record harnesses; native and simulation results
are never physical, synthesis or USB-latency evidence. Exact source/image
binding, Quartus and the physical campaigns are qualified separately.

## Test map

| Requirement | Test | Command or target |
| --- | --- | --- |
| HB-R1, HB-R2, HB-R3 | [Unit contract](#unit-contract) | `n2l_hostbridge_contract`, `n2l_hostbridge_contract_paced` |
| HB-R3 | [SoC integration](#soc-integration) | `n2l_hostwin_soc`, `n2l_host_write_rejection`, `n2l_ps2_bus_contract` |
| HB-R4 | [Frame streaming](#bounded-vga-frame-streaming-verification), [contention](#real-vga-contention-during-streaming) | contract targets, `n2l_hostbridge_contention` |
| HB-R5 | [Bulk](#hardware-bulk-contract), [RX faults](#injected-rx-faults-during-a-frame-stream) | contract targets, `n2l_hostbridge_rx_faults_2m` |
| Buffer sizing | [Occupancy](#exact-rate-runtime-queue-occupancy) | `n2l_hostbridge_occupancy_2m` |
| HB-R6 | [Guest publication](#guest-file-publication-checks) | `test_n2l_hostd`, `test_linux_software`, `test_software` |
| HB-R7 | [Mailbox Files](#mailbox-files-guest-verification), [v3](#mailbox-v3-verification), [v4](#mailbox-v4-verification) | `test_n2l_mailbox*`, `test_n2l_digest` |
| Window probe | [Shared-window probe](#shared-window-probe) | `n2l_hostbridge_window_probe`, `test_n2l_window_probe` |

## Unit contract

Fixture `src/nand2linux/dv/hostbridge/n2l_hostbridge_fixture.sv` wraps the
product `n2l_uart_mux`, `n2l_hostbridge` and `n2l_hostwin` around a host-port
model answering like `n2l_bus` (DONE with the word next cycle for a whole-word
zero-data read inside the 4 KiB `vga_text` window, ERROR otherwise) over a
preloaded 1024-word image. `n2l_hostbridge_contract` runs FAST (`char_clks = 1`);
`_paced` uses `n2l_hostbridge_paced_fixture.sv` with `PACED = 1` (`bit_clks = 2`,
20 clocks per byte) for TX pacing, gated drain and candidate timeout. Test
`test_hostbridge.py`, seed 161, 80 ns clock, 1ns/1ps, lint control
`n2l_hostbridge_lint.v` first; waits scale by `char_clks_o` except the lease
(fixture `TOKEN_TIMEOUT_CYCLES = 4000`). The paced constant differs from the
board; the logic is the same. In order:

1. Console bytes pass both ways unclaimed without escape or loss; `A5 A5 31 32`
   reaches the console after the candidate timeout.
2. READ before claim `BUSY`; PING claims (`[16]`); a second token `BUSY` with
   `[17]`; refresh OK.
3. Owned TX escapes `0xA5`/`0x5A` on the raw wire; the splitter collapses them.
4. READ exact word and echo; misaligned `MISALIGNED_ADDR`; window end and RAM
   `DECODE_MISS`; `byte_en 0x3` `ILLEGAL_BYTE_EN`; WRITE to VGA
   `READ_ONLY_WRITE`; HALT `DECODE_MISS`; opcode `0x55` `UNKNOWN_OPCODE`. Window
   and mailbox: full and `0x3` lane WRITEs, four-word READ_BURST at the window
   end, past-end burst `DECODE_MISS`, VGA/RAM WRITE `READ_ONLY_WRITE`,
   `byte_en 0`, misalignment; CAPABILITY `0x4d420100`, descriptor writes, SEQ
   raises `mailbox_irq_o` and STATUS 1, six-word READ_BURST of the registers.
5. A flipped byte → no response and all 16 bytes to the console in order;
   valid-CRC version 2 → `UNSUPPORTED_VERSION`; owner unchanged.
6. 16-word READ_BURST with console bytes during the response: payload and CRC
   match, console text follows intact; window-crossing `DECODE_MISS`; 17 words
   `MALFORMED`.
7. Opcode `0x20` with byte enables 1/3/7/F and malformed 5: `UNKNOWN_OPCODE`,
   zero data.
8. A 9-byte candidate flushes after timeout; `ab`, PING, `cd` back to back
   yields console `abcd`, an answered PING and `con_rx_dropped` 0.
9. Owner release; new claim; after 2000 idle clocks a foreign claim is `BUSY`
   `[17]` and a foreign `data 0` PING OK `[17]` without refresh or release;
   4400 clocks after the owner's last packet the token lapses; `con_tx_dropped` 0.
10. 160 bytes one clock faster than a character all arrive; 80 back-to-back
    bytes fill the 64-entry queue, excess counted, delivered bytes an in-order
    subsequence (≥ 64), next byte passes.
11. Eight owned `Z`s then a PING: text intact, PING answered.

Codec unit tests (`python3 -B -W error -m unittest src.nand2linux.dv.hostbridge.test_hostbridge`)
pin CRC check value `0x29B1`, request layout, response parser, the escape
rule and scancode packing.

## SoC integration

- The bridge compiles into every `n2l_soc` target; `n2l_host_write_rejection`
  and `n2l_ps2_bus_contract` pass unchanged.
- `n2l_hostwin_soc` (`test_hostwin_soc.py`, seed 167, halt fixture, external
  host port): window WRITE/readback with lanes, last word reachable, next byte
  ERROR, RAM writes ERROR for masks `F/1/0`, capability, commit raises PLIC
  source 3 (read through the PLIC pending word), registers read back, host ACK
  write ignored. The hart then runs a 14-word program: spin on STATUS, store a
  word, echo the host's word, write SIZE (ignored) and ACK the SEQ; the host
  reads both words, STATUS 0, PLIC pending 0 and SIZE unchanged.
- `python3 tools/style/rtl_style.py check --project nand2linux` reports zero
  violations; the SoC fits with timing met
  ([warning contract](../fpga/DE2-115.md#quartus-warnings)).

## Hardware bulk contract

The contract targets cover v2 16/256/1024-byte transfers, full 64-word reads
and writes, end-of-window, crossing/unaligned/zero/65-word rejection,
rejected-header recovery, CRC failure, truncation and reset-only late-payload
quarantine, beside v1 and legacy console behaviour. The native Windows helper
test checks single-write bridge delivery separately from paced relay delivery.

## Bounded VGA frame streaming verification

The FAST and PACED targets call `frame_contract` after the legacy and bulk
checks, with literal opcodes/statuses, strict header and payload CRCs and
public-port models of TX backpressure and memory ERROR:

- Capability bit 19; every FRAME admission field; no read on rejection.
- 600 words: nine 64-word chunks plus one 24-word chunk, stable identity and
  sequence, ordered addresses, one DONE.
- `0x20` during a chunk header, one-slot overflow, overflowing v2 WRITE_BURST
  then an unsupported command, unsupported version, BUSY bulk write and mux
  recovery, wrong-identity cancel, no command bytes in the console.
- Repeated unsupported input cannot starve a frame: nine chunks alternate with
  rejections, final chunk and DONE precede the tenth, within 7000 FAST or
  70000 PACED clocks; a cancel after three rejections yields one CANCELLED and
  release without a second terminal.
- Escapes preserved across chunks; guest writes to the last chunk after the
  first completes are visible (progressive capture).
- Cancel and release during header and payload; cancel in the final chunk,
  during DONE and idle returns identity-echoing MALFORMED after exactly one
  DONE; after expiry BUSY.
- Lease expiry with TX stalls in header and payload completes only the begun
  chunk, then BUSY; a memory error after one chunk ends with identity and no
  DONE.

Assertions bound staging indices and frame offset and forbid memory writes
during a frame. Host tolerance of readout loss is tested offline by
`src/nand2linux/tools/tests/test_n2l_bridge_readout_loss.py`. Keyboard
coverage belongs to [input DV](../input/DV.md).

## Real VGA contention during streaming

`n2l_hostbridge_contention` composes the mux and bridge with the real
bus/VGA/common RAM closure of `n2l_vga_bus_fixture` at 12.5 MHz, seed 161,
within 30000 cycles/300 s. Core writes take five of every nine cycles on a
visible cell while 600 words are captured: all ten chunks and DONE must be
exact, accepted addresses exactly the 600 ascending words, blocked requests
keep their address and at least 100 blocked cycles occur. Permanent contention
returns one bounded MEMORY_ERROR without a partial chunk, then permits release.
Bus collision timing is in [platform DV](../platform/DV.md).

## Exact-rate runtime queue occupancy

`n2l_hostbridge_occupancy_2m`, seed 205, composes mux, bridge, window model and
16550 at 12.5 MHz, divisor 6, alternating 62/63-clock characters. A
simulation-only wrapper samples the mux RX (64), mux TX (1024) and 16550 RX/TX
(16) occupancies each cycle; the guest uses public LSR/RBR/THR. A CRC-checked
2400-byte FRAME runs while 256 host→guest console bytes arrive at the exact
wire rate and the guest emits 256 others; the guest delays its first reads for
eight characters and the fixture stalls the response for eight character
times. Required: zero drops everywhere, every byte and word scored, within
400,000 cycles. Measured peaks: mux RX 15/64, mux TX 254/1024, 16550 RX 9/16,
16550 TX 8/16. These are finite-schedule simulation figures, not board
high-water marks.

## Injected RX faults during a frame stream

`n2l_hostbridge_rx_faults_2m` (`n2l_hostbridge_rx_fault_fixture.sv`,
`test_hostbridge_rx_faults.py`, seed 206, 300,000 cycles, 12.5 MHz, divisor 6)
drives the pin at 500 ns per bit into the product `n2l_uart_phy`, mux, bridge,
`n2l_hostwin` and 16550 (which receives the PHY frame-error count). The only
private probe counts host-port writes. During a FRAME:

1. **Framing error.** `0xA5` with a low stop bit, then a valid v1 WRITE: the
   PHY drops the character and counts one error; the WRITE is answered `BUSY`.
2. **RX overrun.** 24 console characters while the guest stops reading: the
   16550 keeps 16, counts 8 drops and sets `LSR.OE`; a refresh PING is answered.

Required: ten exact chunks and DONE in bound; zero memory writes during the
fault phase; `OE` reported once and cleared on read; exactly the first 16 flood
bytes then later text intact; no faulted or packet byte at the guest; owned
`0xA5`/`0x5A` output exact; mux drops zero; then release, new claim, a 16-word
READ_BURST, one WRITE landing and the diagnostic word at one frame error and
eight drops. Mutants that must fail: a PHY accepting a low stop bit; a 16550
never setting `OE`.

## Shared-window probe

`n2l_hostbridge_window_probe` runs the console
[probe](../../../tools/n2l-console/WORKBENCH.md#shared-window-probe) (Session,
BridgeMemory, Exchange) unmodified over the FAST fixture wire, seed 208, within
400,000 cycles and 300 s (about 34,000 cycles measured). An independent token
preloads 4 KiB at `0xF000`; the probe saves, writes and reads back its pattern
(received WRITE_BURST payloads must equal the SPEC oracle pattern then the
background, digest matching), restores and releases; a fresh token rereads the
background and SEQ 0. With a pending SEQ the next probe refuses after claim,
three register reads and release. No console bytes or drops occur; wall-clock
host deadlines are widened, RTL timeouts are not.

`src/nand2linux/tools/tests/test_n2l_window_probe.py` uses the PacketBridge
fake: exact write/readback/restore (32 WRITE_BURST, 48 READ_BURST, no single
WRITE); range/alignment/seed refusals before any packet; non-idle Linux, baud,
pending and capability refusals; pattern mismatch faulting without restore;
failed restore; lost write never replayed; commit during the probe; deadline
after a write; unproven release; controller command, refusal and fault
handling. Every post-write failure keeps the guard holding the saved bytes.

## Guest file publication checks

`test_n2l_hostd` runs [`hostd_test.c`](../../../../src/nand2linux/sw/hostd/hostd_test.c)
(`python3 -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_hostd`):
names, descriptor layout, empty/single/multi-chunk files, mismatch and restart,
rejection, no-replace re-drop, symlink conflicts, reserved leftovers,
concurrent publishers, `.part` preservation, ENOSPC and the 256 KiB cap.
`test_linux_software` checks mount order, startup refusal and non-UART logging;
`test_software` the recipe pin. The native relay regression checks `/dev/ttyS0`
admission at `B115200`, `B500000`, `B2000000` and an unsupported rate.

## Mailbox Files guest verification

`python3 -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_mailbox`
drives records through the real guardian and worker, built by
`python3 -B -m src.nand2linux.tools.n2l_mailbox_native --output workdir/mailbox/native`.
The harness `mailbox-native` takes a nonzero test epoch; stdio carries LE32
length then one record (with `N2L_MAILBOX_TEST_DESCRIPTOR=1`, the 32-byte
descriptor digest follows the length and a mismatch exits 9 unanswered, as
`hostd.c`). It ticks supervision every 10 ms; EOF starts cleanup; SIGUSR1 kills
the owned worker (harness only). Paths stay under `workdir/`; no board device
is opened. Coverage:

- Empty and 256 KiB files, uploads/downloads, final hash, stat, preview/list,
  directory create/remove, delete; no-follow, no-replace, retarget, failed seal,
  cancel; helper output draining and exit-status replacement.
- Exact duplicate CHUNK/PUBLISH without duplicate effect; malformed batches
  before dispatch; stale epoch/transaction, wrong nonce, clean close/restart,
  worker loss keeping uncertainty.
- Entropy EAGAIN/EINTR/zero/hard error, blocking flags, no readiness before a
  valid epoch, atomic 0600 record and cleanup; Inbox creation and refusal of
  symlink, wrong mode/owner and non-directory without modification.
- Ledger capacity, read-only discovery without allocation, recorded nonces
  admitted at capacity.
- Driver ABI with fake MMIO and user copies: exclusive opens, private copy
  validation, stale replies, owner-close redelivery, legacy ACK refusal for
  RPC, response before ACK, ordered aligned writes, balanced IRQ masking,
  65536 + 12 response bytes accepted and one more refused before MMIO.
- Blocks of 16/256/1024/4096/65399/65400/65401/66560 bytes both ways, one
  worker event per block, separate terminal digest, 256 KiB reuse, cancel
  before the first and after a consumed block, epoch changes. Host tests
  assert the 65525-byte response layout, one credit, delayed receipts under the
  600 s deadline and two write phases plus one read per 256-byte chunk;
  `workdir/mailbox/native/block-timing.json` records diagnostic timings.

[`test_n2l_mailbox_batch.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_batch.py)
runs the native `P` sequence source against the packet model for empty,
1000-byte and 33,632-byte CHUNKs with and without pending polls: identical
packet bytes and writes batched or not, bounded sequence size and count, the
exact accepted prefix and nothing after a refused burst or descriptor write, no
replay after a lost commit reply, phase/batch deadlines on a fake clock and
adapter reply-code rejection. Existing relay tests
([`wire_test.c`](../../../../src/nand2linux/sw/workbench/wire_test.c) via
`n2l_workbench_guest_test`) must pass unchanged; changing
`sw/live/frame_codec.h` needs both relay regressions and a rebuilt relay.

## Mailbox v3 verification

[`test_n2l_mailbox_v3.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_v3.py)
drives the real guest through an independent Python record oracle:

- v3 HELLO/OPEN, v2 HELLO on the same daemon, unknown- and wrong-version
  refusal; a v2-only daemon (`-DN2L_MAILBOX_MAX_VERSION=2`, default 4) answers
  v3 HELLO with bare v2 MALFORMED then serves v2 HELLO, OPEN, a copy and CLOSE.
- Credit-2 CHUNK/NEXT with wait 0 and wait 1.
- Whole-batch refusal (`applied` 0, no worker write, then UNCERTAIN): receipt
  plus three CHUNKs over credit, CHUNK behind two slots, child receipt then a
  receipt for an untransmitted file event.
- Exact redelivery cached; replayed ID, guessed receipt, reordered IDs fail
  closed.
- Setup and publish chains, CONFLICT then RETARGET>PUBLISH, failed SEAL failing
  its chain; MODE>PUBLISH and PUBLISH without SEAL fail EINVAL.
- Refusal at dispatch index 3 and 1 reports `applied` = k with the prefix run once.
- 0, 1, block-boundary and 1 MiB files byte-exact; 1 MiB + 1 BEGIN refused;
  bounded idle hold; record counts printed for 33,632-byte and 1 MiB copies.

[`test_n2l_mailbox_native.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_native.py)
runs the production client against the real guest on virtual clocks:

| Class | Model and requirement |
| --- | --- |
| `SlowGuestV3Tests` | 32 ms per 256-byte burst; 0.1 s + 80 µs per request/response byte; 1000 ms hold. A two-and-a-bit-block file round-trips; a guest 4× slower than the allowance fails "response timeout; outcome unresolved" with no repeated SEQ or later write. |
| `SlowHashV3Tests`, `SlowerHashV3Tests` | Worker clock 50× real time; rehash ≈ 56 µs/byte. The board's 1 MiB Copy (STAT, CANCEL, setup, 17 CHUNKs, receipts, publish chain) obeys `assert_copy_order`: exact setup prefix with lone final receipts; each CHUNK once; ≤ 2 CHUNK records without a receipt; no lone receipt before the last CHUNK; then receipts, one publish chain, receipts. All four rehashes fit; at 4× SEAL misses and the receipt fails "status 7; 1 leading frames applied" without publication. |
| `CopyOrderOracleTests` | The board schedule and other valid ones pass; duplicated/dropped CHUNK, credit overflow, early receipt, missing final receipt, mid-stream lone receipt, missing or second chain and out-of-order setup fail. |
| `OneCpuV3Tests`, `OneCpuSlowerV3Tests` | Daemon and worker pinned to one CPU; 56 µs/byte worker, 80 µs/byte daemon, competing hold, 50× clock. All 17 CHUNK events OK, worst streaming worker < 75 % of deadline (20 runs: CHUNK 52 %, NEXT 65 %, idle host only; loaded hosts can fail). Under a fixed 5 s it fails like the board (last CHUNK UNKNOWN `ECANCELED`, status 7, `applied` 1). At 4× one block fails closed. |
| `ExpiredAdmissionV3Tests`, `…V4Tests` | Worker killed (SIGUSR1) and reaped during the first CHUNK; the second record is refused whole with no event, publication, repeated SEQ or later write. |

## Mailbox v4 verification

Every v2/v3 test still passes (the v3 oracle treats version 5 as unknown).
[`test_n2l_digest.py`](../../../../src/nand2linux/tools/tests/test_n2l_digest.py)
anchors both xxHash32 implementations: seed-0 answers for `""`, `"a"`, `"abc"`
(and the `xxhash` package when installed); board values `02bdd06a` (1 MiB) and
`a7b1f59e` (256 KiB) of the benchmark pattern at every alignment and split;
[`digest_test.c`](../../../../src/nand2linux/sw/workbench/digest_test.c) against
`n2l_digest.py` over 19 lengths to 256 KiB + 3 (seed `0x4e324c31`), misalignment
0..3 and 12 splits; the SHA-256 selection. Ten guest and six host mutants
(constants, rotations, lane loads, stripe carry, length/tail, avalanche, byte
order) must be detected.

[`test_n2l_mailbox_v4.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_v4.py)
(real guest, v3 oracle):

- v4/v3/v2 HELLOs get exact capabilities, version 5 the bare v2 MALFORMED; an
  xxHash32 HELLO is MALFORMED.
- A v4 EXCHANGE with a SHA-256 digest, one flipped bit, a nonzero byte 36..63
  or a body bit flipped after digesting is MALFORMED without a temporary file;
  a correct empty EXCHANGE then succeeds.
- 0, 1, block, block + 1 and 1 MiB round trips; terminal NEXT carries xxHash32.
- Flipped bit, truncation, swapped chunks or zeroed block give SEAL EBADMSG,
  EINVAL for MODE and PUBLISH, no publication, CANCEL cleanup; a BEGIN with a
  nonzero byte 4..31 is MALFORMED.
- A v3 session on the v4 daemon keeps SHA-256; an xxHash32 BEGIN and a digest
  matching only bytes 0..3 fail SEAL.
- A SHA-256 descriptor on a v4 EXCHANGE exits the harness 9 unanswered; a
  one-bit host xxHash32 mutant gets MALFORMED OPEN and stays unresolved.
- Against capped daemons (`-DN2L_MAILBOX_MAX_VERSION=3` or `=2`) the client
  sends exactly HELLO 4, 3 (then 2) and one OPEN; v3 serves an upload.

[`test_n2l_mailbox_v4_host.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_v4_host.py)
(scripted daemons): one committed transaction per HELLO in fallback; fail
closed after one HELLO on v4 MALFORMED, v3 capability, v4 capability without
`digest=xxh32`, v3 MALFORMED or silence; xxHash32 record/descriptor digests
except HELLO, `mailbox_request_sha256` SHA-256, flipped or SHA-256 response
digest a mismatch; a download terminal accepts only the session digest.

`NativeMailboxV4Tests` reruns every native v2/v3 case through the v4 client and
checks post-HELLO record digests, the harness-checked descriptor and receipts
(host `sha256`, `check`, `verified_by` `guest-xxh32`); the
[Files workspace tests](../../../../src/nand2linux/tools/tests/test_n2l_files_workspace_ui.py)
check `check`/`verified_by` for FPGA, replace-readback and host receipts.
Timing model `V4_*` uses the [board-derived costs](HAS.md#deadlines):

| Class | Requirement |
| --- | --- |
| `SlowHashV4Tests` | 1 MiB board-order copy fits the v4 hash deadlines. |
| `SlowerHashV4Tests` | At 6× (121.4 s per rehash) SEAL misses 96.9 s and fails status 7; with the v3 term (159.9 s) it publishes and the test fails. |
| `OneCpuV4Tests` | Worst streaming worker < 75 % (6 runs: CHUNK 3.90–4.25 s of 11.54 s ≤ 37 %; NEXT 6.2–7.7 s of 18.08 s ≤ 43 %). |
| `OneCpuSlowerV4Tests` | At 6× block cost (236 µs/B, 15.5 s per block) a block misses CHUNK's deadline and fails closed. |

**Present check.** The console chooses `n2l-hostd --check` only from Session
proof of a v4 guest and never probes the binary (grepping it on image v3-009
took 16,052 NUL-split lines and overran the 25 s exec).
`BusyboxProbeTests` in
[`test_n2l_build_run.py`](../../../../src/nand2linux/tools/tests/test_n2l_build_run.py)
builds the pinned BusyBox `grep`/`tr`/ash: the old probe exceeds 20,000
allocator calls, each typed check line stays under 5,000 (both 0) and never
reads the binary; in ash on a PTY with 1,024 fds the v4 line reaches
`--check NAME SIZE` with stdin off the terminal, and the pre-CRC-03 line
reproduces `dup2(…,SIZE): Bad file descriptor`. `test_n2l_guided_build` and
`test_n2l_mailbox_host` cover the choice and proof lifetime. Mutants that must
fail: no `</dev/null`; binary grep restored; check without proof; v2/v3 proof
selecting it; proof kept across guest replacement or Session; DMA load, warm
reset or loader not ending proof; no space before `</dev/null`; stale proof
after a failed interval; no proof at a checked close.

## Physical acceptance

Not established by any test above; each campaign records exact source, image
and payload identities:

- Running Linux answers PING with the console usable; a frame read equals the
  screen; an injected `ls\n` executes in the Linux shell.
- At 2 Mbaud: claim/frame/key/release, Files browse, one copy each way with
  SHA256 and byte counts, timings, failed-framing and uncertain-write recovery,
  PHY frame-error and drop counters before, after and around a labelled
  wrong-rate test (only that test may add errors). `/dma-load` binds the N2DMA
  profile, rejects mismatched hashes before I/O and keeps N2L1 as rollback.
- Relay: rebuilt guest binary with matching SHA256, 2 Mbaud shell, clean
  READY/STOP handoff.
- v4 warm reset: one request, no host rate change, one 2 Mbaud
  `I`/`N2DMA\x01\x02\n` exchange; the retained v3 test keeps its 500 kbaud
  transition. Wrong rate or identifier, late baud change and uncertain request
  keep quarantine; a delayed echo prefix is drained without a second request,
  an unrelated byte prevents `I`. A pass needs the exact helper, a deployment
  attestation and a fresh DMA/Linux reload.
- Checked-shell receiver (PTY test: 384-byte record, signal reaps the reader
  before tty restore, 15 s size poll, 300 s final decode within the 2700 s run)
  needs board ACKs and published SHA256.
- Files: TUI and CLI, DMA load, Linux at 2 Mbaud, donut Copy and 1 MiB both ways
  byte-exact with wire/host/guest times, preview/list/delete, VGA
  pause/resume, refused repeat name, readonly `/host`; v4 adds new and repeat
  donut Copy and the present check, compared with run12, run13 and
  `1mib-counters-v3-008`.
