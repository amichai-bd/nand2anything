# UART memory endpoint verification

## Strategy

`n2a_uart_mem_fixture.sv` builds the endpoint into a small simulated system:

- a host PHY pair that the test drives by bytes, at 4 clocks per bit;
- a test-driven project byte stream;
- one single-port 8 KiB word memory, which the endpoint wins over a
  pseudo-random CPU.

The CPU is busy on three clocks in four and draws into the screen window. At
hold it stops, and it acknowledges 24 clocks later. Monitor ports expose
every memory transfer and every CPU stall. Window map:

| Window | Attributes |
| --- | --- |
| Program, `0x0000`-`0x07ff` | write, held read |
| Screen, `0x1000`-`0x13ff` | write, held read, live read |

The fixture parameters are `LIVE_GAP_CYCLES` 32, `MAX_LENGTH` 1024,
`GAP_CYCLES` 1500, `HOLD_TIMEOUT_CYCLES` 400 and `MEM_TIMEOUT_CYCLES` 64.

`test_uart_mem.py` uses its own codec, built from the [HAS](HAS.md) tables.
Its scoreboard shadows memory from every observed write, by both the
endpoint and the CPU. Each endpoint read is compared with the shadow at its
access cycle, and each host payload with the words that were fetched.

```text
python3 tools/build/build.py test n2a_uart_mem_load_readback --seed 61
python3 tools/build/build.py test n2a_uart_mem_contract --seed 62
python3 -B -m unittest tools.bench.tests.test_uart_mem
```

## Test map

| Target | Behavior | Check |
| --- | --- | --- |
| `n2a_uart_mem_load_readback` | Identify | Magic, project, flags, entry, gap and both windows |
| | Load | One hold; a 2 KiB program and a 1 KiB screen written and read back; entry; one release. No CPU access while held, and no release before every segment verified. |
| | Live readback | Two 1 KiB screen reads while the CPU runs and draws. Every word matches memory at its cycle. Live accesses are at least 32 clocks apart. Every CPU stall falls on an endpoint access, and there is at most one stall per 32 clocks. The CPU made accesses on more than half the clocks. |
| | Integrity | The program still reads back intact afterwards. |
| `n2a_uart_mem_contract` | Pass-through | Ordinary bytes, and a SOF while the project is mid-frame, reach the project. |
| | Transmit sharing | 64 project prints around an Identify arrive complete and in order, never inside the response. |
| | Rejections | Version, command, shape, length (0, unaligned, above max), alignment, range (unmapped, past a window end), not held (live program read, write, entry), entry range and alignment. None touches memory. |
| | Overrun | A byte sent during a response |
| | Payload CRC | Checksum status; writes stay in the declared range. |
| | Header CRC, framing error, gap | No response and no forwarding during the discard; the endpoint recovers after the quiet time. |
| | Bus errors | Memory error and bus timeout on read (zero-filled) and on write |
| | Hold | Timeout keeps the hold requested, Identify reports it, and release clears it. |

The host library is tested hardware-free in
`tools/bench/tests/test_uart_mem.py`, against an independent fake endpoint:

- framing and identity;
- chunking;
- poisoning after a failure;
- project bytes before a response;
- the multi-segment load, with verify before entry and one hold and release;
- a later-segment verify failure and a device error, each leaving the CPU
  held;
- live readback without a hold.

## Consumer compositions

| Consumer | Coverage | Owner |
| --- | --- | --- |
| nand2doom | `n2d_de2_115_uart_mem`, `n2d_de10_lite_uart_mem`: load and screen readback through the board compositions | [nand2doom io DV](../../nand2doom/io/DV.md#uart-memory-endpoint) |
| nand2linux | `n2l_uart_mem_hold`, `n2l_uart_mem_epoch`, `n2l_uart_mem_link`; `n2l_uart_mem_soc` composes cached SDRAM load/readback, separate bench boot and live VGA read | [nand2linux platform DV](../../nand2linux/platform/DV.md) |

Fit, timing and physical runs are each consumer's evidence.
The n2l lifecycle observations must preserve the existing common contract and
n2d board endpoint behavior; those compatibility runs remain required even where
the existing consumer leaves the passive observation outputs unused.
