# nand2linux Linux software

Builds the reproducible firmware, kernel, initramfs and device tree for the
Linux platform, and the interactive shell proof, entirely from this
repository: plans work offline, a verified pinned cache can be imported, and
pinned upstream software is built only deliberately. Missing or stale inputs
fail before simulation; nothing silently uses a sibling checkout, runs an
upstream helper outside the repository or downloads during a fast test. The
initial outcome is the filesystem transcript owned by the
[platform HAS](../../src/nand2linux/platform/HAS.md). Source pins, licenses,
configuration identity, compiler versions, hashes and load regions are
reviewable; generated output stays in `workdir/`. Public sources and offline
staging belong to the [vendor input contract](../n2l-vendor/SPEC.md); N2L1
ROM/DT preparation to [n2l-boot](../n2l-boot/SPEC.md); board programming,
physical serial, Quartus, cache tuning and package management are out of scope.

<!-- wiki-budget: owns the Linux build API plus its loader binding forms and the two immutable image qualification records, which carry normative hash evidence -->

## Inputs and pins

One canonical recipe; no profile selector (any `--profile` is refused, never
remapped). The tool selects external tree `src/nand2linux/sw/linux/buildroot`,
pinned by its generic tree digest (sorted relative filenames, NUL, content,
NUL) and the 20-archive download list in
[`software.json`](../../../src/nand2linux/cfg/software.json); platform facts
(12.5 MHz SoC clock, 200 MHz ns16550 reference matching the map and PLL,
upstream pins, tool versions, load addresses) come from
[`platform.json`](../../../src/nand2linux/cfg/platform.json), both through the
single loader `config()` in
[`linux_software.py`](../../../src/nand2linux/tools/linux_software.py).
[Source provenance](../../../src/nand2linux/cfg/provenance.json) records
owner-authored adaptations. The recipe carries the donor VGA/VT console and
the receive-only PS/2 keyboard; a mismatched Image is never accepted. RTL
verification pins Verilator 5.050 under its warning inventory
[`verilator_warnings.json`](../../../src/nand2linux/cfg/cached/verilator_warnings.json);
DV uses Verilator 5.052 and cocotb 2.1.0 through the shared builder. The
external RISC-V GCC 13.2.0, binutils 2.42 and DTC 1.7.2 pins serve boot ROM/DT
preparation; this tool invokes none of them. No tool installation or host
package mutation.

| Component | License | Pin |
| --- | --- | --- |
| OpenSBI v1.3.1 | BSD-2-Clause | `057eb10b6d523540012e6947d5c9f63e95244e94` |
| Buildroot 2025.02.18 | GPL-2.0-or-later | `d030e36bbc9669230c015be971b14b6e062cfdde` |
| Linux 6.12.109, BusyBox 1.37.0 | GPL-2.0-only | via the Buildroot recipe |
| musl 1.2.6 | MIT | via the recipe (static RV32 ILP32 userspace) |
| GCC 13.4.0, binutils 2.43.1 | | recipe-internal toolchain |

The recipe applies the Linux PMU patch series through `BR2_GLOBAL_PATCH_DIR`
and a separately pinned OpenSBI patch directory: the build verifies pristine
source, copies it to `opensbi-patched`, applies the patches and records their
hashes and effective source digest in `build.json` (exclusive outputs);
firmware cache imports must match the patch identity.
[PMU software](../../src/nand2linux/pmon/HAS.md#linux-software) owns counting and guest
qualification.

## Commands

```text
python3 src/nand2linux/tools/linux_software.py plan
python3 src/nand2linux/tools/linux_software.py prepare-inputs --upstream-source <clean-pinned-Buildroot-checkout> --download-cache <dir>
python3 src/nand2linux/tools/linux_software.py import-cache --kind buildroot|opensbi --source <cache-directory>
python3 src/nand2linux/tools/linux_software.py build --kind opensbi --jobs 2 --timeout-seconds 600
python3 src/nand2linux/tools/linux_software.py build --kind buildroot --offline --jobs 2 --timeout-seconds 7200
python3 tools/build/build.py test linux-shell --verilator <installed-verilator>
```

| Command | Contract |
| --- | --- |
| `plan` | Read-only: pins, configuration digest, output. |
| `prepare-inputs` | Validates the exact upstream commit, clean status and selected archive hashes from that commit's hash files; copies only validated downloads into a fresh private output (must be absent) and makes a private local clone without hardlinks; records source commit, archive sizes/hashes and recipe digest; no donor binaries or caches; missing sources or mismatches fail with no network fallback. |
| `import-cache` | Copies verified artifacts from an explicit cache (an external artifact; no source checkout needed), resolving files by fixed basenames and ignoring recorded paths. Symlink artifacts, wrong source commits, configuration digest drift, wrong firmware load addresses or ISA flags, missing files, size/hash mismatches and incompatible kernel/userspace versions fail. The saved Buildroot and kernel configurations must keep every explicit recipe choice (disabled ISA extensions included), the pinned internal compiler versions and the required MMU/SBI/timer/PLIC options. |
| `build` | The only network-capable action. Clones a pinned tag, checks the exact commit and clean status. OpenSBI builds only `fw_jump` for RV32IMA, ILP32, generic platform, fixed firmware/kernel/DTB addresses, PIC, payload and dynamic firmware off. Buildroot (`--offline` needs prepared inputs) copies the recipe into the output, verifies that frozen copy's digest, stages relay and hostd sources, uses its pinned internal compiler, disables download commands (missing packages fail), and needs a process-local Linux-only PATH without empty or whitespace components plus the supplied local cpio. Jobs 1 or 2; fetch/configure and compile have finite timeouts; logs are created exclusively and never reused; failures propagate and no shell simulation starts. Kernel Image, vmlinux, rootfs, resolved configs, font source, the bit-reversed 4096-byte font reference and the shipped relay are hash-bound; cache validation adds driver/font/BusyBox script requirements for the display profile. |

Outputs default under `workdir/` (or `--output`, which must resolve inside this
worktree's `workdir/`). Before any write, an output already holding an
action-owned artifact, manifest, log, upstream output or frozen recipe copy is
refused for imports and builds (an identical cache cannot be re-imported over
itself); prepared source trees, the download cache and upstream scratch may
pre-exist because build consumes them. Nothing is reused or deleted. JSON goes
to stdout; errors exit nonzero with context; recipe comments are attribution,
this page is the runnable interface.

**OpenSBI banner.** The pristine source keeps its release tag, but
`stage_firmware` excludes `.git` from the patched build copy, so the firmware
prints the `v1.3` fallback while provenance stays v1.3.1; changing it is a new
firmware/image qualification ([disposition](#release-tag-and-banner-disposition)).

### Shipped guest components

| Component | Contract |
| --- | --- |
| Console relay | `stage_relay_sources` copies exactly the sources and generated headers named by [n2l_console_relay.py](../../../src/nand2linux/tools/n2l_console_relay.py) (`SOURCES`, `HEADERS`, `generated_headers()`) into `<output>/relay-source/` (repo-relative layout plus `headers/`, hashes in `relay-sources.json`, never reused), passed as `N2L_RELAY_SOURCE`. `package/n2l-relay/n2l-relay.mk` compiles them with the console's fixed argv (`N2L_RELAY_CFLAGS` equals `FLAGS`, source order equals `SOURCES`, both unit-tested), strips `--strip-debug` only and installs `/usr/bin/n2l-relay`; `BR2_STRIP_EXCLUDE_FILES="n2l-relay"` keeps the bytes equal to the host build (`-ffile-prefix-map` touches only stripped debug data). `/etc/inittab` copies it to `/tmp/n2lwb06/relay` at boot. The manifest records the `relay` artifact and `relay_sources`; the cache contract requires it. |
| Host bridge drop | [hostbridge Linux](../../src/nand2linux/hostbridge/LINUX.md): `n2l-hostwin` with kernel extension `BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN` drops `drivers/misc/n2l_hostwin.c` (`CONFIG_N2L_HOSTWIN=y`) into the kernel tree before configuration; `n2l-hostd` compiles the daemon from `stage_hostd_sources` output `<output>/hostd-source/` (list and argv in [n2l_hostd_build.py](../../../src/nand2linux/tools/n2l_hostd_build.py), `N2L_HOSTD_SOURCE`, unit-tested against the .mk), stripped normally. `/etc/inittab` mounts the `/host` tmpfs and respawns `/usr/bin/n2l-hostd`. The manifest records `hostd` and `hostd_sources`; the cache contract requires it. |
| Guest helpers | Overlay POSIX scripts `/usr/bin/n2l-files-preflight` ([console Files](../n2l-console/FILES.md)) and `/usr/bin/n2l-run-check` ([console Run](../n2l-console/BUILD.md#guided-copy-and-run)), mode 0755 (a test holds the modes; the tree digest does not cover them). |

### Shell simulation images

Flat image assembly is not part of this tool; the canonical SoC boots through
N2L1. The `n2l_linux_shell` target consumes `N2L_SHELL_IMAGES`, assembled from
checked `buildroot` and `opensbi` outputs by
[`shell_assemble.py`](../../../src/nand2linux/dv/platform/shell_assemble.py):

```sh
python3 -m src.nand2linux.dv.platform.shell_assemble \
  --buildroot <output>/buildroot --opensbi <output>/opensbi --output workdir/<run>/shell-images
```

It verifies both build records, derives the 25 MHz simulation DTB from the
platform DTS with five exact asserted substitutions (timebase and UART
reference 25 MHz, 115200 baud, `console=ttyS0,115200 earlycon=sbi`), checks
the [shell contract](../../../src/nand2linux/cfg/shell_image.json) and writes
`memory.hex`, `nand2linux.dtb` and a component manifest. Changing the
contract's pins is a reviewed qualification step.

### Userspace refresh procedure

A repository-owned userspace binary (for example `n2l-hostd`) may be refreshed
in a qualified payload by a kernel-only rebuild instead of a cold build (a
procedure, not a command): start from the payload's hash-verified manifest;
compile the binary from a clean committed source archive with the verified musl
SDK, the package's exact flags and `--strip-debug`; replace only that
`rootfs.cpio` entry keeping every other entry's bytes and metadata; rebuild the
pinned Linux archive with the recipe's patches, extensions and the payload's
exact `linux.config`; relink first with the unchanged rootfs, which must equal
the payload `Image` byte for byte except the two GNU build-ID note descriptors
(they hash the absolute build path); only then relink with the new rootfs
(embedded exactly once). The manifest passes `import-cache` validation and
records recipe, source archive, SDK, changed entries and the reproduced
baseline hash; the refresh is selected only by a reviewed `console_dma.json`
rebind. Each refresh's script is kept and pinned
(`provenance.build_script_sha256`) with logs and payload outside the
repository; the refreshed `Image` SHA-256 is bound to the recorded absolute
build directory; an independent rebuild elsewhere must reproduce the replaced
binaries and `rootfs.cpio` byte for byte and the `Image` except the two 20-byte
descriptors.

### Output and source safety

Before any mkdir, copy, write or tool invocation, each mutating action checks
its concrete output directories, files and all `workdir/` ancestors: existing
symlinks (dangling or inward included), non-directory ancestors and non-regular
destinations fail without mutation. Import checks every artifact and manifest;
build checks installed artifacts, logs, upstream artifact and configuration
destinations and source/build/download roots. Mutable build/download scratch
trees follow internal directory aliases transitively, also to targets elsewhere
in the output; each reachable directory is inspected once by resolved path (so
aliases and back-edges terminate); escaping targets are rejected before
traversal; confined file aliases are allowed; dangling links, symlink loops,
unreadable trees and special files fail. Use a fresh output for an incompatible
scratch tree.

The fixed `<kind>-source` root has an immutable Git-input contract: before
build mutation verify its private `.git` with the strict traversal, the exact
40-digit commit, worktree root and Git-directory identity; walk entries without
following symlinks: every regular file matches its tracked mode and blob, every
tracked symlink mode 120000 and the blob of its raw readlink bytes; missing,
modified, untracked or ignored entries (empty directories included), special
files and unsupported modes fail (clean status alone is insufficient); a fresh
clone is checked again before configure. Upstream skeleton links (dangling and
absolute) are accepted only as exact pinned data and never resolved or
manufactured; no pathname whitelist or skip option exists. The output must not
be modified concurrently; preflight is not a sandbox for untrusted builds.

## Loader payload sets

The N2L1 console loader ([codec `n2l1.py`](../../../src/nand2linux/tools/n2l1.py),
[console backend](../n2l-console/LOADER.md#matched-n2l1-pure-backend)) admits
exactly two payload sets, `n2l1.PAYLOAD_SETS`, selected by a profile's `roles`;
any other role list, entry or dtb binding is refused (`unsupported role/entry
binding`). Each role reserves one region of the pinned map
(`n2l1.ROLE_REGION`), 4-aligned, inside `ram`, overlapping neither `bootrom` nor
`n2l_data`, disjoint from the others.

| Set | `roles` | `entry_role` | `dtb_role` | `payloads` keys | `G` sent | Ends in |
| --- | --- | --- | --- | --- | --- | --- |
| `linux` | `["firmware","kernel","dtb"]` | `firmware` | `dtb` | the three roles + `rootfs_provenance_only` | `G <firmware> <dtb>` | passive boot prompt, strict `:` sync, mode `linux` |
| `monitor` | `["monitor"]` | `monitor` | `null` | `monitor` only | `G <firmware base> 0` at the one 500000 rate | the monitor's UART report, mode `monitor` |

The `monitor` role is bound to `regions.firmware` (`0x8020_0000`, 2 MiB): the
[monitor](../../src/nand2linux/monitor/HAS.md) text, `.bss` and stack stay in
that window (`sw/monitor/monitor.ld`), so kernel, dtb, `payload_data`, ROM and
loader workspace are untouched. The image must carry the build-digest slot
(plain bytes are refused as "not a monitor image") and is admitted by exact
SHA-256. Both sets exist only as approved `n2l.console-loader.v2` profiles
declaring the canonical `layout`, current `layout_sha256` and the current wire
contract (`uart`, `limits`, codec prototype) of
`src/nand2linux/cfg/console_uart.json`. The hardware block and `verify_binding`
are identical for both; a monitor profile derives from a qualified Linux
profile of the same bitstream. Argument shapes:

```text
V2_PROFILE APPROVED_SHA256 BINDING_ROOT FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY     # linux set
V2_PROFILE APPROVED_SHA256 BINDING_ROOT MONITOR BAUD LOADER_READY                       # monitor set
```

Mismatched shapes, and `monitor` with a Linux profile, are refused.
`n2l_monitor_build.profile_for(LINUX_PROFILE, monitor.bin, approved_sha256=…)`
copies `hardware`, `layout`/`layout_sha256`, `uart`, `limits`, `provenance`
and `binding` verbatim and sets the monitor roles and hash; `write_profile`
yields the `APPROVED_SHA256` (`n2l_monitor_build.py --output DIR
--linux-profile P --approved-sha256 S` writes `DIR/profile.json`). A Linux
profile whose `layout_sha256` predates the current map is refused by
`load_profile` for both sets (`profile layout_sha256 differs from the current
memory map`) until a reviewer re-pins it (`layout_sha256=` /
`--layout-sha256`). The monitor entry uses the console rate before G because
its banner follows immediately. A new monitor must use a profile whose console
baud matches its source initialization (`profile_for` rejects a 500000 monitor
with a 115200 profile); qualified 115200 monitor images stay loadable through
the legacy flow. Profiles generated by `n2l_console_binding.py` take the
current wire contract and bind only a newly compiled ROM; generation runs full
admission and binding first. The DTB payload must equal the boot build's DTB;
kernel, rootfs and firmware are bound by exact hashes. Tests:
`test_loader_monitor.py` (one-rate handoff on a baud-aware model),
`test_n2l_console_loader.py` (500000 entry without B or post-G switch).

## Loader binding forms

`verify_binding(BINDING_ROOT)` re-reads the retained evidence the profile's
`hardware` block names before admission. Both forms are provenance only: no
record, profile or plan confers live identity, a current-image claim or
physical authorization. Windows Quartus may rewrite the compiled QSF from LF to
CRLF: staged-text comparison normalizes CRLF to LF, while the approved digest
and run manifest bind the raw bytes.

| Form | `binding_form` | Binding root | Proves | Does not prove |
| --- | --- | --- | --- | --- |
| retained replay | absent (or `retained-replay`) | the recorded evidence tree (`binding.project/snapshot/record/replay/fit`) | snapshot input closure, the sole recorded QSF mutation, selected MIF = ROM hex = boot binary, the N2L1 boot manifest naming the qualified protocol source, successful `full_compile` and `timing_audit` within bounds, the accepted offline replay and fit verdict of the original FAIL record, the SOF digest in the compile report | live state; that the original native run passed (the replay is the reviewed adjudication) |
| console synthesis | `console-synth-v1` | one console Synthesize run directory (`binding.result` = `result.json`, `binding.stage` = `stage`) | byte identity of the whole directory with the approved profile and internal consistency (list below) | replay or re-run; that the directory is the original output rather than an assembly of the same files; that the SOF was compiled from the staged sources; the source head (proven only at build time); live state |

`console-synth-v1` binds a bitstream that
[`n2l_console_quartus.synthesize`](../../../src/nand2linux/tools/n2l_console_quartus.py)
produced. The profile records the digest of **every** file under the run
directory (`hardware.files`); `verify_console_synth` requires all present,
byte-identical, nothing unrecorded, no symlink anywhere. Admission, each item
read from the root and compared with the profile:

1. `result.json` hashes to `result_sha256`, has exactly the keys `status rc
   seconds sof sof_sha256 boot_dir stage_manifest_sha256 log warnings errors`,
   `status` `ok`, integer `rc` 0, `errors` 0, names `<project>.sof`, and its
   `sof_sha256`/`stage_manifest_sha256` equal the profile's.
2. `stage/inputs.json` hashes to `stage_manifest_sha256`, records the `cached`
   profile, a safe project name and its QSF; every staged file keeps its digest.
3. The compiled QSF hashes to `compiled_qsf_sha256` and is the staged QSF plus
   only Quartus bookkeeping (`LAST_QUARTUS_VERSION`,
   `RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND`; `n2l1.QUARTUS_BOOKKEEPING`).
4. Exactly one `rom_images` entry, geometry 256 x 128 (256 lines), whose
   `hex_sha256`/`mif_sha256` equal `rom_hex_sha256`/`rom_mif_sha256`, the
   staged `boot/n2l_boot_rom.hex` recorded with that digest, and the QSF
   selecting that MIF with `set_parameter -name BOOT_ROM_HEX_NAME` exactly once.
5. The shared ROM proof (`n2l1._check_rom`): MIF, hex, binary and
   `stage/boot/manifest.json` hash to the profile; the manifest is the N2L1
   producer contract whose qualified protocol source input equals
   `provenance.qualified_protocol.sha256` at `hardware.source_head`; 256 hex
   rows of 32 digits equal the MIF and are the 4 KiB-padded binary.
6. `output_files/<project>.sof` hashes to `sof_sha256`.
7. `<project>.fit.summary` hashes to `fit_summary_sha256`, `Fitter Status :
   Successful`, `Revision Name : <project>`.
8. `<project>.sta.summary` hashes to `sta_summary_sha256`; every row a complete
   `Type`/`Slack`/`TNS` triple with slack ≥ 0 and TNS 0.000; setup and hold
   rows present; any other line (`N/A`, unconstrained) fails.

The verifier cannot tell a retained run directory from one assembled later
from the same files, so whether the root is the unmodified run is established
by the reviewer approving the profile SHA-256 (inspecting the directory and
console run log); a reconstructed directory is only a test fixture. An unknown
`binding_form` is refused; retained-replay keys are unchanged when absent. The
verifier passes the hardware digests and `files_sha256` (canonical digest of
the file manifest) into the plan, never the manifest. `load_profile` caps
profiles at 64 KiB (a run directory with a few hundred `db/` and
`incremental_db/` files uses about 40 KiB); the builder then reports
`loadable: false`. **Layout pin rule:** a v2 profile pins the current map; an
optional base profile must already pin it (`n2l_console_binding.repin_layout`);
an earlier map edition is a new qualification, never read from git history.

**Builder.** [`n2l_console_binding.py`](../../../src/nand2linux/tools/n2l_console_binding.py)
`profile_from_console_fit(fit_dir, payloads=, roles=, base_profile=None)`
reads one run directory (never writing into it), takes `uart`, `limits` and the
codec prototype digest from the current wire contract (a base profile must pin
the current map and declare the same digest), fills the `console-synth-v1`
block, proves `source_head` (default this checkout's HEAD) by comparing every
staged `src/` input with that commit's blobs, and self-checks with
`verify_binding`. `roles` selects `linux` or `monitor`. `write_outputs` writes
`profile.json` and `binding-manifest.json` outside the run directory and never
replaces a different existing file.

```text
python3 src/nand2linux/tools/n2l_console_binding.py --fit-dir RUN [--base-profile BASE [--base-sha256 S]] \
    --set linux --firmware FW --kernel IMAGE --dtb DTB --rootfs CPIO --output DIR
python3 src/nand2linux/tools/n2l_console_binding.py --fit-dir RUN [--base-profile BASE] --set monitor --monitor monitor.bin --output DIR
```

The CLI prints the profile path and SHA-256 (`APPROVED_SHA256`), the SOF
digest, the proven source head and whether `load_profile` admits it.

## Tests

| Test | Coverage |
| --- | --- |
| Host tool tests | Recipe identity, wrong pins, corruption, recorded-path independence, output confinement and concurrency bounds; confinement negatives intercept mutation gateways in isolated fixtures (directory/leaf/dangling links, wrong types, nested and transitive scratch escapes before the first write); positives keep confined aliases, inspect targets outside the roots, bound cycles; source-input tests accept exact pinned skeleton links undereferenced and reject modified, untracked or ignored links, wrong pins, changed blobs or modes, missing entries and exemptions; valid cache import and repeated assembly; transcript tests reject missing, duplicate, reordered, failed and incorrect checkpoints. |
| [`test_n2l_console_binding.py`](../../../src/nand2linux/tools/tests/test_n2l_console_binding.py) | Admission and plan through `read_plan`; the monitor set sharing the hardware block; each admission item refused on a mutated SOF byte, fit summary, missing/negative/`N/A` STA row, QSF MIF line and addition, failed result, wrong stage manifest, absent `result.json`, extra file, symlink; builder refusals; re-pin from an earlier map; with recorded fit outputs and the boot toolchain, a reconstructed run directory as a fixture only. |
| `test_loader_replay_binding.py`, `test_n2l1.py` | The retained-replay form. |

The [platform DV plan](../../src/nand2linux/platform/DV.md) owns the RTL gates
and the asserted shell test. Product RTL is in
`src/nand2linux/rtl/{core,ls,other}/`
([layout](../../src/nand2linux/README.md#rtl-layout)); recorded manifests describe
their original executions and relocation revalidates no warning allowance.

## Image qualification records

Each record qualifies only its exact completed artifacts and observed
consumers; changed sources, hosts, configuration, consumers, diagnostics or
artifacts need a new assessment, and neither record (nor the
[SDK qualification](../n2l-console/SDK.md#sdk-qualification)) is a blanket
exemption. They authorize no programming and establish no physical keyboard,
VGA, warm-reset, Files, UART transport, networking, loader fit or host-console
acceptance; host-generator and source/object dispositions need no physical
result. Raw results are never rewritten into a PASS.

### image003 diagnostic disposition

The builder completed with status 0 in 1208.128 s; the separate supervisor
reported FAIL (405 diagnostic matches and a `CONFIG_IPV6` lookup exception),
retained unchanged as SHA-256
`3d3ab2dd15447e613523ab2d85168e03618e7e279673c73b854ba3cb7ec19236`. Kernel
6.12.109 has `CONFIG_INET` unset and `net/Kconfig` includes `net/ipv6/Kconfig`
only under INET, so IPv6 is absent from both generated headers: the supervisor
indexed an absent key (adjudicated by source, no supervisor change).

| Identity | Value |
| --- | --- |
| Repository source | `65c6bf038618a73e1fd6e164fc45b22d374cc073` |
| Buildroot source | `d030e36bbc9669230c015be971b14b6e062cfdde` (2025.02.18) |
| Recipe/input | `55016ccd79b9d0378a4007a8bf1d0cc285a01c90a23565fabbef93e810779727` |
| Build log | `4073ba7a9f7c3406f16d642fa47c688bd00b3db5a02ce3cbc9e09f6ec916ae51` |
| 405-record inventory | `e5302ccfdfed87050fa86fa5dcb6d912e6e6f2e1ec5689f9ca0c521cd69efb08` |
| Indexed correspondence | `fdcdfe724a56b7f376fe20d39672d3d92c3b6d130d65f17f995d48e8282aa3d3` |
| Image (21,497,936 bytes) | `9ec122a95a8e6805f65e909cb3afefb4d49cc53e36ae848e2c42b42abf2cf80e` |
| vmlinux (56,959,704 bytes) | `3f07437337461c3458fe6ee3eb906aab79bb41c5cf50ad30bb8c91397119a062` |
| newc rootfs (1,281,024 bytes) | `50a0b40d2b77931a128b5f5f74dc343e35a5e4e617edf847d5bc2713853fb760` |
| Kernel configuration | `90fd53b483364b7e7fa0309639af3be8aa3e9540722d80d91b25be7b4e8cf58e` |
| Buildroot configuration | `d96aacdbf06bdd77f5599e5688c846f261b111e89446ed16fc8d63ea20ad5e4e` |

**Partition:** 318 same-package/text SDK candidates plus 87 new subjects = 405
(emissions, not unique texts), no remainder; the correspondence keeps every
original line, stage, raw diagnostic and expanded configure body, normalizing
only absolute paths. The 318 use the SDK record's classes (autoconf
obsolescence and generic switches, optional host tools/documentation, bounded
host formats, musl getcwd, libatomic rules, RV32 atomic/unwind limits), under
source and object conditions: of the SDK manifests' 34 source/artifact pins 30
are byte-identical and four differ (below); target `atomic.o` and
`unwind-dw2.o` are byte-identical to the SDK objects (`63aa0f929c79…d3f6`,
`2e48c1924504…8c97`); 18 more GCC/musl pins match; libc.a/libgcc.a have 1,496
members without `.gnu.lto`; the log has no `-flto`, `-fprofile`,
`-fcompare-debug`, `-fdump` or `fmodules`; the target is static C-only
RV32IMA_Zicsr_Zifencei/ILP32 without multilib.

| Differing artifact (under `buildroot-build/`) | SHA-256 | Correspondence |
| --- | --- | --- |
| build/host-gcc-final-13.4.0/build/gcc/configargs.h | `28ec9b84da818b319104dc1120a01cd24506fc96028dcbe7a5af306c8f7122cf` | Identical after replacing only the old output root; no flags changed. |
| build/host-binutils-2.43.1/ld/libdep.la | `449e45a0aecabc83c558df00df88dd4a8aa363228b0b55387b48dce36297b18e` | Same root replacement in dependency_libs. |
| host/libexec/gcc/riscv32-buildroot-linux-musl/13.4.0/liblto_plugin.la | `95a20185c30507b25a2f2becc320ce9782e97f3950df172c3a8783139a88302f` | Same root replacement in dependency_libs/libdir. |
| …/liblto_plugin.so | `5c7c47e304faf11ae0df42b6ab5efa48b0b4544434f7e0d764764152b1f2d41c` | Payloads identical except .dynamic/.dynstr/.note.gnu.build-id; .text `3bd6294a0ba9fbebfc5010485167beaa37e9084c229ca396eaba4f642a962987`; NEEDED libc.so.6, SONAME kept, RPATH `$ORIGIN/../../../../lib`. Path correspondence only, not LTO. |
| target libatomic/Makefile | `76b0a41abef8b745e789f21dcf819e4bf28296ae63adc4e86b594f96abd5062b` | Root replacement only; duplicate-recipe reasoning limited to it. |

| New subject (log lines) | Count | Disposition and limit |
| --- | ---: | --- |
| Generic configure options (32, 584, 2780, 2892, 3050, 3164, 3332, 3534, 29628, 29733, 29829, 30002, 30138, 30168) | 14 | Unsupported documentation/debug/NLS/shared switches in host cpio, attr, acl, fakeroot, pkgconf, kmod, patchelf; packages completed and consumers were inspected. |
| host-cpio `util.c:653` (775) | 1 | Unchecked read in `prepare_append`, reached only in append mode; the rootfs runs `cpio --reproducible --quiet -o -H newc`. No append qualified. |
| host-attr `attr_copy_fd.c:128`, `attr_copy_file.c:126` (2905, 2912, 2919, 2926) | 4 | Real OOM fallthrough defect: `realloc` failure frees, sets ret=-1, then calls `f/lgetxattr` with NULL and positive size. Accepted for this artifact only: guest ATTR/ACL and device-table xattrs disabled, newc carries none, the recipe uses `rsync -auH`, fakeroot chown/makedevs/mknod and non-append newc; system cp/install and fakeroot's library path could still load it, so no unreachability is claimed; the newc audit of **all 359 entries** (25 files byte for byte, 298 symlinks, 35 directories, `/dev/console`; types, modes, devices, fakeroot transformations; 0:0 except var/www 33:33; timestamps 0) has SHA-256 `7ff454dadb4d536adcf5d611feff80f7f0665bd5b8f7f84df9d1236cd65a106b`. Unsafe under allocation pressure; xattr-preserving consumers, observed failures or other archives need reassessment. |
| fakeroot `AC_CHECK_FUNCS($WRAPPED)` (3312, 3315) | 2 | Literal-argument request; loops intentionally enumerate wrapped functions; no new wrapper support. |
| fakeroot `faked.c:624,665,692` (3563–3730) | 17 | Real `%ll` vs `uint64_t` mismatches in save/load and debug printing; no save/load/debug arguments used (`save_database` returns at once; SIGUSR2 could still print, none observed); metadata independently verified. Not a format-safety qualification. |
| fakeroot `wrapawk:27` (3743) | 1 | `\#` read as literal `#`; directives retained. |
| fakeroot `wrapped.h:227` (3760) | 1 | Prototype-local statx; `TIME64_HACK` undefined excludes wrapper bodies. |
| Bootstrap GCC `stdc-predef.h` (15020) | 1 | Real stderr of the pre-libc `-E -dM | sed | sort` macro_list probe (`inhibit_libc=true`), masked by the pipeline; macro_list has linux/unix; the musl fixincludes consumer is a script that only exits 0 (`a25e77caa0e16d25d7475cf5e9a161717d26a3935f2119c99550957168a8f6a7`, from `fixincludes/mkfixinc.sh` musl case `2ba9202c10bebacd0247d21a573a84ef48137ff4f4980d8430a439302c89e86b`). This probe only. |
| BusyBox `ASH_SLEEP` (26601) | 1 | Ignored; `SLEEP`, `FEATURE_FANCY_SLEEP`, `USLEEP` enabled. |
| BusyBox `usage.c:52` (28689) | 1 | Unchecked write; ELF/table comparison shows all 280 messages / 64,407 bytes match the generated data (nothing executed). |
| BusyBox `i2c_tools.c:1152,1157,1165,1177` (28963, 28971, 28981, 28991) | 4 | Bounded snprintf truncation, not overflow; I2C listing unused and unqualified. |
| BusyBox `modutils.c:118` (29054) | 1 | Returns `xstrdup` for its temporary buffer; modules disabled. |
| BusyBox `dhcpc.c:1655` (29144) | 1 | Temporary serves compiled-out `log1`; INET disabled; no networking. |
| BusyBox `syslogd_and_logger.c:53,54` (29188–29225) | 34 | musl `CODE` `char *c_name` vs const literals; static-lifetime arrays only read. |
| BusyBox `hwclock.c:133` (29245) | 1 | RV32 musl guards leave timezone unused; the path exits with an error; RTC_CLASS disabled. |
| host-kmod gtk-doc (29937) | 1 | `make dist` needs gtk-doc ≥ 1.14 (`m4/gtk-doc.m4:38–47`, `3ce7986c17334d921aea336bd68b4e4b680784aa8833e49076796abfae6907e1`); not requested; depmod built. |
| Finalization ERROR guards (31455, 31457) | 2 | Echoed recipes; the static rootfs lacks both `ld.so.conf` paths. |

The Linux build (30192–31395), n2l-console (31402–31412) and initramfs relink
emit no compiler `warning:`/`error:`; the VGA and PS/2 drivers compile at
30859 and 31114; `WERROR=0` and `KCFLAGS=-Wno-attribute-alias` remain. The
console is static RV32, 82,716 bytes,
`eb096a5bcf5dadb3da55fc6574221775af0e545a8a9419b8058592260fd677ee`; offline
artifact inspection `cc2dee0aadb27d23601a91f8ed145c49b91e558b81d8acee2a6d4a780c2fc971`.

| New-subject source (under `buildroot-build/build/`) | SHA-256 |
| --- | --- |
| host-cpio-2.15/src/util.c | `62cec69e8635ba5fffdf392f611abcd2f92a564d74ef7137afcbd1572db2e50f` |
| host-cpio-2.15/src/copyout.c | `457acb0c28d7c411f2e180d2c0b1bd0a3cce7d7e3d330b3d4f96e7aa02594ed1` |
| host-attr-2.5.2/libattr/attr_copy_fd.c | `1f8d498ef580c00419b5ec1299ebeaf286fe26f5fbca1dda92c88afd9e4eed3b` |
| host-attr-2.5.2/libattr/attr_copy_file.c | `bd5e3c3e5ead44f1126528bc0edc4c68e8931e92aa4cf2f50d3e9a8380ece771` |
| host-fakeroot-1.36/faked.c | `8d65e899c51e1aa51ecb0cdea166f5c579a6a66cf86b004faecaa78fdf39e142` |
| host-fakeroot-1.36/configure.ac | `4e53a00baca3fc466cf2bf17f80aaa4afc6a1434f8c694815c9985fc73864cba` |
| host-fakeroot-1.36/wrapawk | `d28fbe22bfd67c87746a39c916d4a284eda2ec26b67b181bbc7a5abd8e587ace` |
| host-fakeroot-1.36/wrapped.h | `9e7c8e77a16aa017c6223d28ceb917fd4a596f1f22eab1f2068b33c621f427cb` |
| host-fakeroot-1.36/libfakeroot_time64.c | `760feec32d46aa3ce0bf571cae5225ddd28e6065fca66d8d12cb375b8bca4dfd` |
| host-fakeroot-1.36/config.h | `02c5e001a3b19c10a47fc50b9b2d0b60065d4967dbe16e4c9a220ea219058cf5` |
| busybox-1.37.0/applets/usage.c | `f7f9df5cc500636c036f9c214c1403b9169376a1be119ceca71d14953855c076` |
| busybox-1.37.0/miscutils/i2c_tools.c | `a8160288719c84eedb258111055a6191b0ce333ebe3c1743f1e02367016d4b83` |
| busybox-1.37.0/modutils/modutils.c | `85edb2a6187b5eaa0c6a058c199ada553d6b25a312002f95b55543623b61f5de` |
| busybox-1.37.0/networking/udhcp/dhcpc.c | `0f14b3fbdebd24b4611d5308b0b6f70a006773b75d46c827fe5927336f81c78a` |
| busybox-1.37.0/sysklogd/syslogd_and_logger.c | `c52ecb5c991f607c81d5fa85ec0b64baaf746316313e28b3bf940227143f5105` |
| busybox-1.37.0/sysklogd/logger.c | `80bddf77455678d46e64a06e19f611224b6a86fcb92cbfa80a66d9947fb11a37` |
| busybox-1.37.0/sysklogd/syslogd.c | `b9434d10a03f942b647b2d0df545e0b2ffffe27fb873fd89cd477d5569e23bad` |
| busybox-1.37.0/util-linux/hwclock.c | `68f47a7ea33770e1c1e824881d46adc6c8f1191c5b4a9b43d616475d85d29efb` |
| busybox-1.37.0/.config | `2ef6edafa56d7cb9e4062245da0ba399578dd0f792f9faa17bef03d77c708929` |
| musl-1.2.6/include/syslog.h | `d002c25540e6c996f90a833f0847ca1ca80a5feb57c0b6356913a0acbbe31193` |

Usage generator ELF `d38d8dd2521accdaf2bc07bd6e43bbc134196949421fe714a660fa050a38fdf5`,
generated usage header `64255724dca314637c4aa0f9614f37f5f645696ad77fbeee7ca0ad1bd0ea663a`,
decompressed help data `d3d0c4e70155718bb5167ea0f8bb07a95cca63674342f1d61dff302bd2fff4f6`.

### Issue 290 same-recipe image qualification

Qualifies the fresh build behind the shell/performance pin rebind for
[issue 290](https://github.com/amichai-bd/nand2anything/issues/290), a
simulation prerequisite for the paired PLRU measurement. Status: build and
diagnostic assessment, both canonical boot paths, continuous Long16k and both
restore gates passed; final Fast and merge evidence belong to the performance
record; no paired PLRU result is asserted. Boot acceptance is owned by the
[platform DV plan](../../src/nand2linux/platform/DV.md) and snapshot
correctness by [performance DV](../../src/nand2linux/perf/DV.md).

**Subject.** Source base `c9c2fa593c310314a87c3eb01f1d2aaf2f7a891f`;
preliminary boot validation used exactly six changed lines across
`shell_image.json`, `perf.json` and `memset_probe.json` (patch
`a3935802d592934f8dd0f60efdf65cd8341747189f120a7a4825789baaf6fd92`), captured
as commit `229bde2be0690c02b287857c07399095991ae1af` (tree
`578d7add22c5970b56af26befc4a8c44918698e2`). With the LFS path unavailable
without credentials, official sources were fetched (Buildroot
`https://gitlab.com/buildroot.org/buildroot.git` tag `2025.02.18`; OpenSBI
`https://github.com/riscv-software-src/opensbi.git` tag `v1.3.1`; all 20
archives from `https://sources.buildroot.net/` matching the vendor manifest),
validated by `prepare-inputs`, then built offline with two jobs: Buildroot's
internal GCC 13.4.0/binutils 2.43.1/musl 1.2.6 on host GCC 14.2.0; OpenSBI with
external GCC 13.2.0/binutils 2.42; missing host packages (Ubuntu noble bc,
gawk, rsync, libpopt0, libsigsegv2) verified against the official Packages
index and extracted nonroot; Verilator 5.052, cocotb 2.1.0, Python 3.12.14
(cocotb embedded 3.12.12), local jsonschema 4.26.0. Output lived in
`290-qualify-fresh-linux/workdir/` (build, audit, boot) and
`290-qualified-perf-base/workdir/` (Long, snapshots), each consumer read-only
on the hash-verified image. Build IDs bind absolute paths, so whole-image
hashes are not path-independent.

```sh
python3 src/nand2linux/tools/linux_software.py build --kind buildroot \
  --offline --jobs 2 --output "$PWD/workdir/fresh-linux" --timeout-seconds 7200
python3 src/nand2linux/tools/linux_software.py build --kind opensbi \
  --offline --gcc riscv64-unknown-elf-gcc --jobs 2 \
  --output "$PWD/workdir/fresh-opensbi" --timeout-seconds 600
python3 -m src.nand2linux.dv.platform.shell_assemble \
  --buildroot "$PWD/workdir/fresh-linux/buildroot" \
  --opensbi "$PWD/workdir/fresh-opensbi/opensbi" \
  --output "$PWD/workdir/fresh-shell-images"
```

Buildroot: status 0, 1512.983 s, canonical validator passed. OpenSBI: status
0, 10.074 s (shell `time`; `/usr/bin/time` was absent), build record
`769ac20ca309014772a17c008ad645fe9a81d200e7f67c567081e7e9be218756`, log
`3a263acd835823a2a28682dd3b6464bbfb2cb05d72237eeea172738c7ec7e916`.

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| Recipe/input tree | — | `206f9991d8bd7fc010b089d2d6659bfc1780c51b83a8b59ffe7c1f1a2b119706` |
| Build log (31,491 lines) | 7,845,940 | `3814cdbd08308e4857401df79279c40c4a836aebc95584b41097a9db0591c4a0` |
| Image | 21,501,772 | `ac59c5e9a004248f22ab95a0906c19c8c2459107f5c8c69411dea92bc697ccba` |
| vmlinux | 58,549,428 | `8c123d173582f99dfe9b60311f51ca113b1e7d41809a686db988b671a42cc002` |
| rootfs.cpio | 1,539,584 | `7f21afe367fa99e5a3b50916ba3a9c8c8beb2c45b7073fac600941c501c6778c` |
| Build manifest | 8,347 | `d84d448625dd82e9aaec71d832b94ca5e61e93f08854f717425b3a8e1c4f3d1a` |
| Resolved Linux config | 35,282 | `ebc04f217870b7d9bb136ac11074085931da649b3e74be81b50ec6b9564b5309` |
| Resolved Buildroot config | 129,782 | `6bf6182bca5e85d84c627afbec9f9cb7839c3921aed3982fbbbc9e6ab313e1b8` |
| Resolved BusyBox config | 32,828 | `2ef6edafa56d7cb9e4062245da0ba399578dd0f792f9faa17bef03d77c708929` |
| n2l-console | 82,716 | `eb096a5bcf5dadb3da55fc6574221775af0e545a8a9419b8058592260fd677ee` |
| n2l-relay | 131,124 | `f3d7b32f9e66f030f06490c64bb47c8a3a6e139a1de1940fec465df6d7ed4e36` |
| n2l-hostd | 124,012 | `78649800edbe5a09abed246cedc328002ebae31ae991305651b44eef9dbd111c` |
| OpenSBI fw_jump.bin | 264,680 | `eac2c96b739e8d032789a759a316d3c3104359be5f50a8f23b1c825d944219d6` |
| OpenSBI fw_jump.elf | 1,185,200 | `0ffd5b2fc4d8e103d478232f109762ea7f7b6a662ab31a2a93442277165696e2` |
| Assembled memory.hex | | `d7feb1e8040f4a7ad4ad3e399a0c02d5b3b5a599e3c928df0d59ad1e820732d7` |
| Assembled manifest.json | | `aa8ac56519a1a150a710ff42d30da5f3774ce1086edb051c8d25e8611346ca62` |
| Simulation DTB | | `f712d56090a24a316831bccbe9b4b62ea0652a4c4e73cc1c90f0c301b1c4ffba` |
| ROM binary | | `74124649b6e1a5cd5d02f98ff1adced960e0dd7a0a11b0698b7039acf4462c64` |
| ROM ELF | | `4c0dedc80d1a491087a5b4684111b483070867b028c909d5d8fb0d9438b7459e` |
| ROM line-packed hex | | `c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c` |

**Recovery.** The owner/dot privately retains (not a public or repository URL)
`n2l-issue290-linux-candidate-ac59c5e9a004-20261010.tar.gz` (36,021,817 bytes,
`78b3d2afc7635f3e97b78ab48b187013bfea93989c2f204f213635def2538b6d`; the 14-file
import-compatible caches, the three-file shell image, provenance; saved while
pending, so labelled candidate) and
`n2l-issue290-long-snapshots-7b3965eaba9f-20261010.tar.gz` (132,623,287 bytes,
`35ac7475ff6eb173447d562f47319fdf27a98e3be2fc6604a2aa20c5c0f97961`; every
snapshot state, memory, stub, metadata, console prefix and Long evidence, 221
payload checksums, 43 memory hashes; archived after Long PASS). Persistence was
verified by download. Request by exact filename, verify the archive hash,
extract under the consuming worktree's `workdir/`, run `sha256sum -c
SHA256SUMS` (186 checks for the image bundle), then `import-cache --kind
buildroot --source <bundle>/buildroot` and `--kind opensbi --source
<bundle>/opensbi` into fresh outputs; use `<bundle>/shell-images` as
`--images`, `<bundle>/buildroot/vmlinux` as `--vmlinux`, the snapshot bundle's
`snapshots/` as `--snapshots`. A cold rebuild is not asserted to reproduce the
whole Image/ELF hash.

**Oracle binding.** Firmware, simulation DTB and the three ROM artifacts
reproduce the previous pins. The source-derived 303-byte OpenSBI prefix (with
its reserved NUL at print-buffer position 255) is unchanged:
`1e1e91f7657738661484b3dc8b4592decb2c5aab9b9d153ac6c0a8d3d0c4aebd`; nothing was
learned from the RTL transcript; boot, handover and seven command oracles were
kept unfiltered. The new ELF resolves every performance entry: `_start`
`0xc0000000` (physical `0x80400000` before MMU), `paging_init` `0xc0405e74`,
`sched_init` `0xc0408d68`, `rest_init` `0xc02c3b3c`, `do_populate_rootfs`
`0xc04038c4`, `free_initmem` `0xc0002994`; `__memset`/`__pi___memset` stay at
`0xc02be020`, file offset `0x2bf020`, 272 bytes,
`9a55abe57313bab91928b49c7867844af247d9da193e910a556705a8c48107dd`, first
instruction `0x00050293`. So no phase PC, oracle, shadow range or RTL change
follows the new hashes; `checked_image`, `checked_code` and `checked_rom`
passed.

#### Release tag and banner disposition

For [issue 209](https://github.com/amichai-bd/nand2anything/issues/209) the
qualified image and its `OpenSBI v1.3` banner are retained; the source is still
v1.3.1 at the pinned commit; no firmware byte, hash or oracle changes. The
pinned [OpenSBI Makefile](https://github.com/riscv-software-src/opensbi/blob/057eb10b6d523540012e6947d5c9f63e95244e94/Makefile#L93)
computes `OPENSBI_VERSION_GIT` only when its source directory has `.git`, which
`stage_firmware` omits, and the
[version header](https://github.com/riscv-software-src/opensbi/blob/057eb10b6d523540012e6947d5c9f63e95244e94/include/sbi/sbi_version.h)
falls back to 1.3; printing v1.3.1 would be a separate recipe change needing
image and performance qualification, with no functional benefit. Instead of
the [earlier deferral](https://github.com/amichai-bd/nand2anything/issues/209#issuecomment-6022885004)'s
full vendor-stage rebuild, this uses the issue's documented reviewed
requalification: [PR 248](https://github.com/amichai-bd/nand2anything/pull/248)
preserves tags; [PR 475](https://github.com/amichai-bd/nand2anything/pull/475)
qualifies the rebuilt artifacts (its `Image` matches the console pin
`ac59c5e9…ccba`, exact kernel evidence, not equality with the unavailable
historical image). Bridge between preparation routes:

- Both select the same Buildroot and OpenSBI commits; `check_pinned_source`
  checks every tracked mode and blob and rejects untracked content.
- The vendor manifest and PR 475 input manifest bind the same 20 archives by
  path, size and SHA-256; recipe digest, firmware patches, staged sources and
  headers are unchanged.
- Buildroot's pinned
  [setlocalversion](https://github.com/buildroot/buildroot/blob/d030e36bbc9669230c015be971b14b6e062cfdde/support/scripts/setlocalversion)
  uses `git describe` and a clean check; the restored and official tags both
  give `2025.02.18`; the reproducibility epoch `1789067700` is the pinned
  commit's author timestamp, independent of history.
- [Vendor tests](../../../src/nand2linux/tools/tests/test_vendor_inputs.py)
  stage both tag names unmocked and exercise the private clone and downloads;
  [firmware staging tests](../../../src/nand2linux/tools/tests/test_linux_software.py)
  prove `.git` exclusion, real patching and pristine input preservation
  (mechanism tests, not production builds).

PR 475 used official tagged clones and did **not** run `vendor_inputs.py
stage`; no vendor-bundle full build or original-path reproduction is asserted.

**Materiality.** The old shell pin's qualification commit is
`fdb0e3a2ae31ce7a541f47ca07fcb01e5a084655`; all 77 files of the
recipe/patch/staged-source/configuration/build-helper closure and the three
header producers are identical to this base (other changes were an unrelated
monitor and VGA README). Old Image/vmlinux bytes were unavailable, so neither
build-ID-only difference nor instruction or rootfs equality is claimed; no old
measurement or snapshot is reused. Per the
[performance contract](../../src/nand2linux/perf/HAS.md) and
[performance history](../../perf-history/README.md), the scoped evidence for
this nonmaterial same-recipe rebind is a new Long16k, kernel and user-init
restore gates, then unfiltered paired Fast16k on identical image, index,
profile, seed, toolchain and workload (no fresh 4k/16k convergence claim).

**Diagnostic partition.** The log holds 332 warnings, two echoed ERROR guards
and five genuine missing-path/program diagnostics: 334 conventional and 339
comprehensive records, all dispositioned in 32 disjoint groups (emissions,
including repeated initial/final builds; spans name only the subject). Profile:
static, C-only, little-endian RV32IMA_Zicsr_Zifencei/ILP32 without multilib,
F/D or Zfinx, on Debian 13 with host GCC/G++ 14.2.0.

| Subject (log lines) | Count | Disposition and limit |
|---|---:|---|
| **New:** libctf `ctf-hash.c:167/228` (6312, 6316, 6354, 6358) | 4 | Inactive trailing destructor/owner fields omitted; trailing accesses guarded by non-null destructors; plain-prefix instances use plain free. |
| **New:** GCC `gimple-fold.cc:7040/7047` (14804, 14806, 24001, 24003) | 4 | Allocations use the exact SSA_NAME variant size of the variable-sized tree union (`tree.cc:1037`) and initialize only its fields; active optimizer path. |
| **New:** `libgcov-util.c:214/529` (15291, 15296, 24488, 24493) | 4 | Reversed calloc arguments keep the product and zeroing; offline gcov utility, no profile workflow. |
| **New:** GCC `collect2.cc:625` (15307, 24503) | 2 | Product kept; xcalloc forwards to calloc and exits on failure; needs LTO objects, absent. |
| Missing pkg-config probes (4541, 4832, 4983, 5260) | 4 | Real ENOENT resetting PKG_CONFIG; `--without-debuginfod --without-zstd`; headers exclude both. |
| Generic host configure options (34–30060) | 28 | Unsupported common switches; packages completed their roles; an ignored disable switch proves nothing. |
| Optional Fortran, debuginfod, fixed-point (2809, 2824, 4544, 13816, 22888) | 5 | Outside the C image profile. |
| Missing/old Makeinfo (6274, 11242, 11305, 13827, 20049, 20562, 22899) | 7 | Info manuals only. |
| Reproducible date (987, 1596, 2049, 2387) | 4 | Pinned fakedate bytes, `BR2_REPRODUCIBLE=y`. |
| Fakeroot literal-macro arguments (3476, 3479) | 2 | Intentional enumeration; metadata audit establishes the result. |
| Fakeroot `wrapped.h:227` (3768) | 1 | `TIME64_HACK` undefined; `libfakeroot_time64.c:30–255` excluded. |
| GMP Autoconf aliases/quoting (6901–7611) | 101 | Checks and settings kept; aclocal differs only in two version strings; two quoting warnings concern unused none-host text. |
| GCC analyzer tree formats (15148–15218, 24345–24415) | 30 | Tree decoder installed on those chains; `%qE` consumes trees. |
| GCC call-address mode (14618–14621, 23815–23818) | 8 | Mode-independent call predicates; VOIDmode/Pmode invariant. |
| GCC frflags mode (14622, 23819) | 2 | Guarded by hard-float or Zfinx, unselected. |
| GCC expmed guarded mode (14771, 23968) | 2 | Inside the `op0_mode.exists(&imode)` branch. |
| GCC lexer shared actions (14321, 14324, 15319, 15322, 23524, 23527, 24516, 24519) | 8 | Intentional shared CXX-keyword and IWORD/ENUM_BITFIELD actions. |
| libatomic all-multi rules (25525/26, 25529/30, 25536/37, 25928/29, 25938/39, 25942/43) | 12 | Identical recipes; multilib disabled. |
| Libtool convenience metadata (5723, 6396, 6398) | 3 | Static convenience archives; no shared ABI. |
| Libtool install paths (6585, 6782, 13648, 22735) | 4 | libdep static, `.la` removed; plugin directory, SONAME, libc-only dependency and relative RUNPATH agree (plugin code differs; notices only). |
| RV32 atomic declarations (15599+9k, 24851+9k, k=0..27) | 56 | Current object re-read: lane masks, LR.W.aqrl/SC.W.rl retry, narrow returns; aligned byte/halfword RAM, A-extension, non-LTO callers only. |
| Signal-unwind adaptation (25107) | 1 | 32 registers stride 4, mcontext 160/288, SP 2, return column 64, saved PC 288, rt_sigreturn 139. |
| musl getcwd (19299) | 1 | strdup path before return. |
| BusyBox ASH_SLEEP (27004) | 1 | Ignored; external sleep enabled. |
| BusyBox I2C truncation (29083, 29091, 29101, 29111) | 4 | Bounded; unused. |
| BusyBox modutils (29124) | 1 | xstrdup; modules disabled. |
| BusyBox DHCP temporary (29131) | 1 | Compiled-out log; INET disabled. |
| BusyBox syslog const (29134–29171) | 34 | Static literals, read only. |
| BusyBox hwclock timezone (29173) | 1 | Guarded; RTC_CLASS disabled. |
| kmod gtk-doc (29825) | 1 | `make dist` only. |
| Cleanup find ENOENT (31397) | 1 | `target/usr/libexec` absent (masked by xargs); no `.a`/`.la`/`.prl` residue. |
| Echoed ERROR guards (31411, 31413) | 2 | Printed recipes; both `ld.so.conf` paths absent. |

The Linux, VGA/PS2/host-window drivers, console, relay, hostd and relink stages
emit no compiler diagnostics (`WERROR=0`, `KCFLAGS=-Wno-attribute-alias` kept).
Of 79 reference-pin checks against the SDK and image003 records, 70 are
byte-identical; the nine differences got renewed premises (paths under
`buildroot-build/`; `G` = `build/host-gcc-final-13.4.0`, `T` =
`G/build/riscv32-buildroot-linux-musl`, `P` =
`host/libexec/gcc/riscv32-buildroot-linux-musl/13.4.0`):

| Changed subject | SHA-256 | Renewed premise |
|---|---|---|
| build/host-gmp-6.3.0/aclocal.m4 | `e47ce15e84669d059ab5aeae3c2a1b823daa6788149960ab3a828a3ba2580932` | Replacing two `2.71` strings with `2.72` reproduces the prior `375a835ff3669c36b41d22edbc71cd809424d7f2a6641f96f8062c74f05c84a9`. |
| G/build/gcc/configargs.h | `b9d915f668e7888a19dc29cd8c51e14d0169440d8d8ba4ce034fe4f8ef1d3853` | Stated ISA/ABI, C only, no multilib; LTO configured but unused. |
| build/host-binutils-2.43.1/ld/libdep.la | `5797438a1fa005dd651e8b9b05021253561be4fa5f7e24e233863a028d85e910` | Empty dlname/library_names; old_library=libdep.a. |
| P/liblto_plugin.la | `839e124b37f17a94eea1c850451f420095b9a26b5be74ab2ed5335516406bdf6` | Current plugin directory. |
| P/liblto_plugin.so | `a270ccbb15ad65ff4f9f34c93c52f07127b386a6de8804aef29b6ce6ea217ebd` | NEEDED libc.so.6, SONAME kept, RUNPATH `$ORIGIN/../../../../lib`; .text `d151e682da23c9ef2e009512455b42420208c44cfaff49f54c9e8c86b6c4e1c1` (differs from history). |
| build/host-fakeroot-1.36/config.h | `7bd15c9956d07a76c2aad9142021c273ef55cafb82176ae193173a8203c56341` | `TIME64_HACK` undefined (line 297). |
| T/libatomic/Makefile | `d14983d939aca4577b027fae64fc7ba2c73653a227c97c0291c175ee8bd9a996` | Identical all-multi recipes; MULTIDO/MULTICLEAN true, tmake_file empty. |
| T/libgcc/atomic.o | `8d2912d8b4a848e23a9da3979777ad891afd7f05b59c8462da35626c59267809` | .text 2,124 bytes `97fbe37468ce9516475722bd3c12ab073a508f8c6589e1102036d18344456373`: word-aligned address, shift 8 × low bits, byte/halfword masks, complement lane kept, conditional SC retry, one LR.W.aqrl/SC.W.rl pair in all 28 functions. |
| T/libgcc/unwind-dw2.o | `2f9a25e727c1318ccb61d13f28d1bc611b3d03ea7334f30b4418d0d7748dfdd2` | .text 17,192 bytes `e3da1c87fcd127c177ddcfa9ee034888ffa5aedc2b464777b83aeabd0d23e8ee`: 0x2e48–0x2e78 and 0x2f7c check `li a7,139; ecall` halfwords 0x0893/0x08b0/0x0073/0x0000; 0x2f8c–0x2f9c SP 2, offset 288; 0x2fb0–0x2fc4 32 offsets stride 4; 0x2fd4 saved PC at 288(cfa), return column 64; DWARF member offsets mcontext 160, rt_sigframe.uc 128 (unsupported readelf relocations not used). |

getcwd object `5bf0fec2ab85d4193708775e48a0a7f05ac14a7e10ded471e30510fdc67e0507`,
`.text.getcwd` `d81894b42ce50591a65b991a598f7c4db5671471325e85ddc309c90c6179d5b6`
(strdup at 0xec, saved at 0xf4, returned through 0x84). libc.a/libgcc.a have
1,350/146 members without `.gnu.lto`; no enabling `-flto`, `-fprofile`,
`-fcompare-debug`, `-fdump` or `-fmodules`.

| Additional source (G = host-gcc-final copy) | SHA-256 |
|---|---|
| build/host-binutils-2.43.1/libctf/ctf-hash.c | `acc4285d6d00e9507b698dafb2d7230c9e40e5503f9af1ffb23e300483fb28e7` |
| build/host-binutils-2.43.1/libctf/ctf-impl.h | `219bfb0c285be18e4c7207e72ad91bf209449677e023be5b058671d6cba11cf4` |
| G/gcc/gimple-fold.cc | `f3a35f182875f57bf008c24bbb2b48214bf9198b4dfcbcaff0c6ad6f93b4572d` |
| G/gcc/tree.cc | `0739ab560e71228920f4f5bc3d0ad4a7e931a1004928309fcf9240d5cbb19bce` |
| G/gcc/tree-core.h | `72c8a34ea0beb747d9b4ae82cc8c206dce09ed0de5b6a2e0e147df7c959274dc` |
| G/gcc/tree-ssanames.cc | `fd8e2a1ec827003e2087c5533a4a2bf8da081788efe381fb5dce39cdc2065b6d` |
| G/gcc/gimple-match.h | `22962af6a3de149826a8e197ae153d7fffdf50f79dbd0845a794545f25286520` |
| G/gcc/collect2.cc | `fba4b594cc57c301ca402fc04080167a6cf4b58884b5bfd05075821dc1f29cd4` |
| G/libgcc/libgcov-util.c | `c69d1cf7cdc7d56c360e793b58db019b80aa422a6c66333c214dce12612c261c` |
| G/libiberty/xmalloc.c | `d4d15f08e50ce9492d6e1533d07aa45506e26f664fad2282dda6ea582a1c6675` |
| G/include/libiberty.h | `30bb26b74878d324cd3a495ae6913f9dc682fb8519c2acd55520e31f8456a6c1` |
| Buildroot package/makedevs/makedevs.c | `8b65c5452392b611e919ecd9fd291d523e83f926cea05bf039f0c47d07665f4f` |
| build/host-cpio-2.15/src/main.c | `d5f18852c30da812a4af809d1d1382debe3b8a055a6d99de4063da24c012e652` |
| build/host-cpio-2.15/src/copyout.c | `457acb0c28d7c411f2e180d2c0b1bd0a3cce7d7e3d330b3d4f96e7aa02594ed1` |

Allocation evidence: ctf-hash.c:41–56, 156–186, 205–268; tree-core.h:1597,
2062–2100; tree.cc:1037; tree-ssanames.cc:336–344; libiberty xmalloc and the
three call sites. Binutils' four configure scripts share the failed-probe
branch clearing PKG_CONFIG; config.status and config.h give the optional
feature premise.

**Rootfs audit** (`d9182c394b2175056dddec0112ad3e87f5bce998c961b5b22d8a8f11e15163e6`):
**all 363 entries**, 29 regular files byte for byte, 298 symlinks, 35
directories, `/dev/console` 5:1 mode 0622, expectations from the installed
target tree, frozen overlay, pinned cpio init, the exact device table
(`e6efb8ec49ec7c948493bb8cbf179b4ecfd6222c990b10a83507ae57ae1a1e02`) and
fakeroot script (`e0c1775b8b522ae2d1283dc447184699fdd3f750ee681d3bdd724f5e30af6da7`),
never a previous image. The recipe rsyncs `-auH` (excluding the tree marker),
chowns 0:0, applies makedevs, installs init if absent, creates console, empties
run and tmp, touches all to SOURCE_DATE_EPOCH **1789067700** and runs
non-append newc. Owners 0:0 except var/www 33:33; directory nlink 2, others 1;
inodes 0–362; zero device/check fields; all timestamps 1789067700 (image003 had
0). `/etc/network` is 0777 because makedevs.c sets umask 0 (line 490), mkdir
uses 0777 (156) and chmod applies only to named entries (175–186, 565–575),
while its four children are 0755 (recipe fidelity, not a hardening claim). No
`ld.so.conf` path, `usr/libexec` or `.a`/`.la`/`.prl` residue. MODULES, INET and
RTC_CLASS are disabled; IPv6 is absent because `net/Kconfig:127–133` includes it
only under INET; boot, console and file scripts invoke no I2C listing or
hwclock.

Review receipts (not a retention exception; remove logs, snapshots and trees
under the [retained-evidence rule](../../bkm/bkm_devops.md#retained-evidence-budget)
once unfinished work ends): inventory.json
`a89ff084fee8c3ddfdc484828888fb0222dc9c61d645f0ad82ce9597275a9ac9`,
classified-inventory.json
`4eb3d6d228f104b0fc447781b810ef256b8272af86b38876039e6734c6e08b97`, groups.json
`935b5e58b2cbad1faa7e4d9f63a440e278c373945c55c27e396ddadc3ce1b633`,
group-dispositions.json
`878315677addb0956a75f4757544c4446c64c185c3d088c98910c094f8a31771`,
pin-comparison.json
`3f29ca78a445f7cbda248d514facca89a1fdf27f4cd3e39671e498327db8c435`,
elf-artifact-audit.json
`3cf96f1fe8f4e44d8d101e27124ebf75ea5c38a7e587c8c3092ef75714e711f9`,
rootfs-audit.json `d9182c39…63e6`.

**Simulator cost.** The first Long attempt used Verilator's default hot-C++
`OPT_FAST=-Os` and measured 0.981 million cycles/minute between snapshots at
9,580,777 and 12,580,800 cycles, too slow for its 7200 s envelope; it was
interrupted (exit 130) and its partial captures are not accepted. The
replacement uses `MAKEFLAGS='OPT_FAST=-O3'` in a fresh directory (host C++
only; guest software, RTL, assertions, traces off, schedule, workload, guards
and the 480,000,000-cycle Long cap unchanged) with a separately approved
32400 s envelope; both matched Fast builds must use the same optimization and
compiler; `-Os` wall costs are not comparable throughput.

**Recorded validation.**

| Gate | Result |
| --- | --- |
| Focused tests (`test_shell_image`, `test_shell_assemble`, `test_linux_shell`, `test_memset_probe`, `test_rom_handoff`, `test_n2l_perf`, `test_n2l_perf_history`) | 97 passed in 7.050 s, log `2a90f4043cf9fac8e9c39b24a7a07a161d91ddc4c4e8d769c0917c39fc69aca3` (no boot or performance execution). |
| Canonical preload (`build.py --workdir workdir/preload-shell test n2l_linux_shell --seed 85 --timeout-seconds 7200` with `N2L_SHELL_IMAGES`, `N2L_SHELL_VMLINUX`) | All 13 checkpoints and seven commands with assertions, seed 85, 25 MHz, 126,014,053 cycles, 68,609,257 retirements, 1466.172 s wall (1464.29 simulator); first prompt at 108,700,000; margin 173,985,947 cycles (58.0%) to the 300,000,000 cap. Result `dbb8123c46ce0539ce6808f6b28510302e32c94b7b66400a31529ad1635a628f`, UART `f307abc7132985c042ec2b84e584196ee0a571f2a88ac4dfc2bc0cab3d62e14e`, log `05e80c4038402581aa43b5212145e6c236fd61b943487195823651d5c5bdbe67`. ROM-disabled composition. |
| N2L1 ROM-to-shell (`MAKEFLAGS='OPT_FAST=-O3'`, plus `N2L_ROM_INPUTS`; `test n2l_linux_rom_shell --seed 85`) | All 13 checkpoints and seven commands with assertions, 125,699,065 cycles, 68,544,350 retirements, 1346.629 s wall (1295.38 simulator), margin 174,300,935 (58.1%). Raw UART kept the 19-byte ROM/B/G prefix; the Linux oracle consumed every later byte. ROM reset retired count 1 at cycle 13; after G at cycle 27,003 the six jump instructions retired as counts 28,326–28,331; first OpenSBI retirement count 28,332 at cycle 35,941, inside the 6M handoff cap; register-write witnesses, fences, entry/DTB binding, clock/divisor and input rechecks passed. The staged ROM hex kept `c471c69a…2a8c` and passed `checked_rom` before elaboration. All 11 hot compile commands exactly `-O3`. Build log `379b5897959f1c21db3358884572968c6515753f5fcdcf069ee935006731703a`, result `a3833ea7aa2e3b3ab06128a5c987e80bb691874ebe23416e85ac6bb71400ece9`, handoff witness `74f97baffbde2fa7841ed7e3031902211f0d366e54d911440e9673534e67dff1`, UART `91728678b2c95f4ef889a016e30e6a82d9c574315f35368881cbb1193ec32539`, log `2af286053d524b454191aaf050628a839a4c8736af23960c4f674a46068cd4ce`. Preloaded-SDRAM/byte-UART composition, not physical transport. |
| Long16k (`n2l_perf.py run --tier long --profile 16k --seed 221 --jobs 1 --images … --vmlinux … --out workdir/fresh-long-o3 --timeout 32400`, `-O3`, source `229bde2…`) | PASS: 114,360,405 cycles, 67,841,445 public retirements, 13 checkpoints, zero CPI-tracker mismatches, all 216 telemetry checks; 5416.3 s aggregate (5329.516 simulator); first prompt at 99,100,001; cap 480,000,000; about 1.33 M cycles/minute at the end. 43 snapshots, 1,044,631,318 bytes, every memory SHA and metadata copy checked; index `7b3965eaba9fa194e4c3b2f54d2b37bae8b75f9e9c7cb1125a21d77c9047faba` (both PLRU sides must use these exact files). run.json `96499dcc4e18bb93eb57b448a420bbe5c65f871a26d5d1dca30565363a972c89`, summary.json `a284f25b9e4aba597b4c0ddf21d8fb3773c66473053593918df01bd37ea6a286`, test.log `064be92d48c51b29ed1a24c31a988de6f0d6db0824198a4507d9a87d7f87f390`, perf_counters.txt `9f8f98bb7dc140ac291eef8a7207dca328cf3cadf139e8bd322f06e626037633`, UART `676c3ffafda436240cf00809c52ac0da21fdc060e245123906f8e190eca696b3`, source closure `15001bd3d4cf6c5e9da82a673d498d7d4e712a1c51b9fd6ab2afb9729bc28abe`, build log `b604d8b72045d4435d30e3202464b0a87ca86503f4f877046f297701dcc14d15`. Phase weights (retired instructions): linux_early 646261, mm_init 5376134, kernel_setup 833554, kernel_init 6550838, initramfs 26305057, user_init 14857780, shell 7829388. Snapshot `instret` is architectural (frozen by the saved mcountinhibit), not the public count. The first three captures matched the stopped `-Os` attempt byte for byte (bounded correspondence only). |
| Restore gates (`n2l_perf.py gate --snapshots … --index <20 or 30> --profile 16k --seed 221 --timeout 7200`, `-O3`, clean source `70d52e8ac4027da189a17e399b530ddf59b73a74`: only documentation added to the capture source) | Kernel: snapshot 20, cycle 66,580,825, phase 5 initramfs, PC `0xc02b46d0` supervisor (before `free_initmem` at 68,339,302); 47,533,873 cycles, 23,562,941 retirements, 2286.059 simulator s, 2378.318 s wall. User-init: snapshot 30, cycle 96,580,057, phase 6, PC `0xc02c0934` supervisor (before the prompt); 17,778,873 cycles, 9,105,741 retirements, 881.121 / 972.877 s. Latest natural periodic captures in their phases; next_command 0; full remaining workload, 13 checkpoints, unchanged restore comparator, no state mismatch; cap 320,000,000; exit 0; zero CPI mismatches; mcycle and four pmon deltas zero; approximate CLINT mtime delta 220 each (timer/LFSR and dead mepc categories visible, no new exclusion). |

| Restore receipt | Kernel | User-init |
| --- | --- | --- |
| gate.json | `61a86ea977f5b99989e6c92fdfc87d3612b9b6f89b0b9f8d7b687f5dc73cc97f` | `4785ac2fd13049a617ba442c24b03b8bc6bac28d5f84e6c6ee5c30bcfc258541` |
| test.log | `48a457a1d35af7680d8530e7190229784f97e3b0d6b524d7c6d9c383bee05c71` | `33e292536811adfe5229b423c04ce1b64149f1658898f01c0d023460e6041911` |
| restored.state | `ec47d352306866a04a7a215a23775e44c429a1e59d2034c3029896e8501cc528` | `ac998288c76ad09da84f953cc4b7ea413812712fc227c92fa9506c4749f4c7d9` |
| UART | `29a341b84f595689fa48441f4dff26e294ce3064d91b27b2f615565b6beea170` | `9eec4a44e1bcaa322359d1275f8afa06ae37bd73da9399d0212a33361d395d86` |
| build.log | `aa2b25ce212fa7f30aacecf7eca163f3390c3866954c4215b32975846e7bee0c` | `feef1b8490603cde4e666730672e8d984ded3bf7719f8a8ab422ea14d1e9e928` |

**Final record contract.** The prerequisite is based on main
`0826e9dfe4bd4f8aac0d35198c26618d21d9e1dd`, whose five intervening commits
change only Mario, two Mario regression entries and performance-history
presentation (nothing under `src/nand2linux`, `src/common` or `tools/build`);
its executed change is the three artifact-pin JSON files, so the compiled
closure equals the accepted one (a later main needs a fresh closure review).
The [performance-history rule](../../perf-history/README.md) owns the final
clean source Q, Fast result and record-only tail for
[PR 475](https://github.com/amichai-bd/nand2anything/pull/475) (closes
[issue 476](https://github.com/amichai-bd/nand2anything/issues/476)): record
`<UTC-date>-pr0475.json` in [n2l records](../../perf-history/n2l/records/),
naming the exact clean source in `commits.measured`, with the unfiltered
Fast16k at seed 221 on this index, passing the schema and measured-source
validator; only record changes may follow Q. The same Fast-Q may be the PLRU
base after proving the merged prerequisite keeps its closure; the PLRU author
then runs Fast at its clean head with the same image, snapshots, compiler and
`-O3`. No comparison with the unavailable historical image is implied.
