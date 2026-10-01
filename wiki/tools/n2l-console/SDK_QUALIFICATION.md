# Pinned workbench SDK qualification

This record owns upstream build-warning dispositions for the fixed
[HOST build profile](SPEC.md#compilation-and-elf-profile). Consumers are the
single-file C build adapter and the matched workbench runtime. Exceptions apply
only to the exact subjects and pins below; they neither suppress diagnostics nor
qualify the whole SDK, arbitrary user programs, or FPGA execution.

## Scope and inventory identity

The profile is GCC13.4.0/binutils2.43.1/musl1.2.6, static
RV32IMA_Zicsr_Zifencei/ILP32, with multilib disabled. Buildroot source commit is
`d030e36bbc9669230c015be971b14b6e062cfdde`.

| Input | SHA256 |
| --- | --- |
| GCC13.4.0 source archive | `9c4ce6dbb040568fdc545588ac03c5cbc95a8dbf0c7aa490170843afb59ca8f5` |
| musl1.2.6 source archive | `d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a` |
| SDK adapter manifest | `d42bf094617ec7208421f5ec079bfee43c5afed9d7b56344e726de5244adb739` |
| Original SDK build log | `9c582c7c1dd3f533439615143d0f373c2253918f908de0086262ffbfd0ec7ccb` |
| Original warning inventory | `b1122fe66c116f62c535bcbbb5b7a5cbadf2c50cecbfc520646eb78272833d33` |

The inventory contains 322 warning records, including repeated initial/final
compiler diagnostics. All 322 records have accepted narrow dispositions below;
this closes inventory accounting, not SDK or runtime qualification. Counts are
records, not distinct defects.
Original logs/inventories and generated artifacts remain unmodified under
issue103's workdir; qualification must retain their identities, not replace
them with a warning-free summary. Delivery evidence belongs in
[issue #103](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/103)
and [MR !10](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/merge_requests/10).

## Accepted exact subjects

Line numbers in the record column refer to the pinned original build log.

| Subject / records | Exact records | Rationale and limit |
| --- | --- | --- |
| Missing/old Makeinfo,7 | 2388,8890,8947,11509,17688,18192,20585; full multiline bodies | These configure notices disable Info documentation. Omitted Info manuals are outside the fixed C SDK contract. They do not indicate missing libc and do not excuse other configure notices. |
| GCC expmed guarded mode,2 | 12466,21655; expmed.cc:1838 | The use of imode is inside a branch guarded by `op0_mode.exists(&imode)`. Accept the specific maybe-uninitialized false positive, not a general compiler-initialization exception. |
| musl getcwd return,1 | 16943; src/unistd/getcwd.c:25 | Caller storage is returned directly; the local temporary path returns strdup's replacement pointer. The reviewed generated path branches to strdup before returning. Accept this return-local-address false positive; syscall behavior, allocation failure and target execution remain separate. |
| GCC call-address mode heuristic,8 | 12310–12313,21502–21505; riscv.md:2803/2825/2848/2871 | These four call/sibling-call patterns intentionally admit symbolic or register addresses through a mode-independent predicate. genrecog warns without rewriting the pattern. Expanders call riscv_legitimize_call_address with VOIDmode and otherwise materialize Pmode; final j/l and S/U constraints select call-register/symbol forms. Accept this pinned host-generator heuristic exception. It relies on GCC's call-address invariant: VOIDmode register matching alone does not prove every transformation preserves width. |
| GCC frflags profile exclusion,2 | 12314,21506; riscv.md:2941 | The mode-less UNSPEC source causes the diagnostic. Both source and generated recognizer guard the pattern with TARGET_HARD_FLOAT or TARGET_ZFINX; neither is selected by this profile. No exception applies to F/D/Zfinx builds. |
| Duplicate all-multi recipes,12 | 23235/23236,23238/23239,23242/23243,23595/23596,23600/23601,23603/23604 | The generated libatomic Makefile rules900/901 and909/910 have identical recipe bytes. Ordinary repeated-target prerequisites combine, retaining libatomic_la_LIBADD ordering. MULTIDO/MULTICLEAN are true, tmake_file is empty, and config.status disables multilib with this ISA/ABI. Retained log entries23370,23602,23605 show true invocations. Accept these six override/ignored pairs only; no libatomic runtime or multilib-enabled correctness follows. |
| Reproducible date notices,4 | 2969,3576,3963,4286 | The pinned fakedate script and identical installed host date wrapper emit these notices while substituting SOURCE_DATE_EPOCH via `-d @epoch`; Buildroot reproducible mode exports that value. No guest clock or general output-determinism claim follows. |
| Generated lexer shared actions,8 | 12015,12018,13024,13027,21211,21214,22213,22216 | Intentional flex fallthrough at two sites: CXX_KEYWORD/~ /^ /& share IGNORABLE_CXX_KEYWORD (generated cases12–15), and IWORD sequence/ENUM_BITFIELD share SCALAR (cases26–27). YY_DO_BEFORE_ACTION restores token boundaries before the shared action. Both sites repeat in initial/final generator/host builds; no general fallthrough exception applies. |
| Inactive LTO reads,8 | 12989,12992,12995,13018,22179,22182,22185,22206 | The fixed adapter accepts one C snapshot, literal C11 arguments and a clean environment, with no LTO/object inputs or user compiler flags. Pinned libc/libgcc archives contain no .gnu.lto sections across1496 inspected members. Excludes the warned LTO resolution/options readers from this workflow, without declaring unchecked reads safe or qualifying LTO/plugin-enabled use. |
| Inactive gcov-tool,2 | 13003,22192 | libgcov-util.c:455 restores cwd in gcov_read_profile_dir, used by host gcov-tool operations. The fixed adapter invokes no gcov-tool or profile/coverage flags. Failed chdir and coverage workflows remain unqualified. |
| Inactive C++ module server,2 | 22433,22437 | server.cc:620/490 pipe setup and signal notification belong to the C++ module server. The fixed C11 adapter does not select modules or launch that server; pipe-error handling and C++ module service remain unqualified. |
| Atomic-helper pointer declarations,56 | 13318+9k and22567+9k, k=0..27; atomic.c:36/63/70/96 | The28 byte/halfword helper definitions use unsigned-char/short pointers where builtins declare volatile void pointers. On pinned RV32 ILP32 the calling representation agrees; the implementation performs explicit volatile word asm accesses, retaining volatility. Source and exact final object preserve neighboring lanes, LR.W.aqrl/SC.W.rl retry and narrow returns. Accept the pinned helper ABI diagnostic only, not portable C declaration compatibility or hardware atomic correctness. |
| Signal-unwind frame adaptation,1 | 22823; linux-unwind.h/generated md-unwind-support.h:67 | mcontext_t and struct sigcontext are distinct C types. Exact musl/Linux headers and final unwind object agree on32 registers at stride4, mcontext at160 in ucontext/288 in rt_sigframe, SP register2, return column64 and saved-PC load at288(cfa); trampoline discriminator is rt_sigreturn139. Accept this exact-header/exact-object ABI adaptation diagnostic, not general type equivalence, aliasing safety or successful real signal unwind. |

No physical result is needed solely to justify these host-generator/configuration
exceptions. The getcwd exception is a source/generated-code finding, not target
syscall evidence. A changed pin, diagnostic subject, compiler profile or enabling
condition requires a fresh disposition.

The additional 181 accepted HOST-tool records are enumerated by exact original
log line in [the HOST warning partition](SDK_WARNING_HOST181.json), which owns
their 25 source hashes and the reviewed input hash
`37b023cf38e25c4d20985311e2cd5ade4d2f91230d6c7dd86546f7f34c439d7a`.
They are disjoint from the 113 records above; the ten records marked OPEN in
that review input are excluded from this partition and covered separately below.

| Partition group / records | Accepted scope and limit |
| --- | --- |
| configure-compatibility,101 | Pinned Autoconf/GMP aliases and legacy wrappers retain checks, arguments, outputs and settings. Two quoting warnings concern unused none-*-* host diagnostic text. Excludes changed generators, arbitrary obsolete macros, failed checks and GMP arithmetic claims. |
| configure-generic-options,14 | Extra generic Buildroot host switches are tolerated by these exact packages. An ignored disable switch does not establish that its feature is disabled. Fixed artifact identities and required tool-role checks remain mandatory. |
| configure-optional-features,5 | Debuginfod lookup, Automake Fortran-dependent self-tests and target fixed-point C extensions are outside this fixed C profile. No required RISC-V C feature is excused. |
| constant-diagnostic-formats,32 | Exact libcpp formats select literals; SCCVN names stringify enum identifiers; emergency ICE prefix is constant. Adapter LC_ALL=C bounds localization; GCC --disable-nls is not assumed. ICE still fails compilation. |
| analyzer-tree-formats,26 | Exact call-summary/sm-malloc paths install or copy GCC's tree decoder; custom %qE consumes a tree argument, unlike libc printf. No general analyzer or unreviewed diagnostic-manager path is qualified. |
| libtool-convenience-version,3 | Log1867/2478/2480 concern libsframe/libctf/libctf-nobfd convenience archives with empty dlname/libdir metadata. Ignored version metadata changes neither archive objects nor an installed shared-library ABI; plugin path/finish notices are excluded. |

The final 28 records are enumerated in [the final HOST partition](SDK_WARNING_HOST28.json),
with nine additional source/artifact hashes and reviewed input hash
`3995c2f1d5c5c6966b3d494d36a06bc3f35f10322f95391e3b16b0598d04dbc4`.
It shares the HOST181 source pins and is disjoint from all 294 records above.

| Partition group / records | Accepted scope and limit |
| --- | --- |
| genhooks documentation,8 | All four fscanf sites are in emit_documentation, selected with at least two arguments; actual initializer generation passes one quoted hook-kind argument. Makefile selects documentation separately with -d and tm.texi.in. Failed or malformed documentation reads are not declared safe; compiler-generation failures remain failures. |
| driver ICE reports,8 | Ignored writes append bug-report comments/options only after a compiler ICE. The caller retains failing greatest_status and ret_code, so truncated reports cannot turn compilation into adapter success. Missing diagnostics are not waived. |
| driver compare-debug entropy,2 | The sole random-number call is compare-debug-dump-opt, guarded by compare-debug/final-insns options. The strict adapter admits no extra options and creates an environment without GCC_COMPARE_DEBUG. These optional features are excluded; unchecked entropy reads are not declared safe. |
| analyzer dot formatter,4 | digraph installs default_tree_printer through graphviz_out/get_pp; exploded_node::dump_dot calls saved_diagnostic::dump_as_dot_node with that printer. Its %qE argument is a tree consumed by this decoder. Arbitrary external callers or other printer chains are not certified. |
| GORI prefix,2 | The sole in-tree explicit range_def_chain::dump call passes nine literal spaces; gori_map overloads hide the base API. The adapter enables no dump flags. Arbitrary external/plugin/debugger calls, including the NULL default, are excluded. |
| libtool paths,4 | libdep warnings concern a static archive with empty dlname/library_names and old_library=libdep.a; installation removes .la metadata. Two LTO-plugin reminders concern build-tree installation; final log23387–23390 records final installation and finish. Exact installed plugin metadata has matching directory, SONAME, libc-only dependency and fixed host/lib RUNPATH. Dynamic libdep, arbitrary rpaths, relocated SDKs and LTO functionality remain unqualified. |

Supplemental decoder/adapter pins are gcc/graphviz.cc
`299f3966a80e37a1de16960c9e20490d597d9b2f87a4ea8e646516dd6087f4db`
and src/nand2linux/tools/n2l_workbench.py
`510898bd0df0cb129631dab0e5b9fabac92231a406937489e8f6841b0d2dd2dd`.

The atomic-helper exception requires little-endian RV32, naturally aligned byte
or halfword operands in ordinary accessible RAM, the existing A-extension
contract, and non-LTO callers retaining GCC's __sync ordering contract. It does
not cover MMIO, unaligned operands, hardware reservation loss/ordering or new
compiler transformations. The signal-unwind exception depends on the generated
object pin, not layout resemblance alone; a recompiled object needs renewed
readback. Neither exception relies on symbols being absent from one artifact.

## Disposition source pins

GCC paths are relative to its pinned source tree; generated paths name outputs
of that same SDK build. Initial/final compiler copies of the reviewed call-mode
sources and generated predicate agree.

| Source | SHA256 |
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
| Buildroot package/fakedate/fakedate and installed host/bin/date | `f082ec35b8c90e06e45726438e79942acb49bbca1a81a15a743376952423c8ae` |
| libgcc/config/riscv/atomic.c | `3568832bcaa2266280bd4dd73fce429cc483388ac206380d39dbce19ec7750da` |
| libgcc/config/riscv/linux-unwind.h | `7972708f810e267a96d683738fcf82be82080f6c187589a1cbb5db3cddb5f0cd` |
| musl arch/riscv32/bits/signal.h | `2575352b7991c33cf72341353ddf4f55761c68eb3d46a7963aa6f4a2c70805f5` |
| Linux RISC-V UAPI asm/sigcontext.h | `5f97012f9b055f7debc8b78c6fbdf7d3e709048b5bcf525396edb75a8bc70491` |
| Linux RISC-V UAPI asm/ucontext.h | `9475dba9004dbeb08a2c1924ab815154916dc3888f3f2ed19036547bc9cee6ef` |
| Linux RISC-V UAPI asm/ptrace.h | `f623b1a5dd0250b78f856c1a7d1fc59885e67f62c332aa1863eaccb26626ccbe` |
| final target libgcc/atomic.o | `63aa0f929c79d175393f67e1d9f9e2161ce03f9d322f899cd5b9ddfb4567d3f6` |
| final target libgcc/unwind-dw2.o | `2e48c192450479a0857e7089bd0da332c3c701b99d3a5733065b5e9f506e8c97` |

## Remaining qualification boundary

No record in this pinned 322-record inventory remains undispositioned. Only the
exact subjects above are disposed; optional-feature non-use or a successful
compile does not qualify other diagnostics or a changed SDK. Host-tool
diagnostics require source and profile review, not unrelated FPGA tests.

Artifact-specific absence of out-of-line atomic/unwind/getcwd members narrows
that artifact's exposure only. Musl inline atomics, target syscall/PTY/signal/
family/clock/filesystem behavior and actual compile/upload/explicit Run/VGA/
download acceptance remain separate gates. The existing issue63 atomic boundary
is not waived. No sandbox, power persistence, blanket compiler correctness or
general SDK feature support is claimed.
