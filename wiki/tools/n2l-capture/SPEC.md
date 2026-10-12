# nand2linux VGA capture

Two read-only ways to turn the running board's VGA text hardware into media:
a fixed capture artifact with an exact offline renderer, and the
[live readout recorder](#live-readout-recording). Output is a **sequential
memory-derived digital reconstruction, not an atomic raster or photograph**;
cells alone and an assumed font or palette are insufficient evidence. No
private text, invented glyphs, substituted fonts, lossy colors, real-time FPS
claims, new UART protocol, MMIO server, automatic capture loop or device
discovery. The [platform VGA contract](../../src/nand2linux/platform/MAS.md)
owns registers, memories, palette and pixel timing. Helper compilation, target
execution, image identity, capture authorization and media publication are
separate gates; the cells-only `readtext` is a separate console command.

<!-- wiki-budget: one owner for the capture artifact, the live recorder's phases, renderers and publication gates, all cited by the recorder and showcase -->

## Fixed capture artifact

[Helper](../../../src/nand2linux/sw/vga_text/vga_capture.c) (libc, no
arguments): opens `/dev/mem` O_RDONLY|O_SYNC and maps exactly three pages from
`0x30000000` PROT_READ/MAP_SHARED, reading only CTRL/COLOR/STATUS/GEOMETRY, the
600 visible character words at +0x1000 and 1024 font words at +0x2000 (shared
`text_words` routine; never the fourth page, unused text bytes or a write).

| Rule | Contract |
| --- | --- |
| Sample | Four control words, 2400 cell bytes, 4096 font bytes, four control words again; naturally aligned volatile uint32 reads. |
| Timing | Two samples ≥ 50 ms apart (CLOCK_MONOTONIC); acquisition through cleanup and output completion strictly < 2 s from the first timestamp (equality fails). Every observation, cleanup and pre/post-output included, is nondecreasing. These are observed checks, not preemption: the caller supervises the process. |
| Stability | STATUS may change within its three-bit mask (not a frame identifier); other controls stable; GEOMETRY `0x10081e50`; cells and font unchanged between samples. |
| Failure | Interrupted sleep, clock rollback or error, short interval, malformed or changed registers, changed cells or font, cleanup failure: nonzero status. Output starts only after acquisition, unmap and close; short positive writes progress, zero/error/oversized writes fail (possibly leaving a partial artifact). No retries. |
| Success | BOTH full artifact validation and independently observed exit 0; a complete byte stream proves neither completion nor source identity. Redirect stdout to a fresh ordinary file (never print it on the mirrored display). |

**Format version 1** (13120 bytes exactly, little endian):

| Offset | Content |
| --- | --- |
| 0 | ASCII `N2LCAP01` |
| 8 | uint32 total size 13120, uint32 pass count 2 |
| 16 | Four uint64 monotonic ns: first start/end, second start/end |
| 48 | 16 reserved zero bytes |
| 64 | First 6528-byte sample |
| 6592 | Second 6528-byte sample |

Sample: offset 0 the four registers (CTRL, COLOR, STATUS, GEOMETRY); 16 cells
row-major; 2416 font glyph-major rows; 6512 the registers again. The host
rejects trailing or missing bytes, wrong header or masks, time reversal,
elapsed ≥ 2 s, separation < 50 ms or unequal non-STATUS data.
`decode(data, font_reference)` needs an exact 4096-byte reference qualified
from the actual final build (never a substitute for readback). Equal samples
cannot exclude ABA updates, tearing, cross-clock collisions or transients: stop
unrelated writers during an authorized capture and label the quiet-writer
assumption; software cursor changes are real cells.

### Retrieval

Either the single-owner Files download (size/hash verified), or the checked
ordinary [console Session](../n2l-console/SPEC.md) path; neither substitutes
for Files throughput or input acceptance, and nothing is implicit.

| Step | Contract |
| --- | --- |
| Upload | The console's checked upload-only bootstrap of the independently qualified helper ELF (exact identity, size/hash, no-replace); never activated as a relay. |
| Capture | A separate checked `Session.exec` by the same verified Linux owner after completed handback (no unresolved ownership, queued input or other writers): a subshell with no-clobber redirection to a fresh guest file; the outer shell reports the exact exit status. Observed status 0 and the checked prompt strictly within a prospective 30 s bound including delivery and reply (the caller checks finite monotonic start/end, end ≥ start, elapsed strictly < 30 s; equality fails); no BusyBox `timeout` assumed. Timeout, nonzero status, disconnect, malformed reply or incomplete handback rejects and leaves state unknown; never retried. |
| Metadata, retrieval | Separate checked commands (each 30 s) for exact size 13120 and SHA-256, then base64 of the file with only the encoder's stdout on the fixed `/dev/ttyS0` bypass (as `readtext` `uart-ttyS0`; the device checked as a writable character device; no termios, second reader or binary bytes). Ordering between the two routes is not guaranteed; any echo/status/prompt mismatch fails. |
| Validation | Keep raw RX/TX and timestamps. Extract the exact raw reply slice before lossy normalization (`Session.normalize` strips SGR): only base64 alphabet and padding with LF or CRLF line ends, no escapes, stray CR or extra bytes; normalize only CRLF; strict canonical decode; exactly 13120 bytes equal to the guest SHA-256; then artifact and font decoding. |

### Offline media

[Decoder](../../../src/nand2linux/tools/n2l_capture_media.py):

| API | Contract |
| --- | --- |
| `rgb(capture)` | 640×480 RGB8. Cell `(y//16)*80 + x//8`; font row `font[cell*16 + y%16]`, bit `x%8`. Enable 0 is black; otherwise COLOR high nibble foreground, low background; IRGB intensity selects F/5 instead of A/0, channels ×17. No smoothing, decoding or guessed cursor. |
| `encode_media(first, second, durations=(1000,1000))` | PNG and GIF bytes, no file writes (Pillow, host-tested 10.2.0); exactly two different frames; GIF uses the exact 16-entry palette, no quantization; durations multiples of 10 ms in [10, 10000], editorial. |
| `verify_media` | Decodes PNG and all GIF frames; checks dimensions, exact RGB, frame count, durations, loop. |

The caller records capture, producer and final source, loaded
SOF/kernel/DTB/rootfs, helper and font source/reference hashes, exit status,
raw artifacts and media hashes. Linux VGA8x16's GPL-2.0 notice and source
obligations accompany publication.

## Live readout recording

[Recorder](../../../src/nand2linux/tools/n2l_vga_record.py) of the 2400 text
cells through the hardware
[FRAME readout](../../src/nand2linux/hostbridge/HAS.md#bounded-vga-text-frame-streaming):
no guest helper, Linux keeps running, one progressive pass per readout (suits
animation).

```text
n2l_vga_record session --firmware FW --kernel IMAGE --dtb DTB [--boot-record vga|uart]
  [--program ELF --arguments A | --script FILE [--seed N]] [--interval S]
  [--quiet S] [--boot-seconds S] [--run-seconds S] [--yes]
n2l_vga_record render FRAMES --out GIF [--start N] [--end N] [--speed X] [--min-delay MS] [--hold MS]
n2l_vga_record render-uart CHUNKS --out GIF [--speed X] [--min-delay MS] [--hold MS] [--pause TEXT=MS ...]
n2l_vga_record transcript LEFT RIGHT
```

`session` without `--yes` prints the plan and opens no port or JTAG cable; with
it, it refuses like the [headless boot](../n2l-console/SPEC.md#headless-board-actions),
then runs the same DMA plan and Session with `observe_boot=False` and records
a boot phase then an optional program or script phase. Each phase is bounded
(`--boot-seconds`, `--run-seconds`); "quiet" below means the console text ends
with a line-start prompt (anywhere in that text for the boot) and stays quiet
for `--quiet` seconds (default 2); later kernel lines such as `random: crng
init done` restart it.

| Phase | Contract |
| --- | --- |
| Boot `vga` (default) | Directly after the DMA load, `boot-pending` at 2 Mbaud, it claims the bridge (the only claim before a checked prompt), sending PING at CPU release and retrying (on the board the release PING goes unanswered, cause uninvestigated; the claim succeeds about 1.0 s after release, before the Linux VGA console takes over at about 1.5 s). FRAME readouts stream to the end of boot; splitter console bytes extend the boot transcript; at quiet the token is released and the ordinary post-DMA `sync_linux` proves the prompt. |
| Boot `uart` | Same load, claims and sends nothing: keeps every console byte from release through OpenSBI and the kernel log, logging each driver read with host monotonic and UTC arrival times (host read times, including the adapter's latency timer); ends at quiet; `sync_linux` proves the prompt. Never perturbed by a readout. |
| Run (`--program`) | The ELF is staged into the Inbox by checked base64 shell lines, decoded and hashed, checked by the image's Run preparation (`n2l_build_run`); a bridge probe and an approved foreground Run start it; normal admission streams until quiet; a final `sync_linux` proves the shell. |
| Script (`--script`) | After the font check the JTAG keyboard ([endpoint](../../src/common/jtag/HAS.md), console Settings' exact cable and device, as `n2l_headless type`) opens (not earlier: the endpoint is held in reset while the boot loader owns the board). The recorder claims the bridge with normal admission and streams while a thread types: `type TEXT` waits for the prompt, pauses 0.8 s, types TEXT and Enter; `press TEXT` types without Enter (for example `q` for `top`); `wait S` holds. No console text since the claim counts as the prompt. Each key: make, 30 ms, break; the next starts a seeded uniform 0.12–0.22 s later (`--seed`, default 533, recorded); steps and keys logged with monotonic and UTC times. Ends after the script at quiet. A typing error ends the script, is recorded and makes the run unpublishable; the typist stops between keys on any exit; a typist that does not stop is `stop_error` (also unpublishable, never hiding the phase error); logs and keyboard transport always close; a final `sync_linux` proves the shell. Showcase script: [`n2l_vga_shell_demo.txt`](../../../src/nand2linux/tools/n2l_vga_shell_demo.txt). |

**Pacing.** Readouts start ≥ `--interval` apart (default 0.1 s); one readout
is 2740 wire bytes (about 14 ms at 2 Mbaud, so about 14% of the wire); console
bytes are drained between readouts; the board's 1024-byte console FIFO means a
much shorter interval can lose (counted) console bytes. A lost readout (CRC or
framing) is dropped and counted, never published; twenty consecutive losses
fault; resync discards are counted (they may include console text).

**Output** under `workdir/vga-record/<time>/`: `boot.jsonl`, `run.jsonl`,
`script.jsonl` (per readout: index, host monotonic request/receive, UTC, grid
hex), `uart.jsonl` (per UART read: index, monotonic and UTC arrival, hex; the
first, possibly empty, holds bytes pending at release), `keys.jsonl`,
`boot-console.raw`, `run-console.raw`, `script-console.raw`, raw RX/TX, events
and `result.json` (image hashes, frame/drop/resync counts, claim and prompt
times after DMA, script identity, seed, key count and error, font check).

**Font check.** The bridge cannot read font RAM or registers, so rendering
assumes the [Linux driver's](../../../src/nand2linux/sw/linux/buildroot/package/n2l-vga-console/src/n2l_vga_con.c)
state: the kernel VGA8x16 font ([reference](../../showcase/nand2linux/linux-font-8x16.c),
rows bit-reversed; `linux_software.font_reference`), COLOR `0x70`, CTRL `1`.
After the boot sync `font_check` verifies it: BusyBox `dd` on `/dev/mem` returns
nothing for this window, so four checked lines each read one 1 KiB font quarter
with 256 `devmem` word reads hashed by `sha256sum` (reference quarters hashed
in the same text form), and two lines read CTRL and COLOR. A mismatch, wrong
register, a run or UART boot not ending at the prompt, a script error or typist
stop error sets `publishable: false` and exit 1 (recordings kept). Nothing is
written to VGA windows.

| Renderer | Contract |
| --- | --- |
| `render` | Offline, deterministic: merges consecutive identical grids; each grid lasts until the next differing readout's real host receive time, divided by `--speed`; grids under `--min-delay` (default 20 ms; browsers stretch shorter delays) are skipped with their time given to the previous frame; delays rounded to 10 ms; final frame held `--hold` ms; by default starts just before the first change, keeping the pre-console screen as one opening frame. Pixels from `n2l_capture_media.indices` and `palette` (exact IRGB); `verify_gif` compares every frame's pixels and delays before writing. |
| `render-uart` | Replays `uart.jsonl` through an 80x30 serial terminal, one screen per arrival with the same merging, scheduling, font, palette and decode-back, in color `0xa0` (bright green, never mistaken for VGA). Prints bytes from 0x20 (CP437 above 0x7f) with deferred autowrap at column 80; CR, LF with scrolling, BS, TAB; CSI `H`/`f`, `J`, `K`; other escapes consumed. Starts with the empty screen at release. `--pause TEXT=MS` (1..30000) holds the screen of the first chunk whose cumulative bytes contain TEXT, shifting later frames; a TEXT never seen is refused; pauses are listed in the summary and named in captions. A rendering of real UART bytes at host arrival times, not VGA. |
| `transcript` | Compares two boot transcripts from `Linux version` to the first line-start prompt, CRs and printk timestamps removed; exit 1 on difference (shows whether readouts lost console bytes). |

Readouts are sequential memory reads at host-chosen times (a readout during
writes may mix rows; real memory state), not raster captures, refresh
measurements or photographs. Any speed-up appears in the caption.

## Publication

The [DevOps policy](../../bkm/bkm_devops.md#output-and-evidence) governs
promotion; synthetic tests never promote files.

| Asset | Gate |
| --- | --- |
| `wiki/showcase/nand2linux/linux-vga-text.png`, `linux-vga-text-sampled.gif` | 640x480, together ≤ 256 KiB; the PNG is the first reconstructed frame; the GIF exactly the two verified frames with editorial durations. An independent reviewer checks successful target exits, raw hashes, qualified final-image font equality, exact RGB, privacy and notices; sanitized `linux-vga-text-provenance.json` records identities, sample times, durations, media hashes and the sequential/quiet-writer limits without private paths or raw logs; captions say memory-derived digital reconstruction. The README gallery changes only after these gates; webcam and UART-replay assets are not relabelled. |
| `de2-115-boot.gif`, `de2-115-donut.gif`, `de2-115-shell.gif` | Live recordings with a matching font check (all four quarters, COLOR `0x70`, CTRL `1`), no lost readout or resync byte in the rendered range, captions stating real-time or speed-up and the progressive-readout limit, and an unchanged webcam still (`de2-115-webcam-{boot,donut,shell}.jpg`) taken while readouts stayed identical unless the owner waives it (recorded in the manifest; the shell capture has such a waiver). |
| `de2-115-uart-boot.gif` | Captioned as a board UART capture, not VGA, naming its editorial holds. |
| `de2-115-vga-manifest.json` | Sanitized: source and image identities, recorder revision, UTC times, readout counts, font and color check, comparison with an unrecorded boot (transcript, kernel times, prompt time), render parameters, media hashes; no local paths. Frame logs and transcripts stay in `workdir/`. |

## Tests

| Command | Coverage |
| --- | --- |
| `python3 -B -Werror -m unittest src.nand2linux.tools.tests.test_vga_capture src.nand2linux.tools.tests.test_capture_media -v` | Short host C compiles (5 s each), the real helper with fake MMIO/syscalls (2 s each), malformed and unstable artifacts, timing/mask/font negatives, rollback and exact/late deadline failures after output including partial writes, a full stream with failed exit rejected; compile-time bindings to the memory-map header's three pages, offsets and geometry with mutated-constant adversaries; an independent tile-based pixel oracle over all 256 glyphs, all rows/bits, the bottom-right cell and all 16 IRGB colors, rejecting high-bit masking, first-cell and first-row reuse mutants; exact PNG/GIF round trips. No target ELF runs. |
| `python3 -B -Werror -m unittest src.nand2linux.tools.tests.test_n2l_vga_record -v` | Against the progressive-memory fake bridge: boot streaming to prompt and quiet with escaped console bytes kept, interval pacing, release, admission refusals (wrong mode, baud, run without admission); grid merging with real intervals, speed and short-frame folding, deterministic GIF bytes with exact pixels and delays, frame-log round trip and refusals, reference font bit order, transcript comparison (timestamps removed, lost byte detected); UART boot capture to prompt and quiet (a late kernel line restarts quiet, nothing sent), its admission and bound, chunk log round trip, terminal wrap/scroll/control/escapes, `render-uart` delays, pauses and last-screen pixels; script parsing (including the showcase script), prompt wait, key sequence, seeded intervals, error and stop paths, ending only after the script and a prompt, admission, the publication gate, a `--script` plan opening nothing, and `--yes --script` with fake session and keyboard (keyboard opens only after `sync_linux` and the font check; keys and results recorded; on a typing error or failing phase the typist stops and logs and transport close; `stop_error` without masking the phase error). |

Physical raster qualification and real final-image capture are separate gates.
