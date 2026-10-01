# Linux text display microarchitecture

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/display/MAS.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

## Composition

Project-local display RTL owns two 4096-byte RAMs, register decode, settings
handshake and a two-read scanout pipeline. Common raster and reset/scalar
synchronizers remain unchanged. Each local memory has four 1024x8 common
`n2a_sync_ram` CPU lanes (`g_cpu[*].u_ram`) and four explicit 1024x8
pixel-facing replicas, each a common independent-clock
[`n2a_sdp_ram_dc`](../../../common/memory/SHARED_CONTRACTS.md#independent-clock-read-replica-collision-undefined)
(`g_pixel[*].u_ram`) written on `clk_i` and read on `pixel_clk_i` at
`pixel_address_i[11:2]`. Both sets receive identical reset-gated, byte-masked
writes. The replicas are the collision-undefined class: a same-word
cross-clock collision yields unspecified pixel data for that read only, and
storage is never corrupted. Mario dual-clock RAM forbids same-word collisions
and is not reused for live scanout.
CPU same-port read/write returns old data on the read edge, with no additional
latency. A registered read qualifier selects the common RAM's new registered
word after an enabled edge. A hold register captures the preceding raw result
when the preceding qualifier was true, including on a reset edge; otherwise it
holds. Disabled reads, write-only edges and reset therefore preserve the last
enabled response even though the common RAM continues reading internally.
RAM and response contents before initialization/first read are unspecified;
there is no reset sweep. Pixel read and lane-selection latency are unchanged.
Fresh Quartus reports must establish CPU SINGLE_PORT/OLD_DATA, pixel-only
mixed-clock collision subjects, actual geometry and fitted resources. Behavioral
simulation alone does not prove inferred atom collision behavior.

For this explicit replica implementation, full synthesis Warning276027 can
apply only to the eight pixel instances: `u_font` and `u_text`, each
`g_pixel[0].u_ram` through `g_pixel[3].u_ram` (reported as
`n2a_sdp_ram_dc:u_ram|altsyncram:u_ram` under
`n2l_board_system:u_system|n2l_soc:u_soc|n2l_display:g_display.u_display|n2l_display_ram:`
when the Intel backend is selected). Require report mapping of each to its
pixel output and pixel read clock (`Simple Dual Port`, `Dual Clock`,
`Mixed Width RDW Don't care`); names alone do not establish roles. Their same-address cross-clock write/read
collision may return unspecified pixel data during mutation. Stable later reads,
stored bytes, lane selection and pipeline timing remain defined. Snapshot writer
exclusion covers the complete accepted stable interval. None of the eight
`g_cpu` common-RAM instances qualifies: each must retain single-port OLD_DATA
and the defined output hold adapter. Unexpected subjects/counts or CPU collision
warnings fail review. This is a report-specific contract, not a code-wide waiver
or extension of the elaboration warning classifier.

The new bus window is opt-in for display compositions. Default flat consumers
retain their unmapped aperture. Decode, early access checks, response selection,
host access and SoC device composition change together. The atomic lookup
qualifier must reach physical-access checks so device AMOs fail before access.
The board PLL adds a divide-by-two pixel output while retaining both
divide-by-four SoC/SDRAM outputs and the 40000 ps SDRAM phase.

## Registers and CDC

Offsets are byte addresses. Read-only writes have no effect.

| Offset | Meaning |
| --- | --- |
| 0x00 | Requested enable bit 0, reset 0; other bits read zero. |
| 0x04 | Requested global IRGB color byte, reset 0x70. |
| 0x08 | Sampled visible/hblank/vblank levels in bits 0/1/2, diagnostic only. |
| 0x0c | Geometry 0x10081e50. |
| 0x10 | Requested settings epoch, unsigned 32-bit. |
| 0x14 | Acknowledged active settings epoch. |
| 0x18 | Acknowledged active settings: enable bit 8, color bits 7:0. |
| 0x1c | Synchronized frame counter, unsigned 32-bit. |

A settings write increments the requested epoch. One in-flight mailbox holds
the complete enable/color/epoch bundle stable until pixel-domain acknowledgement.
Further writes update requested state and coalesce into a later mailbox, never
alter an in-flight bundle. A synchronized request toggle causes the pixel
domain to latch the settled bundle at frame start and return an acknowledgement
toggle with the active bundle. CPU publication follows acknowledgement and
captures a stable returned bundle. The pixel pipeline carries the settings
selected for each input pixel through both reads, including pixel (0,0).
No request-value read is called pixel-active evidence.

The pixel frame count increments at frame start and crosses as registered Gray
code through two sampling stages before CPU conversion to binary. Generated
clocks retain their real PLL relationship. Timing constraints must cover bundle
settling and Gray bus skew; broad asynchronous clock-group exceptions must not
hide related-clock register paths. RTL simulation does not prove metastability.
Reset clears request/ack ownership, frame count and enable in both domains.
Each caller supplies a domain reset with synchronous release, derived from the
common reset epoch. Common scalar CDC synchronizers assert reset asynchronously;
display state/RAM request gating and raster state sample that same domain reset
synchronously. This intentional mixed use follows the board reset contract.
The public fixture scopes SYNCASYNCNET annotations to its two reset ports only;
it does not waive CDC data-path warnings or establish physical reset timing.

## Immutable snapshot acquisition

The root-only misc device allocates a per-open record and mutex in open, calls
nonseekable_open and leaves llseek absent. Open performs no MMIO or acquisition:
misc_open holds a global subsystem mutex across that callback. Each object starts
NEW; its first nonzero read tries the global acquisition mutex outside misc_open.
Contention latches FAILED/EBUSY. Acquisition errors latch their exact errno;
subsequent nonzero reads return that error without reacquiring or exposing bytes.
Success latches READY after CRC and the final deadline check. READY reads copy
only immutable buffered bytes, with EOF after the exact record. Close frees it.
Zero-count reads return zero without MMIO or state changes in every state.

A per-open trylock excludes overlapping callbacks, including buffer/position
access. Contention returns EBUSY without changing the in-flight object. VFS may
serialize syscall callers before callback entry; EBUSY is not promised for every
pair of concurrent same-fd syscalls. A READY user-copy error preserves READY and
simple_read_from_buffer position semantics. Global ownership ends before user
copy. The five-second monotonic acquisition deadline starts after successful
global trylock and checks signals between attempts. Acquisition/publication
decisions are bounded and rechecked; scheduler stalls and VFS entry delays do not
permit a total syscall wall-time guarantee.

For one candidate, take console_trylock, record writer generation and the frame
counter only after requested and active settings/epochs agree, then release.
Wait outside the lock for a later observed frame. Reacquire, reject any changed
generation/settings, and copy all text/font bytes plus cursor metadata using
ordered MMIO. Release, wait for total frame progress of at least four from the
initial observation, and reacquire to check generation/settings once more.
The accepted interval spans the copy and at least one complete stable raster.
Record the initial/final frame counters. Modular progress must be 4..300;
reset/backward movement is failure. Hardware reset restarts the Linux session;
a capture from an interrupted session is never joined to its successor.

Let L be acquisition of the baseline console lock, q0 the device sample of its
owned baseline frame request returning B, q1 the device sample of the owned
final request, and V the final protected generation/settings validation. Let
S(k) denote frame k start, F = 16.8 ms, C the settings commit time, and D the
scanout tail. Required premises are causal request ownership (no pre-L response
substitution), pre-device CDC propagation below F, D < F, and C <= q0. RAM,
writer generation and the requested settings/epoch tuple remain stable from L
through V without ABA or reset. The selected pixel-active tuple remains stable
from its commit C onward; a pending settings commit may occur between L and q0.
Then L <= q0 < S(B+2), while the complete output frame B+2 ends before
S(B+4) <= q1 <= V. The full raster lies inside the protected stable interval.
It lies after C because C <= q0 < S(B+2). It need not follow the copy or software
baseline adoption. CPU response retention
does not invalidate this existence proof: it extends that stable interval, and
is not subject to a separate one-frame or 8 ms admission limit.

Integration tests must establish causal response ownership and the pre-device
CDC bound, including registered sampling, independently of CPU return latency.
Common uninterrupted reset and sole console-writer ownership are mandatory.
The five-second monotonic acquisition deadline remains independent: recheck
after MMIO, at baseline/final decisions, throughout copy, after CRC and at READY
publication. Scheduler stalls cannot justify a total syscall wall-time claim.
Production-C delayed-owned-return acceptance and exact deadline boundary tests
are required; stale pre-request data is a bus ownership failure, not a return-age
heuristic that software can detect from an untagged counter alone.

All driver mutations increment an unsigned generation under console ownership,
including cursor-only updates and VT switch. No debug sysfs writer, /dev/mem
display mapping, second driver or host writer is permitted during capture.
Generation overflow during a candidate fails; a counter cannot silently wrap
into equality. Console locks protect only MMIO/state work, never frame waits
or UART transfer. Continuous writers or failed lock acquisition time out; no
writer is silently disabled to manufacture a stable picture.

The exporter must prearm before the filesystem demonstration, acquire into
process memory after its trigger and the final prompt settle, then perform
bounded nonblocking direct-ttyS0 writes. It requires existing raw output mode,
changes no termios/loglevel settings, and preserves errors in tmpfs. Export
lifetime after the trigger is at most 60 seconds; prearmed waiting is separately
bounded by the transport specification (`wiki/tools/n2l-display/SPEC.md`, retired by #102).
Exact exporter invocation and compiled-kernel API checks belong to the
software integration checkpoint; no hardware acceptance follows from this
design document or the host ABI implementation.
