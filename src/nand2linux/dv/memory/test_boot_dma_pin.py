"""Real UART pins through boot handoff, DMA framing and backing SDRAM."""

import os
from concurrent.futures import ThreadPoolExecutor
import queue
import threading
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE
from src.nand2linux.tools.n2l_dma_codec import (
    crc128_n2p, decode_boot_reply, decode_manifest_reply, decode_readback_reply,
    decode_verify_reply, decode_write_reply, encode_boot_commit,
    encode_boot_request, encode_manifest, encode_readback_query,
    encode_status_query, encode_verify_query, encode_write,
)
from src.nand2linux.tools.n2l_dma_transfer import Transfer


class PinDriver:
    def __init__(self, dut):
        self.d = dut
        self.device = Device(1)
        self.cycles = 0
        self.model_cycle = 0
        self.levels = [1]
        self.cursor = 1
        self.tx_quarter = 0
        self.max_cycles = 100_000

    async def step(self, reset=False):
        d = self.d
        await Timer(35, unit='ns')
        d.clk.value = 1
        await Timer(1, unit='ns')
        self.cycles += 1
        assert self.cycles <= self.max_cycles
        if int(d.cpu_run.value):
            assert int(d.boot_rx_valid.value) == 0, 'boot DMA received a post-release byte'
        command = (int(d.dram_ras_n.value) * 4 +
                   int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value))
        d.device_drive.value = int(reset or not (
            command == WRITE or self.device.write is not None))
        await Timer(39, unit='ns')
        d.clk.value = 0
        await Timer(1, unit='ns')
        if not reset:
            self.model_cycle += 1
            data = self.device.pins(
                self.model_cycle, command, int(d.dram_addr.value),
                int(d.dram_bank.value), int(d.dram_data.value),
                int(d.dram_dqml.value) | (int(d.dram_dqmh.value) << 1))
            await Timer(3, unit='ns')
            d.device_data.value = data
            await Timer(1, unit='ns')
        else:
            await Timer(4, unit='ns')
        self.levels.append(int(d.serial_tx.value))

    async def wait(self, signal, expected=1, limit=6000):
        for _ in range(limit):
            if int(signal.value) == expected:
                return
            await self.step()
        raise AssertionError(f'{signal._name} did not reach {expected}')

    async def identify(self):
        """Cold or re-armed I/B exchange at exact 2 Mbaud, then the host guard."""
        await self.send(b'I', fast=True)
        assert await self.receive(8, fast=True) == b'N2DMA\x01\x02\n'
        await self.send(b'B', fast=True)
        assert await self.receive(1, fast=True) == b'b'
        await self.wait(self.d.high_rate, limit=500)
        for _ in range(125):
            await self.step()

    async def send(self, payload, fast=False):
        """fast=False drives 25 clocks per bit (500 kbaud), a wrong-rate host."""
        d = self.d
        for value in payload:
            bits = [0] + [(value >> index) & 1 for index in range(8)] + [1]
            for bit in bits:
                d.serial_rx.value = bit
                period = 25
                if fast:
                    period = 7 if self.tx_quarter == 3 else 6
                    self.tx_quarter = (self.tx_quarter + 1) & 3
                for _ in range(period):
                    await self.step()
        d.serial_rx.value = 1

    async def receive(self, count, fast=False, limit=30_000):
        period = 6.25 if fast else 25
        data = bytearray()
        while len(data) < count:
            while True:
                for index in range(max(1, self.cursor), len(self.levels)):
                    if self.levels[index-1] == 1 and self.levels[index] == 0:
                        start = index
                        break
                else:
                    self.cursor = max(1, len(self.levels) - 1)
                    if limit <= 0:
                        raise AssertionError(
                            'serial reply start missing: '
                            f'handoff={int(self.d.handoff_fault.value)} '
                            f'engine={int(self.d.engine_fault.value)} '
                            f'mux={int(self.d.mux_fault.value)} '
                            f'cpu={int(self.d.cpu_run.value)} '
                            f'writes={int(self.d.line_writes.value)} '
                            f'reads={int(self.d.line_reads.value)}')
                    limit -= 1
                    await self.step()
                    continue
                break
            stop = start + round(9.5 * period)
            while len(self.levels) <= stop:
                if limit <= 0:
                    raise AssertionError('serial reply stop missing')
                limit -= 1
                await self.step()
            assert self.levels[stop] == 1, 'UART stop bit low'
            value = 0
            for bit in range(8):
                value |= self.levels[start + round((1.5 + bit) * period)] << bit
            data.append(value)
            self.cursor = stop + 1
        return bytes(data)


@cocotb.test(timeout_time=45, timeout_unit='ms')
async def boot_dma_pin_terminal_sequence(dut):
    """Seed a synthetic cursor; exercise final W, q, and refused wrap on pins."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 360_000, 270)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 360_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    await driver.identify()

    images = {'firmware': b'F', 'kernel': b'K' * 4097, 'dtb': b'D'}
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)

    # The fixed image windows permit at most 8720 chunks, so seq=65535 is
    # unreachable by an ordinary manifest. Seed only the epoch's cursors in
    # this test fixture. The manifest and all following bytes traverse UART
    # pins, the production receiver/CRC, SDRAM writer, and reply encoder.
    state = dut.u_dma.u_engine.u_epoch.state_q
    assert len(state) == 616, 'epoch packed layout changed; review cursor seed'
    epoch = dut.u_dma.u_engine.u_epoch
    assert (int(epoch.expected_role.value), int(epoch.expected_seq_num.value),
            int(epoch.committed_next_sequence.value)) == (0, 0, 0)
    raw = int(state.value)
    # Packed t_state offsets, from its least-significant store_seq upward.
    fields = ((0, 17, 65535), (17, 32, 0), (49, 2, 1),
              (51, 17, 65535), (68, 32, 0), (100, 2, 1))
    for shift, width, value in fields:
        raw = (raw & ~(((1 << width) - 1) << shift)) | (value << shift)
    state.value = raw
    await Timer(1, unit='ns')
    assert (int(epoch.expected_role.value), int(epoch.expected_seq_num.value),
            int(epoch.committed_next_sequence.value)) == (1, 65535, 65535)

    await driver.send(encode_write('kernel', 65535, generation, 0,
                                   images['kernel'][:4096], 4096), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (65535, True)
    writes = int(dut.line_writes.value)
    assert writes > 0
    assert (int(epoch.expected_role.value), int(epoch.expected_offset.value),
            int(epoch.committed_next_sequence.value)) == (1, 4096, 65536)
    await driver.send(encode_readback_query(generation, 'kernel', 0, 1, 1), fast=True)
    assert decode_readback_reply(await driver.receive(17, fast=True),
                                 generation, 'kernel', 0, 1) == b'K'
    await driver.send(encode_status_query(generation), fast=True)
    reply = await driver.receive(19, fast=True)
    assert reply[0] == ord('q') and reply[1:5] == generation.to_bytes(4, 'little')
    assert int.from_bytes(reply[5:9], 'little') == 65536
    assert reply[9] == 1 and int.from_bytes(reply[10:14], 'little') == 4096
    assert int.from_bytes(reply[15:19], 'little') == zlib.crc32(reply[:15])

    await driver.send(encode_write('kernel', 0, generation, 4096, b'X', 4097), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (0, False)
    assert (int(dut.line_writes.value), int(dut.cpu_run.value),
            int(dut.record_valid.value), int(dut.engine_fault.value),
            int(dut.rx_frame_errors.value)) == (writes, 0, 0, 0, 0)


@cocotb.test(timeout_time=12, timeout_unit='ms')
async def boot_dma_pin_verified_handoff(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 100_000, 244)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    assert int(dut.cpu_run.value) == 0

    await driver.identify()
    assert int(dut.handoff_fault.value) == 0

    images = {'firmware': b'F' * 17, 'kernel': bytes(range(19)),
              'dtb': b'D' * 11}
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    # Credits stay zero until the manifest reply drains. Measure write-stage
    # credit pressure only from a baseline the idle, credited link holds.
    for _ in range(20):
        await driver.step()
    granted = (int(dut.credit_zero_cycles.value),
               int(dut.credit_zero_rx_bytes.value))
    for _ in range(50):
        await driver.step()
    assert (int(dut.credit_zero_cycles.value),
            int(dut.credit_zero_rx_bytes.value)) == granted
    await driver.send(encode_write('firmware', 0, generation, 0,
                                   images['firmware'], 17), fast=True)
    await driver.send(encode_write('kernel', 1, generation, 0,
                                   images['kernel'], 19), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (0, True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (1, True)
    await driver.send(encode_write('dtb', 2, generation, 0,
                                   images['dtb'], 11), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (2, True)
    held_cycles = int(dut.credit_zero_cycles.value) - granted[0]
    held_bytes = int(dut.credit_zero_rx_bytes.value) - granted[1]
    assert held_cycles > 0 and held_bytes > 0, (held_cycles, held_bytes)
    assert int(dut.rx_frame_errors.value) == 0
    dut._log.info('write-stage credit pressure after manifest grant: '
                  'zero_credit_cycles=%d rx_bytes_while_zero=%d',
                  held_cycles, held_bytes)
    await driver.send(encode_verify_query(generation), fast=True)
    assert decode_verify_reply(await driver.receive(70, fast=True),
                               generation, images).verified
    await driver.send(encode_readback_query(generation, 'kernel', 3, 16, 19), fast=True)
    readback = await driver.receive(32, fast=True)
    assert decode_readback_reply(readback, generation, 'kernel', 3, 16) == (
        images['kernel'][3:19])
    await driver.send(encode_boot_request(generation), fast=True)
    decode_boot_reply(await driver.receive(10, fast=True), generation)
    assert int(dut.cpu_run.value) == 0
    await driver.send(encode_boot_commit(generation), fast=True)
    await driver.wait(dut.cpu_run, limit=1000)
    assert (int(dut.record_valid.value), int(dut.record_generation.value),
            int(dut.record_entry.value), int(dut.record_dtb.value)) == (
                1, generation, 0x80200000, 0x83ff0000)
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value),
            int(dut.mux_fault.value), int(dut.line_writes.value),
            int(dut.line_reads.value)) == (0, 0, 0, 5, 5)
    # A complete new manifest and an otherwise actionable W must never reach
    # the boot engine after the one-way transfer. This fixture has no CPU UART.
    replacement = {'firmware': b'X' * 17, 'kernel': images['kernel'],
                   'dtb': images['dtb']}
    await driver.send(encode_manifest(replacement), fast=True)
    await driver.send(encode_write('firmware', 0, generation + 1, 0,
                                   replacement['firmware'], 17), fast=True)
    for _ in range(10 * 7):
        await driver.step()
    assert (int(dut.line_writes.value), int(dut.line_reads.value),
            int(dut.record_valid.value), int(dut.record_generation.value),
            int(dut.record_entry.value), int(dut.record_dtb.value)) == (
                5, 5, 1, generation, 0x80200000, 0x83ff0000)


@cocotb.test(timeout_time=40, timeout_unit='ms')
async def boot_dma_pin_full_chunk_retry(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 400_000, 246)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 400_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    await driver.identify()

    images = {'firmware': b'F',
              'kernel': bytes((index * 73 + 19) & 255 for index in range(4096)),
              'dtb': b'D'}
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)

    bad = bytearray(encode_write('firmware', 0, generation, 0,
                                 images['firmware'], 1))
    bad[-1] ^= 1
    await driver.send(bad, fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (0, False)
    assert int(dut.line_writes.value) == 0
    await driver.send(encode_write('firmware', 0, generation, 0,
                                   images['firmware'], 1), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (0, True)
    await driver.send(encode_write('kernel', 1, generation, 0,
                                   images['kernel'], 4096), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (1, True)
    await driver.send(encode_write('dtb', 2, generation, 0,
                                   images['dtb'], 1), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (2, True)
    await driver.send(encode_verify_query(generation), fast=True)
    assert decode_verify_reply(await driver.receive(70, fast=True),
                               generation, images).verified
    assert (int(dut.line_writes.value), int(dut.line_reads.value)) == (258, 258)
    # These counts include the pre-manifest window, before credits are
    # granted; verified_handoff owns the write-stage credit-pressure check.
    assert int(dut.credit_zero_cycles.value) > 0
    assert int(dut.credit_zero_rx_bytes.value) > 0
    assert int(dut.rx_frame_errors.value) == 0
    dut._log.info('boot credit pressure: zero_credit_cycles=%d '
                  'rx_bytes_while_zero=%d frame_errors=%d',
                  int(dut.credit_zero_cycles.value),
                  int(dut.credit_zero_rx_bytes.value),
                  int(dut.rx_frame_errors.value))


@cocotb.test(timeout_time=3, timeout_unit='ms')
async def boot_dma_pin_framing_fault(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 20_000, 247)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 20_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    await driver.identify()
    # Start a manifest with a low stop bit; the hardware must fault the epoch
    # before it can accept another frame or release the CPU.
    bits = [0] + [(ord('M') >> bit) & 1 for bit in range(8)] + [0]
    for bit in bits:
        dut.serial_rx.value = bit
        period = 7 if driver.tx_quarter == 3 else 6
        driver.tx_quarter = (driver.tx_quarter + 1) & 3
        for _ in range(period):
            await driver.step()
    dut.serial_rx.value = 1
    await driver.wait(dut.engine_fault, limit=200)
    assert (int(dut.cpu_run.value), int(dut.line_writes.value),
            int(dut.line_reads.value)) == (0, 0, 0)


@cocotb.test(timeout_time=8, timeout_unit='ms')
async def boot_dma_pin_wrong_digest(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 65_000, 249)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 65_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    await driver.identify()

    images = {'firmware': b'F', 'kernel': b'K', 'dtb': b'D'}
    manifest = bytearray(encode_manifest(images))
    manifest[10] ^= 1  # wrong expected firmware digest, valid frame CRC
    manifest[-4:] = zlib.crc32(manifest[:-4]).to_bytes(4, 'little')
    await driver.send(manifest, fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for sequence, (role, payload) in enumerate(images.items()):
        await driver.send(encode_write(role, sequence, generation, 0,
                                       payload, len(payload)), fast=True)
        assert decode_write_reply(await driver.receive(13, fast=True),
                                  generation) == (sequence, True)
    await driver.send(encode_verify_query(generation), fast=True)
    response = await driver.receive(70, fast=True)
    assert response[:1] == b'v' and response[5] == 0
    assert int.from_bytes(response[-4:], 'little') == zlib.crc32(response[:-4])
    assert int.from_bytes(response[6:22], 'little') == crc128_n2p(images['firmware'])
    assert (int(dut.record_valid.value), int(dut.cpu_run.value)) == (0, 0)
    await driver.send(encode_boot_request(generation), fast=True)
    await driver.wait(dut.engine_fault, limit=500)
    assert (int(dut.record_valid.value), int(dut.cpu_run.value)) == (0, 0)


@cocotb.test(timeout_time=15, timeout_unit='ms')
async def boot_dma_pin_verified_mutation_fault(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 100_000, 263)
    dut.clk.value = 0
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    images = {'firmware': b'F', 'kernel': b'K', 'dtb': b'D'}
    for forbidden in ('W', 'Z'):
        dut.rst.value = 1
        driver.device = Device(1)
        driver.model_cycle = 0
        for _ in range(4):
            await driver.step(reset=True)
        dut.rst.value = 0
        await driver.wait(dut.initialized, limit=5100)
        await driver.identify()
        await driver.send(encode_manifest(images), fast=True)
        generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
        assert credits == 2
        for sequence, (role, payload) in enumerate(images.items()):
            await driver.send(encode_write(role, sequence, generation, 0,
                                           payload, 1), fast=True)
            assert decode_write_reply(await driver.receive(13, fast=True),
                                      generation) == (sequence, True)
        await driver.send(encode_verify_query(generation), fast=True)
        assert decode_verify_reply(await driver.receive(70, fast=True),
                                   generation, images).verified
        writes = int(dut.line_writes.value)
        reads = int(dut.line_reads.value)
        if forbidden == 'W':
            command = encode_write('firmware', 3, generation, 0, b'X', 1)
        else:
            command = b'Z'
        await driver.send(command, fast=True)
        if forbidden == 'W':
            assert decode_write_reply(await driver.receive(13, fast=True),
                                      generation) == (3, False)
            await driver.send(encode_boot_request(generation), fast=True)
            await driver.wait(dut.engine_fault, limit=500)
        else:
            await driver.wait(dut.engine_fault, limit=500)
        assert (int(dut.line_writes.value), int(dut.line_reads.value),
                int(dut.record_valid.value), int(dut.cpu_run.value)) == (
                    writes, reads, 0, 0), forbidden


@cocotb.test(timeout_time=25, timeout_unit='ms')
async def boot_dma_pin_interrupted_scan(dut):
    """A UART error or cold reset during V leaves no release path to resume."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 220_000, 271)
    dut.clk.value = 0
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 220_000

    async def cold_reset():
        # Fresh SDRAM content: no earlier epoch's stored bytes can be reused.
        dut.rst.value = 1
        driver.device = Device(1)
        driver.model_cycle = 0
        for _ in range(4):
            await driver.step(reset=True)
            assert (int(dut.cpu_run.value), int(dut.record_valid.value)) == (0, 0)
        dut.rst.value = 0
        await driver.wait(dut.initialized, limit=5100)
        await driver.identify()

    async def load_and_start_scan(images):
        await driver.send(encode_manifest(images), fast=True)
        generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
        assert (generation, credits) == (1, 2)
        for sequence, (role, payload) in enumerate(images.items()):
            await driver.send(encode_write(role, sequence, generation, 0,
                                           payload, len(payload)), fast=True)
            assert decode_write_reply(await driver.receive(13, fast=True),
                                      generation) == (sequence, True)
        assert (int(dut.line_reads.value), int(dut.record_valid.value),
                int(dut.cpu_run.value)) == (0, 0, 0)
        await driver.send(encode_verify_query(generation), fast=True)
        for _ in range(2000):
            if int(dut.line_reads.value) >= 2:
                break
            await driver.step()
        else:
            raise AssertionError('stored-SDRAM scan did not start')
        return generation

    def lines(images):
        return sum((len(payload) + 15) // 16 for payload in images.values())

    images = {'firmware': b'F' * 33,
              'kernel': bytes((index * 29 + 7) & 255 for index in range(256)),
              'dtb': b'D' * 11}
    total = lines(images)

    # A malformed high-rate stop bit arrives while the scan owns SDRAM reads.
    await cold_reset()
    generation = await load_and_start_scan(images)
    writes = int(dut.line_writes.value)
    quiet = len(driver.levels)
    bits = [0] + [(0x55 >> bit) & 1 for bit in range(8)] + [0]
    for bit in bits:
        dut.serial_rx.value = bit
        period = 7 if driver.tx_quarter == 3 else 6
        driver.tx_quarter = (driver.tx_quarter + 1) & 3
        for _ in range(period):
            await driver.step()
    dut.serial_rx.value = 1
    await driver.wait(dut.engine_fault, limit=200)
    interrupted = int(dut.line_reads.value)
    assert 2 <= interrupted < total, (interrupted, total)
    assert int(dut.rx_frame_errors.value) != 0
    # Neither the stalled scan, a repeated V, nor G/C may release.
    for _ in range(3 * total * 30):
        await driver.step()
    for command in (encode_verify_query(generation),
                    encode_boot_request(generation),
                    encode_boot_commit(generation)):
        await driver.send(command, fast=True)
    for _ in range(1000):
        await driver.step()
        assert (int(dut.record_valid.value), int(dut.cpu_run.value)) == (0, 0)
    assert (int(dut.line_reads.value), int(dut.line_writes.value)) == (
        interrupted, writes)
    assert all(driver.levels[quiet:]), 'faulted scan transmitted a reply'
    driver.cursor = len(driver.levels)

    # A cold reset during a second scan drops the epoch with the scan.
    await cold_reset()
    await load_and_start_scan(images)
    assert int(dut.line_reads.value) < total
    await cold_reset()
    assert (int(dut.line_reads.value), int(dut.line_writes.value),
            int(dut.record_valid.value), int(dut.cpu_run.value)) == (0, 0, 0, 0)

    # A fresh, fully written epoch still refuses G/C until its own scan.
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for sequence, (role, payload) in enumerate(images.items()):
        await driver.send(encode_write(role, sequence, generation, 0,
                                       payload, len(payload)), fast=True)
        assert decode_write_reply(await driver.receive(13, fast=True),
                                  generation) == (sequence, True)
    writes = int(dut.line_writes.value)
    quiet = len(driver.levels)
    await driver.send(encode_boot_request(generation), fast=True)
    await driver.send(encode_boot_commit(generation), fast=True)
    for _ in range(1000):
        await driver.step()
        assert (int(dut.record_valid.value), int(dut.cpu_run.value)) == (0, 0)
    assert int(dut.engine_fault.value) == 1
    assert (int(dut.line_reads.value), int(dut.line_writes.value)) == (0, writes)
    assert all(driver.levels[quiet:]), 'unverified G/C drew a reply'
    driver.cursor = len(driver.levels)
    await cold_reset()

    # Only a complete new load and a full rescan of every declared line
    # authorize G/C; the interrupted scans contribute nothing.
    replacement = {'firmware': b'R' * 33, 'kernel': images['kernel'][::-1],
                   'dtb': b'T' * 11}
    await driver.send(encode_manifest(replacement), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for sequence, (role, payload) in enumerate(replacement.items()):
        await driver.send(encode_write(role, sequence, generation, 0,
                                       payload, len(payload)), fast=True)
        assert decode_write_reply(await driver.receive(13, fast=True),
                                  generation) == (sequence, True)
    await driver.send(encode_verify_query(generation), fast=True)
    assert decode_verify_reply(await driver.receive(70, fast=True),
                               generation, replacement).verified
    assert int(dut.line_reads.value) == lines(replacement) == total
    await driver.send(encode_boot_request(generation), fast=True)
    decode_boot_reply(await driver.receive(10, fast=True), generation)
    assert int(dut.cpu_run.value) == 0
    await driver.send(encode_boot_commit(generation), fast=True)
    await driver.wait(dut.cpu_run, limit=1000)
    assert (int(dut.record_valid.value), int(dut.record_generation.value),
            int(dut.record_entry.value), int(dut.record_dtb.value)) == (
                1, generation, 0x80200000, 0x83ff0000)
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value),
            int(dut.mux_fault.value)) == (0, 0, 0)
    dut._log.info('interrupted scan: fault after %d of %d lines; full rescan '
                  '%d lines before release; cycles=%d',
                  interrupted, total, int(dut.line_reads.value), driver.cycles)


class HeldDriver(PinDriver):
    """Fails the step at which the faulted handoff grants the engine the link."""
    held = True

    async def step(self, reset=False):
        await super().step(reset)
        if self.held and not reset:
            d = self.d
            assert (int(d.high_rate.value), int(d.boot_rx_valid.value),
                    int(d.cpu_run.value), int(d.record_valid.value)) == (0, 0, 0, 0)


@cocotb.test(timeout_time=6, timeout_unit='ms')
async def boot_dma_pin_cold_500k_identify_fault(dut):
    """A cold 500 kbaud I faults the 2 Mbaud-only handoff until cold reset."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 30_000, 272)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = HeldDriver(dut)
    driver.max_cycles = 30_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    quiet = len(driver.levels)
    await driver.send(b'I')  # 25 clocks per bit: a host left at 500 kbaud
    await driver.wait(dut.handoff_fault, limit=100)
    # FAILED is sticky: a correct 2 Mbaud I and a valid manifest draw no
    # reply and never reach the engine, which stays in reset.
    await driver.send(b'I', fast=True)
    images = {'firmware': b'F', 'kernel': b'K', 'dtb': b'D'}
    await driver.send(encode_manifest(images), fast=True)
    for _ in range(2000):
        await driver.step()
    assert all(driver.levels[quiet:]), 'faulted handoff transmitted'
    # engine_fault may mirror the PHY framing count; the held engine's own
    # witnesses are the zero SDRAM line counts and the HeldDriver checks.
    assert (int(dut.handoff_fault.value), int(dut.line_writes.value),
            int(dut.line_reads.value)) == (1, 0, 0)

    # Cold reset (on the board: SOF reprogram) re-arms a 2 Mbaud identity.
    dut.rst.value = 1
    driver.device = Device(1)
    driver.model_cycle = 0
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    assert int(dut.handoff_fault.value) == 0
    driver.cursor = len(driver.levels)
    driver.held = False
    await driver.wait(dut.initialized, limit=5100)
    await driver.identify()
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value)) == (0, 0)
    dut._log.info('cold 500 kbaud I: sticky FAILED, no TX or engine grant; '
                  'cold reset re-identified at 2 Mbaud; cycles=%d', driver.cycles)


@cocotb.test(timeout_time=20, timeout_unit='ms')
async def boot_dma_pin_host_transaction(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 200_000, 248)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 200_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    requests = queue.Queue()

    class Port:
        max_write_bytes = 8192
        def clock(self):
            return driver.cycles / 12_500_000
        def call(self, operation, payload, deadline):
            if self.clock() >= deadline:
                raise TimeoutError('host operation missed simulation deadline')
            done = threading.Event()
            result = {}
            requests.put((operation, payload, deadline, done, result))
            if not done.wait(30):
                raise TimeoutError('pin simulation did not service host request')
            if 'error' in result:
                raise result['error']
            return result.get('value')
        def write(self, data, *, deadline):
            return self.call('write', data, deadline)
        def read(self, count, *, deadline):
            return self.call('read', count, deadline)
        def set_baud(self, baud, *, deadline):
            return self.call('baud', baud, deadline)
        def sleep(self, seconds, *, deadline):
            return self.call('sleep', seconds, deadline)
        def drain_tx(self, *, deadline):
            return self.call('drain', None, deadline)

    images = {'firmware': b'F' * 17, 'kernel': bytes(range(19)),
              'dtb': b'D' * 11}
    port = Port()
    bauds = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(Transfer(port).load, images,
                                 diagnostic_readback=True)
        high_rate = False
        while not future.done():
            try:
                operation, payload, deadline, done, result = requests.get_nowait()
            except queue.Empty:
                await driver.step()
                continue
            try:
                if operation == 'baud':
                    # The boot PHY has no other rate; any other host rate faults it.
                    assert payload == 2_000_000, payload
                    bauds.append(payload)
                    high_rate = True
                elif operation == 'write':
                    await driver.send(payload, fast=high_rate)
                    result['value'] = len(payload)
                elif operation == 'read':
                    result['value'] = await driver.receive(payload, fast=high_rate)
                elif operation == 'sleep':
                    for _ in range(round(payload * 12_500_000)):
                        await driver.step()
                elif operation == 'drain':
                    await driver.wait(dut.cpu_run, limit=1000)
                else:
                    raise AssertionError(f'unknown host request {operation}')
                assert port.clock() < deadline
            except BaseException as exc:
                result['error'] = exc
            finally:
                done.set()
        transfer = future.result()
    assert bauds == [2_000_000], bauds
    assert transfer['payload_bytes'] == 47
    assert transfer['chunks'] == 3
    assert transfer['payload_bytes_per_second'] > 0
    assert transfer['uart_tx_bytes'] > transfer['payload_bytes']
    assert transfer['uart_rx_bytes'] > transfer['payload_bytes']
    assert transfer['diagnostic_readback_bytes'] == transfer['payload_bytes']
    assert transfer['elapsed_seconds'] >= transfer['verification_seconds']
    assert transfer['verification_seconds'] >= transfer['hardware_scan_seconds'] > 0
    assert transfer['scan_controller_wait_cycles'] > 0
    assert transfer['status_queries'] == 0
    assert transfer['commit_transmitted']
    assert int(dut.cpu_run.value)
    assert int(dut.record_valid.value)
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value),
            int(dut.mux_fault.value)) == (0, 0, 0)
