# Fixed VGA capture artifact and reconstruction

Source: [helper](../../../src/nand2linux/sw/vga_text/vga_capture.c),
[decoder](../../../src/nand2linux/tools/n2l_capture_media.py).
The canonical [platform VGA contract](../../src/nand2linux/platform/MAS.md)
owns registers, memories, palette and pixel timing. The fixed artifact path
has no device transport/CLI, no default execution and no publication action;
the [live readout recorder](#live-readout-recording) is the device-side tool.

## Acquisition

The libc helper takes no arguments. It opens `/dev/mem` O_RDONLY|O_SYNC and
maps exactly three pages from0x30000000 PROT_READ/MAP_SHARED. It samples only
CTRL/COLOR/STATUS/GEOMETRY,600 visible character words at+0x1000 and1024 font
words at+0x2000; the fourth page and unused text bytes are not read. It shares
the existing `text_words` acquisition routine; no memory writes are performed.

Each sample is four control words,2400 cell bytes,4096 font bytes and four
control words again. All reads are naturally aligned volatile uint32 accesses.
The two samples are separated by at least50ms using CLOCK_MONOTONIC; the
acquisition through cleanup/output completion must be strictly below2seconds
from the first timestamp. Equality at the deadline fails. Interrupted sleep,
clock rollback/error, short interval, malformed registers, changed settings,
changed cells/font or cleanup failure produce nonzero status. STATUS may change
within its three-bit mask; it is not a frame identifier. Other controls must be
stable; geometry must equal0x10081e50. Output starts only after successful
acquisition/unmap/close. Short positive writes progress; zero/error/oversized
write fails, possibly leaving a partial artifact. No automatic retries.

These are observed deadline checks, not preemption of blocked Linux syscalls;
the caller must additionally supervise the process. Success requires BOTH full
artifact validation and independently observed exit0. A complete byte stream
alone cannot prove successful process completion or authentic source identity.
Redirect stdout to a fresh ordinary file before execution; do not print the
capture while reading the mirrored display. Existing single-owner Files download
can retrieve the completed file with size/hash verification. The checked ordinary
Session alternative below provides equivalent artifact/exit evidence without
requiring a Files relay. No helper upload, target compile, capture or image
deployment is implicit.

### Checked ordinary Session alternative

Reuse the existing [console Session](../n2l-console/SPEC.md) and its explicit
checked upload-only bootstrap for the independently qualified helper ELF; upload
requires exact source/ELF identity, size/hash verification and no-replace publication.
Uploading the capture helper never activates it as a workbench relay. Capture and
retrieval are separate explicit checked `Session.exec` operations by the same
verified Linux owner after completed handback, with no unresolved guest/native
ownership, queued input or unrelated writers. No new transport or protocol is added.

Capture in a subshell with no-clobber redirection to a fresh ordinary guest file;
the outer shell must survive to report the helper's exact exit status. Require
observed status0 and the checked prompt strictly within a prospectively chosen
30s aggregate bound, including command delivery and reply. The caller independently
checks finite monotonic start/end observations with end>=start and elapsed time
strictly less than30s for each operation; a Session success
at deadline equality is insufficient. The helper's internal
strict2s acquisition/cleanup/output limit remains unchanged. No BusyBox timeout
applet is assumed. Timeout, nonzero status, disconnect, malformed/reordered reply
or incomplete handback rejects acceptance and leaves target state unknown until
explicitly resolved; host timeout is not process termination. Never retry implicitly.

After successful capture, separate checked commands obtain exact file size13120
and SHA256, then base64-encode that completed file for retrieval. Only the encoder's
stdout may use the existing fixed `/dev/ttyS0` bypass, as in `readtext`'s
`uart-ttyS0` profile: command echo, stderr, status and prompt keep their ordinary
checked route. Check that device is a writable character device; do not change
termios/baud, add a second reader or print binary capture bytes. This avoids
mirroring the encoded payload to VGA, but does not guarantee ordering between
the two output routes; any checked echo/status/prompt mismatch fails closed.
Each metadata/retrieval operation has its own prospective30s bound.

Retain raw RX/TX and checked operation results/timestamps. In addition to successful
checked echo/status/prompt, extract and validate the exact raw reply body slice
before any lossy console normalization: `Session.normalize` strips SGR, so its
returned body alone cannot prove strict transport contents. Accept only base64
alphabet/padding and LF or CRLF encoder line endings, reject all escape sequences,
stray CR or extra bytes, then normalize only CRLF to LF. Decode strictly and reject
noncanonical encoding or extra data. Require
exact13120 decoded bytes and equality with the guest file SHA256 before normal
artifact/font decoding. A byte count, hash or complete stream alone cannot replace
the independently observed helper exit0. Retain the same producer/source/font and
actually loaded SOF/kernel/DTB/rootfs identities, quiet-writer limitations, privacy,
media and independent-publication review as for Files retrieval. This alternative
does not satisfy or replace Files throughput or concurrent-input acceptance.

## Format version1 (13120 bytes exactly, little endian)

| Offset | Content |
| --- | --- |
| 0 | Eight bytes ASCII `N2LCAP01` |
| 8 | uint32 total size13120, uint32 pass count2 |
| 16 | Four uint64 monotonic ns: first start/end, second start/end |
| 48 | Sixteen reserved zero bytes |
| 64 | First6528-byte sample |
| 6592 | Second6528-byte sample |

Sample offsets:0 four uint32 registers in CTRL/COLOR/STATUS/GEOMETRY order;
16 cells row-major byte indices;2416 font glyph-major row bytes;6512 the four
registers again. The host rejects trailing/missing bytes, wrong header/masks,
time reversal, elapsed>=2s, separation<50ms or unequal non-STATUS sample data.
`decode(data, font_reference)` requires an exact4096-byte reference qualified
from the actual final build, never a substitute for font readback.

Two equal samples cannot rule out ABA updates, tearing, cross-clock collisions
or a transient setting between reads. Stop unrelated writers/probes during a
separately authorized capture, retain timestamps and label the quiet-writer
assumption. Software cursor changes are real cell changes, not host overlays.
No atomic scan, physical refresh-rate, monitor-color or photographic claim follows.

## Offline media

`rgb(capture)` returns640*480 RGB8 bytes. Cell=(y//16)*80+x//8;
font row=font[cell_value*16+y%16], selected bit=x%8. Enable0 produces black;
otherwise color high nibble selects foreground and low nibble background.
IRGB intensity selects F/5 rather than A/0 channel levels, then channels are
multiplied by17. No font smoothing, text decoding or guessed cursor is added.

`encode_media(first, second, durations=(1000,1000))` returns PNG/GIF bytes
without filesystem writes. Pillow is an offline encoding/decoding dependency
(host checkpoint tested with10.2.0). Exactly two different RGB frames are
required. GIF uses the exact16-entry digital palette with no quantization;
durations are10ms multiples in[10,10000], explicitly editorial rather than
real-time FPS. `verify_media` decodes PNG and all composed GIF frames and checks
dimensions, exact RGB bytes, frame count, duration and loop metadata.

The caller records capture/producer/final source, loaded SOF/kernel/DTB/rootfs,
helper and font source/reference hashes plus exit status, raw artifacts and
rendered RGB/media hashes. Linux VGA8x16's actual GPL-2.0 notice and corresponding
source/license obligations must accompany eventual publication. Current source
or synthetic test artifacts do not establish loaded-image identity. Raw files
remain ignored; publication requires the separate acceptance below.

## Live readout recording

Source: [recorder](../../../src/nand2linux/tools/n2l_vga_record.py). It records
the running board's 2400 text cells through the hardware
[FRAME readout](../../src/nand2linux/hostbridge/HAS.md#bounded-vga-text-frame-streaming).
It needs no guest helper and does not stop Linux. Unlike the fixed artifact
above, each readout is one progressive pass, so it suits animation.

`session --firmware FW --kernel IMAGE --dtb DTB [--boot-record vga|uart]
[--program ELF --arguments A | --script FILE [--seed N]] [--interval S]
[--quiet S] [--boot-seconds S] [--run-seconds S] [--yes]`
without `--yes` prints the plan and opens no port or JTAG cable. With it, it
refuses like the
[headless boot](../n2l-console/SPEC.md#headless-board-actions). It then runs
the same DMA plan and Session, and records in two phases. The first is the
boot, recorded one of two ways (`--boot-record`, default `vga`); the second is
an optional program run or typed shell script:

- **boot (`vga`).** Directly after its own DMA load (`observe_boot=False`, so the load
  returns at CPU release instead of draining the boot log), while the Session is
  `boot-pending` at 2 Mbaud, it claims the bridge. This is the only bridge
  claim before a checked prompt, and only this explicit phase makes it.
  It sends PING at CPU release and retries until the bridge answers. On the
  board the PING sent at release is not answered (the cause was not
  investigated) and the claim succeeds about 1.0 s after release, during the
  early kernel boot, before the Linux VGA console takes over (about 1.5 s).
  FRAME readouts then stream to the end of the boot. The splitter's console
  bytes extend the Session's boot transcript. The phase ends once a prompt has
  appeared at the start of a line, anywhere in that text, and the console has
  then stayed quiet for `--quiet` seconds (default 2). Kernel messages such as
  `random: crng init done` may follow the prompt. The recorder then
  releases the token, and the ordinary post-DMA `sync_linux` proves the prompt.
- **boot (`uart`).** Directly after the same DMA load, still `boot-pending` at
  2 Mbaud, `uart_boot` claims nothing and sends nothing. It keeps every
  console byte from CPU release, through the OpenSBI banner and the kernel log,
  to the prompt, logging each driver read with its host monotonic and UTC
  arrival time. It ends, like the VGA boot phase, once a line-start prompt has
  appeared and the console has stayed quiet for `--quiet` seconds. The bytes
  extend the boot transcript and the ordinary post-DMA `sync_linux` proves the
  prompt. Arrival times are host read times: they include the USB serial
  adapter's buffering (its latency timer), not the board's transmit instants.
  This boot is never perturbed by a readout, because none is taken.
- **run** (with `--program`). The ELF is staged into the FPGA Inbox by checked
  base64 shell lines, decoded and hashed on the guest, then checked by the
  image's Run preparation (`n2l_build_run`). A bridge probe and an approved
  foreground Run start it. The console's normal admission then lets the
  recorder stream until the console text ends with the prompt and stays quiet
  for `--quiet` seconds.
  A final `sync_linux` proves the shell.
- **script** (with `--script`, instead of `--program`). After the font check
  the JTAG keyboard ([common endpoint](../../src/common/jtag/HAS.md), console
  Settings' exact cable and device, as `n2l_headless type`) opens. It cannot
  open earlier: the endpoint is held in the SoC's functional reset while the
  boot loader owns the board, and its status reads invalid. The recorder claims the bridge with the console's
  normal admission (checked Linux) and streams FRAME readouts while a thread
  types the script's steps through the JTAG keyboard, so the UART carries only
  readouts and the shell's echoed console text. `type TEXT` waits for the
  console text to end with the prompt, pauses 0.8 s, then types TEXT and Enter;
  `press TEXT` types at once without Enter (for example `q` to quit `top`);
  `wait S` holds. No console text since the claim counts as
  the prompt, which the sync and font check just proved. Each key is a press (make codes, 30 ms, break codes), and the
  next key starts a seeded uniform 0.12 to 0.22 s after the previous one
  (`--seed`, default 533, recorded). Every step and key is logged with host
  monotonic and UTC times. The phase ends once the script has finished and the
  console text ends with the prompt and has stayed quiet for `--quiet`
  seconds. A typing error (for example uncertain JTAG delivery) ends the
  script, is recorded and makes the run unpublishable; on any exit the typist
  stops between keys, never leaving a key pressed by choice. A typist that
  does not stop in time is recorded as `stop_error`, which also makes the run
  unpublishable, without hiding the phase's own error; the logs are closed and
  the keyboard transport is closed either way. A final
  `sync_linux` proves the shell. The showcase script is
  [`n2l_vga_shell_demo.txt`](../../../src/nand2linux/tools/n2l_vga_shell_demo.txt).

Each readout starts at least `--interval` (default 0.1 s) after the previous
one. A readout is 2740 wire bytes, about 14 ms at 2 Mbaud, so the default uses
about 14 % of the wire and the console keeps the rest. Between readouts the
recorder keeps draining console bytes. The board's 1024-byte console FIFO is
finite (hostbridge HAS), so a much shorter interval can lose console bytes,
which are counted. A lost readout (CRC or framing) is dropped and counted,
never published. Twenty consecutive losses fault the run. Resync discards
are counted too, because bytes discarded while hunting include console text.
Each phase is bounded (`--boot-seconds`, `--run-seconds`).

Output goes below `workdir/vga-record/<time>/`: `boot.jsonl`, `run.jsonl` and
`script.jsonl` (one object per complete readout, with index, host monotonic
request/receive times, UTC time and the grid as hex), `uart.jsonl` (one object
per UART read: index, host monotonic and UTC arrival time, bytes as hex; the
first, possibly empty, holds bytes already pending at CPU release),
`keys.jsonl` (script steps and keys), `boot-console.raw`, `run-console.raw`,
`script-console.raw`, raw RX/TX, events and `result.json`. The result records
image hashes, frame, drop and resync counts, the claim and prompt times after
DMA, the script identity, seed, key count and error, and the font check.

The bridge cannot read the font RAM or the registers. Rendering therefore
assumes the
[Linux driver's](../../../src/nand2linux/sw/linux/buildroot/package/n2l-vga-console/src/n2l_vga_con.c)
loaded state: the kernel VGA8x16 font
([reference source](../../showcase/nand2linux/linux-font-8x16.c), rows
bit-reversed; `linux_software.font_reference`), color `0x70` and enable `1`.
After the boot sync, `font_check` tests that assumption on the board. BusyBox
`dd` on `/dev/mem` returns no bytes for this window, so four checked shell lines
each read one 1 KiB quarter of the font RAM with 256 BusyBox `devmem` word
reads and hash the printed words with `sha256sum`. The reference quarters are
hashed in the same text form. Two more lines read CTRL and COLOR with `devmem`.
The result records each quarter's board and reference hash and both registers.
A mismatch, a wrong register or a run phase that did not end at the prompt
sets `publishable: false` and the exit status 1, as does a UART boot that did
not end at the prompt, a script error or a typist stop error; the recordings are still kept. Nothing is written to the VGA windows.

`render FRAMES --out GIF [--start N] [--end N] [--speed X] [--min-delay MS]
[--hold MS]` is offline and deterministic. It merges consecutive identical
grids. Each distinct grid lasts until the next differing readout arrives, in
real host receive time, divided by `--speed`. A grid whose scaled time is
under `--min-delay` (default 20 ms, because browsers stretch shorter GIF
delays) is skipped, and its time goes to the previous frame. Delays are
rounded to 10 ms, and the final frame is held `--hold` ms. By default the GIF
starts just before the first change from the initial screen. That initial
screen is the readout before the Linux VGA console takes over, kept as one
opening frame. Pixels come from `n2l_capture_media.indices` and `palette`
(exact IRGB, no quantization). `verify_gif` decodes every frame and compares
pixels and delays before anything is written. Any speed-up must appear in the
caption.

`render-uart CHUNKS --out GIF [--speed X] [--min-delay MS] [--hold MS] [--pause TEXT=MS ...]`
replays `uart.jsonl` through an 80x30 serial terminal and renders one screen
per arrival with the same merging, scheduling, font, palette and decode-back
check as `render`, in color `0xa0` (bright green on black) so that it is never
mistaken for a VGA readout. The terminal prints bytes from 0x20 (CP437 glyphs
above 0x7f) with deferred autowrap at column 80, and handles CR, LF with
scrolling, BS and TAB. CSI cursor position (`H`/`f`), erase in display (`J`)
and erase in line (`K`) are applied, and every other escape sequence is
consumed without effect. The GIF starts with the empty screen at CPU release.
Each `--pause TEXT=MS` (1 to 30000 ms) holds the screen of the first chunk
whose cumulative bytes first contain TEXT for MS more, so that a banner can be
read; every later frame moves by the same amount, and a TEXT that never
appears is refused. The summary lists each pause
by text, chunk and milliseconds, and the caption must name these holds as
editorial, like any speed-up. It is a rendering of real board UART bytes at their host arrival times, not a
VGA capture.

`transcript LEFT RIGHT` compares two boot transcripts from `Linux version` to
the first line-start prompt, with CRs and printk timestamps removed. It
exits 1 on any difference. A recorded boot compared with an unrecorded
headless boot shows whether the readout lost or garbled console bytes.

These are sequential memory readouts at host-chosen times. They are not raster
captures, a measured display refresh, or photographs. A readout taken while
Linux writes cells can mix old and new rows. This is real memory state, not a
host overlay.

## Publication

The [DevOps policy](../../bkm/bkm_devops.md#output-and-evidence) permits only
`wiki/showcase/nand2linux/linux-vga-text.png` and
`wiki/showcase/nand2linux/linux-vga-text-sampled.gif` for this capture path.
Both are 640x480; their combined size must not exceed 256 KiB. The PNG matches
the first reconstructed frame. The GIF contains exactly the two distinct
verified frames and records editorial sampled durations, never an inferred
physical refresh rate. No files are promoted merely because the encoder passes
synthetic tests.

Before publication, an independent reviewer checks actual successful target
exits, raw artifact hashes, qualified final-image font equality, exact decoded
RGB equality, privacy and applicable source/license notices. Sanitized
`wiki/showcase/nand2linux/linux-vga-text-provenance.json` records source and
artifact identities, sample times, durations, media hashes and the sequential
read/quiet-writer limitations without private machine paths or raw logs.
Captions explicitly say memory-derived digital reconstruction. The Linux README
gallery changes only after these gates; webcam and UART-replay
assets and their evidence are not relabelled as these captures.

Live readout recordings publish only as the policy's
`de2-115-boot.gif`, `de2-115-donut.gif` and `de2-115-shell.gif`, and a UART
boot capture only as `de2-115-uart-boot.gif`, whose caption says it is a board
UART capture, not VGA, and names its editorial holds. They need a font check that
matches the board (all four quarters, COLOR `0x70`, CTRL `1`) and no lost
readout or resync byte in the rendered range. Each needs a caption that states
real-time or speed-up playback and the progressive-readout limitation. A
recorded session is accompanied by an unchanged webcam still
(`de2-115-webcam-{boot,donut,shell}.jpg`) taken while the matching readouts
stayed identical, unless the owner waives it for that capture; the manifest
then records the waiver. The published shell capture has no still by such a
waiver. The sanitized `de2-115-vga-manifest.json`
records source and image identities, the recorder revision, capture UTC times, readout counts, the
font and color check, the comparison with an unrecorded boot (transcript,
kernel times, prompt time), render parameters and media hashes, without local
paths. Frame logs and console transcripts stay in `workdir/`.

## Verification

`python3 -B -Werror -m unittest src.nand2linux.tools.tests.test_vga_capture
src.nand2linux.tools.tests.test_capture_media -v` runs short host C compilations
(5s each), actual helper with fake MMIO/syscalls (2s each), malformed/unstable
artifact tests, timing/mask/font negatives and exact PNG/GIF round-trip tests.
Every observed clock value, including cleanup and pre/post-output observations,
must be nondecreasing relative to the immediately previous observation. A full
byte stream followed by a failed exit is not an accepted capture. Tests exercise
rollback and exact/late deadline failures after output, including partial writes.
Compile-time bindings reject drift in the owning memory-map header's three
pages, register offsets and geometry; host compile adversaries mutate each bound
constant. The independent tile-based pixel oracle covers all 256 glyph IDs,
all rows/bits, the bottom-right cell and all 16 IRGB foreground/background colors;
high-bit masking, first-cell reuse and first-row reuse mutants are rejected.
No target ELF is executed. Physical raster qualification and real
final-image capture are separate acceptance gates, not inferred from these synthetic tests.

`python3 -B -Werror -m unittest src.nand2linux.tools.tests.test_n2l_vga_record -v`
drives the recorder against the progressive-memory fake bridge used by the
FRAME stream tests. It covers boot-phase streaming until prompt and quiet with
escaped console bytes kept complete, interval pacing, release, and explicit
admission refusals (wrong mode, wrong baud, run without admission). It also
covers grid merging with real intervals, speed scaling and short-frame folding,
deterministic GIF bytes with exact decoded pixels and delays, frame-log
round trip and refusals, the reference font bit order, and the transcript
comparison with printk timestamps removed and a lost byte detected. For the UART
boot and script phases it covers passive capture until prompt and quiet (a
late kernel line restarts the quiet, nothing is sent), its admission and bound,
the chunk log round trip and refusals, the terminal's wrapping, scrolling,
control bytes and escape sequences, `render-uart` delays, editorial pauses and
exact last-screen pixels, script parsing (including the committed showcase script), the typist's
prompt wait, key sequence, seeded intervals, error and stop paths, the script
phase ending only after the script and a trailing prompt, its admission, the
publication gate, a `--script` plan that opens neither board nor keyboard,
and the `--yes --script` orchestration with a fake console session and
keyboard: the keyboard opens only after `sync_linux` and the font check, the
typed keys and result fields are recorded, and on a typing error or a failing
phase the typist is stopped, the logs closed and the transport closed; a typist that
fails to stop is recorded as `stop_error` without masking the phase error.
