# c2c bridge verification

The existing link/node Verilator targets check the [c2c HAS](HAS.md). Both join two
instances through `n2p_c2c_wires`, a jumper model that crosses each output to
the peer's matching input, delays the data wires 15 ns behind the request
wire, and can make one side absent (every pin at the pull-up level). The two
sides run on independent clocks.

`n2p_c2c_link` stresses two crossed links. For each clock plan (A 25 MHz
against B equal with a phase offset, 3% slower, 4% faster and about 10 MHz),
it sends 600 random bytes each way at once with random valid gaps and random
receive back-pressure, and requires exact, ordered delivery. It then resets B
and requires A's link to drop, the link to recover and a new stream to be
exact; then it makes B absent and requires the link to stay down until B
returns. Four more cases per clock plan reset A or B at a random point of a
running full-duplex stream, or while B refuses to accept (so A holds a
back-pressured high nibble with its request toggled and B a full byte
register); each requires the peer's link to drop and a fresh stream to be
exact after recovery. The random stream and reset points use the recorded
`DV_SEED`. Increasing the data
skew to 130 ns makes the stream comparison fail, which shows the test can see
a handshake margin violation.

`n2p_c2c_pair` runs two nodes, A (ID 1) with the host UART at 16 clocks per
bit and B (ID 2) with its UART idle, on 25 MHz and about 24.2 MHz clocks. A
pin-level host and a word-memory model cover:

- local and hop-1 CR peek of `ID`, poke of `SCRATCH0/1` and `LED` (B's LED
  output changes, A's does not), and a 9-word remote CR burst read;
- remote memory bursts of 256 words at both ends of the memory and of one
  word, a local burst that leaves B's memory unchanged, and 12 random bursts
  on either node, each compared with the model;
- RANGE for remote memory read and write and a local CR burst, BAD_CMD for
  reserved command bits, NO_ROUTE for hops 2, each followed by a good request;
- recovery from a partial frame after the inter-byte timeout;
- NO_ROUTE for remote read and write while B is absent, local work meanwhile,
  link status bits clear, then recovery with B's CRs reset and its memory
  kept, and B's request counter;
- a reset of A after the status of a hop-1, 16-word read: B's read data is a
  CR write of A's `LED` at byte offsets 0-3, and A's `LED` must stay zero
  40,000 cycles after the link recovers, with B answering normally next.

```sh
python3 tools/build/build.py test n2p_c2c_link --verilator /path/to/verilator
python3 tools/build/build.py test n2p_c2c_pair --verilator /path/to/verilator
python3 -m unittest src.nand2playground.tools.test_c2c_frames
```

## Board wrapper and host qualification

`n2p_c2c_board` instantiates both actual board tops with their default
217-cycle UART and 2^20-cycle timeout, common portable RAM and the same
jumper component. Its two reference clocks have a phase offset and run at
50 MHz and about 48.39 MHz, so the wrappers produce independent 25 MHz and
about 24.19 MHz node clocks. It uses the existing pin-level host with an
explicit bit-period argument instead of copying that driver.

The bounded, seedable test checks full remote ID `0xc2c00002`, local ID,
LED CR readback and physical-output mapping (including the independent
link-up LED), three distinct 256-word writes/readbacks at addresses 0, 768
and 0, and counts 768 words/3072 bytes each direction. Disconnect floats
both directions to pulled-up levels while the remote node keeps running.
Read and full 256-word write return NO_ROUTE, local access continues, and
reconnection preserves the earlier memory. A remote logical reset also
drops the link, returns NO_ROUTE while held, clears the LED state and
recovers, while portable RAM survives reset. The existing node/link tests
retain their mid-transaction abort and adversarial skew coverage.

Host unit tests cover fragmented serial reads, every response status, unknown
status, partial response timeout, short writes, no automatic retry, explicit
recovery (including a 10 ms host timeout during an 89 ms response and a
transport that never drains), word-by-word verification and file/frame bounds. Dry-run never
opens a port or creates a readback file. Board structural tests verify all
pins, direction-dependent pull-ups/current strength, target families, source
existence, exact staging (including the existing DMA project), and clean
Verilator lint of both QSF source closures with portable RAM.

```sh
python3 tools/build/build.py test n2p_c2c_board
python3 -m unittest src.nand2playground.tools.test_c2c_frames \
  src.nand2playground.tools.test_c2c_host src.nand2playground.tools.test_c2c_board
python3 src/nand2playground/tools/stage_quartus.py --project n2p_c2c_de2_115 \
  --output workdir/quartus/c2c_de2
python3 src/nand2playground/tools/stage_quartus.py --project n2p_c2c_de10_lite \
  --output workdir/quartus/c2c_de10
# In each printed staged fpga directory:
quartus_sh --flow compile n2p_c2c_de2_115
quartus_sh --flow compile n2p_c2c_de10_lite
```

Each project must pass fit and all-corner setup/hold timing at 25 MHz, with
no unconstrained timing endpoints, verified fitted pins, M9K use and an
explicit warning inventory. Sources and source SHA are recorded with the
results. The sole Verilator composition waiver matches this board's reset
synchronizer output, whose asynchronous assertion and synchronous release
serve the synchronous node and asynchronous common UART/CDC contracts.

These targets prove modeled RTL composition only; Quartus proves synthesis,
fitting and the stated internal timing assumptions. Neither establishes
physical electrical behavior, actual jumpers, LED visibility or recovery on
real boards. The [acceptance amendment](https://github.com/amichai-bd/nand2anything/issues/134#issuecomment-6100758804)
explicitly substitutes simulation/fit qualification for physical bring-up.
