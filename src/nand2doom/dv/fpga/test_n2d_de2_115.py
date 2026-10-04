"""DE2-115 board wrapper: low-chip SDRAM BFM, JP5 UART, PS/2 and ADV7123 VGA."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

from src.nand2doom.tools.n2d_uart_debug_host import (
    CMD_HALT, CMD_PING, CMD_POKE, CMD_PEEK, CMD_RESUME, request, decode_response,
)

PIXEL_NS = 40
LINE_NS = 800 * PIXEL_NS
PALETTE_ENTRY = 0x1001_0000
FRAMEBUFFER = 0x1000_0000
RESULT = 0x100
COLOR = 0x96c  # RGB444 palette entry 0: red 9, green 6, blue 12
SCAN_CODE = 0x1c


def _i(opcode, rd, funct3, rs1, imm):
    return ((imm & 0xfff) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _s(rs2, rs1, imm):
    return (((imm >> 5) & 0x7f) << 25) | (rs2 << 20) | (rs1 << 15) | (2 << 12) | \
        ((imm & 0x1f) << 7) | 0x23


def _beq(rs1, rs2, offset):
    imm = offset & 0x1fff
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3f) << 25) | (rs2 << 20) | \
        (rs1 << 15) | (((imm >> 1) & 0xf) << 8) | (((imm >> 11) & 1) << 7) | 0x63


# Commit the palette, poll the input FIFO DATA register until a PS/2 event
# arrives, store it at RESULT and park. x5/x6 are scratch registers.
PROGRAM = (
    (0x20001 << 12) | (5 << 7) | 0x37,  # lui  x5, 0x20001 (video control)
    _i(0x13, 6, 0, 0, 1),               # addi x6, x0, 1
    _s(6, 5, 0),                        # sw   x6, 0(x5): palette commit
    (0x20002 << 12) | (5 << 7) | 0x37,  # lui  x5, 0x20002 (input DATA)
    _i(0x03, 6, 2, 5, 0),               # lw   x6, 0(x5): pops one event
    _beq(6, 0, -4),                     # beq  x6, x0, -4: empty reads zero
    _s(6, 0, RESULT),                   # sw   x6, RESULT(x0)
    0x0000006f,                         # jal  x0, 0
)


def odd_parity(value):
    return 0 if value.bit_count() & 1 else 1


@cocotb.test(timeout_time=25, timeout_unit="ms")
async def board_serial_sdram_video_contract(dut):
    dut.KEY.value = 0
    dut.UART_RX.value = 1
    dut.PS2_CLK.value = 1
    dut.PS2_DAT.value = 1
    dut.dram_drive_i.value = 0
    dut.dram_data_i.value = 0
    cocotb.start_soon(Clock(dut.CLOCK_50, 20, unit="ns").start())
    await Timer(100, unit="ns")
    assert int(dut.LEDR.value) & 8
    dut.KEY.value = 1
    memory, rows, initial = {}, {}, []
    refresh_edges = []
    writes = []

    def check_constant_pins():
        assert int(dut.LEDR.value) >> 4 == 0 and int(dut.LEDG.value) == 0
        for digit in range(8):
            assert int(getattr(dut, f"HEX{digit}").value) == 0x7f, "7-segment digit lit"
        assert int(dut.VGA_BLANK_N.value) == 1 and int(dut.VGA_SYNC_N.value) == 0

    async def read_return(value):
        # CL2 from the external rising edge, then the datasheet's max tAC.
        await Timer(86, unit="ns")
        dut.dram_data_i.value = value
        dut.dram_drive_i.value = 1
        await Timer(34, unit="ns")
        dut.dram_drive_i.value = 0

    async def sdram():
        edge = 0
        while True:
            await RisingEdge(dut.DRAM_CLK)
            edge += 1
            cmd = (int(dut.DRAM_RAS_N.value), int(dut.DRAM_CAS_N.value),
                   int(dut.DRAM_WE_N.value))
            bank, address = int(dut.DRAM_BA.value), int(dut.DRAM_ADDR.value)
            dqm = int(dut.DRAM_DQM.value)
            assert int(dut.DRAM_CKE.value) and not int(dut.DRAM_CS_N.value)
            # The high chip shares every command but must never drive DQ[31:16].
            assert dqm >> 2 == 3, "high SDRAM chip unmasked"
            if cmd != (1, 1, 1) and len(initial) < 4:
                initial.append(cmd)
            if cmd == (0, 1, 0):
                assert address & 1024
                rows.clear()
            elif cmd == (0, 0, 1):
                assert not rows
                refresh_edges.append(edge)
            elif cmd == (0, 0, 0):
                assert address == 0x20 and bank == 0
            elif cmd == (0, 1, 1):
                assert not rows
                rows[bank] = address
            elif cmd in ((1, 0, 0), (1, 0, 1)):
                key = (bank, rows[bank], address & 1023)
                if cmd == (1, 0, 1):
                    cocotb.start_soon(read_return(memory.get(key, 0)))
                else:
                    assert not int(dut.dram_drive_i.value), "DQ bus contention"
                    value = int(dut.dram_data_o.value)
                    old = memory.get(key, 0)
                    if not dqm & 1:
                        old = (old & 0xff00) | (value & 0xff)
                    if not dqm & 2:
                        old = (old & 0xff) | (value & 0xff00)
                    memory[key] = old
                    writes.append(key)
            else:
                assert cmd == (1, 1, 1)

    task = cocotb.start_soon(sdram())
    await Timer(190, unit="us")
    assert int(dut.LEDR.value) & 8, "system released before SDRAM initialization"
    check_constant_pins()
    await Timer(60, unit="us")
    assert int(dut.LEDR.value) == 7, "PLL/init/halt status must be set, reset clear"
    check_constant_pins()
    assert initial == [(0, 1, 0), (0, 0, 1), (0, 0, 1), (0, 0, 0)]

    async def receive():
        packet = bytearray()
        length = 7
        while len(packet) < length:
            await FallingEdge(dut.UART_TX)
            await Timer(1500, unit="ns")
            value = 0
            for bit in range(8):
                value |= int(dut.UART_TX.value) << bit
                await Timer(1000, unit="ns")
            assert int(dut.UART_TX.value), "UART stop bit"
            packet.append(value)
            if len(packet) == 6:
                length += packet[5] * 4
        return decode_response(bytes(packet))

    async def exchange(command, sequence, timeout_us=500, **kwargs):
        receiver = cocotb.start_soon(receive())
        for value in request(command, sequence, **kwargs):
            for bit in (0, *((value >> i) & 1 for i in range(8)), 1):
                dut.UART_RX.value = bit
                await Timer(1000, unit="ns")
        response = await with_timeout(receiver, timeout_us, "us")
        assert response.sequence == sequence and response.status == 0, response
        return response.words

    # Low-chip SDRAM through the JP5 UART: all four banks, a row crossing and
    # byte masks on DQM[1:0].
    assert await exchange(CMD_PING, 1) == (0x3144324e, 1)
    for bank in range(4):
        address = (bank << 24) | 0x7fc
        value = 0x12345678 ^ (bank * 0x11111111)
        await exchange(CMD_POKE, 2 + bank * 3, address=address,
                       words=(value, 0xabcdef01), byte_enable=15)
        assert await exchange(CMD_PEEK, 3 + bank * 3, address=address, count=2) == (value, 0xabcdef01)
        await exchange(CMD_POKE, 4 + bank * 3, address=address,
                       words=(0xdeadbeef,), byte_enable=5)
        assert memory[(bank, 0, 1022)] == ((value & 0xff00) | 0xef)
        assert memory[(bank, 0, 1023)] == (((value >> 16) & 0xff00) | 0xad)

    # Video and input setup while halted: palette entry 0 of the inactive
    # bank, the first 16 source pixels of row 0 at index 0, then the program.
    await exchange(CMD_POKE, 20, address=PALETTE_ENTRY, words=(COLOR,), byte_enable=15)
    await exchange(CMD_POKE, 21, address=FRAMEBUFFER, words=(0, 0, 0, 0), byte_enable=15)
    await exchange(CMD_POKE, 22, address=0, words=PROGRAM, byte_enable=15)
    await exchange(CMD_RESUME, 23)

    # One Set-2 make code on the on-board PS/2 pins (device-clocked frame).
    await Timer(20, unit="us")
    for bit in (0, *((SCAN_CODE >> i) & 1 for i in range(8)), odd_parity(SCAN_CODE), 1):
        dut.PS2_DAT.value = bit
        await Timer(1370, unit="ns")
        dut.PS2_CLK.value = 0
        await Timer(1370, unit="ns")
        dut.PS2_CLK.value = 1
    dut.PS2_DAT.value = 1
    await Timer(50, unit="us")
    await exchange(CMD_HALT, 24, timeout_us=3000)
    assert await exchange(CMD_PEEK, 25, address=RESULT, count=1) == ((1 << 31) | SCAN_CODE,), \
        "PS/2 event did not reach the program"
    assert writes and len(refresh_edges) > 5
    assert max(b - a for a, b in zip(refresh_edges, refresh_edges[1:])) <= 195
    task.cancel()

    # The committed palette becomes active at the vertical-blank boundary
    # (line 480) that precedes the next vertical sync pulse. Scaled source
    # row 0 then appears on output lines 40 and 41 of the following frame.
    await FallingEdge(dut.VGA_VS)
    # Sync starts on line 490; begin sampling half-way through line 38.
    await Timer(73 * LINE_NS + 400 * PIXEL_NS, unit="ns")
    expected = ((COLOR >> 8) * 0x11, ((COLOR >> 4) & 0xf) * 0x11, (COLOR & 0xf) * 0x11)
    samples, phase_violations = [], []

    async def watch_rgb_changes():
        # RGB launches on the rising 25 MHz edge, which is the falling DAC
        # clock edge; it must never change at the rising VGA_CLK sample edge.
        while True:
            await dut.VGA_R.value_change
            if int(dut.VGA_CLK.value):
                phase_violations.append(get_sim_time("ns"))

    watcher = cocotb.start_soon(watch_rgb_changes())
    for _ in range(3 * 800):
        await RisingEdge(dut.VGA_CLK)
        rgb = (int(dut.VGA_R.value), int(dut.VGA_G.value), int(dut.VGA_B.value))
        for channel in rgb:
            assert channel >> 4 == channel & 0xf, f"4-bit channel not replicated: {rgb}"
        samples.append(rgb)
    watcher.cancel()
    assert not phase_violations, phase_violations
    lit = [index for index, rgb in enumerate(samples) if rgb == expected]
    assert lit, "committed palette color never reached the DAC"
    first = lit[0]
    # Border line 39 and the horizontal blank before line 40 stay black.
    assert first >= 400 + 160, "color appeared on the black border"
    assert all(rgb == (0, 0, 0) for rgb in samples[:first]), "border must be black"
    assert samples[first:first + 16] == [expected] * 16, "first 16 scaled pixels"
    check_constant_pins()
    cocotb.log.info("PASS low-chip SDRAM, DQM[3:2] high, JP5 UART, PS/2, VGA DAC replication/phase")
