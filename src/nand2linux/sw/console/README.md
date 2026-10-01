# Persistent console input (#74)

[`console.c`](../linux/buildroot/package/n2l-console/src/console.c) owns one boot
shell PTY and one translated Linux VT input reader.
UART and local VT input reach that same shell. It mirrors shell output to UART
and tty1, replacing (not accompanying) the former BusyBox script wrapper when
packaged. The recipe installs it as the sole `ttyS0::once` process. This recipe
has not been built or deployed; the retained image still has the old wrapper.

The VT remains in its existing K_XLATE/K_UNICODE keyboard mode. No evdev reader,
scancode decoder, repeat timer, second shell, or TIOCSTI injection is added.
Raw VT termios preserves translated control/arrow bytes for the destination
PTY's own line discipline. Only active VT1 accepts local input.

The exclusive `/run/n2l-console` directory is an ownership marker. Existing
directory/socket or uncertain prior ownership refuses startup before launching
a shell. There is no UART fallback shell. Uncatchable death can leave the
session failed; restart requires external ownership reconciliation, not unlink.

`input.h` defines the fixed, local SOCK_SEQPACKET handoff. A foreground relay
in the boot shell's session CLAIMs before READY, ENABLEs an exact child
reservation, PAUSEs during transitions, and RELEASEs after revocation. Each
control has a seven-second monotonic deadline; success at/after the deadline
is failure. Data is at most one 32-byte chunk and binds epoch + reservation.
This is not an extension of the UART wire protocol and has no host key ACKs.

BOOT restoration requires RELEASED, peer pidfd death, the exact persistent
boot-shell process group regaining foreground ownership, and exact outer-PTY
termios restoration. Lost protocol,
unexpected peer death, or uncertain ownership leaves local input DISABLED.
UART transport remains available for diagnosis; it does not authorize local
input to a guessed PTY. Markers remain after uncertainty. The wrapper uses
SO_PEERPIDFD from the pinned Linux 6.12 UAPI without a PID-reuse fallback.

The relay hooks are opt-in `N2L_LIVE_LOCAL_INPUT`, requiring the libc local
client object from the same package; the old build remains unchanged. A new
local-enabled target build (revision1 or workbench) must use normal libc CRT
startup and `main`; never `-nostdlib`, `-nostartfiles` or freestanding `_start`.
Only the unchanged RV32 legacy build without either feature owns `_start`.
The host preprocessor regression checks all three exact RV32 entry selections
without compiling or executing a target binary. A new
image deployment must pair with this enabled relay, not a legacy relay that
does not CLAIM input ownership. `/console-input legacy|persistent-v1` in the
existing TUI selects the known deployed contract; the selection is shown in
the next live/workbench plan and bound into its confirmation/provenance. The
legacy default is only for the existing qualified deployment, not inference
about an unknown image. Legacy launch rejects either wrapper marker. Persistent
launch requires both exact environment markers, the fixed socket and exact
`N2L-CONSOLE-INPUT/1` output from the same identity-checked relay. Missing,
malformed or unsupported capability fails before framing; there is no fallback.
The probe itself does not open UART, change termios, map memory or fork.

Ordinary foreground shell/editor programs keep normal PTY keyboard behavior.
Manually executing an incompatible obsolete relay outside the supported
launch interlock is unsupported; process groups and termios do not distinguish
an editor from a framing program, and no such automatic detection is claimed.

Teardown uses one absolute 5.5-second pre-END budget for local pause, existing
child cleanup and all output; it does not add sequential seven-second waits
to the existing host six-second STOP bound. RELEASE requires successful cleanup and a completely written END, and gets
at most 2.5 seconds within the host's existing three-second prompt wait. An
earlier failed live session still reports nonzero END and shell status; that
status does not prohibit RELEASE when teardown itself succeeded. Host recovery
requirements remain unchanged. No late zero/success revives either budget.
Incomplete END or failed cleanup never releases keyboard ownership.

The kernel recipe explicitly enables NET+UNIX for local AF_UNIX sockets, not
network services. INET/IPV6/PACKET/NETDEVICES/NETFILTER/UNIX_DIAG/BPF_SYSCALL
remain disabled. Pinned Linux6.12.109 `net/Kconfig` gates `net/unix/Kconfig`
under NET; `net/core/sock.c` implements SO_PEERPIDFD via pidfd_prepare, and
`fs/Makefile` always builds pidfs/anon_inodes (no optional PIDFD config is
required). TTY/PROC_FS/VT/CONSOLE_TRANSLATIONS/VT_CONSOLE/UNIX98_PTYS/devtmpfs
and the platform VGA driver supply /dev/tty1, PTYs and peer-session checks.
Existing build artifact validation must compare the actual post-Kconfig
`linux.config` against this recipe, including NET/UNIX; fragment presence alone
is not a successful kernel-build or runtime capability claim.

The revision-1 delivery hook also has a direct actual-C/PTY test: translated
bytes reach the PTY without host ACK creation, partial UART chunks exclude
local writes, and child exit revokes buffered input before PAUSE. The same
test links the real workbench input helper and checks reservation replacement
discards buffered old input. Adapter state is seeded for this delivery test;
full HOST_TEST revision-1 and workbench round trips additionally exercise
actual startup/READY, real child PTY keyboard consumption, STOP/END and return
to the same boot shell. They use only explicit FIFO/regular-memory fixtures;
target compilation and deployed-image qualification remain pending.

Host checks use real PTYs and sockets, with fake VT supplied explicitly to
the host-only build. They prove same boot PID before/after a real inner PTY,
control/arrow-byte preservation, stale-owner refusal and unexpected peer-death
revocation. The deterministic C client test checks deadline equality,
epoch/reservation mismatch, malformed packets and pending-data revocation.
These checks do not prove kernel key translation, physical PS/2, a built image,
or a deployed relay.
