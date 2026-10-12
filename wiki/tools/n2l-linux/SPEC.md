# Linux software preparation specification

Project-local public sources and offline staging are owned by the
[vendor input contract](../n2l-vendor/SPEC.md). This page owns the build/profile API
and its validation.

## Inputs and pins

There is one canonical recipe and no profile selector. The tool
selects the exact external tree `src/nand2linux/sw/linux/buildroot`, pinned by
its generic tree digest in `cfg/software.json` together with the pinned
20-archive download list; the platform facts (12.5 MHz SoC clock, 200 MHz
ns16550 reference matching the canonical map/PLL, upstream source pins, tool
versions, load addresses) come from `platform.json`. `config()` is the single
loader; platform facts describe the board composition, while recipe and
firmware-patch identities are independently pinned. `plan`,
`prepare-inputs`, `import-cache` and `build` write below a repo-derived default
output under `workdir/` (or an explicit `--output`). Before any write, an output
that already holds an action-owned artifact, manifest, log, upstream build
output or frozen recipe copy is refused for both imports and builds (so an
identical cache cannot be re-imported over itself); logs are created
exclusively; `prepare-inputs` needs an absent output; symlinked or wrong-typed
destinations are refused. Prepared source trees, the download cache and an
upstream scratch directory may pre-exist because build consumes them. Nothing
is ever reused or deleted: use a fresh output. Any `--profile` value is refused explicitly as an unsupported selector and
never remapped. The recipe uses the unmodified donor VGA/VT console plus the
receive-only PS/2 keyboard package, strict offline preparation, exact-Git
source, scratch/output validation, frozen recipe copy, job/deadline and
artifact/config/font checks. N2L1 ROM/DTB preparation is separate; no N2A1
ROM or compiled software output is imported. RTL verification pins Verilator
5.050 under its exact warning inventory
[`verilator_warnings.json`](../../../src/nand2linux/cfg/cached/verilator_warnings.json).

`prepare-inputs --upstream-source <clean-pinned-Buildroot-checkout>
--download-cache <upstream-download-directory>` validates the exact upstream
commit/clean status and selected archive hashes from that commit's hash files.
It copies only validated download inputs into a fresh private output and makes
a private local clone with no hardlinks. It imports no donor binaries or output
cache. Input closure is recorded with source commit, archive sizes/hashes and
recipe digest. Missing sources or hash mismatches fail without network fallback.

`build --kind buildroot --offline --jobs 2 --timeout-seconds 7200` requires
those prepared inputs. It copies the pinned recipe tree into the output,
verifies that frozen copy's digest on its own, stages the console relay
sources, and builds from it.

The canonical recipe is pinned by the generic tree digest in
[`software.json`](../../../src/nand2linux/cfg/software.json). It includes the
Linux PMU patch series through `BR2_GLOBAL_PATCH_DIR`; the digest algorithm is
unchanged. OpenSBI's separate patch directory is also pinned there. The build
verifies pristine upstream source, copies it to `opensbi-patched`, applies the
patches, and records their hashes and effective source digest in `build.json`.
The patched tree and patch log are exclusive outputs. Firmware cache imports
must match the current patch identity in addition to existing address/ISA/hash
checks. [PMU software](../../src/nand2linux/pmon/HAS.md#linux-software) owns the counting,
coherent group, failure and guest qualification contracts.

The image ships the console relay. `stage_relay_sources` copies the
exact repository sources and generated wire headers named by
[n2l_console_relay.py](../../../src/nand2linux/tools/n2l_console_relay.py)
(`SOURCES`, `HEADERS`, `generated_headers()`) into `<output>/relay-source/`
(repo-relative layout plus `headers/`, hashes in `relay-sources.json`, never
reused) and passes `N2L_RELAY_SOURCE=<that directory>` to make. The
`package/n2l-relay/n2l-relay.mk` package compiles them with the console's fixed
argv (`N2L_RELAY_CFLAGS` equals `FLAGS`, source order equals `SOURCES`; a unit
test enforces both), strips with `--strip-debug` only and installs
`/usr/bin/n2l-relay`; `BR2_STRIP_EXCLUDE_FILES="n2l-relay"` keeps Buildroot from
stripping it further, so the installed bytes equal the host-side relay build
(the toolchain wrapper's `-ffile-prefix-map` touches only stripped debug data).
`/etc/inittab` copies it to `/tmp/n2lwb06/relay` at every boot, the path the
console launches it from, so Start screen needs no upload. The manifest records
the `relay` artifact (`n2l-relay`, bytes and sha256) and `relay_sources`; the
cache contract requires that artifact.

The image also ships the Linux side of the UART host bridge file drop
([hostbridge/LINUX.md](../../src/nand2linux/hostbridge/LINUX.md)): the
`n2l-hostwin` package plus kernel extension `BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN`
drop `drivers/misc/n2l_hostwin.c` (`CONFIG_N2L_HOSTWIN=y` in `linux.config`)
into the kernel tree before it is configured, and the `n2l-hostd` package
compiles the daemon from the sources `stage_hostd_sources` copies into
`<output>/hostd-source/` (list and argv in
[n2l_hostd_build.py](../../../src/nand2linux/tools/n2l_hostd_build.py),
passed as `N2L_HOSTD_SOURCE=<that directory>`; a unit test holds the .mk to
them). Unlike the relay it has no host-side build to match byte for byte, so
Buildroot strips it normally. `/etc/inittab` mounts the `/host` tmpfs and
respawns `/usr/bin/n2l-hostd`. The manifest records the `hostd` artifact
(`n2l-hostd`) and `hostd_sources`; the cache contract requires that artifact.
The root filesystem overlay also installs the console's short-command guest
helpers `/usr/bin/n2l-files-preflight` (mailbox Files readiness,
[console FILES](../n2l-console/FILES.md)) and `/usr/bin/n2l-run-check` (Run
check, [console SPEC](../n2l-console/SPEC.md)). They are POSIX shell scripts
tracked with mode 0755 and bound by the recipe tree digest; a unit test holds
their modes because that digest does not cover them.
Download commands are disabled: missing additional packages fail explicitly.
The launch environment must be a process-local Linux-only PATH without empty
or whitespace components and with the explicitly supplied local cpio available.
This command includes a new internal toolchain build, not donor compiler reuse.
Configuration and compilation are separately bounded; a failed run's log paths
must not be reused. Source authoring outside the frozen recipe may proceed while
this software-only build runs. Kernel Image, vmlinux, rootfs, resolved configs,
actual font source, bit-reversed 4096-byte font reference and the shipped relay
are hash-bound in the result. Cache validation retains every prior check and adds driver/font/
BusyBox script requirements for the display profile.

[`linux_software.py`](../../../src/nand2linux/tools/linux_software.py) consumes
[`platform.json`](../../../src/nand2linux/cfg/platform.json) (upstream
revisions, required external tool versions, memory capacity and load addresses)
and [`software.json`](../../../src/nand2linux/cfg/software.json) (canonical
recipe digest, download list) through one loader, `config()`. [Source provenance](../../../src/nand2linux/cfg/provenance.json)
records owner-authored adaptations; dependencies retain their upstream licenses.

OpenSBI v1.3.1 is BSD-2-Clause, pinned at
`057eb10b6d523540012e6947d5c9f63e95244e94`. Buildroot 2025.02.18 is
GPL-2.0-or-later, pinned at `d030e36bbc9669230c015be971b14b6e062cfdde`; its recipe
selects Linux 6.12.109 (GPL-2.0-only), BusyBox 1.37.0 (GPL-2.0-only), musl 1.2.6
(MIT), GCC 13.4.0 and binutils 2.43.1 for its static RV32 ILP32 userspace.
Upstream package hash files and configuration belong to that pinned Buildroot.
Downloaded upstream sources/licenses and output remain in `workdir/`.

The pinned external tool versions (RISC-V GCC 13.2.0, binutils 2.42, DTC 1.7.2,
GPL-2.0-or-later) stay recorded in `platform.json` for the boot ROM/DT preparation;
this tool itself invokes none of them. Verilator 5.052 and cocotb 2.1.0 are the DV
dependencies selected through the shared builder. There is no automatic tool
installation or host package mutation. A checked cache avoids a cold Buildroot
build but never skips recipe/content validation.

## Commands and effects

```text
python3 src/nand2linux/tools/linux_software.py plan
python3 src/nand2linux/tools/linux_software.py import-cache --kind buildroot --source <cache-directory>
python3 src/nand2linux/tools/linux_software.py import-cache --kind opensbi --source <cache-directory>
python3 src/nand2linux/tools/linux_software.py build --kind opensbi --jobs 2 --timeout-seconds 600
python3 src/nand2linux/tools/linux_software.py build --kind buildroot --jobs 2 --timeout-seconds 7200
python3 tools/build/build.py test linux-shell --verilator <installed-verilator>
```

`plan` is read-only and reports exact pins, configuration digest and output.
`import-cache` reads an explicitly supplied cache and copies verified artifacts
into the selected output. A cache may be delivered as an external artifact;
there is no required source checkout. Artifact paths embedded in recorded
manifests are ignored: files are resolved by fixed basenames inside the supplied
cache. Symlink artifacts, wrong source commits, configuration digest drift,
wrong firmware load addresses, wrong ISA flags, missing files, size/hash
mismatches and incompatible kernel/userspace versions fail.
The saved resolved Buildroot and kernel configurations must preserve every
explicit recipe choice, including disabled ISA extensions, and the pinned
internal compiler versions and required MMU/SBI/timer/PLIC options.

The Buildroot external-tree digest covers sorted relative filenames, NUL,
content, NUL. Its pinned value is preserved with the committed upstream-derived
recipe. Comments in that upstream-derived recipe are attribution/context;
commands on this page are the runnable local interface.

`build` is the only network-capable action. It clones a pinned tag then checks
its exact commit and clean status. OpenSBI builds only `fw_jump` for RV32IMA,
ILP32, generic platform and fixed firmware/kernel/DTB addresses, with PIC,
payload and dynamic firmware disabled. The pristine source retains its release
tag, but `stage_firmware` excludes `.git` from the fresh patched build copy.
Thus the pinned OpenSBI source uses its `v1.3` major/minor fallback at runtime;
source provenance remains v1.3.1. This qualified banner is retained, as explained
in the [release-tag disposition](PERF_IMAGE_QUALIFICATION.md#release-tag-and-banner-disposition).
Changing it requires a new firmware/image qualification rather than editing
the shell oracle alone. Buildroot applies the local external
configuration and uses its pinned internal compiler. Jobs are constrained to
one or two. Fetch/configure and compile have explicit finite timeouts. Build
logs, sources, download cache, installed artifacts and manifests stay under the
selected output. Build failures propagate; no shell simulation starts on failure.

Flat image assembly (reset stub, combined `memory.hex`) is not an action of the
canonical tool; the canonical SoC boots through the N2L1 ROM/DT preparation owned
by [`n2l_boot.py`](../n2l-boot/SPEC.md). The `n2l_linux_shell` target consumes
its image set through `N2L_SHELL_IMAGES`. That DV-only set is assembled from
this tool's checked `buildroot` and `opensbi` outputs by
[`shell_assemble.py`](../../../src/nand2linux/dv/platform/shell_assemble.py):

```sh
python3 -m src.nand2linux.dv.platform.shell_assemble \
  --buildroot <output>/buildroot --opensbi <output>/opensbi --output workdir/<run>/shell-images
```

It verifies both build records, derives the 25 MHz simulation DTB from the
platform DTS with five exact, asserted substitutions (timebase and UART
reference 25 MHz, 115200 baud, `console=ttyS0,115200 earlycon=sbi`), checks
the result against the [shell contract](../../../src/nand2linux/cfg/shell_image.json)
and writes `memory.hex`, `nand2linux.dtb` and a component manifest. Changing
the contract's pins is a separate, reviewed qualification step.

The [issue 290 same-recipe image qualification](PERF_IMAGE_QUALIFICATION.md)
records its exact fresh-build diagnostic, boot and performance-input evidence,
scope limits and private owner artifact-recovery route.

A repository-owned userspace binary (for example `n2l-hostd`) may be refreshed in
a qualified payload by a kernel-only rebuild instead of a cold Buildroot build.
The recipe starts from the payload's hash-verified manifest, compiles the binary
from a clean committed source archive with the verified musl SDK, the package's
exact flags and `--strip-debug`, and replaces only that `rootfs.cpio` entry while
keeping every other entry's bytes and metadata. It rebuilds the pinned
Linux archive with the recipe's kernel patches and extensions and the payload's
exact `linux.config`. It first relinks with the unchanged rootfs, which must equal
the payload `Image` byte for byte except the two GNU build-ID note descriptors
(they hash the absolute build path). Only then does it relink with the new
rootfs, which must be embedded exactly once. The manifest passes the same cache
validation as `import-cache` and records the recipe, source archive, SDK,
changed rootfs entries and the reproduced baseline hash. The refreshed payload
is selected only by a reviewed `console_dma.json` rebind.

This is a procedure contract, not a repository command. Each refresh's recipe
script is kept and hash-pinned (`provenance.build_script_sha256`) together
with its logs and payload outside the repository. The refreshed `Image` SHA256 is bound to the absolute
kernel build directory, because both GNU build-ID notes hash debug information
that embeds it; the evidence records that directory. An independent rebuild from
another directory must reproduce `n2l-hostd` (and any other replaced binary) and
`rootfs.cpio` byte for byte, and the `Image` except those two 20-byte
descriptors.

Errors return nonzero with context. Output paths must resolve inside the current
worktree's `workdir/`, even when supplied explicitly. JSON is emitted to stdout;
logs and manifests remain generated evidence, not tracked sources.

Before any mkdir, copy, file write or external tool invocation, each mutating
action checks its concrete output directories, files and all workdir ancestors.
Existing symlinks (including dangling or inward-pointing links) at these paths,
non-directory ancestors, and non-regular file destinations fail without mutation.
Import checks every artifact and manifest; build checks installed artifacts, logs,
known upstream artifact/configuration destinations and source/build/download
roots. Existing mutable build/download scratch trees follow internal directory aliases
transitively, including targets elsewhere under the selected output outside the
source/build/download roots. Every reachable directory is inspected once using
its resolved path, so multiple aliases and directory back-edges terminate without
skipping descendants. Escaping targets are rejected before traversal. Confined
file aliases are allowed; dangling links, unresolvable symlink loops, unreadable
trees and special files fail before mutation. Use a fresh output for an
incompatible existing scratch tree.

The fixed `<kind>-source` root has a separate immutable Git-input contract.
Before build mutation, verify its private `.git` directory with the existing
strict scratch traversal, exact configured 40-digit commit, worktree root and
Git-directory identity. Enumerate the pinned tree and walk filesystem entries
without following symlinks: every regular file must match its tracked mode and
Git blob; every tracked symlink must match mode 120000 and the Git blob of its
raw readlink bytes. Missing/modified entries, extra untracked or ignored entries
(including empty directories), special files and unsupported modes fail.
Clean Git status alone is insufficient. A freshly cloned source is checked
again before configure/build. Read-only Git identity queries are permitted
during preflight; they do not run build tools.

This accepts upstream runtime skeleton link payloads, including dangling and
absolute links, only as exact pinned source data. Never resolve these links as
destinations or manufacture their runtime targets. There is no pathname
whitelist, generic skip-tree option or exemption for mutable output aliases
into a verified source tree: mutable traversal still inspects those targets
strictly. Source metadata and ordinary concrete output checks remain mandatory.
The output tree must not be concurrently modified by another process while an
action runs; preflight is not a sandbox for untrusted concurrent filesystem edits
or untrusted build programs. Upstream execution remains explicitly pinned.

## Loader payload sets

The N2L1 console loader ([codec `n2l1.py`](../../../src/nand2linux/tools/n2l1.py),
Session adapter and operations in the
[console SPEC](../n2l-console/SPEC.md#matched-n2l1-pure-backend)) admits
exactly two payload sets, `n2l1.PAYLOAD_SETS`, selected by a profile's
`roles`; any other role list, entry or dtb binding is refused
(`unsupported role/entry binding`). A role's reservation is one region of the
pinned memory map (`n2l1.ROLE_REGION`), 4-aligned, inside `ram`, overlapping
neither `bootrom` nor `n2l_data`, disjoint from the other reservations.

| Set | `roles` | `entry_role` | `dtb_role` | `payloads` keys | `G` sent | Ends in |
| --- | --- | --- | --- | --- | --- | --- |
| `linux` | `["firmware","kernel","dtb"]` | `firmware` | `dtb` | the three roles + `rootfs_provenance_only` | `G <firmware> <dtb>` | passive boot prompt, strict `:` sync, mode `linux` |
| `monitor` | `["monitor"]` | `monitor` | `null` | `monitor` only (no rootfs provenance) | `G <firmware base> 0` at the one 500000 rate | the monitor's UART report at the profile rate, mode `monitor` |

The `monitor` role is bound to `regions.firmware` (`0x8020_0000`, 2 MiB): the
[monitor](../../src/nand2linux/monitor/HAS.md) image's TEXT, `.bss` and stack
all live inside that window (`sw/monitor/monitor.ld`), so nothing of the
kernel, dtb, `payload_data`, ROM or loader workspace is written. The image
itself must carry the build-digest slot (the plan recomputes the build digest
the banner will print; plain bytes are refused as "not a monitor image") and
is admitted by exact SHA-256 like every payload. Both sets exist only as
explicitly approved `n2l.console-loader.v2` profiles (there is no default
profile and no other schema); every profile declares the canonical `layout`,
the current `layout_sha256` and the current wire contract (`uart`, `limits`,
codec prototype) of `src/nand2linux/cfg/console_uart.json`, and its roles must
be exactly one of the two shapes. The hardware binding
block and `verify_binding` are identical for both sets — a monitor profile is
derived from a qualified Linux profile of the same bitstream, never from a
device.

Argument shapes (CLI `load`/`go`/`monitor` and TUI `/load`/`/go`/`/monitor`):

```text
V2_PROFILE APPROVED_SHA256 BINDING_ROOT FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY     # linux set
V2_PROFILE APPROVED_SHA256 BINDING_ROOT MONITOR BAUD LOADER_READY                       # monitor set
```

The profile's roles select the shape: a Linux profile with the monitor shape,
a monitor profile with the Linux shape, and the `monitor` operation with a
Linux profile are refused. Deriving the monitor profile:
`n2l_monitor_build.profile_for(LINUX_PROFILE, monitor.bin, approved_sha256=…)`
copies `hardware`, `layout`/`layout_sha256`, `uart`, `limits`, `provenance`
and `binding` verbatim, sets the monitor roles and the image's SHA-256, and
`write_profile` yields the `APPROVED_SHA256` the loader takes
(`n2l_monitor_build.py --output DIR --linux-profile P --approved-sha256 S`
writes `DIR/profile.json` next to the build). The map pin is copied too: a
Linux v2 profile whose `layout_sha256` predates a later map edition is refused by
`load_profile` for both sets until a reviewer re-pins it
(`layout_sha256=` / `--layout-sha256`), which is a reviewed decision, not a
tool default; `load_profile` names a stale pin explicitly (`profile
layout_sha256 differs from the current memory map`). The monitor set's entry
uses the profile console rate before G because its banner follows the jump
immediately; at the one 500000 rate no switch is needed. `test_loader_monitor.py`
covers the one-rate handoff on a baud-aware transport model;
`test_n2l_console_loader.py` checks 500000 entry without a B/post-G switch.
Profiles generated by `n2l_console_binding.py` take the current wire contract
and can bind only a newly compiled ROM built from the current sources.
Generation runs full profile admission and hardware binding before writing any
profile.
The current DTB payload must equal the boot build's DTB output; kernel/rootfs
and firmware remain bound by their exact artifact hashes.

## Verification

Host tests exercise recipe identity, wrong pins, content corruption,
recorded-manifest path independence, output confinement and concurrency
bounds. Confinement negatives intercept mutation gateways and use only isolated
workdir fixtures, covering directory/leaf/dangling links, wrong file types and
nested and transitive scratch-tree escapes before the first write. Positive
tests preserve confined file/directory aliases, inspect alias targets outside
the initial roots, and bound directory-cycle traversal; dangling links, symlink
loops and reachable special files have negative tests.
Source-input tests accept exact pinned runtime skeleton symlink payloads without
dereferencing them and reject modified/untracked/ignored links, wrong pins,
changed blobs/modes, missing entries and attempts to exempt mutable outputs.
Valid local cache import
and repeated assembly remain supported. Transcript unit tests reject missing, duplicate, reordered, failed and
incorrect filesystem checkpoints. The [platform DV plan](../../src/nand2linux/platform/DV.md)
owns focused RTL gates and the final asserted shell test.

## Loader binding forms

Windows Quartus may rewrite the compiled QSF from LF to CRLF. The staged-text
comparison normalizes CRLF to LF; the approved compiled-QSF digest and run
manifest still bind its exact raw bytes. All assignments and permitted
bookkeeping checks remain unchanged.


The N2L1 console loader ([codec `n2l1.py`](../../../src/nand2linux/tools/n2l1.py),
Session adapter and operations in the
[console SPEC](../n2l-console/SPEC.md#matched-n2l1-pure-backend)) admits a
profile only after `verify_binding(BINDING_ROOT)` has re-read the retained
build evidence its `hardware` block names. There are two binding forms,
selected by `hardware.binding_form`; both are provenance only: no retained
record, profile or plan confers a live device identity, a current-image claim
or physical authorization.

| Form | `binding_form` | Binding root | Proves | Does not prove |
| --- | --- | --- | --- | --- |
| retained replay | absent (or `retained-replay`) | the recorded evidence tree (`binding.project/snapshot/record/replay/fit`) | the snapshot input closure, the sole recorded QSF mutation, the selected MIF = ROM hex = boot binary, the N2L1 boot manifest naming the qualified protocol source, a successful `full_compile` and `timing_audit` within their bounds, the accepted offline replay and fit verdict of the original FAIL record, the SOF digest in the compile report | any live state; that the original native run passed (it did not: the replay is the reviewed adjudication) |
| console synthesis | `console-synth-v1` | one retained run directory of the console's Synthesize flow (`binding.result` = `result.json`, `binding.stage` = `stage`) | see the admission list below: byte-identity of the whole directory with the approved profile plus the internal consistency of its contents | any replay or independent re-run; that the directory is the original run's output rather than an assembly of the same files (established at profile approval, see below); that the SOF was compiled from the staged sources; the source head (recorded provenance, proven only at build time); any live state |

`console-synth-v1` binds a bitstream that
[`n2l_console_quartus.synthesize`](../../../src/nand2linux/tools/n2l_console_quartus.py)
produced (boot ROM build, `n2l_quartus.py --stage --boot`, `quartus_sh --flow
compile`). Because there is no replay, the profile records the digest of
**every** file below the run directory (`hardware.files`) and
`verify_console_synth` requires all of them present, byte-identical, with no
unrecorded file and no symlink anywhere, so the directory an approved profile
was derived from cannot change afterwards without refusal. Admission list,
every item read from the binding root and compared with the profile:

1. `result.json` hashes to `result_sha256`, has exactly the console's keys
   (`status rc seconds sof sof_sha256 boot_dir stage_manifest_sha256 log
   warnings errors`), `status` `ok`, integer `rc` 0 and `errors` 0, names
   `<project>.sof`, and its `sof_sha256`/`stage_manifest_sha256` equal the
   profile's.
2. `stage/inputs.json` hashes to `stage_manifest_sha256`, records the
   `cached` staging profile, a safe project name and its QSF; every recorded
   staged file still carries its recorded digest.
3. The compiled QSF hashes to `compiled_qsf_sha256` and is the staged QSF
   followed only by Quartus's own bookkeeping lines (`LAST_QUARTUS_VERSION`,
   `RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND`; `n2l1.QUARTUS_BOOKKEEPING`); any
   other addition fails closed.
4. Exactly one `rom_images` entry with geometry 256 x 128 (256 lines), its
   `hex_sha256`/`mif_sha256` equal to `rom_hex_sha256`/`rom_mif_sha256`, the
   staged `boot/n2l_boot_rom.hex` recorded with that digest, and the QSF
   selecting that MIF with `set_parameter -name BOOT_ROM_HEX_NAME` exactly
   once and no conflicting assignment.
5. The shared ROM proof of both forms (`n2l1._check_rom`): MIF, hex, binary
   and `stage/boot/manifest.json` hash to the profile; the manifest is the
   `N2L1` producer contract whose input for the qualified protocol source
   equals `provenance.qualified_protocol.sha256` at `hardware.source_head`;
   256 hex rows of 32 hex digits equal the MIF word for word and are the
   4 KiB-padded boot binary.
6. `output_files/<project>.sof` hashes to `sof_sha256`.
7. `<project>.fit.summary` hashes to `fit_summary_sha256`, reports `Fitter
   Status : Successful` and `Revision Name : <project>`.
8. `<project>.sta.summary` hashes to `sta_summary_sha256`; every row is a
   complete `Type`/`Slack`/`TNS` triple with slack >= 0 and TNS 0.000, setup
   and hold rows exist, and any other line (an `N/A` or unconstrained row
   included) fails closed.

**What the verifier proves and what the reviewer proves.**
`verify_console_synth` proves that the binding root is byte-identical to the
directory the approved profile recorded and that its contents are mutually
consistent (result, stage manifest, QSF, ROM, SOF digest, summaries). It
cannot distinguish the retained output of one console Synthesize run from a
directory assembled afterwards from the same files (a `result.json` written by
anything other than `synthesize` is indistinguishable from a console result),
and it does not prove that the SOF was compiled from the staged sources (no
replay). Whether the binding root is the retained, unmodified run directory is
therefore established when the profile's SHA256 is approved, by the reviewer
who inspects the run directory and the console run log, not by the verifier.
A directory reconstructed after the fact (re-staging plus copied outputs, a
hand-written `result.json`) is not a valid binding root for an approved
profile; it may be used only as a test fixture.

The form requires an explicitly approved `n2l.console-loader.v2` profile;
`load_profile` refuses an unknown `binding_form` and keeps the retained-replay
keys unchanged when `binding_form` is absent. The
verifier's return carries the hardware digests plus `files_sha256` (the
canonical digest of the file manifest) into the plan provenance, never the
manifest itself. The file manifest lives inside the profile, which
`load_profile` caps at 64 KiB: a run directory with Quartus `db/` and
`incremental_db/` trees of a few hundred files uses roughly 40 KiB, so a much
larger run directory can exceed the cap; the builder's self-check then
reports `loadable: false` rather than failing silently.

**Layout pin rule.** A v2 profile must pin the current memory map
(`layout_sha256` equals the current pinned map hash). An optional base profile
must already pin it (`n2l_console_binding.repin_layout`); an earlier map
edition is a new qualification and is never looked up in git history.

**Builder.**
[`n2l_console_binding.py`](../../../src/nand2linux/tools/n2l_console_binding.py)
`profile_from_console_fit(fit_dir, payloads=, roles=, base_profile=None)` reads
one run directory (never writes into it), takes `uart`, `limits` and the codec
prototype digest from the current wire contract (an optional reviewed v2 base
profile must pin the current map and declare the same digest, or it is
refused), pins the current layout, fills the
`console-synth-v1` hardware block, proves `source_head` (default: this
checkout's HEAD) by comparing every staged `src/` input with that commit's
blobs, and self-checks the result with `verify_binding` before returning.
`roles` selects the payload set: `linux` (firmware/kernel/dtb plus rootfs
provenance) or `monitor` (`roles ["monitor"]`,
entry `monitor`, no dtb role, `payloads.monitor`; the monitor shape). `write_outputs` puts
`profile.json` and `binding-manifest.json` (the relied-on digests and the
file manifest) in an output directory outside the run directory and never
replaces an existing profile or manifest with different bytes.

```text
python3 src/nand2linux/tools/n2l_console_binding.py --fit-dir RUN [--base-profile BASE [--base-sha256 S]] \
    --set linux --firmware FW --kernel IMAGE --dtb DTB --rootfs CPIO --output DIR
python3 src/nand2linux/tools/n2l_console_binding.py --fit-dir RUN [--base-profile BASE] --set monitor --monitor monitor.bin --output DIR
```

The CLI prints the profile path and SHA256 (the `APPROVED_SHA256` the loader
takes), the bound SOF digest, the proven source head and whether
`load_profile` admits the file at this checkout. Tests:
[`test_n2l_console_binding.py`](../../../src/nand2linux/tools/tests/test_n2l_console_binding.py)
(admission and plan through `read_plan`, the monitor set sharing the hardware
block, each admission item refused on a mutated SOF byte, fit summary,
missing/negative/`N/A` STA row, QSF MIF line and addition, failed result,
wrong stage manifest, absent `result.json`, extra file and symlink; builder
refusals; the re-pin from an earlier map edition; and, when recorded fit
outputs and the boot toolchain are present, a reconstruction of a run
directory from the recorded SOF/summaries and the current staging, a test
fixture only, never a binding root for an approved profile).
The retained-replay form is covered by `test_loader_replay_binding.py` and
`test_n2l1.py`.

## RTL source layout

Linux product RTL, including board tops and PLL adapters, lives in
`src/nand2linux/rtl/{core,ls,other}/`;
[the layout page](../../src/nand2linux/README.md#rtl-layout) owns the grouping.
Recorded source and warning manifests describe their original executions; a
source relocation does not revalidate a warning allowance.

The [exact image003 diagnostic disposition](IMAGE003_QUALIFICATION.md) records
the source-bound exception for that completed canonical image only, preserving
its supervisor failure and all separate physical acceptance gates.

A newly compiled monitor must use a profile whose console baud matches its
source initialization. `n2l_monitor_build.profile_for` rejects pairing the
500000 monitor build with a 115200 profile; qualified 115200 monitor images
and profiles remain loadable through the explicit legacy flow.
