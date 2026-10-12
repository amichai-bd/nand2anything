# nand2mario UART loader verification

## Oracles

- The [protocol model](../../../../src/nand2mario/dv/uart/loader_model.py) predicts, from the exact request bytes and loader state (held, initialized, sticky flags raised via `event`, display shown, pin, pinned record), the response frame, the pin and the implied backing operations in load-port order. It shares the CRC with the host tool; the tool's unit test pins it to the check value.
- The [host tool unit test](../../../../src/nand2mario/tools/tests/test_cart_loader.py) uses a fake byte-queue device: CRC check value, encoding, chunking, and recovery or failure (never false success) for truncated CRC tails, corrupted SYNC, noise, mismatched echoes, a delayed WRITE ACK, a stale ACK with the reply lost, a queued PING reply during HOLD and the stale-frame bound; dump transport, CLI, snapshot codes and final answers. The snapshot client is in the [frame-snapshot tool test](../../../tools/n2m-board/SPEC.md#verification).

## Target: `n2m_uart_loader`

[`n2m_uart_loader_fixture`](../../../../src/nand2mario/dv/uart/n2m_uart_loader_fixture.sv)
(loader, host-side PHYs, bit-level line override) under
[`test_uart_loader.py`](../../../../src/nand2mario/dv/uart/test_uart_loader.py):
Verilator 5.052, 8 clocks per bit, 4,000-clock timeout, seed 83. The bench
is the host and plays the backing (ready 0-3, response 1-4) and the display
(levels, pin pulses, seeded record, ready 0-3, response 0-5). Every exchange
checks the exact response, the load operations (rejects commit nothing) and
the pin.

| Area | Check |
| --- | --- |
| PING | Not held, initialized, no flags; noise outside a frame gets nothing; uninitialized backing shows. |
| Hold | WRITE and READ before HOLD answer NOT_HELD, backing untouched; HOLD raises `hold_o`, idempotent. |
| WRITE/READ | 1, 7, 2, 256 bytes at start, header, `$3FFF` and the last 256 of ROM, read back; RAM at both ends; ROM and RAM at one offset distinct. |
| Rejects | BAD_CRC for a payload byte and each CRC byte (untouched), corrupted RELEASE does not release; BAD_COMMAND `$00`, `$06`, `$7F`, `$FF`; BAD_ARGUMENT PING with length, HOLD with address, RELEASE with RAM bit; BAD_ADDRESS past either store, either reserved bit, RAM offset above 32 KiB, for READ and WRITE; last byte of each store reachable. |
| Line events | Framing error in a frame: no response, reported once by the next PING; bad stop bit outside a frame reported. Partial frame times out and is reported once; a frame just inside the timeout completes. Overrun: PING right behind a 256-byte WRITE on a slow backing is dropped and reported; the WRITE reads back. |
| Release | RELEASE drops `hold_o`, idempotent; reload without reset reads new bytes. |
| Snapshot | Held: SNAP_PIN with nothing shown NO_FRAME, no pulse; SNAP_READ NOT_PINNED; SNAP_RELEASE harmless; BAD_ARGUMENT for SNAP_PIN with address, SNAP_RELEASE with length; corrupted SNAP_PIN BAD_CRC, no pin. Pin; a second pin after blank keeps it. 23 reads equal the record; last byte reachable; BAD_ADDRESS past 5,768, at 5,768, high bits. Pin lost under a 200-byte payload (dropped at request 38 and at the first request): OK with bytes then zeros, next read NOT_PINNED. Released hold: all three work, release pulses once. |
| Negative control | Comparison rejects a frame differing in one byte. |
| Random | 300 mixed frames (valid, corrupted, unknown, bad arguments, out of range, hold toggles, snapshot commands); `hold_o` and pin match after each. Asserted: 15 writes, 12 reads, 8 snapshot reads; every status code three times; lengths 1 and 256; both stores; 50 backing and 20 snapshot stall edges. |

```sh
python3 tools/build/build.py test n2m_uart_loader [--seed <n>]
python3 -m unittest src.nand2mario.tools.tests.test_cart_loader
```

## System coverage

[`n2m_system` SDRAM boot](../system/DV.md#n2m_system-sdram-boot): PING
before and after SDRAM init, HOLD, 512 WRITE frames, a corrupted rewrite
that changes nothing, sampled READ, RELEASE, then HOLD and cartridge RAM
READs. [`n2m_system` frame snapshot](../system/DV.md#n2m_system-frame-snapshot):
the real display, NO_FRAME before the first frame, pin cleared by HOLD. Not
exercised: 115200 baud itself (the common UART owns bit timing), a real
port, pyserial, parity, flow control, or concurrent preload and loader use
(forbidden and asserted).
