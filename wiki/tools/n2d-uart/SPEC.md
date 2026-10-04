# nand2doom host UART specification

## Bulk API and finite transfers

The bulk wire format is owned by [I/O MAS](../../src/nand2doom/io/MAS.md#bulk-wire-extension).
`Client.capabilities()` sends the non-mutating legacy capability query once and
requires N2B2/4096/flags3. `Client.bulk_write(address, data)` and
`Client.bulk_read(address, length)` each perform exactly one bulk exchange and
require prior successful capability discovery. Addresses and lengths are
word-aligned, with 4..4096 bytes; reads return exact bytes. A malformed request
is rejected locally before a transport write. Any uncertain transport/device
failure poisons the client; no fallback/retry/Resume follows. Device error
diagnostics retain completed-prefix count but never return partial read data
as success. Capability success does not prove the selected image was loaded.

`load MANIFEST --bulk --verify` retains pre-open full manifest snapshots, Halt,
all-byte stored readback comparison, reset-PC and optional explicit Resume.
Whole-word portions use bulk blocks; sub-word final bytes use masked legacy
Poke and exact legacy Peek comparison. Bulk transfer is explicit; existing
legacy callers retain their original command encoding. CLI `dump ADDRESS LENGTH
--output PATH --bulk` requires a maintained halted endpoint and writes a fresh
workdir-confined file only after all requested bytes validate. It never claims
frame/palette coherency, changes execution state, or reads side-effecting MMIO.

A whole-operation monotonic budget is distinct from each command timeout and
includes control, bulk data and verification. Before each request the client
reserves its complete transaction timeout; deadline exhaustion does not send
another request. The capture caller additionally owns its tighter 120-second
budget and clock history. Larger packets require no driver/registry changes:
16ms-response-latency plus 1Mbaud wire-time host models count two write and two
read exchanges per verified 8192 bytes, and 17 reads per 64000+1024 snapshot.
Modelled timing is not physical transfer-rate evidence.

`Client.operation_deadline` defaults to `None`; an owning caller can set an
absolute value in the same monotonic clock domain. CLI `--budget` defaults to
1800 seconds (finite, at least one transaction timeout, maximum 86400), starting
after open and covering the identity check onward. Capture integration must
keep its normal and cleanup phase deadlines distinct: reserving 105 seconds
for normal work must not prevent its authorized release cleanup through 120.
`BulkError.completed` is `None` on uncertain/malformed transport completion;
only a fully CRC-checked device error supplies a diagnostic completed prefix.
No caller may treat that prefix as an accepted partial image.

## Streaming load

The stream wire format is owned by
[I/O MAS](../../src/nand2doom/io/MAS.md#streaming-load-session).
`load MANIFEST --stream [--resume]` runs: identity Ping, maintained Halt,
stream Hello (identity `N2S1`), all segment bytes as windowed Write frames,
one chained stored-SDRAM Digest per segment, End, reset-PC, and optional
explicit Resume. It cannot be combined with `--bulk` or `--verify`: the
chained digest of stored SDRAM, compared with the snapshot before reset-PC,
is its verification. Frames are at most 1024 bytes at 1024-byte offsets inside
each segment; a segment's final partial word is a short last frame, so no
masked Poke is needed.

`StreamSession` keeps up to eight frames in flight without waiting for each
reply. Each frame carries its absolute address, so a resend is idempotent and
a different sequence number identifies each transmission. Replies arrive in
frame order: a reply for a later frame marks every earlier unanswered frame
lost. Lost frames, frames answered checksum, memory, timeout, grant or busy,
and frames still unanswered after the window timeout (the larger of 0.2 s and
three window wire times, plus 50 ms latency) are resent, each at most eight
times. Any other status, an unexpected reply kind, a wrong identity, a digest
mismatch, a short write, an exhausted retry budget or the whole-operation
budget stops the load with `StreamError`, poisons the client and sends no
reset-PC or Resume; the endpoint stays halted. Hello is resent up to three
times. A Digest waits for its reply with a timeout scaled to its length.
Stale replies (for transmissions already resent) are ignored, and reply
parsing resynchronizes on the `0x7a` start byte and CRC-8.

A stream load interrupted mid-frame (killed host, cable fault) needs no reset.
The device drops the partial frame after its 40 ms frame gap and closes the
session after 2 s of silence. Every invocation begins with legacy Ping and
Halt, and inside a session those bytes are treated as stream data. The
operator therefore waits at least 2 s after an interrupted stream before the
next invocation. No reset, reprogram or recovery command is needed.

The link rate is a property of the loaded image. `--baud` (default
`uart.json` `baudrate`, 1 Mbaud) selects the port rate for every command. It
accepts an integer or a board name from `uart.json` `board_baudrates`:
`de10_lite` is 1,000,000 and `de2_115` is 3,000,000, the FT232R maximum.
`n2d_capture.py` and `n2d_control.py` take the same option, and pass the
rate to the shared `open_serial`. The plan prints
the stream frame count and the wire time at that rate; for the pinned Doom
manifest (29,172,220 bytes, 28,490 frames) that is 98.9 s at 3 Mbaud and
296.6 s at 1 Mbaud, plus the device-bound stored-SDRAM digest scans and no
per-frame turnaround. Modelled timing is not physical transfer-rate evidence.

## Existing command interface

[`n2d_uart.py`](../../../src/nand2doom/tools/n2d_uart.py) preserves the legacy API of the
[`N2D1 and bulk codec`](../../../src/nand2doom/tools/n2d_uart_debug_host.py).
[`uart.json`](../../../src/nand2doom/cfg/uart.json) records host baud, identity,
and allowed windows matching the [I/O protocol](../../src/nand2doom/io/MAS.md).
The existing serial-pin DV consumers retain the codec's API and wire behavior.

Run from the checkout root with Python 3.10 or newer (including native Windows
Python). Global options precede the command. Numeric arguments accept decimal
or a `0x` prefix. Examples below are hardware-free:

```text
python src/nand2doom/tools/n2d_uart.py --help
python src/nand2doom/tools/n2d_uart.py --dry-run ping
python src/nand2doom/tools/n2d_uart.py --dry-run peek 0 8
python src/nand2doom/tools/n2d_uart.py --dry-run poke 0 0x12345678 --byte-enable 15
python src/nand2doom/tools/n2d_uart.py --dry-run input 0x31c
python src/nand2doom/tools/n2d_uart.py --dry-run load workdir/software/n2d_validation/manifest.json --verify
python src/nand2doom/tools/n2d_uart.py --dry-run caps
python src/nand2doom/tools/n2d_uart.py --dry-run load workdir/software/n2d_validation/manifest.json --bulk --verify
python src/nand2doom/tools/n2d_uart.py --dry-run dump 0x10000000 64000 --bulk --output workdir/frame.bin
python src/nand2doom/tools/n2d_uart.py --baud de2_115 --dry-run load workdir/software/n2d_doom/manifest.json --stream
```

| Command | Contract |
| --- | --- |
| `ping` | Return N2D1 identity and acknowledged halt bit. |
| `caps` | Query/validate N2B2 identity, 4096-byte maximum and write/read flags. |
| `halt` / `resume` | Explicit execution control; no implicit halt for ordinary peek/poke/reset-PC. |
| `reset-pc ADDRESS` | Aligned SDRAM entry; CPU must already be maintained/halted. |
| `peek ADDRESS COUNT` | 1..8 aligned words in one allowed debug window. Print hexadecimal words. |
| `poke ADDRESS WORD... [--byte-enable MASK]` | 1..8 unsigned words, mask 1..15 (default 15), same bounded windows. |
| `input EVENT` | One ten-bit `{extended, break, scan_code}` event, no CPU halt required. |
| `load MANIFEST [--verify] [--resume]` | Validate all segments, Ping, Halt, acknowledged writes, optional chunk readback, reset-PC, optional Resume. |
| `load MANIFEST --bulk --verify [--resume]` | Capability check, maintained Halt, bulk writes/full readback and verified masked tails; explicit final Resume only. |
| `load MANIFEST --stream [--resume]` | Maintained Halt, windowed CRC-protected stream frames with idempotent resend, chained stored-SDRAM digest, reset-PC; explicit final Resume only. |
| `dump ADDRESS LENGTH --bulk --output workdir/FILE` | Require already maintained Halt; exact aligned SDRAM/framebuffer bytes, publish fresh file only after complete validation; no frame-ready claim. |

`--plan` aliases `--dry-run`. Plans never import serial, open a port, write an
output file, or send a packet. Ordinary single-command plans show an illustrative sequence-zero
command frame; live commands first send identity Ping, so their sequence is one.
Live calls require `--port PORT` with the explicitly identified OS port. There
is no port default, enumeration, or trial-write discovery. Bench ownership and
board/electrical identity must be established out of band under the
[FPGA contract](../../src/nand2doom/fpga/HAS.md). A different loaded protocol
must not be probed to determine ownership.

## Transport and failure

Pyserial is an optional live-only dependency (`python -m pip install pyserial`
in the intended host environment; native Windows pyserial 3.5 is supported).
The tool does not install it. One owned handle is configured for `--baud` and 8-N-1, no software/hardware flow control, DTR/RTS false before open,
nonblocking reads, and bounded writes. It neither purges buffers nor toggles
reset lines. OS/adapter behavior during open still requires bench coordination.
Timeout properties are not changed mid-packet, avoiding Windows line-state
reconfiguration while transmitting.

`--timeout SECONDS` defaults to 1, accepts finite 0.01..60, and bounds the whole
request write plus response read. The serial write timeout uses the same bound;
reads poll against a monotonic deadline. A request uses exactly one write call.
A partial write aborts rather than retransmitting or trying to finish a frame
across the FPGA parser's short inter-byte deadline. A successful full write is
followed by fragmented reads of exactly the header and bounded payload.

Response delimiter/version, command OR response bit, sequence, legal status,
exact command-dependent count, CRC, and Ping identity/halt field are validated.
An error response requires zero words. Stale or malformed data aborts without
resynchronization or flushing. Sequences advance modulo 256 within a session.
This is not a persistent replay guard across separate CLI invocations.

Any transport/device failure poisons the client; no subsequent command or retry
is allowed on that client. The CLI closes its owned handle on success/failure.
The platform's separate 65,536-clock Halt/maintenance allowance is 2.62144 ms,
within the existing default one-second command timeout. No host timeout or
wire-format change is required. A Halt timeout may leave the CPU stopped with
maintenance still active; Ping cannot establish completed maintenance, and a
later completion cannot repair unknown firmware clock history. The owning
[Halt contract](../../src/nand2doom/memory/MAS.md#maintained-halt-bound) does
not authorize automatic retry, reset, Resume, or reuse of a failed capture.
Exit codes are 0 success, 2 argument/manifest failure, and 3 dependency,
transport, device, readback, or close failure. An operator interrupt also closes
the handle and never sends recovery commands. After a failure, effects of an
unacknowledged transaction may be uncertain. The operator must inspect/recover
the endpoint before starting another invocation; do not blindly rerun a load.

## Manifest and loader

The loader accepts schema 1, little-endian RV32IM/ilp32 and the image builder's
map revision. Both existing builder spellings are supported: `entry_address`
or `entry`, and segment `file` or `path`. Conflicting aliases and duplicate JSON
keys fail. There must be 1..256 nonempty segments with integer aligned starts,
nonoverlapping byte ranges wholly inside SDRAM, and a complete aligned entry
instruction inside a segment. Partial final words are legal.

Files must resolve inside the manifest directory using portable relative
paths; Windows drive paths and backslashes are rejected on all platforms.
Exact lengths and SHA-256 are checked. Every byte is retained in an immutable
snapshot before open, so subsequent file changes cannot alter transmitted data.
Combined segment storage is bounded by SDRAM capacity. Other builder metadata
is not copied into a second host schema.

Engine/game-data metadata, a `.wad` segment, or use of the reserved high SDRAM
game-data window triggers Doom validation. Engine and Freedoom metadata must
exactly match the pinned owning [`n2d_doom.py` recipe](../../../src/nand2doom/tools/n2d_doom.py),
including URLs, versions/revision, archive digests, and license identifiers.
The WAD segment must also have the recipe's exact address, length, and SHA-256.
This validates the builder's declared provenance and asset identity; it does
not authenticate an arbitrary binary's source history. No assets are fetched.

Load begins only after identity Ping and successful maintained Halt. Full words
use at-most-eight-word LOAD packets; a one-to-three-byte tail uses one POKE with
only low byte lanes enabled. No read-modify-write is needed and adjacent bytes
are preserved. Each packet completes before the next starts. `--verify` peeks
at most eight words after each <=32-byte chunk and compares exactly the segment
bytes, ignoring unrelated lanes of the tail word. Verification is finite and
adds one round trip per chunk. Only after all segments succeed does reset-PC
select the entry; `--resume` then explicitly releases execution.

The plan prints bytes, write acknowledgement count, and a wire-only lower bound.
Runtime progress prints each segment and every approximately 64 KiB of
acknowledged bytes with measured rate and ETA. This is not whole-image atomicity:
earlier acknowledged packets remain on later failure. Error output reports
acknowledged byte count; no cleanup writes, automatic reset, or resume follow.
For roughly 29 MB, about 900,000 stop-and-wait packets are required. The wire-only
floor is roughly 450 seconds, while 2 ms of additional round-trip latency per
packet adds roughly 30 minutes; real throughput must be measured on the bench.

## Verification and reference inspection

The bulk design additionally inspected the block/CRC32 approach in owner-authored Linux baseline
`tools/fpga/n2l_uart_load.py` at pin
`5898f868902d75baf38c55d24e67b0800533dbce` (read-only). That CPU bootloader
uses different framing, payload CRC/echo, baud negotiation, optional compression
and retry policy. No source was copied. N2D2 protects its header as well as
payload, keeps fixed baud and never retries uncertain commands; it reuses the
local hardware atomic engine, not a 16550/CPU software loader. There is no
runtime reference-repository dependency.

[`test_n2d_uart.py`](../../../src/nand2doom/tools/tests/test_n2d_uart.py) uses a
fragmenting byte transport and deterministic fake memory. It checks every
command, identity gating, sequence wrap, CRC/header/count/status failures,
deadlines, short writes/reads, no retries, handle cleanup, pre-open rejection,
both manifest formats, Doom metadata/asset validation, multiple segments, all
tail lengths, sentinels, explicit resume, and failed-load stopping. Subprocess
help/dry-run checks disable site packages to prove pyserial is unnecessary.

```text
python -B -m unittest discover -s src/nand2doom/tools/tests -p test_n2d_uart.py -v
python -B -m unittest discover -s src/nand2doom/tools/tests -p test_n2d_uart_stream.py -v
python tools/build/build.py test n2d_uart_debug --verilator VERILATOR_PATH --seed 33
python tools/build/build.py test n2d_uart_debug_memory --verilator VERILATOR_PATH --seed 31
python tools/build/build.py test n2d_uart_stream --verilator VERILATOR_PATH --seed 125
```

[`test_n2d_uart_stream.py`](../../../src/nand2doom/tools/tests/test_n2d_uart_stream.py)
uses an independent in-order device model with fragmented reads and a fake
clock. It checks frame alignment and coverage, the clean command order,
recovery from a silently dropped frame, a checksum reply, a lost reply, reply
noise, a memory status and a lost final reply (window timeout), stopping on a
protocol rejection, the retry bound, a stored-digest mismatch, a wrong
identity, codec rejection of malformed frames and replies, the chained digest
identity, the Doom wire-time model, the dry-run plan and live CLI through an
injected opener, and `--baud` parsing plus its delivery to the opener in
`n2d_control` and `n2d_capture`.

The latter tests preserve the existing serial-pin [DV contract](../../src/nand2doom/io/DV.md).
Mock and Verilator results are not physical Windows/USB/FPGA acceptance.

Local owner-authored Linux baseline `tools/uart_ctrl/uart_ctrl.py` and `d2xx_transport.py`, and
nand2mario `tools/n2m/host/transport.py`, were inspected read-only for transport
patterns. No source was imported or adapted; this implementation is original
repository code. Their protocols, reset/purge/discovery behavior, and D2XX
backend are not adopted. N2D1 framing continues to use the existing local codec.
