# Once-only warm-reset helper

`request.c` is a fixed Linux `/dev/mem` consumer of the warm-reset
registers. It is not a
generic register writer, Linux reboot service, or hung-core recovery mechanism.
`--check` performs only CAPABILITY/STATUS reads; `--request` rechecks both and
emits an arming marker, drains the tty, then performs exactly one naturally
aligned 32-bit REQUEST store. A 10ms tail wait covers UART mux/PHY bytes that
the 8250 tty drain does not see. If the marker, drain or wait fails, no store occurs.
`--probe-arming` follows the same capability/status check, marker write,
tty drain and tail wait as `--request`, then exits without any REQUEST store.
It diagnoses the guest execution and UART marker path, not reset acceptance.
For a 2 Mbaud DMA deployment, `--request-ack NONCE` requires exactly 32
lowercase hex digits. It disables tty echo, clears stale input, emits and
drains a marker containing NONCE, then waits at most 10 seconds for one exact
`N2L_RESET_COMMIT NONCE` input line. Only that line permits the single REQUEST
store. Missing, wrong, or late input exits without a store. The host sends the
commit only after observing the complete matching marker and retains a durable
UNKNOWN guard from before the request's first byte through fresh ROM proof.
The marker proves the checked helper path was reached, not reset acceptance.
A returned status2 means uncertainty, never permission to retry. No
request-success output is used.

No compiled helper or qualified deployment is shipped. A separately authorized
existing RV32 Linux toolchain must compile/package this source; review the ELF,
source/tool identity and actual word-store/I/O fences before use. This source
slice runs only host C logic tests, not a kernel/SDK build. Keep the helper outside
the Buildroot console package; an explicitly authorized upload installs the
qualified artifact at fixed `/tmp/n2lr` with the reviewed hash. The TUI consumer
rehashes the guest file before the read-only capability check. It does not upload
or replace this file itself.

Use only through the confirmed [console consumer](../../../../wiki/tools/n2l-console/LOADER.md#once-only-warm-reset-consumer).
There is no default reset-capable deployment record. Existing qualified older
hardware is refused. Host C fakes include this actual implementation with bounded
fake MMIO; they do not establish Linux `/dev/mem`, privilege, actual RV32 codegen,
loaded-image identity or physical reset qualification.
