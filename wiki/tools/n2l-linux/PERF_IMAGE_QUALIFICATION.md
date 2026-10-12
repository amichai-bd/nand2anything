# Same-recipe shell/performance image qualification for issue 290

Status: the exact-artifact build/diagnostic assessment, both canonical boot
paths, continuous Long16k and both snapshot restore gates have passed. Final
measured-source performance and merge evidence are owned by the performance
record and exact-head review described below. No paired PLRU result is
asserted by this qualification page.

This record owns the exact fresh-build disposition behind the shell/performance
pin rebind for [issue 290](https://github.com/amichai-bd/nand2anything/issues/290).
It is a simulation prerequisite for the paired PLRU implementation measurement.
The [Linux tool specification](SPEC.md) owns production; the
[platform DV plan](../../src/nand2linux/platform/DV.md) owns boot acceptance and
[performance DV](../../src/nand2linux/perf/DV.md) owns snapshot correctness.
This record does not replace the separately pinned board payload or establish
physical board, UART bulk transport, keyboard/VGA, warm-reset or networking
acceptance. Diagnostic dispositions below apply only to these artifacts and
observed consumers. Changed sources, hosts, features or artifacts require a new
assessment.

## Subject, reproduction and immutable identities

Source base is `c9c2fa593c310314a87c3eb01f1d2aaf2f7a891f`. Preliminary boot
validation used exactly six changed lines across `shell_image.json`, `perf.json`
and `memset_probe.json`, patch SHA256
`a3935802d592934f8dd0f60efdf65cd8341747189f120a7a4825789baaf6fd92`.
The clean capture commit carrying precisely that change is
`229bde2be0690c02b287857c07399095991ae1af`, tree
`578d7add22c5970b56af26befc4a8c44918698e2`. The preliminary worktree HEAD and
index were kept unchanged during its running preload gate. Runtime source
identities are recorded below; the final measured-source SHA is owned by the
performance record.

Official pinned sources were fetched directly after the repository's LFS path
proved unavailable without Git credentials. No credentials were exported or
checksum checks bypassed. Buildroot came from
`https://gitlab.com/buildroot.org/buildroot.git`, tag `2025.02.18`, commit
`d030e36bbc9669230c015be971b14b6e062cfdde`; OpenSBI from
`https://github.com/riscv-software-src/opensbi.git`, tag `v1.3.1`, commit
`057eb10b6d523540012e6947d5c9f63e95244e94`. All 20 package archives from the
Buildroot-configured official `https://sources.buildroot.net/` mirror matched
the repository vendor manifest's size and SHA256 before use. `prepare-inputs`
validated the source commits and staged the unchanged local recipe. Builds
then ran offline with two compiler jobs.

Buildroot used its recipe-pinned internal GCC 13.4.0, binutils 2.43.1 and musl
1.2.6; host GCC was 14.2.0. OpenSBI used external RISC-V GCC 13.2.0/binutils
2.42. Host dependencies missing from the installed toolchain were the official
Ubuntu noble bc, gawk, rsync, libpopt0 and libsigsegv2 packages, verified against
the retained official Packages index before nonroot extraction. Simulation
used Verilator 5.052 and cocotb 2.1.0; launcher Python was 3.12.14, while the
recorded cocotb embedded interpreter was 3.12.12. Existing local jsonschema
4.26.0 was reused through a process-local search path; no dependency install
or mutation occurred during simulation.

Build, audit and boot output belongs to `290-qualify-fresh-linux/workdir/`;
Long and snapshot output belongs to `290-qualified-perf-base/workdir/`. Each
consumer writes only its own workdir and uses the same hash-verified image
read-only. These are generated evidence locations, not portable cache paths.
Generated debug information/build IDs can bind the absolute build directory,
so the whole-image hash is not a promise of path-independent reproduction.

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

Buildroot completed with status 0 in 1512.983 seconds and passed the canonical
artifact/configuration validator. OpenSBI completed with status 0 in 10.074
seconds. A discarded initial timing-wrapper invocation failed before execution
because `/usr/bin/time` was absent; shell `time` supplied these actual timings.
The successful firmware build record SHA256 is
`769ac20ca309014772a17c008ad645fe9a81d200e7f67c567081e7e9be218756`;
its log SHA256 is
`3a263acd835823a2a28682dd3b6464bbfb2cb05d72237eeea172738c7ec7e916`.
The Buildroot recipe/input SHA256 is
`206f9991d8bd7fc010b089d2d6659bfc1780c51b83a8b59ffe7c1f1a2b119706`.

| Simulation component | SHA256 |
| --- | --- |
| OpenSBI fw_jump.bin, 264680 bytes | `eac2c96b739e8d032789a759a316d3c3104359be5f50a8f23b1c825d944219d6` |
| OpenSBI fw_jump.elf, 1185200 bytes | `0ffd5b2fc4d8e103d478232f109762ea7f7b6a662ab31a2a93442277165696e2` |
| Assembled memory.hex | `d7feb1e8040f4a7ad4ad3e399a0c02d5b3b5a599e3c928df0d59ad1e820732d7` |
| Assembled manifest.json | `aa8ac56519a1a150a710ff42d30da5f3774ce1086edb051c8d25e8611346ca62` |
| Simulation DTB | `f712d56090a24a316831bccbe9b4b62ea0652a4c4e73cc1c90f0c301b1c4ffba` |
| ROM binary | `74124649b6e1a5cd5d02f98ff1adced960e0dd7a0a11b0698b7039acf4462c64` |
| ROM ELF | `4c0dedc80d1a491087a5b4684111b483070867b028c909d5d8fb0d9438b7459e` |
| ROM line-packed hex | `c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c` |

## Exact artifact availability and recovery

The owner/dot privately retains the exact candidate archive
`n2l-issue290-linux-candidate-ac59c5e9a004-20261010.tar.gz`: **36,021,817 bytes**,
SHA256 `78b3d2afc7635f3e97b78ab48b187013bfea93989c2f204f213635def2538b6d`.
Persistence was verified by downloading it back and checking its complete
SHA256. It contains the 14-file import-compatible Buildroot/OpenSBI caches,
the exact three-file shell image, and pinned-source/license/hash provenance.
The archive was saved while qualification was pending and retains its candidate
label; the final decision is this record, not a relabeled binary archive.

This is private owner/dot Library retrieval, **not** a public or repository-wide
download URL. A fresh checkout does not automatically possess these bytes.
Request this exact filename from the owner/dot; after retrieval, verify the
archive hash, extract below the consuming worktree's `workdir/`, and run
`sha256sum -c SHA256SUMS` from the bundle root (186 checks). Then, from the
matching repository source, import into fresh output directories:

```sh
python3 src/nand2linux/tools/linux_software.py import-cache --kind buildroot \
  --source <bundle>/buildroot --output "$PWD/workdir/recovered-buildroot"
python3 src/nand2linux/tools/linux_software.py import-cache --kind opensbi \
  --source <bundle>/opensbi --output "$PWD/workdir/recovered-opensbi"
```

Use `<bundle>/shell-images` as `--images` and `<bundle>/buildroot/vmlinux` as
`--vmlinux` for performance. The retained shell trio avoids requiring a new
DTB/assembly toolchain for exact reuse. The canonical validators still reject
wrong hashes, sources or configurations. A cold rebuild from the same source
and SOURCE_DATE_EPOCH is not asserted to reproduce the whole Image/ELF hash;
absolute debug/build-ID paths and host tool versions remain relevant.
The separate exact Long archive is
`n2l-issue290-long-snapshots-7b3965eaba9f-20261010.tar.gz`, **132,623,287 bytes**,
SHA256 `35ac7475ff6eb173447d562f47319fdf27a98e3be2fc6604a2aa20c5c0f97961`.
Private owner/dot persistence was verified by downloading it back, checking all
221 payload checksums, the original complete index and all 43 memory hashes.
It retains every snapshot state, memory, stub, metadata and console prefix,
plus Long run/summary/compiler evidence and provenance. Retrieve and verify it
as above, run `sha256sum -c SHA256SUMS` from its bundle root, and use its
`snapshots/` directory for `--snapshots`. It was archived after Long PASS while
restore/Fast remained pending; the archive preserves that historical status.
Subsequent reviewed qualification and performance results belong below and in
the performance record, rather than relabeling the archived evidence.

## Source-derived phase and oracle binding

Firmware, simulation DTB and all three ROM artifacts reproduce the previous
pins exactly. Although upstream tag metadata is retained for commit validation,
firmware staging excludes `.git`; the pinned source's fallback release string
is therefore `OpenSBI v1.3`. The existing source-derived 303-byte prefix,
including its reserved NUL at print-buffer position 255, remains unchanged:
SHA256 `1e1e91f7657738661484b3dc8b4592decb2c5aab9b9d153ac6c0a8d3d0c4aebd`.
No expected banner was learned from the RTL transcript. Ordered boot, console
handover and seven command oracles were retained without filtering.

The new ELF independently resolves every existing performance entry address:

| Symbol | ELF value / qualified trigger |
| --- | --- |
| `_start` | `0xc0000000` / physical `0x80400000` before MMU enable |
| `paging_init` | `0xc0405e74` |
| `sched_init` | `0xc0408d68` |
| `rest_init` | `0xc02c3b3c` |
| `do_populate_rootfs` | `0xc04038c4` |
| `free_initmem` | `0xc0002994` |

`__memset`/`__pi___memset` remain at `0xc02be020`, ELF file offset `0x2bf020`,
272 bytes with SHA256
`9a55abe57313bab91928b49c7867844af247d9da193e910a556705a8c48107dd` and first
instruction `0x00050293`. Thus no phase PC, source-derived oracle, shadow range
or RTL change accompanies the new whole-ELF/Image hashes. Actual `checked_image`,
`checked_code` and `checked_rom` checks passed on these bytes.

## Release-tag and banner disposition

For [issue 209](https://github.com/amichai-bd/nand2anything/issues/209), retain
this qualified image and its `OpenSBI v1.3` runtime banner. The source release
is still v1.3.1 at the exact pinned commit. This decision changes neither a
firmware byte nor a hash/oracle, and does not claim a new simulation result.
The rationale is source-derived: the pinned
[OpenSBI Makefile](https://github.com/riscv-software-src/opensbi/blob/057eb10b6d523540012e6947d5c9f63e95244e94/Makefile#L93)
only computes `OPENSBI_VERSION_GIT` when its own source directory contains
`.git`. `stage_firmware` deliberately omits that directory from the patched
copy. The pinned
[version header](https://github.com/riscv-software-src/opensbi/blob/057eb10b6d523540012e6947d5c9f63e95244e94/include/sbi/sbi_version.h)
defines the fallback major/minor as 1 and 3. Source-tag restoration therefore
cannot make the current firmware print v1.3.1. Supplying that string or carrying
Git metadata into the patched tree would be a separate firmware recipe change
requiring image and performance qualification. The qualified binary and
source-derived prefix above already agree; changing them solely to display the
patch release has no functional benefit for this tag-preservation fix.

The issue's [earlier deferral](https://github.com/amichai-bd/nand2anything/issues/209#issuecomment-6022885004)
requested a full vendor-stage rebuild at the original path and a v1.3.1 banner
requalification. For kernel evidence, this disposition uses the issue's allowed
**documented, reviewed requalification** alternative:
[PR 248](https://github.com/amichai-bd/nand2anything/pull/248) preserves tags;
[PR 475](https://github.com/amichai-bd/nand2anything/pull/475) independently
qualifies the actual rebuilt artifacts. Separately, retaining v1.3 answers the
original body's explicit request to decide whether to restore the banner and
supersedes the later comment's assumption that it must return to v1.3.1, for
the source-derived reason above. In particular,
the 21,501,772-byte `Image` in the diagnostic table matches the issue's exact
console pin `ac59c5e9a004248f22ab95a0906c19c8c2459107f5c8c69411dea92bc697ccba`.
That is exact kernel hash evidence, not equality to the unavailable historical
whole shell/performance image discussed below.

The preparation-route bridge has these independently checkable boundaries:

- Both routes select the same Buildroot and OpenSBI commit objects named above.
  `check_pinned_source` checks every tracked mode and Git blob and rejects
  untracked content; bundle history and transport cannot change those trees.
- The vendor manifest and PR 475 input manifest bind the same complete set of
  20 archives by path, byte count and SHA256. The external recipe digest,
  firmware patches, staged relay/daemon sources and generated headers are
  unchanged. These identities are prerequisites, not inferred from a boot PASS.
- Buildroot's pinned
  [setlocalversion](https://github.com/buildroot/buildroot/blob/d030e36bbc9669230c015be971b14b6e062cfdde/support/scripts/setlocalversion)
  uses `git describe` and a clean-tree check. The restored annotated tag and
  the official tag both return `2025.02.18` at the pinned commit. Their tagger
  identity/signature is not a compiler-version input. The private clone keeps
  that tag. The pinned Makefile's reproducibility epoch is `1789067700`, also
  the pinned commit's author timestamp, so history availability does not
  change that epoch fallback.
- The expanded [vendor unit test](../../../src/nand2linux/tools/tests/test_vendor_inputs.py)
  executes staging for both tag names, checks commit/tree/clean status without
  mocking source validation, and exercises the private Buildroot clone and
  download copies. The [firmware staging test](../../../src/nand2linux/tools/tests/test_linux_software.py)
  proves `.git` exclusion, real patch application and preservation of the
  pristine input. These are synthetic mechanism tests, not a full build of
  the production bundles.

PR 475 used official tagged clones because its LFS acquisition was unavailable;
it did **not** run `vendor_inputs.py stage`. No later vendor-bundle full build
or original-path reproduction is asserted here. Repeating compilation would
add an end-to-end run of that acquisition route, but is not needed for this
reviewed requalification: source, version-producing metadata, package bytes
and recipe inputs are bound above, while the exact resulting artifacts have
already passed the full qualification on this page. Absolute paths, host tools
and whole-image determinism retain the stated limits. Future input or recipe
changes cannot inherit this disposition without reassessment.

## Materiality and matched measurement

The old shell pin's introducing qualification commit is
`fdb0e3a2ae31ce7a541f47ca07fcb01e5a084655`. Comparison against its authenticated
Git tree found all 77 files in the actual recipe/firmware-patch/staged guest
source+header/configuration/build-helper closure identical to this base; the
three generated-header producer modules also have identical Git blobs. Broader
software changes were an unrelated monitor and VGA README, neither staged
into this recipe. Resolved current configurations pass the unchanged recipe,
all phase addresses and the critical memset code are unchanged, and complete
current rootfs verification is documented below.

These are same-recipe/source evidence, not historical whole-image equality:
old Image/vmlinux bytes were unavailable. It is not established that only GNU
build IDs differ, nor that every instruction or rootfs byte equals the old
build. The new artifacts have their actual new hashes. No old measurement is
relabeled and no historical snapshot is reused. The bounded purpose is a
fresh clean-base versus same-base-plus-PLRU comparison, using identical new
image, snapshot index, profile, seed, toolchain and workload on both sides.

The [performance contract](../../src/nand2linux/perf/HAS.md) calls for Long once
per image and full calibration on material input/decision changes;
[performance history](../../perf-history/README.md) requires final Fast,
with Standard optional. The source/configuration closure and exact unchanged
bindings support the nonmaterial same-recipe rebind for the logic-equivalent
PLRU implementation study. The scoped evidence is a new Long16k, kernel and
user-init restore-to-shell gates, then unfiltered paired Fast16k. This does not
claim fresh 4k/16k tier convergence or remove existing Fast representativeness
limitations. Unexpected behavioral or phase drift requires reassessment.

## Fresh Linux image diagnostic qualification

This decision applies only to the completed artifact below. It is the new-build
warning/rootfs assessment required by [the Linux tool contract](SPEC.md), not an
extension of [image003](IMAGE003_QUALIFICATION.md) or the
[SDK exception record](../n2l-console/SPEC.md#sdk-qualification) to arbitrary builds.
Changed sources, host tools, configuration, diagnostic subjects, artifacts or
consumers require reassessment. No FPGA programming, physical acceptance,
general SDK/compiler correctness or additional feature support is authorized.

### Immutable subject and raw result

The offline builder completed with status 0 in 1,512.983 seconds. Its log still
contains **332 warnings**, **two echoed ERROR guards**, and **five genuine
missing-path/program diagnostics**. Thus the conventional warning:/error:
inventory has **334 records**; the comprehensive inventory has **339 records**.
The five additional messages are not hidden by the successful make result.
All 339 records have the narrow dispositions below; the build is not described
as warning-clean. No diagnostics, warning flags or raw results were rewritten.

The build used repository `c9c2fa593c310314a87c3eb01f1d2aaf2f7a891f`, Buildroot
`d030e36bbc9669230c015be971b14b6e062cfdde` (2025.02.18), Linux 6.12.109,
BusyBox 1.37.0, musl 1.2.6 and an internally rebuilt GCC 13.4.0/binutils 2.43.1
on Debian 13 with host GCC/G++ 14.2.0. The profile is static, C-only,
little-endian RV32IMA_Zicsr_Zifencei/ILP32, without multilib, F/D or Zfinx.
Verified official source inputs were reused; compiled output was not imported.
The canonical recipe and command remain owned by [SPEC](SPEC.md).

| Subject | Bytes, where applicable | SHA256 |
|---|---:|---|
| Recipe/input tree | — | `206f9991d8bd7fc010b089d2d6659bfc1780c51b83a8b59ffe7c1f1a2b119706` |
| Complete build log, 31,491 lines | 7,845,940 | `3814cdbd08308e4857401df79279c40c4a836aebc95584b41097a9db0591c4a0` |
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

### Complete diagnostic partition

Counts are emissions, including repeated initial/final builds. Line numbers
refer to the immutable log above. Large spans identify only the named warning
subject, not every log line in the span. These 32 disjoint groups total 339.

| Exact subject / current log location | Count | Disposition and limit |
|---|---:|---|
| **New:** libctf `ctf-hash.c:167/228`; 6312,6316,6354,6358 | 4 | Private structures intentionally omit inactive trailing destructor/owner fields. Full allocation and all trailing-field accesses are guarded by non-null destructor callbacks; plain-prefix instances use plain free. No general CTF parser or arbitrary callback qualification. |
| **New:** GCC `gimple-fold.cc:7040/7047`; 14804,14806,24001,24003 | 4 | Both allocations use the exact SSA_NAME variant size of GCC's variable-sized tree union, initialize that discriminator and only its typed/SSA fields. `tree.cc:1037` independently specifies this size. This is an active optimizer path, not an unused-feature exception. |
| **New:** gcov utility `libgcov-util.c:214/529`; 15291,15296,24488,24493 | 4 | Reversed conventional calloc count/sizeof arguments retain the correct product and zeroing. The file is the host offline gcov utility; this build selects no profile workflow. No profile parser or arbitrary count validation follows. |
| **New:** GCC `collect2.cc:625`; 15307,24503 | 2 | sizeof(char *) and count retain the allocation product. The pinned xcalloc forwards to calloc, handles either zero symmetrically and exits on allocation failure. The path also requires actual LTO objects, absent here. No LTO functionality is qualified. |
| Actual missing pkg-config probes; 4541,4832,4983,5260 | 4 | Binutils/gas/ld/bfd version probes genuinely fail with ENOENT and reset PKG_CONFIG to empty. Actual configure flags are `--without-debuginfod --without-zstd`; generated headers exclude both optional capabilities. Core tools do not require them. This does not claim the probe succeeded or excuse required missing tools. |
| Generic host configure options; 34–30060, exact unrecognized-option notices | 28 | Current Buildroot's common documentation/debug/NLS/shared switches are unsupported by the named host packages. Those packages completed their required host roles. An ignored disable switch is not evidence that its feature is disabled; no arbitrary configure failure is waived. |
| Optional Fortran, debuginfod, fixed-point; 2809,2824,4544,13816,22888 | 5 | These are optional Automake Fortran-dependent self-tests, host debuginfod lookup and target fixed-point extensions outside this actual C image profile. Required RISC-V C features are not excluded. |
| Missing/old Makeinfo; 6274,11242,11305,13827,20049,20562,22899 | 7 | Expanded bodies disable Info manuals. Those documents are outside the current image/compiler-build consumer. Required compiler-generation work remains required. |
| Reproducible date; 987,1596,2049,2387 | 4 | Source and installed wrappers both match the pinned fakedate bytes and BR2_REPRODUCIBLE=y. The notices report intentional SOURCE_DATE_EPOCH substitution, not real-time or whole-build determinism. |
| Fakeroot literal-macro arguments; 3476,3479 | 2 | Exact source loops intentionally enumerate wrapped stat/mknod functions. Current generated config and the complete output metadata audit establish the actual result; no additional wrapper support is inferred. |
| Fakeroot `wrapped.h:227` statx tag; 3768 | 1 | TIME64_HACK is undefined in the current host config; `libfakeroot_time64.c:30–255` excludes wrapper bodies. Prototype-local type visibility does not qualify statx/time64 runtime semantics. |
| GMP Autoconf obsolete aliases/quoting; 6901–7611 | 101 | Current configure.ac and pinned macro bodies retain checks, arguments and settings. Generated aclocal differs only in two version-guard/message strings. Two quoting warnings concern unused none-host diagnostic text. GMP arithmetic and changed generators remain outside this exception. |
| GCC analyzer custom tree formats; 15148–15218,24345–24415 | 30 | Current pinned call-summary/sm-malloc/diagnostic-manager/engine and digraph/graphviz chains install the tree decoder which consumes `%qE` tree arguments. This is not libc printf and does not qualify other decoder/caller chains. |
| GCC call-address mode heuristic; 14618–14621,23815–23818 | 8 | Four pinned call/sibling patterns intentionally admit symbolic/register addresses through mode-independent predicates. Expanders preserve the VOIDmode/Pmode call-address invariant and final constraints select forms. No arbitrary transformation/width guarantee follows. |
| GCC frflags mode heuristic; 14622,23819 | 2 | Source and generated recognizer guard the pattern by hard-float or Zfinx, neither selected in this resolved profile. No F/D/Zfinx qualification. |
| GCC expmed guarded mode; 14771,23968 | 2 | The exact source uses imode within the `op0_mode.exists(&imode)` guarded branch. This specific maybe-uninitialized false positive is accepted, not general initialization warnings. |
| GCC generated lexer shared actions; 14321,14324,15319,15322,23524,23527,24516,24519 | 8 | Pinned CXX-keyword/operator and IWORD/ENUM_BITFIELD cases intentionally share actions; YY_DO_BEFORE_ACTION restores token boundaries. These two repeated sites only. |
| Duplicate libatomic all-multi rules; 25525/26,25529/30,25536/37,25928/29,25938/39,25942/43 | 12 | Actual recipe bytes agree; repeated prerequisites combine and retain LIBADD ordering. MULTIDO/MULTICLEAN=true, tmake_file empty, multilib disabled; actual log records true invocations. No multilib or libatomic runtime guarantee. |
| Libtool convenience version metadata; 5723,6396,6398 | 3 | Current libsframe/libctf/libctf-nobfd metadata has empty dlname/library_names/libdir and names static convenience archives. Ignored version metadata changes no installed shared-library ABI. |
| Libtool install paths; 6585,6782,13648,22735 | 4 | libdep remains a static archive and installed .la metadata is removed. Current plugin directory/SONAME/libc-only dependency and final relative RUNPATH agree. Plugin code differs from the old artifact; only these install/path notices are accepted, not LTO behavior or arbitrary SDK relocation. |
| RV32 atomic helper declarations; 15599+9k and 24851+9k, k=0..27 | 56 | Current distinct object was re-read: all 28 helpers preserve lane masks/neighbors, LR.W.aqrl/SC.W.rl retry and narrow returns. ILP32 pointer representations and explicit volatile asm accesses agree. Only aligned byte/halfword ordinary RAM, existing A-extension and non-LTO __sync callers; no MMIO or hardware-ordering qualification. |
| Signal-unwind type adaptation; 25107 | 1 | Current distinct object and exact musl/Linux headers establish 32 GP registers at stride 4, mcontext offset 160 in ucontext/288 in rt_sigframe, SP 2, return column 64, saved PC 288 and rt_sigreturn 139. Exact ABI adaptation, not general type equivalence, aliasing safety or real signal unwind. |
| musl getcwd local-storage return; 19299 | 1 | Source and current object route temporary storage through strdup before returning its replacement; caller storage returns directly. Syscalls and allocation-failure runtime behavior remain separate. |
| BusyBox nonexistent ASH_SLEEP; 27004 | 1 | Assignment is ignored; actual config enables SLEEP/FEATURE_FANCY_SLEEP/USLEEP. No nonexistent ash sleep builtin is claimed. |
| BusyBox I2C path truncation; 29083,29091,29101,29111 | 4 | Bounded snprintf can truncate long sysfs names without overflow. Current boot/console/file workflow does not use I2C listing; long-name I2C functionality is unqualified. |
| BusyBox modutils local storage; 29124 | 1 | Exact source returns xstrdup for its temporary buffer, otherwise caller storage. Current kernel MODULES is disabled. No module-loading support follows. |
| BusyBox DHCP temporary address; 29131 | 1 | Temporary address serves compiled-out verbose log1; requested_ip assignment remains. Exact BusyBox config and disabled kernel INET bound the consumer; no network acceptance. |
| BusyBox syslog discarded const; 29134–29171 | 34 | Exact musl literal name arrays have static lifetime. Current logger/syslogd bind const pointers and only read/compare names; no write through the discarded qualifier occurs in these consumers. |
| BusyBox hwclock unused timezone; 29173 | 1 | Current RV32 musl syscall guards exclude the timezone operation, which retains failure status and exits. RTC_CLASS is disabled and boot/console do not invoke hwclock. Unsupported clock behavior is not declared functional. |
| kmod source-distribution documentation; 29825 | 1 | Expanded body says make dist needs gtk-doc >=1.14. Current host depmod is built; make dist is not requested. Only source-distribution documentation is excluded. |
| Actual cleanup find ENOENT; 31397 | 1 | Optional target/usr/libexec is absent. The xargs pipeline masks find's failure; final archive inspection proves the directory absent and no .a/.la/.prl residue anywhere. Only this exact missing-directory cleanup is accepted. |
| Echoed finalization ERROR guards; 31411,31413 | 2 | These are printed shell recipes, not executed error output. Complete final rootfs inspection verifies absence of both forbidden ld.so.conf paths. |

The Linux, project VGA/PS2/host-window drivers, console, relay, hostd and final
initramfs relink stages emitted no compiler warning:/error: diagnostics.
Existing `WERROR=0` and `KCFLAGS=-Wno-attribute-alias` remain; no stricter rebuild
or removal of upstream defects is implied by absent diagnostics.

### Current-source and generated-artifact premises

Of 79 explicit reference-pin checks against the SDK/image003 records as present
at the repository commit above, 70 are byte-identical; the nine differences are
listed below. Their current premises were reviewed, rather than inheriting old
exceptions by warning text. In particular, the old target objects and old
plugin `.text` are not reproduced. Original old bytes were unavailable; no
historical object/code comparison beyond recorded hashes is claimed.

Paths in the following tables are relative to `buildroot-build/` unless a
source tree is explicitly identified. `G` means
`build/host-gcc-final-13.4.0`; `T` means
`G/build/riscv32-buildroot-linux-musl`; `P` means
`host/libexec/gcc/riscv32-buildroot-linux-musl/13.4.0`.

| Changed subject | Current SHA256 | Renewed premise |
|---|---|---|
| build/host-gmp-6.3.0/aclocal.m4 | `e47ce15e84669d059ab5aeae3c2a1b823daa6788149960ab3a828a3ba2580932` | Replacing exactly two `2.71` guard/message strings with `2.72` reproduces prior SHA `375a835ff3669c36b41d22edbc71cd809424d7f2a6641f96f8062c74f05c84a9`; all macro bodies agree. |
| G/build/gcc/configargs.h | `b9d915f668e7888a19dc29cd8c51e14d0169440d8d8ba4ce034fe4f8ef1d3853` | Actual arguments select the stated ISA/ABI, C only and no multilib. LTO is available in GCC's configuration, but not enabled by current image compile flags. |
| build/host-binutils-2.43.1/ld/libdep.la | `5797438a1fa005dd651e8b9b05021253561be4fa5f7e24e233863a028d85e910` | Empty dlname/library_names; old_library=libdep.a. |
| P/liblto_plugin.la | `839e124b37f17a94eea1c850451f420095b9a26b5be74ab2ed5335516406bdf6` | Installed metadata names the current plugin directory. |
| P/liblto_plugin.so | `a270ccbb15ad65ff4f9f34c93c52f07127b386a6de8804aef29b6ce6ea217ebd` | NEEDED libc.so.6, SONAME liblto_plugin.so, final RUNPATH `$ORIGIN/../../../../lib`; current .text SHA d151e682da23c9ef2e009512455b42420208c44cfaff49f54c9e8c86b6c4e1c1 differs from historical code. |
| build/host-fakeroot-1.36/config.h | `7bd15c9956d07a76c2aad9142021c273ef55cafb82176ae193173a8203c56341` | TIME64_HACK explicitly undefined at line 297. |
| T/libatomic/Makefile | `d14983d939aca4577b027fae64fc7ba2c73653a227c97c0291c175ee8bd9a996` | Both all-multi recipes agree; prerequisites combine; MULTIDO/MULTICLEAN=true and tmake_file empty. |
| T/libgcc/atomic.o | `8d2912d8b4a848e23a9da3979777ad891afd7f05b59c8462da35626c59267809` | Current .text, 2,124 bytes: SHA `97fbe37468ce9516475722bd3c12ab073a508f8c6589e1102036d18344456373`; renewed instruction-level assessment below. |
| T/libgcc/unwind-dw2.o | `2f9a25e727c1318ccb61d13f28d1bc611b3d03ea7334f30b4418d0d7748dfdd2` | Current .text, 17,192 bytes: SHA `e3da1c87fcd127c177ddcfa9ee034888ffa5aedc2b464777b83aeabd0d23e8ee`; renewed header/object ABI assessment below. |

Current atomic code aligns each word address down to four, shifts by eight
times the original low address bits, uses byte/halfword masks, preserves the
complement lane, and conditionally retries failed SC. All 28 functions contain
one LR.W.aqrl/SC.W.rl pair; return values are narrow or boolean as specified.
Source and these instructions support the bounded declaration exception, not
physical reservation/ordering behavior or portability of the C declarations.

Current unwind `.text` 0x2e48–0x2e78 and 0x2f7c checks halfwords
0x0893/0x08b0/0x0073/0x0000 (`li a7,139; ecall`). At 0x2f8c–0x2f9c it selects SP 2
and frame offset 288. The 0x2fb0–0x2fc4 loop emits 32 register offsets at stride 4;
0x2fd4 loads saved PC at 288(cfa) and sets return column 64. Exact current
musl/Linux header pins agree with the referenced SDK table. Ordinary current
DWARF member offsets confirm mcontext 160 and rt_sigframe.uc 128. Readelf's
unsupported SET/SUB_ULEB128 relocations in location/range lists were not used as
proof; this decision relies on source layouts, member-offset constants and
actual instruction readback.

The current getcwd object SHA is
`5bf0fec2ab85d4193708775e48a0a7f05ac14a7e10ded471e30510fdc67e0507`;
its .text.getcwd SHA is
`d81894b42ce50591a65b991a598f7c4db5671471325e85ddc309c90c6179d5b6`.
At 0xec it calls strdup on the temporary-buffer path, saves the returned pointer
at 0xf4 and returns it through 0x84. Current libc.a/libgcc.a contain 1,350/146 ELF
members, with no .gnu.lto sections. The actual build log contains no enabling
-flto, -fprofile, -fcompare-debug, -fdump or -fmodules argument.

#### Additional source pins for the new subjects

Initial and final GCC copies of these reviewed sources agree. The referenced
SDK and image003 records own unchanged source hashes for their old subjects;
the following pins preserve the additional reasoning independently of temporary
audit files.

| Source | SHA256 |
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
| Buildroot source package/makedevs/makedevs.c | `8b65c5452392b611e919ecd9fd291d523e83f926cea05bf039f0c47d07665f4f` |
| build/host-cpio-2.15/src/main.c | `d5f18852c30da812a4af809d1d1382debe3b8a055a6d99de4063da24c012e652` |
| build/host-cpio-2.15/src/copyout.c | `457acb0c28d7c411f2e180d2c0b1bd0a3cce7d7e3d330b3d4f96e7aa02594ed1` |

The new allocation source arguments are specifically: libctf's guarded prefix
layout at ctf-hash.c:41–56,156–186,205–268; GCC's SSA variant declaration at
tree-core.h:1597/2062–2100 and size at tree.cc:1037; initializer
at tree-ssanames.cc:336–344; calloc wrappers in libiberty/xmalloc.c and the
three exact call sites named in the partition. Binutils' four generated
configure scripts share the explicit failed-version-probe branch which clears
PKG_CONFIG; the actual config.status arguments and config.h exclusions provide
the current optional-feature premise, rather than assuming an ignored option.

### Complete rootfs content and metadata disposition

The complete newc audit checks **all 363 entries**: **29 regular files byte for
byte**, **298 symlink targets**, **35 directories**, and character
`/dev/console` **5:1**, mode **0622**. Expected contents came from the actual
installed target tree plus the frozen overlay and pinned Buildroot cpio init;
expected changes came from the exact device table and fakeroot script, not a
previous image's metadata. All frozen overlay regular files also match their
source directly. No missing or extra entry remains.

The actual recipe copies target with rsync -auH, excludes only the target-tree
marker, chowns all entries 0:0, applies makedevs, installs init if absent,
creates console, empties run/tmp and touches all entries to the recorded
SOURCE_DATE_EPOCH **1789067700**. It runs non-append
`cpio --reproducible --quiet -o -H newc`. The audit verifies every type, mode,
UID/GID, device number, link count, inode and timestamp: owners 0:0 except
var/www 33:33; directory nlink 2 and other nlink 1; reproducible inodes 0–362;
zero archive device/check fields; all timestamps 1789067700. This differs from
image003's timestamp 0 and is not hidden as historical byte reproduction.

`/etc/network` is a real directory with mode 0777. Buildroot makedevs.c:490 sets
umask 0; recursive mkdir at 156 uses 0777; leaf chmod at 175–186 and 565–575 applies
only to named table entries. The missing parent therefore receives 0777 while
its four named child directories receive 0755. The initial audit's assumed 0755
parent mode was corrected from this source, with no artifact mutation. This is
recipe fidelity, not a filesystem-hardening or multi-user-security claim.

The device-table SHA is
`e6efb8ec49ec7c948493bb8cbf179b4ecfd6222c990b10a83507ae57ae1a1e02`;
the generated fakeroot script SHA is
`e0c1775b8b522ae2d1283dc447184699fdd3f750ee681d3bdd724f5e30af6da7`.
The complete audit receipt SHA is
`d9182c394b2175056dddec0112ad3e87f5bce998c961b5b22d8a8f11e15163e6`.
Neither ld.so.conf path, optional usr/libexec, nor any .a/.la/.prl residue exists
in the archive. Guest ATTR/ACL and device-table xattrs are disabled; newc carries
no xattrs. This establishes the completed output only, not general host-attr
OOM safety, xattr fidelity or arbitrary future archives.

Current kernel MODULES, INET and RTC_CLASS are disabled. IPV6 is absent because
net/Kconfig:127–133 includes its Kconfig only under INET, not because an absent
key means enabled. Current boot/console/file scripts invoke neither I2C listing
nor hwclock. Unsupported applet modes remain unsupported even when installed.

### Evidence retention and remaining boundaries

The immutable raw log and complete 339-record correspondence remain available
through review and the unfinished paired measurement. After their unfinished-work
need ends, remove logs, snapshots and generated trees under the
[DevOps cleanup and 50 KiB retained-evidence rule](../../bkm/bkm_devops.md#retained-evidence-budget).
Only the bounded evidence index and at most one small summary may remain;
substantive decisions and measurements belong in this wiki/PR and the performance
history. The following hashes identify review-time receipts and do not create
an exception to that cleanup rule or replace the source/consumer reasoning.
- inventory.json: `a89ff084fee8c3ddfdc484828888fb0222dc9c61d645f0ad82ce9597275a9ac9`
- classified-inventory.json: `4eb3d6d228f104b0fc447781b810ef256b8272af86b38876039e6734c6e08b97`
- groups.json: `935b5e58b2cbad1faa7e4d9f63a440e278c373945c55c27e396ddadc3ce1b633`
- group-dispositions.json: `878315677addb0956a75f4757544c4446c64c185c3d088c98910c094f8a31771`
- pin-comparison.json: `3f29ca78a445f7cbda248d514facca89a1fdf27f4cd3e39671e498327db8c435`
- elf-artifact-audit.json: `3cf96f1fe8f4e44d8d101e27124ebf75ea5c38a7e587c8c3092ef75714e711f9`
- rootfs-audit.json: `d9182c394b2175056dddec0112ad3e87f5bce998c961b5b22d8a8f11e15163e6`


No physical result is needed solely for these exact host-generator/configuration
or source/object warning dispositions. Conversely they establish no Linux boot,
RTL timing/performance, loader fit, physical input/VGA, warm-reset, Files or
host-console acceptance. Those gates retain their own artifact-bound evidence.
Future changes require renewed disposition; neither prior image003 nor this
record is a blanket exemption.

## Simulator host-cost control

The first Long attempt used Verilator's default hot-C++ `OPT_FAST=-Os`. It
progressed normally but measured only 0.981 million cycles/minute between
snapshots at 9,580,777 and 12,580,800 cycles. Its original 7200-second wall
envelope was therefore inadequate for the expected workload. It was explicitly
interrupted with exit 130; its partial captures are incomplete evidence and are
not a completed Long or an accepted snapshot set.

The replacement uses the upstream Verilator makefile's supported
`MAKEFLAGS='OPT_FAST=-O3'` override in a fresh build/output directory. This
changes only host C++ optimization, preserving guest software, RTL, assertions,
traces-disabled setting, snapshot schedule, workload, image guards and the
480,000,000-cycle Long functional cap. The separately approved wall envelope
is 32400 seconds. Both matched Fast builds must use the same effective hot-C++
optimization and compiler; prior `-Os` host wall costs are not presented as
comparable throughput. The effective compiler command and measured replacement
throughput are recorded with the actual result, not inferred from the flag.

## Recorded validation

The preliminary exact patch passed 97 focused tests in 7.050 seconds, status 0:

```sh
python3 -m unittest \
  src.nand2linux.tools.tests.test_shell_image \
  src.nand2linux.dv.platform.test_shell_assemble \
  src.nand2linux.tools.tests.test_linux_shell \
  src.nand2linux.tools.tests.test_memset_probe \
  src.nand2linux.tools.tests.test_rom_handoff \
  src.nand2linux.tools.tests.test_n2l_perf \
  src.nand2linux.tools.tests.test_n2l_perf_history
```

The result log SHA256 is
`2a90f4043cf9fac8e9c39b24a7a07a161d91ddc4c4e8d769c0917c39fc69aca3`.
These Python checks establish no boot or performance execution by themselves.

### Canonical preload

On the preliminary exact patch above, the unchanged canonical preload gate
passed all 13 checkpoints and seven commands with assertions enabled: seed 85,
25 MHz, 126,014,053 cycles, 68,609,257 retired instructions, and 1466.172 seconds
wall time (1464.29 simulator seconds). The first prompt arrived at 108,700,000
cycles. The margin to the unchanged 300,000,000-cycle functional cap was
173,985,947 cycles (58.0%). No image, instruction, checkpoint or cap changed.

```sh
export N2L_SHELL_IMAGES="$PWD/workdir/fresh-shell-images"
export N2L_SHELL_VMLINUX="$PWD/workdir/fresh-linux/buildroot/vmlinux"
python3 tools/build/build.py --workdir workdir/preload-shell \
  test n2l_linux_shell --seed 85 --timeout-seconds 7200
```

The shell result JSON SHA256 is
`dbb8123c46ce0539ce6808f6b28510302e32c94b7b66400a31529ad1635a628f`;
raw UART SHA256 is
`f307abc7132985c042ec2b84e584196ee0a571f2a88ac4dfc2bc0cab3d62e14e`;
test log SHA256 is
`05e80c4038402581aa43b5212145e6c236fd61b943487195823651d5c5bdbe67`.
This is explicitly ROM-disabled composition. The independent reviewer read
back the PASS, exact image and cycle margin before the separate ROM grant.

### Actual N2L1 ROM-to-shell

After independent preload readback and a separate resource grant, the real
ROM-enabled composition passed all 13 checkpoints and seven commands, with
assertions enabled: seed 85, 25 MHz, 125,699,065 cycles, 68,544,350 retired
instructions, 1346.629 seconds aggregate wall time (1295.38 simulator seconds).
The margin to the unchanged 300M cap is 174,300,935 cycles (58.1%). The real ROM
overlay remained enabled. Raw UART retained the 19-byte ROM/B/G protocol
prefix; the unchanged Linux oracle consumed every byte after that prefix.

The first committed ROM reset instruction was count 1 at cycle 13. After the
G command at cycle 27,003, all six exact jump instructions had consecutive
retirement counts 28,326–28,331; first OpenSBI retirement was count 28,332 at
cycle 35,941, inside the unchanged 6M handoff cap. Register-write witnesses,
fence/fence.i, entry and DTB binding, clock/divisor reconciliation and final
input rechecks all passed. This is preloaded-SDRAM/byte-UART composition,
not physical baud or bulk payload transport evidence.

The runner first copied `fresh-rom/n2l_boot_rom.hex` into its private
`workdir/rom-shell-o3/cocotb/n2l_linux_rom_shell/test/` directory and called
`checked_rom` against that staged file before simulator elaboration. Source
and staged hex both retain SHA256
`c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c`.

```sh
export MAKEFLAGS='OPT_FAST=-O3'
export N2L_SHELL_IMAGES="$PWD/workdir/fresh-shell-images"
export N2L_SHELL_VMLINUX="$PWD/workdir/fresh-linux/buildroot/vmlinux"
export N2L_ROM_INPUTS="$PWD/workdir/fresh-rom"
python3 tools/build/build.py --workdir workdir/rom-shell-o3 \
  test n2l_linux_rom_shell --seed 85 --timeout-seconds 7200
```

All 11 effective hot-C++ compile commands use exactly `-O3`, without a later
override. The build log SHA256 is
`379b5897959f1c21db3358884572968c6515753f5fcdcf069ee935006731703a`.
The shell result JSON SHA256 is
`a3833ea7aa2e3b3ab06128a5c987e80bb691874ebe23416e85ac6bb71400ece9`;
handoff witness JSON SHA256 is
`74f97baffbde2fa7841ed7e3031902211f0d366e54d911440e9673534e67dff1`;
raw UART SHA256 is
`91728678b2c95f4ef889a016e30e6a82d9c574315f35368881cbb1193ec32539`;
test log SHA256 is
`2af286053d524b454191aaf050628a839a4c8736af23960c4f674a46068cd4ce`.

### Continuous Long16k and immutable snapshot set

The completed clean capture source is
`229bde2be0690c02b287857c07399095991ae1af` (tree
`578d7add22c5970b56af26befc4a8c44918698e2`). Long16k passed at seed 221,
25 MHz, with **114,360,405 cycles**, **67,841,445 public retirements**, all
**13 transcript checkpoints**, zero CPI-tracker mismatches and all **216
telemetry consistency checks** passing. Aggregate wall time was **5416.3
seconds**; simulator wall time was **5329.516 seconds**. The first shell
prompt was at 99,100,001 cycles. These are the telemetry/capture composition's
own results, not interchangeable cycle counts for the separate preload or ROM
compositions above. The unchanged functional cap was 480,000,000 cycles.

```sh
export MAKEFLAGS='OPT_FAST=-O3'
python3 src/nand2linux/tools/n2l_perf.py run \
  --tier long --profile 16k --seed 221 --jobs 1 \
  --images <qualification-worktree>/workdir/fresh-shell-images \
  --vmlinux <qualification-worktree>/workdir/fresh-linux/buildroot/vmlinux \
  --out workdir/fresh-long-o3 --timeout 32400
```

The completed output contains **43** snapshots, **1,044,631,318 bytes**
including the index and all snapshot members. Every memory SHA and per-snapshot
metadata copy was checked against the final index. Index SHA256:
`7b3965eaba9fa194e4c3b2f54d2b37bae8b75f9e9c7cb1125a21d77c9047faba`.
The same original index, memory, state, restore stub and console-prefix files
must be used for both sides of the PLRU comparison. Their capture SHA remains
229bde2; later documentation/rebase source identities do not relabel the capture.

| Long output | SHA256 |
| --- | --- |
| run.json | `96499dcc4e18bb93eb57b448a420bbe5c65f871a26d5d1dca30565363a972c89` |
| summary.json | `a284f25b9e4aba597b4c0ddf21d8fb3773c66473053593918df01bd37ea6a286` |
| test.log | `064be92d48c51b29ed1a24c31a988de6f0d6db0824198a4507d9a87d7f87f390` |
| perf_counters.txt | `9f8f98bb7dc140ac291eef8a7207dca328cf3cadf139e8bd322f06e626037633` |
| UART | `676c3ffafda436240cf00809c52ac0da21fdc060e245123906f8e190eca696b3` |

The final retired-instruction phase weights are linux_early 646261,
mm_init 5376134, kernel_setup 833554, kernel_init 6550838,
initramfs 26305057, user_init 14857780 and shell 7829388. These are the
new image's measured weights, not copied historical calibration values.
Snapshot metadata's architectural `instret` is not the public retirement count:
the saved mcountinhibit value freezes architectural minstret; public retirements
and telemetry continue independently.

The successful Long build recorded source-closure SHA256
`15001bd3d4cf6c5e9da82a673d498d7d4e712a1c51b9fd6ab2afb9729bc28abe`.
Effective hot-C++ commands use `-O3` with no later optimization override;
build.log SHA256 is
`b604d8b72045d4435d30e3202464b0a87ca86503f4f877046f297701dcc14d15`.
The final periodic intervals measured about 1.33 million cycles/minute on this
host. The first three capture state/memory/console triples also matched the
stopped `-Os` attempt byte for byte; that is bounded early correspondence,
not a completed-run equivalence claim or acceptance of the stopped run.

### Kernel and user-init restore-to-shell gates

Both full restore gates passed on clean source
`70d52e8ac4027da189a17e399b530ddf59b73a74`. Compared with the capture source,
that tree adds only this owning documentation and its SPEC link; all runtime
inputs, RTL, DV and tools are identical. The worktree stayed clean and its HEAD
unchanged throughout both runs. They ran in parallel only after Long completed,
within the two-simulator limit, using seed 221, profile 16k and `OPT_FAST=-O3`.

The selected snapshots were existing natural periodic captures from the
completed index, not manufactured cutoffs:

| Gate | Snapshot | Capture cycle | Phase | PC / privilege |
| --- | --- | --- | --- | --- |
| Kernel | 20 | 66,580,825 | 5 / initramfs | 0xc02b46d0 / supervisor |
| User-init | 30 | 96,580,057 | 6 / user_init | 0xc02c0934 / supervisor |

Snapshot 20 precedes free_initmem at 68,339,302 cycles. Snapshot 30 follows that
entry and precedes the first prompt at 99,100,001 cycles. They are the latest
natural periodic captures in their respective required phase categories,
limiting additional run cost without changing capture stimulus or acceptance.
Both have next_command 0: all seven shell commands remain. Each gate checked
its original console prefix plus the entire remaining workload, all 13
checkpoints and the unchanged architectural restore comparator. No exact
state field mismatched. The documented approximate timer/LFSR and dead mepc
categories remain visible in the receipts; no new exclusion was introduced.

```sh
export MAKEFLAGS='OPT_FAST=-O3'
# Run once for each (index, output): (20, restore-kernel-o3),
#                                  (30, restore-user-init-o3).
python3 src/nand2linux/tools/n2l_perf.py gate \
  --snapshots <capture-worktree>/workdir/fresh-long-o3/snapshots \
  --index <index> --out workdir/<output> \
  --profile 16k --seed 221 --timeout 7200 \
  --images "$PWD/workdir/fresh-shell-images" \
  --vmlinux "$PWD/workdir/fresh-linux/buildroot/vmlinux"
```

Both retain the 320,000,000-cycle functional cap. Kernel restore completed in
47,533,873 cycles, with 23,562,941 public retirements, 2286.059 simulator seconds
and 2378.318 seconds invocation wall time. User-init restore completed in
17,778,873 cycles, with 9,105,741 public retirements, 881.121 simulator seconds
and 972.877 seconds invocation wall time. Both exit statuses were zero;
CPI-tracker mismatches were zero. Architectural mcycle and all four pmon
restore deltas were zero; the retained approximate CLINT mtime delta was 220
in each. These restore-local cycle counts are not full cold-boot measurements.

| Receipt | Kernel SHA256 | User-init SHA256 |
| --- | --- | --- |
| gate.json | `61a86ea977f5b99989e6c92fdfc87d3612b9b6f89b0b9f8d7b687f5dc73cc97f` | `4785ac2fd13049a617ba442c24b03b8bc6bac28d5f84e6c6ee5c30bcfc258541` |
| test.log | `48a457a1d35af7680d8530e7190229784f97e3b0d6b524d7c6d9c383bee05c71` | `33e292536811adfe5229b423c04ce1b64149f1658898f01c0d023460e6041911` |
| restored.state | `ec47d352306866a04a7a215a23775e44c429a1e59d2034c3029896e8501cc528` | `ac998288c76ad09da84f953cc4b7ea413812712fc227c92fa9506c4749f4c7d9` |
| UART | `29a341b84f595689fa48441f4dff26e294ce3064d91b27b2f615565b6beea170` | `9eec4a44e1bcaa322359d1275f8afa06ae37bd73da9399d0212a33361d395d86` |

Both fresh gate builds' hot C++ object commands use exactly `-O3`, with no later
override. Kernel build.log SHA256 is
`aa2b25ce212fa7f30aacecf7eca163f3390c3866954c4215b32975846e7bee0c`;
user-init build.log SHA256 is
`feef1b8490603cde4e666730672e8d984ded3bf7719f8a8ab422ea14d1e9e928`.

### Final source and performance-record contract

Before the final Fast measurement, this prerequisite is based on current main
`0826e9dfe4bd4f8aac0d35198c26618d21d9e1dd`. Compared with the original source
base, its five intervening commits change Mario, two Mario shared-regression
entries and performance-history presentation. They change nothing under
src/nand2linux, src/common or tools/build. The final prerequisite's executed
change remains only the three artifact-pin JSON files. Its compiled n2l target
closure is therefore the same as the accepted Long/restore closure; the runtime
image/workload/phase identities are checked again by the performance runner.
A later main advancement requires a fresh closure review rather than assuming
whole-tree identity.

The [performance-history rule](../../perf-history/README.md) owns the final
clean measured source Q, Fast result and record-only tail for
[PR 475](https://github.com/amichai-bd/nand2anything/pull/475), which closes
[issue 476](https://github.com/amichai-bd/nand2anything/issues/476).
Its record is named `<UTC-date>-pr0475.json` in
[the n2l records directory](../../perf-history/n2l/records/).
It must name the exact clean final source in commits.measured, contain the
unfiltered Fast16k result at seed 221 using this original index, and pass the
schema and measured-source validator before merge. Only performance-history
record changes may follow Q. Exact-head author unit/link/record receipts and
independent review complete that merge gate; this page does not pre-assert a
Fast or paired-PLRU result.

The same accepted Fast-Q may serve as the PLRU comparison's base after proving
that the merged prerequisite preserves its executed closure. The PLRU author
then finalizes/rebases its source and diagrams, runs Fast at that clean head
with the same image, snapshots, compiler and `-O3`, and records the paired
comparison. No comparison against the unavailable historical image is implied.
