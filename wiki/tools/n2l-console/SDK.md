# Standalone HOST browser and build backend

[n2l_workbench.py](../../../src/nand2linux/tools/n2l_workbench.py)
([tests](../../../src/nand2linux/tools/tests/test_n2l_workbench.py)) imports
no console or transport code; the TUI uses it through a separate local
worker. Guest transfers and Run are separate gates.

| API | Contract |
| --- | --- |
| `browse(path, offset=0, limit=100)` | Sorted HOST entries and total; pages ≤ 200 entries; directories over 4096 entries rejected; kinds distinguish files, directories, symlinks, special files; display names escape controls, filenames stay literal. |
| `HostBrowser` | Navigation and single `.c` selection; a failed selection clears the previous candidate; never opens special files or follows selected leaf symlinks; reads ≤ 1 MiB with nonblocking no-follow open and descriptor checks. Trusted HOST operations, not a sandbox. |
| `plan_build(source, sdk_manifest, output)` | Inert: validates inputs, returns exact argv and source/SDK identities; creates nothing, invokes nothing. |
| `build(plan, cancel=threading.Event())` | Revalidates identities, creates a fresh canonical directory under this worktree's `workdir/` (existing refused), snapshots source as `hello.c`, writes `plan.json`, bounded `diagnostics.log`, `hello`, `result.json`. One translation unit with SDK headers; no header trees, build scripts or custom flags. No stale artifact after failure. |

## Local SDK manifest

| Field | Contract |
| --- | --- |
| `schema` | Integer 1 (normalized SDK) or 2 (pinned internal links); booleans invalid. |
| `target`, `abi`, `isa`, `compiler_kind` | `riscv32-linux-musl` (schema 2 also `riscv32-buildroot-linux-musl`), `ilp32`, `rv32ima_zicsr_zifencei`, `gcc`. |
| `root` | Canonical absolute provisioned SDK path; local manifests and machine paths stay in `workdir/`. |
| `sysroot` | Canonical relative directory below root. |
| `files` | Every SDK regular file's relative path to SHA-256 (the manifest itself excluded); ≤ 50000 files, each ≤ 512 MiB. |
| `symlinks` | Schema 2: relative link name to literal relative target, ≤ 50000; schema 1 rejects links. |
| `roles` | Pinned files for `compiler`, `linker`, `assembler`, `cc1`, `stdio`, `libc`, `libgcc`, `crt1`, `crti`, `crtn`, `crtbegin`, `crtend`; tools executable; stdio/libc/crt1 below sysroot (schema 1 also crti/crtn; schema 2 permits GCC runtime copies in the SDK). |
| `provenance` | Nonempty record naming source/config identities and real compile validation evidence. |

Every file is hashed before use; missing, extra, changed or special files
reject the SDK. Schema 2 verifies a raw Buildroot host tree unmodified:
directory links are inventoried, never traversed; each literal target must
match and resolve inside the root (absolute, escaping and looping links
reject); dangling guest links may stay inventoried but no role may resolve to
one. The compiler keeps its alias path (Buildroot's wrapper uses argv[0]). A
manifest is trusted provenance plus integrity, not authentication or proof of
a working C toolchain; no eligible SDK ships with the backend.

## Compilation and ELF profile

The fixed GCC argv selects RV32IMA_Zicsr_Zifencei, ILP32, C11, static
non-PIE, no relaxation, `--strip-debug` (debug sections from pinned static
libraries are not transferred; not `--strip-all`, not an ABI change),
warnings as errors and a non-executable stack, visible in CLI and TUI plans;
no custom flag or artifact replacement. Qualification compares fresh stripped
and unstripped builds: entry, program headers, allocated section layouts and
content and LOAD bytes match except `e_shoff`, `e_shnum`, `e_shstrndx` (bytes
32..35 and 48..51); non-debug symbols remain.

The compiler runs with explicit sysroot and tool search directories, literal
argv (`shell=False`), a clean minimal environment (no include, library,
prefix or preload overrides), `SOURCE_DATE_EPOCH=0`, TMPDIR inside its fresh
output, its own process group, 30 s and 64 KiB combined diagnostics (kept as
bytes; consumers escape them). Cancel, timeout, excess diagnostics and nonzero
exit fail and terminate only that group. Success needs a final
cancel/deadline check after EOF, polling and cleanup; finishing exactly at
the deadline fails.

ELF validation: ELF32 LE RISC-V EXEC, flags 0 soft-float ILP32, bounded
consistent tables, no PT_INTERP/PT_DYNAMIC, readable nonoverlapping LOAD
ranges with matching file/virtual offsets within 4096-byte pages (also for
`p_align` 0 or 1), no W+X, a four-byte-aligned entry in file-backed executable
memory, explicit non-executable GNU stack, file ≤ 256 KiB, LOAD memory sum ≤
1 MiB. Exactly one RISC-V attribute section declaring RV32IMA with optional
Zicsr/Zifencei, also accepting binutils' implied labels Zmmul1.0, Zaamo1.0,
Zalrsc1.0 in canonical order (M and A still mandatory, no added requirement);
attributes for arch, 16-byte stack alignment and unaligned access only;
unknown extensions or attributes fail. Attributes do not prove every
instruction; toolchain provenance and target acceptance are also needed. A
source change before or during compilation rejects the result; failed jobs
keep a failed record and diagnostics. No build grants upload or run.

```sh
python3 -B src/nand2linux/tools/n2l_workbench.py --help
python3 -B src/nand2linux/tools/n2l_workbench.py browse src/nand2linux/sw
python3 -B src/nand2linux/tools/n2l_workbench.py plan /absolute/path/hello.c \
  --sdk workdir/sdk.json --output workdir/hello-plan-001
python3 -B src/nand2linux/tools/n2l_workbench.py build /absolute/path/hello.c \
  --sdk workdir/sdk.json --output workdir/hello-build-001
timeout 60s python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_workbench -v
```

Plan and build need a provisioned SDK; help, browse and tests need none.
Errors return nonzero JSON. Tests (Python fixtures only, fake compilers):
paging, types, control characters, navigation, selection invalidation, SDK
hash/inventory/path/profile rejection, internal-link preservation and
mutation/escape/loop rejection, implied-ISA labels, literal argv with the
debug-only strip, clean environment, source staleness, compiler
failure/timeout/cancel/log bounds, invalid ELF.

## SDK qualification

Owns the upstream build-warning dispositions for the fixed
[build profile](#compilation-and-elf-profile), consumed by the single-file C
build adapter and the workbench runtime. Exceptions apply only to the exact
subjects and pins below; they suppress no diagnostic and qualify neither the
whole SDK, user programs nor FPGA execution. A changed pin, subject, compiler
profile or enabling condition needs a fresh disposition. Original logs,
inventories and artifacts are kept unmodified outside the repository; their
identities, not a warning-free summary, are retained.

Profile: GCC 13.4.0, binutils 2.43.1, musl 1.2.6, static
RV32IMA_Zicsr_Zifencei/ILP32, multilib disabled; Buildroot commit
`d030e36bbc9669230c015be971b14b6e062cfdde`.

| Input | SHA-256 |
| --- | --- |
| GCC 13.4.0 source archive | `9c4ce6dbb040568fdc545588ac03c5cbc95a8dbf0c7aa490170843afb59ca8f5` |
| musl 1.2.6 source archive | `d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a` |
| SDK adapter manifest | `d42bf094617ec7208421f5ec079bfee43c5afed9d7b56344e726de5244adb739` |
| Original SDK build log | `9c582c7c1dd3f533439615143d0f373c2253918f908de0086262ffbfd0ec7ccb` |
| Original warning inventory | `b1122fe66c116f62c535bcbbb5b7a5cbadf2c50cecbfc520646eb78272833d33` |

The inventory holds 322 warning records (records, not distinct defects;
initial and final compiler copies repeat), all dispositioned: 113 below, 181
in [HOST181](SDK_WARNING_HOST181.json) (reviewed input
`37b023cf38e25c4d20985311e2cd5ade4d2f91230d6c7dd86546f7f34c439d7a`, 25 source
hashes) and 28 in [HOST28](SDK_WARNING_HOST28.json) (reviewed input
`3995c2f1d5c5c6966b3d494d36a06bc3f35f10322f95391e3b16b0598d04dbc4`, nine more
hashes); the three sets are disjoint. Line numbers are in the original log.

| Subject, records | Log lines | Accepted scope and limit |
| --- | --- | --- |
| Missing/old Makeinfo, 7 | 2388, 8890, 8947, 11509, 17688, 18192, 20585 (full bodies) | Info manuals omitted; not other configure notices. |
| GCC expmed guarded mode, 2 | 12466, 21655; expmed.cc:1838 | `imode` use is guarded by `op0_mode.exists(&imode)`; this maybe-uninitialized false positive only. |
| musl getcwd return, 1 | 16943; getcwd.c:25 | Generated path branches to strdup before returning; source finding, not syscall or allocation evidence. |
| GCC call-address mode heuristic, 8 | 12310–12313, 21502–21505; riscv.md:2803/2825/2848/2871 | Mode-independent call predicates; expanders call `riscv_legitimize_call_address` with VOIDmode or materialize Pmode; j/l and S/U constraints select forms. Relies on GCC's call-address invariant. |
| GCC frflags profile exclusion, 2 | 12314, 21506; riscv.md:2941 | Guarded by TARGET_HARD_FLOAT or TARGET_ZFINX, unselected; no F/D/Zfinx exception. |
| Duplicate all-multi recipes, 12 | 23235/23236, 23238/23239, 23242/23243, 23595/23596, 23600/23601, 23603/23604 | libatomic Makefile rules 900/901 and 909/910 identical; prerequisites combine keeping `libatomic_la_LIBADD` order; MULTIDO/MULTICLEAN true, multilib disabled (log 23370, 23602, 23605). No libatomic runtime or multilib claim. |
| Reproducible date notices, 4 | 2969, 3576, 3963, 4286 | Pinned fakedate wrapper substituting SOURCE_DATE_EPOCH via `-d @epoch`; no guest clock or determinism claim. |
| Generated lexer shared actions, 8 | 12015, 12018, 13024, 13027, 21211, 21214, 22213, 22216 | Intentional flex fallthrough (CXX_KEYWORD/~/^/& to IGNORABLE_CXX_KEYWORD, cases 12–15; IWORD/ENUM_BITFIELD to SCALAR, cases 26–27); YY_DO_BEFORE_ACTION restores boundaries. |
| Inactive LTO reads, 8 | 12989, 12992, 12995, 13018, 22179, 22182, 22185, 22206 | Adapter takes one C snapshot, C11, clean environment, no LTO inputs or flags; pinned libc/libgcc have no `.gnu.lto` sections across 1496 members. LTO use unqualified. |
| Inactive gcov-tool, 2 | 13003, 22192 | libgcov-util.c:455; no gcov-tool or coverage flags used. |
| Inactive C++ module server, 2 | 22433, 22437 | server.cc:620/490; C11 adapter never launches it. |
| Atomic-helper pointer declarations, 56 | 13318+9k and 22567+9k, k=0..27; atomic.c:36/63/70/96 | Calling representation agrees on RV32 ILP32; explicit volatile word asm keeps volatility; final object keeps neighboring lanes, LR.W.aqrl/SC.W.rl retry, narrow returns. Requires LE RV32, naturally aligned byte/halfword in ordinary RAM, the A-extension contract, non-LTO callers; not MMIO, unaligned, reservation loss or hardware atomicity. |
| Signal-unwind frame adaptation, 1 | 22823; md-unwind-support.h:67 | Exact headers and final object agree: 32 registers stride 4, mcontext at 160 in ucontext/288 in rt_sigframe, SP register 2, return column 64, saved PC at 288(cfa), rt_sigreturn 139. Depends on the object pin; a recompiled object needs renewed readback. |

| HOST181 group, records | Accepted scope and limit |
| --- | --- |
| configure-compatibility, 101 | Pinned Autoconf/GMP aliases and legacy wrappers keep checks, arguments, outputs and settings; two quoting warnings concern unused `none-*-*` text. Not changed generators, other macros, failed checks or GMP arithmetic. |
| configure-generic-options, 14 | Extra generic Buildroot switches tolerated; an ignored disable switch proves nothing; artifact identities and role checks still required. |
| configure-optional-features, 5 | Debuginfod, Automake Fortran self-tests, target fixed-point C extensions are outside the profile. |
| constant-diagnostic-formats, 32 | libcpp formats select literals; SCCVN names stringify enums; constant ICE prefix; LC_ALL=C bounds localization. ICE still fails. |
| analyzer-tree-formats, 26 | Call-summary/sm-malloc paths install GCC's tree decoder; `%qE` consumes a tree. |
| libtool-convenience-version, 3 | Log 1867/2478/2480: convenience archives with empty dlname/libdir; no installed shared ABI change. |

| HOST28 group, records | Accepted scope and limit |
| --- | --- |
| genhooks documentation, 8 | fscanf sites only in `emit_documentation` (selected with -d and tm.texi.in); generation failures remain failures. |
| driver ICE reports, 8 | Ignored writes follow an ICE; failing status is kept, so no adapter success. |
| driver compare-debug entropy, 2 | Only under compare-debug options; the adapter admits none and sets no GCC_COMPARE_DEBUG. |
| analyzer dot formatter, 4 | `default_tree_printer` via graphviz_out; `%qE` is a tree. |
| GORI prefix, 2 | Sole in-tree `range_def_chain::dump` call passes nine spaces; no dump flags. |
| libtool paths, 4 | libdep static archive; LTO-plugin reminders concern build-tree install, final install in log 23387–23390 with matching plugin directory, SONAME, libc-only dependency and fixed RUNPATH. |

| Disposition source pin | SHA-256 |
| --- | --- |
| gcc/expmed.cc | `74758e300212207712ca2465e71fa7172d5d36c1a0782948eecb20fabcc7a9ac` |
| musl src/unistd/getcwd.c | `7101e9ce4e6f16a313deab6196ce8f04ca70a0a060d40a7c5b79733e03c2bf23` |
| gcc/config/riscv/riscv.md | `de60979b8598d19ce89f568ea7aab892b6e9c9c5a9e8f021ab593fbdc48f22dd` |
| gcc/genrecog.cc | `392e8df4caf8bd8863d08fbcb5be355b1e7dd710fa586d3817fcce8ea5e4ebd9` |
| gcc/config/riscv/riscv.h | `7d6b476fb36e3f666d851d770e91d83e7b49c29f9b9cf374bb11ef4d5d8e88f9` |
| gcc/config/riscv/predicates.md | `26a7946e20246cf18b018c1bb605254b5975546b7f87ee14046307ec90fb6bdb` |
| gcc/config/riscv/constraints.md | `28575b12816596d4272282661bb9dd5af0ad488d406ae7364d67de72f4e73505` |
| gcc/config/riscv/riscv.cc | `47a17101398aab4c745425a85a1fd988f9d799891c7df37c4f7ac7d228e513e2` |
| generated gcc/insn-preds.cc | `277484d264fab0b884ee5a375fcb27c51844728981cd3985f63e5b81423a06cd` |
| generated target libatomic/Makefile | `f375d8735c1056f2df81efcbebb3b41e0ed1de4a34f1097ff97b422af026046c` |
| gcc/gengtype-lex.l | `3c1f06676468fd7faf6d516600631fe0772d4cbe81fa9d6b9053aa793af31abe` |
| gcc/gengtype-lex.cc | `8284462659d73542736d999b437866158f274456db4b3d1fb2ac546a5a617076` |
| gcc/lto/lto-common.cc | `dd2ce32730227c0fe7b64c1c0d5b339803cc5ff0929f85147ec1f1be934326fd` |
| gcc/lto-wrapper.cc | `a27c186f86748c589c0eff923b546bb4eb543a8b3af426bb4c95ada2a6555b51` |
| libgcc/libgcov-util.c | `c69d1cf7cdc7d56c360e793b58db019b80aa422a6c66333c214dce12612c261c` |
| c++tools/server.cc | `e4839af2ec8a17378a7a28d3052f7055d85f8948f45733a114dc117785f14a0d` |
| Buildroot fakedate and installed host/bin/date | `f082ec35b8c90e06e45726438e79942acb49bbca1a81a15a743376952423c8ae` |
| libgcc/config/riscv/atomic.c | `3568832bcaa2266280bd4dd73fce429cc483388ac206380d39dbce19ec7750da` |
| libgcc/config/riscv/linux-unwind.h | `7972708f810e267a96d683738fcf82be82080f6c187589a1cbb5db3cddb5f0cd` |
| musl arch/riscv32/bits/signal.h | `2575352b7991c33cf72341353ddf4f55761c68eb3d46a7963aa6f4a2c70805f5` |
| Linux RISC-V UAPI asm/sigcontext.h | `5f97012f9b055f7debc8b78c6fbdf7d3e709048b5bcf525396edb75a8bc70491` |
| Linux RISC-V UAPI asm/ucontext.h | `9475dba9004dbeb08a2c1924ab815154916dc3888f3f2ed19036547bc9cee6ef` |
| Linux RISC-V UAPI asm/ptrace.h | `f623b1a5dd0250b78f856c1a7d1fc59885e67f62c332aa1863eaccb26626ccbe` |
| final target libgcc/atomic.o | `63aa0f929c79d175393f67e1d9f9e2161ce03f9d322f899cd5b9ddfb4567d3f6` |
| final target libgcc/unwind-dw2.o | `2e48c192450479a0857e7089bd0da332c3c701b99d3a5733065b5e9f506e8c97` |
| gcc/graphviz.cc (HOST28 supplement) | `299f3966a80e37a1de16960c9e20490d597d9b2f87a4ea8e646516dd6087f4db` |
| src/nand2linux/tools/n2l_workbench.py (HOST28 supplement) | `510898bd0df0cb129631dab0e5b9fabac92231a406937489e8f6841b0d2dd2dd` |

Boundary: only these subjects are disposed; optional-feature non-use or a
successful compile qualifies nothing else; host-tool diagnostics need source
and profile review, not FPGA tests. An artifact's lack of out-of-line atomic,
unwind or getcwd members narrows that artifact only. Musl inline atomics,
target syscall/PTY/signal/clock/filesystem behavior and compile, upload, Run,
VGA and download acceptance remain separate gates.
