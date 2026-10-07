# nand2mario UART loader verification plan

## Oracles

- The Python [protocol model](../../../../src/nand2mario/dv/uart/loader_model.py)
  is written from [HAS.md](HAS.md): given the exact bytes of a request frame
  and the loader's state (held, initialized, the sticky flags the bench
  raised through `event`) it predicts the response frame and the backing
  operations the frame implies (writes committed, bytes read, in load-port
  order). It shares the CRC function with the host tool as a protocol fact;
  that function is pinned to the standard check value by the tool's unit
  test, so the model and the RTL cannot share a CRC mistake.
- The host tool's [unit test](../../../../src/nand2mario/tools/tests/test_cart_loader.py)
  covers the CRC check value, frame encoding and decoding, chunking, the
  session's retries and final errors against a fake byte-queue device: a
  truncated CRC tail alone and followed by the next frame, a corrupted SYNC,
  line noise before a frame and noise with no SYNC, mismatched command,
  address, RAM-bit and length echoes, a delayed WRITE ACK whose duplicate
  must not complete a later WRITE, a stale ACK with the real reply lost, a
  queued PING reply that HOLD must not accept, and the stale-frame bound;
  each recovers or fails with a loader error, never a false success. Each of
  these tests fails on the session before this recovery existed. The dump
  transport and command line are covered too.

## `n2m_uart_loader`

Fixture [`n2m_uart_loader_fixture`](../../../../src/nand2mario/dv/uart/n2m_uart_loader_fixture.sv)
(the loader with a host-side `n2a_uart_tx`/`n2a_uart_rx` pair, a bit-level
override of the receive line and the load port exposed) under
[`test_uart_loader.py`](../../../../src/nand2mario/dv/uart/test_uart_loader.py)
with Verilator 5.052 at the 25 MHz clock contract, 8 clocks per bit and a
4,000-clock receive timeout (the registry's parameters). Seed 83 is the
registry default; the random phase prints and accepts any seed. The bench
is the host (bytes through the fixture's transmitter and receiver) and plays
the backing on the load port with randomized ready (0-3 edges) and response
(1-4 edges) delays over a byte store filled with seeded garbage on first
read. Every exchange checks the exact response bytes against the model and
the accepted load-port operations against the model's implied list (so a
rejected frame commits nothing).

Directed checks, in order:

- PING: not held, initialized, no flags; line noise outside a frame gets no
  response; an uninitialized backing shows in the status.
- WRITE and READ before HOLD answer NOT_HELD without touching the backing;
  HOLD raises `hold_o` and is idempotent.
- WRITE of 1, 7, 2 and 256 bytes at the start, the header, `$3FFF` and the
  last 256 bytes of ROM, each read back; RAM through the RAM bit at both
  ends; ROM and RAM at one offset are distinct.
- BAD_CRC for a corrupted payload byte and for each corrupted CRC byte, the
  bytes untouched; a corrupted RELEASE does not release; BAD_COMMAND for
  `$00`, `$06`, `$7F`, `$FF`; BAD_ARGUMENT for PING with a length, HOLD
  with an address and RELEASE with the RAM bit; BAD_ADDRESS for ranges
  ending past either store, for both reserved bits and for a RAM offset
  above 32 KiB, with READ and WRITE alike; the last byte of each store is
  reachable.
- Framing error inside a frame: no response, the next PING reports it once;
  a bad stop bit outside a frame is reported too. Receive timeout: a
  partial frame left idle is dropped and reported once; a frame whose bytes
  arrive just inside the timeout still completes.
- Overrun: with the backing slowed to its maximum delays, a PING sent right
  behind a 256-byte WRITE is dropped and reported once; the WRITE completes
  and reads back.
- RELEASE drops `hold_o` and is idempotent; a reload without reset (HOLD
  again, rewrite the header area) reads back the new bytes.
- Bench negative control: the response comparison rejects a frame differing
  in one byte.
- Randomized phase of 160 frames mixing valid writes and reads (lengths 1,
  2, 255, 256 and random; ROM and RAM; range starts at 0, the store end and
  random), corrupted payload/CRC bytes, unknown commands, argument-bearing
  PING/HOLD/RELEASE, out-of-range addresses, and HOLD/RELEASE toggles, each
  predicted by the model; `hold_o` equals the model's hold after every
  frame. Coverage asserted: at least 15 accepted writes and 12 accepted
  reads, every status code at least 3 times, lengths 1 and 256, both stores,
  at least 50 edges on which the backing stalled the loader.

Run:

```sh
python3 tools/build/build.py test n2m_uart_loader
python3 tools/build/build.py test n2m_uart_loader --seed <n>
python3 -m unittest src.nand2mario.tools.tests.test_cart_loader
```

## System coverage

The [`n2m_system` SDRAM boot test](../system/DV.md#n2m_system-sdram-boot)
drives the loader through the host tool's encoder: PING before and after
the SDRAM initialized, HOLD, 512 WRITE frames, a corrupted rewrite that
changes nothing, sampled READ verification, RELEASE, and after the program
halts a second HOLD with cartridge RAM READs.

## Limits

These tests do not exercise 115200 baud itself (the common UART tests own
the bit timing; the loader is rate-agnostic), a real serial port or the
board's pins, pyserial, parity or flow control, or concurrent use of the
direct preload port and the loader (forbidden by contract and asserted in
the composition).
