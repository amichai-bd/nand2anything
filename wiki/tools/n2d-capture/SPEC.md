# nand2doom capture tool specification

## Inputs and CLI

[`n2d_capture.py`](../../../src/nand2doom/tools/n2d_capture.py) reuses
[`n2d_uart.Client`](../n2d-uart/SPEC.md), its codec, identity, packet limits,
poisoning, no-retry policy, and optional serial opener. There are no external
local-script imports. Python 3.10+ includes native Windows support.

```text
python -B src/nand2doom/tools/n2d_capture.py --help
python -B src/nand2doom/tools/n2d_capture.py --dry-run --manifest workdir/software/n2d_doom/manifest.json --hardware-image workdir/bench/validated.sof --output workdir/captures/frame01
```

Live operation additionally requires `--port` with the already identified OS
port and `--clock-history-attested`. These are operator inputs, not hardware
discovery or authorization. `--timeout` is finite 0.01..1 seconds (default 0.5)
for each complete transaction. A plan validates local inputs and prints the
resolved mailbox, required N2B2 capabilities, 17 payload transactions, exact block
lengths and deadline, without importing
serial, opening anything, or creating files/directories. Use `-B` to suppress
Python bytecode cache writes as in the examples.

The output must be a fresh directory beneath this checkout's `workdir/`, using
the Doom builder's symlink/output confinement. Planning additionally rejects
an existing non-directory component anywhere from `workdir` through the output,
and rejects a symlink at the workdir root as well as nested symlinks. Dry-run
and live entry return a handled planning failure before directory creation,
file writes or serial open; existing ancestors are never replaced. The manifest's normal N2D1
segment validation checks every binary/WAD byte before serial open. Capture
additionally verifies the ABI/layout, recipe digest, full ELF digest, and linked
identity bytes. The hardware image is read only to record its SHA-256; an
operator must establish its actual loading and source provenance separately.
No programmer is executed.

After an authorized live capture has returned successfully and closed its
handle, decode its `indices.bin` and `palette.bin` with the separate
`n2d_frame_decode.py` entry point. Keep all raw output under `workdir/`; the
[physical showcase recipe](../../showcase/doom/README.md#reconstructing-the-media)
documents the three-sample conversion and narrowly permitted publication set.
Planning is not bench authorization. A poisoned session or unknown prior clock
history requires explicit operator reconciliation before another invocation.

## Identity and exact addresses

The [Doom builder](../build/SPEC.md) computes a SHA-256 input identity from
owned firmware source hashes, builder source, adapted engine tree, pinned
engine/WAD hashes, verified libc artifacts and compiler version. It compiles
those 32 bytes as `n2d_capture_identity` before linking. After linking it resolves
unique symbols with build-time binutils, checks mailbox BSS kind/size/alignment
and identity bytes, and records the exact mailbox/identity addresses and full
ELF digest beside the existing binary/WAD digests. Linker assertions keep the
mailbox inside startup-cleared BSS and outside heap/stack/WAD allocations.

There is no circular hash: the embedded identity describes inputs; final ELF
and binary hashes are external manifest records. The host verifies their
correspondence through the builder manifest and embedded identity. This is
reproducible build provenance, not cryptographic authentication of arbitrary
source claims or a readback hash of all live firmware memory. The operator must
have loaded and verified these exact manifest segments. Runtime uses no `nm`,
compiler, WSL command, or ELF-address guess.

## Transaction order

1. Validate local inputs and explicit history attestation. Ping must identify a
   running N2D1 endpoint. An initially halted CPU has unknown halt age and is
   rejected without an automatic Resume. On the same Client negotiate N2B2,
   4096-byte maximum and flags3 before the first Halt. Unsupported capabilities
   fail without a second handle, legacy payload fallback or execution mutation.
2. Obtain maintained Halt and read/validate the initialized 24-word header.
   An outstanding request, error, stale READY, or exhausted sequence is rejected.
   A fresh invocation does not adopt an earlier snapshot. Explicit operator
   reconciliation must release an outstanding request and observe acknowledgement
   before another capture; uncertain history remains uncertain.
3. Resume, then use short Halt/header/Resume polls to observe a changed real
   clock-service generation within 15 seconds of operation start. Recheck IDLE,
   identity and accepted-sequence history. Issue `last+1` by writing only the
   host request word and verifying its readback while maintained halted.
4. Resume and poll until 30 seconds from start for READY with matching request,
   accepted and ready sequences, a changed generation, known palette, no pending
   commit and no error. PREPARING or partially published READY is not a snapshot.
5. Keep Halt continuously: use production `Client.bulk_read` for fifteen
   4096-byte and one 2560-byte framebuffer blocks, then one 1024-byte SDRAM
   palette-shadow block. Recheck all header words and reject upper palette bits.
   Mailbox/control traffic remains legacy; payload exchanges total exactly 17.
6. While still halted, write request=0 and verify it. Resume; poll for request=0,
   ready=0, IDLE and changed sample generation. Resume after that acknowledgement.
   Only this complete sequence permits success artifacts.

The accepted sequence is an ownership witness throughout release. Once any
header reports `last == owned sequence`, every later release header and every
acknowledgement poll must retain that value. Before a successful snapshot's
release write, reread and require the exact captured header; acknowledgement
must retain palette knowledge as well as the accepted sequence. A same-image
reset is invalid even if magic, ABI and identity still match. Observed ownership
loss disables automatic cleanup: send no release write or further Resume after
that validating header read. This also applies to an intermediate acknowledgement
poll that has not yet satisfied IDLE/sampling progress. Failures publish no
success artifacts or conditional continuity claim.

Pre-acceptance cancellation is distinct: bounded cleanup may observe the prior
accepted sequence until firmware accepts this request. If acceptance is observed,
the new sequence becomes mandatory for all subsequent release polls. Generation
is a wrapping u32 sample counter; only inequality proves a new sample. A numeric
decrease across wrap is valid and does not replace accepted-sequence validation.

A nonzero replacement/reset/header identity mismatch invalidates ownership;
there is no automatic cleanup against an unknown image or foreign request.
The host does not access inactive palette MMIO and never sends palette commits.

## Clock bounds and failures

The strict firmware sample gap is **less than 171.79869184 seconds** at 25 MHz.
The host cannot reconstruct earlier missed counter periods. History attestation
means the operator has established no earlier loss, exclusive endpoint ownership,
and a sample age of at most 10 seconds at entry. Success explicitly retains this
assumption; a newly observed generation does not certify earlier history.

The monotonic 120-second deadline starts before Ping and never resets on Resume,
polling, or generation changes. Fifteen seconds are reserved for bounded cleanup;
new dump/control commands must finish before the 105-second cutoff. Each command
reserves its whole fixed timeout before issue. Generation changes establish real
sampling before READY and after release; a Resume alone is never sample evidence.
The 10-second entry age plus whole 120-second operation leaves margin below a
counter period, including resampling. Pre-READY and release-ack polling halts
have a 5-second ordinary bound, far below the signed sleep half-period
85.89934592 seconds. Cleanup commands use the remaining whole-operation reserve.
READY park is outside `DG_SleepMs` and frequently services the production clock.

Capability and bulk calls use the same reservation and post-call elapsed-time
checks as control commands. The Capture caller owns these phase deadlines and
does not install a permanent 105-second `Client.operation_deadline` that could
block authorized cleanup through 120 seconds. Client and Capture use the same
monotonic time domain. A returned block is appended only after full Client
framing/status/address/sequence/length/CRC validation and Capture's post-check.
`BulkError.completed` is diagnostic only; no failed block prefix is image data.

On a healthy local deadline/validation abort with known ownership and remaining
reserve, the host writes/verifies release, resumes, observes release and sampling,
then discards the incomplete capture. Firmware ERROR acknowledgement permits
bounded cleanup but never successful image acceptance. A poisoned Client sends
no further request, release, retry, or Resume. Keyboard interruption similarly
performs no speculative cleanup. An OS close failure cannot produce success.

Failures write `failure.json` and `.partial` raw files; no `capture.json` is
written. The report marks continuity unknown, or `lost-clock-continuity` if the
elapsed duration plus entry-age bound reaches the strict period. The operator
must also treat any later unattended halt exceeding that bound as lost continuity;
the exited tool cannot measure future delay. No clock reset or automatic image
reload masks lost time. Long successful captures advance real elapsed game time.

## Artifacts and verification

The framebuffer blocks read the back-bank window. The firmware makes the back
bank equal to the displayed frame before READY (it completes the pending swap
and copies the front bank back), so the snapshot is the displayed image. The
window always reads a 320x200 index image: on half-width hardware (the
DE10-Lite) each stored even-x pixel is returned for both of its columns, so
`indices.bin` is already the 320-wide image reconstructed by pixel doubling.
`capture.json` records `horizontal_pairs_equal`, which is always true for a
half-width capture.

Successful fresh output contains `indices.bin`, `palette.bin`, and
`capture.json`: exact raw hashes; source/build recipe, ELF, firmware, WAD and
operator-selected hardware-image hashes; sequence, frame, committed video status,
clock generations, event order/monotonic timings, UTC timestamp, dimensions,
coherency method, conditional clock history and limitations; selected bulk
protocol, negotiated capabilities and exact framebuffer/shadow block lengths.
The operator-selected hardware hash must identify the actual validated new bulk
SOF; earlier source/API history is not proof of that hardware. Decoding is a separate
invocation of the existing lossless decoder; this tool produces no images itself.

Host byte-transport tests exercise the production Client, exact addresses/counts,
fragmentation, initial/foreign state, no sample progress, wrong READY, bad palette,
header changes, poison/no cleanup, and healthy deadline release. Firmware and
public-port RTL coverage belongs to the [software DV plan](../../src/nand2doom/software/DV.md).
No host mock or Verilator result certifies physical USB latency or Windows serial
operation.
