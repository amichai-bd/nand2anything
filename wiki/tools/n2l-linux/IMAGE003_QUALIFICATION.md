# Exact image003 diagnostic disposition

This decision record qualifies only the completed canonical image003 build
identified below. It does not approve a new build, repair upstream defects,
authorize programming, or establish physical keyboard, warm-reset or Files acceptance.
Changed sources, configuration, consumers, diagnostics or artifacts require a
new assessment. The [Linux tool specification](SPEC.md) remains the command
contract; [SDK qualification](../n2l-console/SPEC.md#sdk-qualification) owns the
earlier SDK exceptions. This record does not extend those exceptions generally.

## Immutable subject and retained failure

The builder completed with status 0 in 1208.128 seconds. The separate supervisor
reported FAIL: 405 diagnostic matches and a `CONFIG_IPV6` lookup exception.
That raw result is retained unchanged, SHA256
`3d3ab2dd15447e613523ab2d85168e03618e7e279673c73b854ba3cb7ec19236`.
This document is a separate source/artifact adjudication, not a rewritten PASS.

| Identity | Exact value |
| --- | --- |
| Repository source | `65c6bf038618a73e1fd6e164fc45b22d374cc073` |
| Buildroot source | `d030e36bbc9669230c015be971b14b6e062cfdde` (2025.02.18) |
| Recipe/input SHA256 | `55016ccd79b9d0378a4007a8bf1d0cc285a01c90a23565fabbef93e810779727` |
| Build log SHA256 | `4073ba7a9f7c3406f16d642fa47c688bd00b3db5a02ce3cbc9e09f6ec916ae51` |
| Original 405-record inventory SHA256 | `e5302ccfdfed87050fa86fa5dcb6d912e6e6f2e1ec5689f9ca0c521cd69efb08` |
| Indexed correspondence SHA256 | `fdcdfe724a56b7f376fe20d39672d3d92c3b6d130d65f17f995d48e8282aa3d3` |
| Image (21,497,936 bytes) SHA256 | `9ec122a95a8e6805f65e909cb3afefb4d49cc53e36ae848e2c42b42abf2cf80e` |
| vmlinux (56,959,704 bytes) SHA256 | `3f07437337461c3458fe6ee3eb906aab79bb41c5cf50ad30bb8c91397119a062` |
| newc rootfs (1,281,024 bytes) SHA256 | `50a0b40d2b77931a128b5f5f74dc343e35a5e4e617edf847d5bc2713853fb760` |
| Kernel configuration SHA256 | `90fd53b483364b7e7fa0309639af3be8aa3e9540722d80d91b25be7b4e8cf58e` |
| Buildroot configuration SHA256 | `d96aacdbf06bdd77f5599e5688c846f261b111e89446ed16fc8d63ea20ad5e4e` |

Kernel 6.12.109 has `CONFIG_INET` unset. Its `net/Kconfig` gates inclusion of
`net/ipv6/Kconfig` on INET; IPv6 is absent from both generated configuration
headers, not enabled. The supervisor incorrectly indexed an absent key. This
source/configuration proof adjudicates that check only; no supervisor code or
result was changed.

## Complete partition

The indexed correspondence retains every original line, package/stage, raw
diagnostic and expanded body of otherwise blank configure warnings. Only
absolute build paths are normalized. There are **318 same-package/text prior
SDK candidates plus 87 new subjects = 405**, with no unclassified remainder.
Text correspondence alone is not acceptance: the following source and object
conditions govern the earlier candidates, and the next table governs all 87
new subjects. Counts include repeated emissions, not just unique text.

The 318 candidates use the exact classes/rationales in the SDK record:
autoconf obsolescence and generic unsupported configure switches; optional host
tools/documentation; bounded host format/diagnostic call sites; musl getcwd;
libatomic rules; and RV32 atomic/unwind limitations. The correspondence checks
all 34 source/artifact pins in the two linked SDK host-warning manifests:
30 are byte-identical. Four generated path/host-plugin artifacts differ and
need the explicit qualification below, not an automatic inherited exemption.
Most importantly the rebuilt target `atomic.o` and `unwind-dw2.o` are byte-for-byte
the SDK-qualified objects, SHA256 respectively
`63aa0f929c79d175393f67e1d9f9e2161ce03f9d322f899cd5b9ddfb4567d3f6`
and `2e48c192450479a0857e7089bd0da332c3c701b99d3a5733065b5e9f506e8c97`.
The SDK's instruction-level limits remain in force; no new atomic capability
or exception-unwinding guarantee is asserted.

Eighteen additional GCC/musl source/generated-predicate pins from the SDK's
markdown table also match. Current libc.a/libgcc.a have 1,496 members with no
`.gnu.lto` section. The build log has no `-flto`, `-fprofile`, `-fcompare-debug`,
`-fdump` or `fmodules`; the clean environment excludes caller GCC debug flags.
The target remains static, C-only RV32IMA_Zicsr_Zifencei/ILP32, no multilib.
These actual-build observations preserve the prior non-use reasoning only for
these subjects; a source pin alone would not suffice.

### Generated path and host-plugin correspondence

The following current artifacts differ from prior SDK pins. Paths here are
relative to `buildroot-build/`, not additional repository files.

| Artifact | Current SHA256 | Bounded correspondence |
| --- | --- | --- |
| build/host-gcc-final-13.4.0/build/gcc/configargs.h | `28ec9b84da818b319104dc1120a01cd24506fc96028dcbe7a5af306c8f7122cf` | Byte-identical after replacing only the old output root with the current root; no flags changed. |
| build/host-binutils-2.43.1/ld/libdep.la | `449e45a0aecabc83c558df00df88dd4a8aa363228b0b55387b48dce36297b18e` | Same exact-root replacement; dependency_libs path only. |
| host/libexec/gcc/riscv32-buildroot-linux-musl/13.4.0/liblto_plugin.la | `95a20185c30507b25a2f2becc320ce9782e97f3950df172c3a8783139a88302f` | Same exact-root replacement; dependency_libs/libdir only. |
| host/libexec/gcc/riscv32-buildroot-linux-musl/13.4.0/liblto_plugin.so | `5c7c47e304faf11ae0df42b6ab5efa48b0b4544434f7e0d764764152b1f2d41c` | All section payloads identical except .dynamic/.dynstr/.note.gnu.build-id; .text SHA256 `3bd6294a0ba9fbebfc5010485167beaa37e9084c229ca396eaba4f642a962987`. |

The plugin retains NEEDED libc.so.6 and SONAME liblto_plugin.so. Buildroot host
RPATH finalization changes the old absolute host/lib to `$ORIGIN/../../../../lib`,
which resolves to this build's host/lib. This permits only this installation
path correspondence, not general LTO functionality. The generated target
libatomic/Makefile likewise differs only by exact output-root replacement;
current SHA256 `76b0a41abef8b745e789f21dcf819e4bf28296ae63adc4e86b594f96abd5062b`.
The duplicate-recipe reasoning remains limited to that same Makefile subject.

### New-subject dispositions

| New subject (build-log lines) | Count | Exact disposition and limit |
| --- | ---: | --- |
| Generic configure options: 32,584,2780,2892,3050,3164,3332,3534,29628,29733,29829,30002,30138,30168 | 14 | Buildroot's common autotools options include unsupported documentation/debug/NLS/shared switches in host cpio/attr/acl/fakeroot/pkgconf/kmod/patchelf. These are explicit ignored options, not missing required guest features. Package configuration/build/install completed; actual host consumers and final rootfs are independently inspected. This does not waive arbitrary future configure warnings. |
| host-cpio `util.c:653` (775) | 1 | Unchecked read in `prepare_append`; `copyout.c:627` calls it only for append mode. Actual rootfs command is `cpio --reproducible --quiet -o -H newc`, without append. Built host cpio is selected by PATH and imports libc only. No append behavior is qualified. |
| host-attr `attr_copy_fd.c:128` / `attr_copy_file.c:126` (2905,2912,2919,2926) | 4 | Real OOM fallthrough defect; only the completed-build disposition below applies. |
| fakeroot configure `AC_CHECK_FUNCS($WRAPPED)` (3312,3315) | 2 | Autoconf requests literal arguments; source loops intentionally enumerate wrapped stat/mknod functions. Generated configuration and successful filesystem metadata qualification supply the actual build result; no new wrapped-function support is claimed. |
| fakeroot `faked.c:624,665,692` (3563–3730) | 17 | Real `%ll` versus host `uint64_t`/fake inode type mismatches in database save/load and debug printing. Actual invocation has no save/load/debug arguments; `save_database` returns immediately without save_file and loading is option-gated. SIGUSR2 can invoke debug output, so this is not global unreachability. No such debug invocation/output was observed. Exact resulting metadata is independently verified. Do not reuse as a format-safety or save/load qualification. |
| fakeroot `wrapawk:27` (3743) | 1 | `\#` is interpreted as literal `#` by the build awk; the rule copies preprocessor directives. Generated wrappers retain those directives. This is an unnecessary escape warning, not loss of generated declarations. |
| fakeroot `wrapped.h:227` (3760) | 1 | Prototype-local statx declaration in the time64 translation unit; actual `TIME64_HACK` is undefined, excluding its wrapper bodies. No time64 wrapper or statx runtime qualification is inferred. |
| bootstrap GCC `stdc-predef.h` (15020) | 1 | See bootstrap qualification below; this is real stderr, not merely an echoed error word. |
| BusyBox nonexistent `ASH_SLEEP` (26601) | 1 | Obsolete assignment is ignored. Actual final config enables `SLEEP`, `FEATURE_FANCY_SLEEP`, `USLEEP`; ash can use the external applet. No nonexistent sleep builtin is claimed. |
| BusyBox host usage generator `usage.c:52` (28689) | 1 | Unchecked write could truncate help on output failure. Read-only ELF/table comparison proves all 280 messages / 64,407 bytes in this completed generator match both uncompressed and decompressed generated usage data exactly. No generator artifact was executed during qualification. |
| BusyBox `i2c_tools.c:1152,1157,1165,1177` (28963,28971,28981,28991) | 4 | Bounded snprintf may truncate long sysfs paths during I2C bus listing; not buffer overflow. This image's console/input/file workflow does not use I2C listing. Long-name I2C behavior is not qualified. |
| BusyBox `modutils.c:118` (29054) | 1 | Source explicitly returns `xstrdup(local_modname)` when the temporary buffer was used; otherwise returns caller storage. It does not return its local array. Kernel modules are disabled. |
| BusyBox `dhcpc.c:1655` (29144) | 1 | Temporary address exists only for compiled-out verbose `log1`; assignment also updates requested_ip. No networking acceptance follows; kernel INET is disabled. |
| BusyBox `syslogd_and_logger.c:53,54` (29188–29225) | 34 | Musl CODE has `char *c_name`, while literal names are const under warning flags. File-scope compound arrays have static lifetime; BusyBox binds const CODE pointers and logger/syslogd consumers only compare/read names. No write through the discarded qualification occurs in these consumers. |
| BusyBox `hwclock.c:133` (29245) | 1 | RV32 musl syscall guards leave timezone argument unused. This path cannot provide the requested timezone syscall and exits with an error; it is not qualified functionality. RTC_CLASS is disabled and boot/console workflow does not invoke hwclock. |
| host-kmod optional configure body (29937) | 1 | See optional-host qualification below. |
| Finalization printed ERROR guards (31455,31457) | 2 | These are echoed shell recipes checking for forbidden ld.so.conf paths, not executed error output. Completed static rootfs lacks both paths; no runtime loader search configuration is required. |

### Bootstrap and optional-host qualification

Line 15020 is real initial GCC stderr from `-E -dM | sed | sort` macro_list
generation before libc, with `inhibit_libc=true`. The final pipeline command
masks the preprocessing failure; this is not concealed as successful
preprocessing. Actual macro_list contains linux/unix. For this musl target its
fixincludes consumer is a generated shell script that only exits 0, SHA256
`a25e77caa0e16d25d7475cf5e9a161717d26a3935f2119c99550957168a8f6a7`.
The generating `fixincludes/mkfixinc.sh` musl case has SHA256
`2ba9202c10bebacd0247d21a573a84ef48137ff4f4980d8430a439302c89e86b`.
Thus the incomplete probe cannot change headers through this consumer; musl,
final GCC and actual kernel/userspace builds subsequently completed. Accept
only this bootstrap metadata probe, not arbitrary compiler errors or other
libc targets.

Line 29937's expanded host-kmod warning says `make dist` source distributions
cannot be produced without gtk-doc >= 1.14. Its source `m4/gtk-doc.m4:38–47`
has SHA256 `3ce7986c17334d921aea336bd68b4e4b680784aa8833e49076796abfae6907e1`.
This build does not request make dist; host depmod builds successfully. Only
that absent source-distribution documentation support is excluded.

## Host-attr: bounded completed-build exception

`realloc(old_value=value,size)` failure for nonzero size frees old storage,
reports an error and sets ret=-1, but falls through to `fgetxattr`/`lgetxattr`
with NULL and positive size. This is a genuine defect, not a compiler false
positive. Its consumers must not be declared universally unreachable.

The actual dependency chain is rootfs (`fs/common.mk`) → host-fakeroot →
host-acl → host-attr. Guest ATTR/ACL and device-table extended attributes are
disabled; newc does not carry xattrs. The rootfs recipe uses `rsync -auH`, then
fakeroot chown/makedevs/mknod and non-append newc creation, not xattr preservation.
Host fakeroot, libacl and built cpio have only libc dynamic dependencies.
However system cp/install import the copy routines, and fakeroot's host-library
search path can select this libattr for the conditional `/init` installation.
No allocator/function trace exists. Absence of OOM/xattr errors in the completed
log is supporting evidence only, not proof every allocation succeeded.

The independent newc audit verifies **all 359 entries**: 25 regular files byte
for byte, 298 symlink targets, 35 directories and `/dev/console`; exact file
types/modes/device numbers and recorded fakeroot transformations; UID/GID 0:0
except var/www 33:33; timestamps zero. Audit SHA256
`7ff454dadb4d536adcf5d611feff80f7f0665bd5b8f7f84df9d1236cd65a106b`.
This actual content/metadata evidence, configured lack of xattr requirements,
and lack of observed runtime failure support accepting these four diagnostics
for this completed artifact only. The defect remains unsafe under relevant
allocation pressure; future xattr-preserving consumers, observed allocation
failures or different archives require reassessment. No xattr fidelity,
host-library general safety, guest execution or physical behavior is claimed.

## Product-owned diagnostics and evidence boundaries

The Linux build section (30192–31395), n2l-console section (31402–31412), and
final initramfs relink emit no compiler `warning:`/`error:` diagnostics. The
project VGA and PS/2 drivers compile at lines 30859 and 31114. Existing
`WERROR=0` / `KCFLAGS=-Wno-attribute-alias` remain; this is not a stricter rebuild.
The console is static RV32, 82,716 bytes, SHA256
`eb096a5bcf5dadb3da55fc6574221775af0e545a8a9419b8058592260fd677ee`.
Offline artifact inspection SHA256
`cc2dee0aadb27d23601a91f8ed145c49b91e558b81d8acee2a6d4a780c2fc971`
does not substitute for loader fit/profile, RTL, input/VGA, warm-reset or TUI
physical acceptance. Those gates remain with their owning issues.

## New-subject source pins

Paths below are relative to the retained `buildroot-build/build/` tree. These
identify reviewed sources, not a permission to accept all their warnings.

| Path | SHA256 |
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

The completed usage generator ELF SHA256 is
`d38d8dd2521accdaf2bc07bd6e43bbc134196949421fe714a660fa050a38fdf5`;
generated usage header is
`64255724dca314637c4aa0f9614f37f5f645696ad77fbeee7ca0ad1bd0ea663a`;
complete decompressed help data is
`d3d0c4e70155718bb5167ea0f8bb07a95cca63674342f1d61dff302bd2fff4f6`.
