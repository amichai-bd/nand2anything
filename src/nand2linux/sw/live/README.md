# Foreground live relay

See the owning [live SPEC](../../../../wiki/tools/n2l-console/LIVE.md).
`abi.h` uses retained Linux6.12.109/musl1.2.6 UAPI sources (archive hashes in the
[existing helper README](../vga_text/README.md)). RV32 uses ppoll_time64=414,
clock_gettime64=403,waitid95,fcntl64=25,ioctl29,clone220(SIGCHLD,null stack),
execve221,setsid157,kill129. Kernel termios is36 bytes; timespec has two64-bit
fields; siginfo128 bytes has PID at12 onRV32 versus16 on hostx86_64. mmap2 offset
uses4096 units onRV32, byte offsets onhost. No openpty/libutil/target libc assumed.

Use pinned existing Clang/LLD18 hashes from helper README. Generate shared header:

```
python3 -c 'from src.nand2linux.tools.n2l_live import c_definitions; print(c_definitions(),end="")' > workdir/issue87-live/wire.h
timeout 30s /home/abendavid/tools/llvm18/bin/clang --target=riscv32-linux-gnu -march=rv32ima_zicsr_zifencei -mabi=ilp32 -DN2L_LIVE_RV32 -std=c11 -Os -ffreestanding -fno-builtin -fno-stack-protector -fno-pic -fno-pie -mno-relax -msmall-data-limit=0 -nostdlib -static --ld-path=/home/abendavid/tools/llvm18/bin/ld.lld -Wl,--no-relax,-e,_start,--build-id=none,-z,noexecstack,-s -Wall -Wextra -Werror -Iworkdir/issue87-live src/nand2linux/sw/live/relay.c -o workdir/issue87-live/relay-rv32
```

Use a fresh artifact name for each build. Compile permission does not authorize
upload/execution. Validate exact ELF/hash with existing program profile and preserve
uploader bounds. HOST_TEST build uses inherited pipes/regular-file memory and host
PTYs only; never execute the target ELF in host tests. Clock failure is sticky and
revokes authority; cleanup loops have finite poll counts independent of that clock.
Normal return restores saved inherited flags as well as termios. No target termios
change is made merely by building these sources.

For separately authorized offline host verification, generate wire.h above into
a fresh workdir, then compile and run only the fake HOST_TEST peer:

```sh
timeout 30s /home/abendavid/tools/llvm18/bin/clang -DN2L_LIVE_HOST_TEST -std=c11 -Os -g -fno-builtin -Wall -Wextra -Werror -fsanitize=address,undefined -Iworkdir/issue87-live src/nand2linux/sw/live/relay.c -o workdir/issue87-live/relay-host
timeout 30s /home/abendavid/tools/llvm18/bin/clang -std=c11 -Os -g -fno-builtin -Wall -Wextra -Werror -fsanitize=address,undefined -Iworkdir/issue87-live src/nand2linux/tools/tests/live_relay_faults.c -o workdir/issue87-live/relay-faults
timeout 30s workdir/issue87-live/relay-faults
timeout 30s /home/abendavid/tools/llvm18/bin/clang -std=c11 -Os -g -fno-builtin -Wall -Wextra -Werror -fsanitize=address,undefined -Iworkdir/issue87-live src/nand2linux/tools/tests/live_relay_video_ack.c -o workdir/issue87-live/relay-video-ack
timeout 30s workdir/issue87-live/relay-video-ack
timeout 30s /home/abendavid/tools/llvm18/bin/clang -std=c11 -Os -g -fno-builtin -Wall -Wextra -Werror -fsanitize=address,undefined -Iworkdir/issue87-live src/nand2linux/tools/tests/live_relay_video_lifetime.c -o workdir/issue87-live/relay-video-lifetime
timeout 30s workdir/issue87-live/relay-video-lifetime
timeout 30s python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_live_slow_bridge -v
N2L_LIVE_HOST_ELF="$PWD/workdir/issue87-live/relay-host" timeout 30s python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_live_relay -v
```

HOST_TEST accepts fixture fds for memory, output and inherited PTY only. It must
never use actual /dev/mem, ttyS0 or COM. Tests do not execute the RV32 artifact.
Choose fresh output names on subsequent runs to preserve earlier evidence.

## Workbench composition (not yet deployed)

`N2L_LIVE_WORKBENCH` builds this same relay loop at revision 2. It links the
matched `sw/workbench` service, child reaper, file worker, SHA, and file/child
adapters from #103; it requires libc and is **not** the freestanding command
above. Supply `wire.h`, `workbench_wire_generated.h` and
`workbench_child_generated.h` from the matched Python contracts. Target builds
must use the qualified RV32 Linux SDK and its normal libc entry point, with
`N2L_LIVE_RV32` selecting the audited raw syscall numbers.

The relay still owns the only framing/serial loop and samples actual text
memory. Initial READY is IDLE: no implicit shell is forked. A separate worker
handles FILE requests; explicit child COMMIT/RUN uses the PTY reaper. Output
is consumed from the service only after the corresponding bytes reach tty1.
File events share the 2048 wire-byte/s debt policy; lease/input controls and
child events take priority. Complete UART writes, not encoding, make event
receipts admissible. The current `WB_DELETE_CONTRACT` READY retains the
`WB_HASH_CONTRACT` capability enabling 55s worker/60s
receipt only for SEAL/MODE/PUBLISH/CANCEL; ordinary operations keep 5/7s.
These control-through-receipt deadlines do not
bound a running program's lifetime. Faults quarantine the guardian until STOP.

`test_n2l_workbench_relay` accepts only `N2L_WORKBENCH_HOST_ELF`, a separately
compiled HOST_TEST binary using inherited fake descriptors. It exercises real
host file publication/readback, explicit child execution/output/exit, and
reservation-bound input. This is not RV32 execution, physical VGA evidence or
authorization to replace the deployed relay.

Workbench relay metadata tracing is opt-in with `N2L_RELAY_DIAG=1`. The bounded
post-teardown file and stage meanings are owned by the
[live diagnostic contract](../../../../wiki/tools/n2l-console/LIVE.md#opt-in-relay-diagnostics).
The host build record pins the exact source lines used by first-fault sites.
