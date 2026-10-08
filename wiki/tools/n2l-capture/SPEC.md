# Fixed VGA capture artifact and reconstruction

Source: [helper](../../../src/nand2linux/sw/vga_text/vga_capture.c),
[decoder](../../../src/nand2linux/tools/n2l_capture_media.py).
The canonical [platform VGA contract](../../src/nand2linux/platform/MAS.md)
owns registers, memories, palette and pixel timing. This tool has no device
transport/CLI, no default execution and no publication action.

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

## Explicit candidate image qualification

The #357 DE2-115 image has BOOT_DMA_ENABLE=1: its active boot transport is
**N2DMA-v1 at 2 Mbaud**, not the ROM's retained N2L1/500 kbaud provenance.
The n2l_dma_candidate tool supplies an explicit n2l.dma-candidate.v2 profile
for this interface. It changes neither wire format, geometry, stored-SDRAM
digest, nor once-only release. Production DMA and N2L1 admission stay unchanged;
a candidate never activates a registry entry or uses production=False.

Build a prospective local profile from a confined binding view containing
byte copies of the genuine native fit receipt, original stage/ROM and reports,
software producers/artifacts, runtime DTB producer, and capture helper/source.
Keep the original fit untouched. The view uses the fit's stage/, software/
and runtime-dtb/ relative paths, plus helper/vga_capture.elf and
helper/vga_capture.c. Include fit-receipt.json and compile.log.
Every regular file is pinned by length/hash. Added files, symlinks, special
files, traversal, duplicate/unknown JSON keys and altered source commits are
refused. No console result, old FAIL, replay or PASS-label adapter is manufactured.

~~~sh
python3 -m src.nand2linux.tools.n2l_dma_candidate build   --profile workdir/candidate357v2/profile.json   --binding-root workdir/candidate357v2/binding --id n2l-357-capture   --hardware-source-head FITTED_SHA --host-source-head TOOL_CHECKPOINT_SHA
python3 -m src.nand2linux.tools.n2l_dma_candidate plan   --profile workdir/candidate357v2/profile.json --approved-sha256 REVIEWED_SHA256   --binding-root workdir/candidate357v2/binding --loader-ready --seconds 500
~~~

Both commands are offline. Builder self-validation is prospective validation,
not external approval. Physical use requires independent review of the exact
profile SHA, original evidence and source checkpoint, and a separately assigned
slot. The verifier proves byte linkage/internal consistency, not historical
execution origin, live programming or device authority.

Admission checks the native receipt against its original compile log,
fit/STA summaries, source/SDC/QSF closure and exact ROM packing. It validates
actual PLL frequencies/phases, nonnegative native timing, all original 384 DQ
transitions against accepted pad/terminal/clock bounds with next-beat hold
unrelaxed, zero unconstrained/illegal paths and retained data/OE/reset reports.
Original reports are bound rather than a caller-supplied derived PASS.
CPU is **25 MHz**, controller/device **100 MHz**, device phase **−3000 ps**;
pixel/DAC are 25 MHz, DAC phase +20000 ps. Software's **12.5 MHz** CLINT
timebase is separate. The production profile's old clock_hz field is not the
actual hardware clock identity.

Maintained software cache validators, actual artifact lengths/hashes,
runtime 2 Mbaud DTB policy, font source/reference and static musl helper
profile remain mandatory. Rootfs, font and helper are provenance/artifacts,
not extra DMA segments. Preserve the native 178-warning/source-disposition
and retired raw-comparison limitation, and the maintained kernel cache's
unavailable original GCC13.4 compiler-binary limitation.

The candidate read_plan with explicit profile, reviewed SHA, binding,
loader_ready=True and seconds=500.0 returns the existing DMA Prepared/plan.
Session.dma_load revalidates the entire binding and canonical plan under its
existing sole-owner lock before the first wire operation, then consumes that
prepared candidate once. Binding or stale-confirmation rejection writes
nothing; partial/late transfer and digest failure are terminal, and a used
candidate cannot be replayed through another Session. The existing codec/
transfer sends CPU release only after the stored-SDRAM digest succeeds.

The separately reviewed driver retains one 900 s slot deadline and one
Session for load, verified boot/shell, helper upload and both captures.
Each artifact still has one strict <30 s acquisition/exit/prompt/metadata/
raw-retrieval deadline and the helper's internal 2 s bound; no retry or restore
is implicit. Loaded-image/font and physical capture acceptance still follow
the preceding sections.


### Guarded candidate slot and operational closure

The profile also binds the complete operational repository Python import
closure, including function-local imports, from the maintained admission,
Session, programmer, ownership, headless, upload receiver and decoder tools.
Repository sources are compared both with lexical working files and their
exact host-source git blobs. The two fixed ignored driver/parser files are
bound by length and SHA256 in `ignored_sources`; they are not git artifacts.
Do not run an ignored script as the entry point. The maintained
`src/nand2linux/tools/n2l_candidate_slot.py` checks these identities before
importing it. Modified decoder, receiver, ownership, driver or parser bytes
invalidate admission before any program, open or wire operation.

An externally reviewed `n2l.capture-slot.v1` manifest has exactly `schema`,
`profile_sha256`, `ignored_sources`, `arguments` and `preconditions`.
Arguments explicitly specify profile, binding root, approved profile SHA,
base DMA confirmation, port, cable, IDCODE, fresh nonce/output and900s bound.
Preconditions record the external sole-owner, quiet-writer, no-queued-input
and safe-foreground assumptions/evidence. This is qualification, never an
implicit physical reservation. `qualified_plan` adds the exact slot-manifest
SHA and lexical path to the confirmed plan and frozen admission. The normal
Session in-lock recheck reloads the actual slot/profile and complete closure.
Changing a manifest, path, artifact or source invalidates the confirmation.
Retain the supplied path facts: reject parent traversal and symlink components
before normalization, and repeat those checks at admission. Resolving a link
to matching bytes does not qualify its forbidden spelling.

~~~sh
python3 -m src.nand2linux.tools.n2l_candidate_slot --slot-manifest workdir/candidate357v2/slot.json --approved-slot-sha256 REVIEWED_SLOT_SHA256
~~~

Default behavior validates and prints the offline driver preview, opening
nothing. Execution additionally needs the exact preview confirmation,
separately assigned slot ID and renewed voltage/device/ownership checks;
`--execute` cannot grant that authority. The 900s prospective slot includes
one absolute30s PROGRAM phase across fresh detection and programming, with
child limits capped by remaining time. Exact/late completion, rollback and
nonfinite time/budget reject; neither detection nor programming is repeated.
A close failure writes its receipt and propagates a nonzero outcome. If the
operation already failed, preserve that original exception and the close
failure separately. Never infer closed UART, idle guest or free resources from
an unsuccessful close; no recovery or restore is attempted.

Slot and each acquisition attempt record UTC observations bracketed by host
monotonic readings at start/end, including partial/failing attempts. All
bounds use monotonic time. Guest helper ticks are a separate CLOCK_MONOTONIC
domain, with no synchronized UTC conversion claimed. Receipts retain those
limits, observed Session mode/pending bytes/foreground/busy state, checked
process/job observations and external quiet-writer assumptions. Unquiet or
queued state refuses capture without interrupting another foreground.
Matching sequential pairs do not establish atomicity or exclude ABA/tearing.
Resource release still needs a separate host inspection after Session close.

`test_n2l_candidate_slot` covers the real canonical aggregate programmer,
source/path drift before import/program/open and at real Session admission,
and the complete two-capture synthetic driver flow including unresolved close,
original-error preservation, partial UTC spans and queued-input refusal.
Synthetic fixtures never qualify target acquisition or publication.
