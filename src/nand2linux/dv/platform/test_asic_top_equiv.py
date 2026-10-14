"""n2l_asic_top runs in lockstep with the board top n2l_de2_115.

platform/DV.md "ASIC top equivalence": both chips boot side by side from
the same serial stream. The host drives the real 2 Mbaud boot UART (I/B
identify, manifest, three role writes, verify, boot request and commit),
the boot ROM fetches and hands over to the serial-loaded firmware, and the
firmware programs the console 16550 for exact 2 Mbaud, prints "ASIC\\n"
and fills the VGA text and one glyph so the raster lights. The fixture
compares every pin group and the retirement stream at every falling
clk_mem edge; any difference fails the test.
"""

import os

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from src.nand2linux.tools.n2l_dma_codec import (
    decode_boot_reply, decode_manifest_reply, decode_verify_reply,
    decode_write_reply, encode_boot_commit, encode_boot_request,
    encode_manifest, encode_verify_query, encode_write,
)

BIT_NS = 500  # exact 2 Mbaud
ROM_BASE, ROM_END = 0x80000000, 0x80001000
FIRMWARE_BASE = 0x80200000
MESSAGE = b'ASIC\n'
GROUPS = ('UART_TX', 'VGA RGB', 'VGA HS/VS', 'VGA DAC clock', 'SDRAM command/address',
          'SDRAM DQ', 'JTAG TDO', 'clk_cpu vs c0', 'retire', 'DRAM_CLK')


def _i(imm, rs1, funct3, rd, opcode):
    return ((imm & 0xfff) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _s(imm, rs2, rs1, funct3):
    return (((imm >> 5) & 0x7f) << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | \
        ((imm & 0x1f) << 7) | 0x23


def _lui(rd, imm20):
    return ((imm20 & 0xfffff) << 12) | (rd << 7) | 0x37


def _addi(rd, rs1, imm):
    return _i(imm, rs1, 0, rd, 0x13)


def _b(offset, rs2, rs1, funct3):
    o = offset & 0x1fff
    return (((o >> 12) & 1) << 31) | (((o >> 5) & 0x3f) << 25) | (rs2 << 20) | \
        (rs1 << 15) | (funct3 << 12) | (((o >> 1) & 0xf) << 8) | (((o >> 11) & 1) << 7) | 0x63


def firmware():
    """RV32I console and display program, linked at FIRMWARE_BASE."""
    t0, t1, t2, t3 = 5, 6, 7, 28
    code = [
        _lui(t0, 0x10000),                       # 16550 at 0x1000_0000
        _addi(t1, 0, 0x80), _s(3, t1, t0, 0),    # LCR: divisor latch
        _addi(t1, 0, 6), _s(0, t1, t0, 0),       # DLL 6: exact 2 Mbaud
        _s(1, 0, t0, 0),                         # DLM 0
        _addi(t1, 0, 3), _s(3, t1, t0, 0),       # LCR: 8N1
        _lui(t2, 0x30002), _addi(t1, 0, -1),     # glyph 1 of the font RAM: solid
        _s(16, t1, t2, 2), _s(20, t1, t2, 2), _s(24, t1, t2, 2), _s(28, t1, t2, 2),
        _lui(t2, 0x30001), _lui(t1, 0x01010), _addi(t1, t1, 0x101),
        _addi(t3, 0, 600),                       # 600 text words = 2400 cells
    ]
    loop = len(code)
    code += [_s(0, t1, t2, 2), _addi(t2, t2, 4), _addi(t3, t3, -1)]
    code.append(_b((loop - len(code)) * 4, 0, t3, 1))   # bne t3, x0, loop
    for value in MESSAGE:
        code += [_addi(t1, 0, value), _s(0, t1, t0, 0)]
    code.append(0x0000006f)                      # j .
    return b''.join(word.to_bytes(4, 'little') for word in code)


class Host:
    """Time-based 2 Mbaud serial host on the shared UART pins."""

    def __init__(self, dut):
        self.d = dut
        self.rx = bytearray()
        cocotb.start_soon(self._monitor())

    async def _monitor(self):
        d = self.d
        while True:
            await FallingEdge(d.uart_tx)
            await Timer(BIT_NS // 2, unit='ns')
            if int(d.uart_tx.value):
                continue
            value = 0
            for bit in range(8):
                await Timer(BIT_NS, unit='ns')
                value |= int(d.uart_tx.value) << bit
            await Timer(BIT_NS, unit='ns')
            assert int(d.uart_tx.value) == 1, 'UART stop bit low'
            self.rx.append(value)

    async def send(self, payload):
        for value in payload:
            for bit in [0] + [(value >> i) & 1 for i in range(8)] + [1]:
                self.d.serial_rx.value = bit
                await Timer(BIT_NS, unit='ns')

    async def receive(self, count, limit_us=2000):
        for _ in range(limit_us):
            if len(self.rx) >= count:
                data = bytes(self.rx[:count])
                del self.rx[:count]
                return data
            await Timer(1, unit='us')
        d = self.d
        raise AssertionError(f'serial reply missing: have {bytes(self.rx)!r}; '
                             f'mismatches {int(d.mismatch_count.value)} '
                             f'mask {int(d.mismatch_mask.value):#x}')


async def wait_level(signal, limit_us, step_ns=1000):
    for _ in range(limit_us * 1000 // step_ns):
        if int(signal.value):
            return
        await Timer(step_ns, unit='ns')
    raise AssertionError(f'{signal._name} did not rise within {limit_us} us')


def check_lockstep(dut):
    count = int(dut.mismatch_count.value)
    mask = int(dut.mismatch_mask.value)
    groups = [name for bit, name in enumerate(GROUPS) if mask >> bit & 1]
    assert count == 0, (f'{count} lockstep mismatches from '
                        f'{int(dut.first_mismatch_ps.value)} ps in {groups}')


@cocotb.test(timeout_time=20, timeout_unit='ms')
async def asic_top_equiv(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_SEED'])) == (25_000_000, 595)
    dut.key0.value = 0
    dut.serial_rx.value = 1
    host = Host(dut)
    retired = []

    async def retire_monitor():
        while True:
            await RisingEdge(dut.clk_cpu)
            if int(dut.retire_valid.value):
                retired.append(int(dut.retire_pc.value))
    cocotb.start_soon(retire_monitor())

    await Timer(3, unit='us')
    dut.key0.value = 1
    await wait_level(dut.sdram_initialized, limit_us=400)
    assert not int(dut.cpu_run.value)

    await host.send(b'I')
    assert await host.receive(8) == b'N2DMA\x01\x02\n'
    await host.send(b'B')
    assert await host.receive(1) == b'b'
    # The engine owns the link four quiet characters (20 us) after 'b' drains
    await Timer(40, unit='us')

    images = {'firmware': firmware(), 'kernel': bytes(range(19)), 'dtb': b'D' * 11}
    await host.send(encode_manifest(images))
    generation, credits = decode_manifest_reply(await host.receive(11, limit_us=20000))
    assert credits == 2
    for index, (name, payload) in enumerate(images.items()):
        await host.send(encode_write(name, index, generation, 0, payload, len(payload)))
        assert decode_write_reply(await host.receive(13, limit_us=20000), generation) == (index, True)
    await host.send(encode_verify_query(generation))
    assert decode_verify_reply(await host.receive(70), generation, images).verified
    await host.send(encode_boot_request(generation))
    decode_boot_reply(await host.receive(10), generation)
    assert not retired, 'CPU retired before the boot commit'
    await host.send(encode_boot_commit(generation))
    await wait_level(dut.cpu_run, limit_us=200, step_ns=200)

    # Boot ROM fetch, then the hand-off into the serial-loaded firmware
    for _ in range(200):
        if FIRMWARE_BASE in retired:
            break
        await Timer(1, unit='us')
    else:
        raise AssertionError(f'firmware not reached; first retires {retired[:8]}')
    assert ROM_BASE <= retired[0] < ROM_END, retired[:4]
    rom_retires = retired.index(FIRMWARE_BASE)
    assert rom_retires > 0 and all(ROM_BASE <= pc < ROM_END for pc in retired[:rom_retires])

    # Console path: the CPU's 16550 owns UART_TX after the hand-off
    assert await host.receive(len(MESSAGE), limit_us=500) == MESSAGE

    # Display path: the next active line after the fill lights the raster
    await wait_level(dut.lit_pixels, limit_us=3000, step_ns=5000)
    check_lockstep(dut)
    compared = int(dut.compare_count.value)
    dut._log.info('lockstep: %d compares, 0 mismatches; %d ROM retires before firmware; '
                  '%d lit pixels; %d TDO toggles; SDRAM model writes %d reads %d',
                  compared, rom_retires, int(dut.lit_pixels.value),
                  int(dut.tdo_toggles.value), int(dut.model_writes.value),
                  int(dut.model_reads.value))
    assert compared > 100_000
    assert int(dut.tdo_toggles.value) > 0, 'JTAG scan ports never moved TDO'
    assert int(dut.model_writes.value) >= 4 and int(dut.model_reads.value) >= 4
