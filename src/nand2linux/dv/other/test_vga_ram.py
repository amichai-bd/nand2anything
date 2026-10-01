"""Public-port contract of the cached VGA text/font RAM composition.

The oracle is an independent Python word memory plus a held register, derived
from the cached MAS "Display and software baseline" and the common held-read
and collision-undefined contracts, never from the RTL structure. Bus side on
`clk` (12.5 MHz): a write lands the enabled lanes of one word (wr_en with a
non-zero lane_wr_en, no rst gating); an enabled read (rd_en) shows the
pre-edge word one edge later and a disabled read holds the previous word
while address and write traffic change; a same-edge same-address enabled
read plus write returns the OLD word. Scan-out side on `pix_clk` (25 MHz):
one byte per pixel clock, lane selected by the registered low two address
bits, reading exactly what the bus wrote (every lane mask preserving the
unselected bytes, and words written while rst was high). rst qualifies the
RTL assertions only: writes, reads, the hold and pixel reads behave
identically with rst high. The pixel clock starts only after every checked
word has its final value, and the bus never writes a checked word while the
pixel side runs, so no value check sits on a cross-clock collision; the
common DC tests own that masking.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

EXPECTED_CLOCK_HZ = 12_500_000
DEPTH = 1024
LANES = 4
MASK_WORD_BASE = 16  # words 17..31 hold the fifteen masked updates


@cocotb.test(timeout_time=200, timeout_unit="us")
async def cached_vga_ram_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}")
    assert max_cycles >= 200, f"cycle budget too small: {max_cycles}"
    half_ns = 1_000_000_000 // clock_hz // 2  # 40 ns halves: 80 ns bus period
    assert len(dut.word_idx) == 10 and len(dut.pix_byte_addr) == 12 and len(dut.rd_word) == 32
    cocotb.log.info("cached_vga_ram seed=%d clock_hz=%d max_cycles=%d", seed, clock_hz, max_cycles)

    memory: dict[int, int] = {}
    held: int | None = None  # oracle bus output after the last edge; None = unspecified
    cycles = 0

    def pattern(index: int) -> int:
        value = 0
        for lane in range(LANES):
            value |= ((0x3C + 0x4D * lane + 0x71 * index) & 0xFF) << (8 * lane)
        return value

    def merged(old: int, new: int, mask: int) -> int:
        value = old
        for lane in range(LANES):
            if mask >> lane & 1:
                value = (value & ~(0xFF << (8 * lane))) | (new & (0xFF << (8 * lane)))
        return value

    async def edge(*, word: int, wr_en: bool = False, mask: int = 0, data: int = 0,
                   rd_en: bool = False, rst: bool = False, label: str) -> int:
        """Drive one bus edge (manual clock), apply the oracle, compare when known."""
        nonlocal held, cycles
        cycles += 1
        assert cycles <= max_cycles, f"cycle budget exceeded: {cycles}>{max_cycles}"
        dut.clk.value = 0
        dut.rst.value = int(rst)
        dut.word_idx.value = word
        dut.wr_en.value = int(wr_en)
        dut.lane_wr_en.value = mask
        dut.wr_word.value = data
        dut.rd_en.value = int(rd_en)
        await Timer(half_ns, unit="ns")
        dut.clk.value = 1
        # Oracle: the enabled read samples the PRE-edge word; the write lands after.
        if rd_en:
            assert word in memory, f"cycle={cycles} {label}: read of uninitialized word {word}"
            held = memory[word]
        if wr_en:
            assert mask != 0, "stimulus error: write without lanes"
            memory[word] = merged(memory.get(word, 0), data, mask)
        await Timer(half_ns, unit="ns")
        observed = int(dut.rd_word.value)
        if held is not None:
            assert observed == held, (
                f"cycle={cycles} {label} word={word} rd_en={int(rd_en)} wr_en={int(wr_en)} mask={mask:#x} "
                f"rst={int(rst)} expected=0x{held:08x} observed=0x{observed:08x}")
        return observed

    for name in ("clk", "rst", "wr_en", "word_idx", "lane_wr_en", "wr_word", "rd_en", "pix_clk", "pix_byte_addr"):
        getattr(dut, name).value = 0

    w_min, w_max, w_a, w_b, w_c = 0, DEPTH - 1, 5, 6, 7
    mask_words = {mask: MASK_WORD_BASE + mask for mask in range(1, 16)}

    # 1. Initialize the boundary words, the working words and the fifteen
    #    mask words (full-mask base pattern) with all four lanes distinct.
    for index, word in enumerate((w_min, w_max, w_a, w_b, w_c)):
        await edge(word=word, wr_en=True, mask=0xF, data=pattern(index), label="initializing write")
    for mask, word in mask_words.items():
        await edge(word=word, wr_en=True, mask=0xF, data=pattern(100 + mask), label="mask word base write")

    # 2. Enabled reads, one edge each, including the boundary words.
    for word in (w_min, w_max, w_a, w_b, w_c):
        await edge(word=word, rd_en=True, label="enabled read")

    # 3. Every non-zero lane mask on its own word: the same-edge enabled read
    #    shows the OLD word (read-first) and the next enabled read shows the
    #    merged word with the unselected bytes preserved. These words are read
    #    back on the pixel side later and never written again.
    for mask, word in mask_words.items():
        value = pattern(200 + mask) ^ 0xFFFF_FFFF
        await edge(word=word, wr_en=True, mask=mask, data=value, rd_en=True, label=f"read-first with mask {mask:#x}")
        await edge(word=word, rd_en=True, label=f"merged word after mask {mask:#x}")

    # 4. Consecutive enabled reads of different words change every edge (no extra stage).
    for word in (w_a, w_b, w_c, w_a, w_max, w_min):
        await edge(word=word, rd_en=True, label="consecutive enabled reads")

    # 5. Disabled: the output holds across address changes and writes to other
    #    words and to the held word itself.
    frozen = held
    for index in range(4):
        await edge(word=(w_b, w_c, w_b, w_c)[index], wr_en=True, mask=0xF, data=pattern(40 + index),
                   label="disabled read during traffic")
        assert held == frozen
    await edge(word=w_min, wr_en=True, mask=0x1, data=pattern(44), label="disabled read, frozen word written")
    assert held == frozen
    memory_after_hold = dict(memory)
    # 6. Re-enable: the new word appears one edge later, no extra cycle.
    await edge(word=w_min, rd_en=True, label="re-enabled read")
    assert held == memory_after_hold[w_min]

    # 7. rst=1: writes, enabled reads and the hold behave exactly as with rst=0.
    #    w_b's FINAL value is written here with rst high (lanes 1 and 2 only)
    #    and w_c's by a same-edge collision write, both read back by pixels.
    await edge(word=w_b, wr_en=True, mask=0x6, data=pattern(50), rst=True, label="write with rst high")
    await edge(word=w_b, rd_en=True, rst=True, label="enabled read with rst high")
    assert held == memory[w_b]
    await edge(word=w_c, wr_en=True, mask=0xF, data=pattern(51), rst=True, label="disabled read with rst high")
    assert held == memory[w_b]
    await edge(word=w_c, rd_en=True, wr_en=True, mask=0xF, data=pattern(52), rst=True,
               label="read-first collision with rst high")
    await edge(word=w_c, rd_en=True, rst=True, label="post-collision read with rst high")
    await edge(word=w_a, rd_en=True, rst=False, label="enabled read after rst release")

    # Boundary words take their final value now; every pixel-checked word
    # (boundaries, w_b, w_c, the fifteen mask words) is untouched from here on.
    await edge(word=w_min, wr_en=True, mask=0xF, data=pattern(0), label="final pixel word 0")
    await edge(word=w_max, wr_en=True, mask=0xF, data=pattern(1), label="final pixel word max")
    await edge(word=w_min, rd_en=True, label="confirm pixel word 0")
    await edge(word=w_max, rd_en=True, label="confirm pixel word max")
    dut.clk.value = 0
    checked_words = [w_min, w_max, w_b, w_c] + [mask_words[m] for m in range(1, 16)]
    frozen_memory = {word: memory[word] for word in checked_words}

    # 8. Scan-out: start the 25 MHz pixel clock and read all four bytes of
    #    every checked word, one pixel edge after its address, lane selected
    #    by the registered low two address bits. Bus traffic continues on clk
    #    to the unchecked word w_a only (no collision with a checked word);
    #    the second half of the pixel sweep runs with rst high on the bus side
    #    and the traffic keeps writing/reading with rst high.
    cocotb.start_soon(Clock(dut.pix_clk, 40, unit="ns").start())
    rst_high = False

    async def bus_traffic() -> None:
        for index in range(24):
            await edge(word=w_a, wr_en=True, mask=0xF, data=pattern(60 + index),
                       rd_en=(index % 2 == 0), rst=rst_high, label="bus traffic during scan-out")
    traffic = cocotb.start_soon(bus_traffic())

    async def pixel_read(byte_addr: int) -> int:
        await FallingEdge(dut.pix_clk)
        dut.pix_byte_addr.value = byte_addr
        await RisingEdge(dut.pix_clk)
        await ReadOnly()
        return int(dut.pix_byte.value)

    pixel_reads = 0
    for position, word in enumerate(checked_words):
        if position == len(checked_words) // 2:
            rst_high = True  # bus side asserts rst for the rest of the sweep
        for lane in range(LANES):
            observed = await pixel_read(word * 4 + lane)
            pixel_reads += 1
            expected = (frozen_memory[word] >> (8 * lane)) & 0xFF
            assert observed == expected, (
                f"pixel word={word} lane={lane} rst={int(rst_high)} "
                f"expected=0x{expected:02x} observed=0x{observed:02x}")
    # Back-to-back pixel addresses alternate every pixel edge (no hold), rst still high.
    for byte_addr in (w_min * 4 + 3, w_max * 4 + 0, mask_words[0x5] * 4 + 1, w_b * 4 + 2):
        observed = await pixel_read(byte_addr)
        pixel_reads += 1
        expected = (frozen_memory[byte_addr // 4] >> (8 * (byte_addr % 4))) & 0xFF
        assert observed == expected, f"pixel byte_addr={byte_addr} expected=0x{expected:02x} observed=0x{observed:02x}"
    await traffic
    assert {word: memory[word] for word in checked_words} == frozen_memory, "stimulus error: checked word written"
    cocotb.log.info("cached_vga_ram bus_cycles=%d pixel_reads=%d words=%d", cycles, pixel_reads, len(memory))
