# c2c bridge verification

Two Verilator cocotb targets check the [c2c HAS](HAS.md). Both join two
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

These targets prove the modeled RTL composition only. Board pins, pull-ups,
real jumper behavior and Quartus fit are the board follow-up's gates.
