"""Two-credit ordered m/a replies and UART-drained credit return."""

import os
import struct
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools.n2l_dma_codec import (
    decode_manifest_reply, decode_write_reply,
)


@cocotb.test()
async def boot_dma_replies_wire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 239)
    dut.clk.value = 0
    dut.rst.value = 1
    for name in ('manifest_result_valid', 'manifest_result_accepted',
                 'manifest_result_generation', 'write_start', 'write_generation',
                 'write_frame_done', 'write_frame_accepted',
                 'write_frame_sequence', 'reject_valid', 'reject_sequence',
                 'commit_valid', 'commit_generation', 'commit_sequence',
                 'rx_errors', 'link_fault', 'tx_ready', 'tx_drained'):
        getattr(dut, name).value = 0

    async def tick():
        await Timer(2, unit='ns')
        dut.clk.value = 1
        await Timer(2, unit='ns')
        dut.clk.value = 0
        await Timer(2, unit='ns')

    async def pulse(name):
        getattr(dut, name).value = 1
        await tick()
        getattr(dut, name).value = 0

    async def wait_tx():
        for _ in range(5):
            if int(dut.tx_valid.value):
                return
            await tick()
        raise AssertionError('reply TX did not start')

    async def take_reply(length):
        await wait_tx()
        dut.tx_drained.value = 0
        wire = bytearray()
        for index in range(length):
            assert int(dut.tx_valid.value) == 1
            if index == 3:
                held = int(dut.tx_byte.value)
                await tick()
                await tick()
                assert int(dut.tx_byte.value) == held
            dut.tx_ready.value = 1
            await Timer(1, unit='ns')
            wire.append(int(dut.tx_byte.value))
            await tick()
            dut.tx_ready.value = 0
        assert int(dut.tx_valid.value) == 0
        return bytes(wire)

    async def drain():
        dut.tx_drained.value = 1
        await tick()

    dut.rst.value = 0
    dut.rst.value = 1
    await tick()
    dut.rst.value = 0
    await Timer(1, unit='ns')
    dut.manifest_result_accepted.value = 1
    dut.manifest_result_generation.value = 7
    await pulse('manifest_result_valid')
    assert int(dut.credits.value) == 0
    manifest_reply = await take_reply(11)
    expected_m = b'm\x01' + struct.pack('<IB', 7, 2)
    assert manifest_reply == expected_m + struct.pack('<I', zlib.crc32(expected_m))
    assert decode_manifest_reply(manifest_reply) == (7, 2)
    assert (int(dut.credits.value), int(dut.manifest_reply_done.value)) == (0, 0)
    dut.tx_drained.value = 1
    await Timer(1, unit='ns')
    assert int(dut.manifest_reply_done.value) == 1
    await tick()
    assert int(dut.credits.value) == 2

    async def start_write(sequence, accepted, generation=7):
        dut.write_generation.value = generation
        await pulse('write_start')
        dut.write_frame_sequence.value = sequence
        dut.write_frame_accepted.value = int(accepted)
        await pulse('write_frame_done')

    await start_write(0, True)
    await start_write(1, True)
    assert int(dut.credits.value) == 0
    dut.commit_generation.value = 7
    dut.commit_sequence.value = 0
    dut.commit_valid.value = 1
    await Timer(1, unit='ns')
    assert int(dut.commit_ready.value) == 1
    await tick()
    dut.commit_valid.value = 0
    # The second commit can complete while the first ACK is still queued.
    dut.commit_sequence.value = 1
    dut.commit_valid.value = 1
    await Timer(1, unit='ns')
    assert int(dut.commit_ready.value) == 1
    await tick()
    dut.commit_valid.value = 0
    first = await take_reply(13)
    expected_a0 = b'a' + struct.pack('<IHBB', 7, 0, 1, 1)
    assert first == expected_a0 + struct.pack('<I', zlib.crc32(expected_a0))
    assert decode_write_reply(first, 7) == (0, True)
    assert int(dut.credits.value) == 0
    await drain()
    assert int(dut.credits.value) == 1
    second = await take_reply(13)
    expected_a1 = b'a' + struct.pack('<IHBB', 7, 1, 1, 1)
    assert second == expected_a1 + struct.pack('<I', zlib.crc32(expected_a1))
    assert decode_write_reply(second, 7) == (1, True)
    assert int(dut.credits.value) == 1
    await drain()
    assert int(dut.credits.value) == 2

    await start_write(2, False)
    dut.reject_sequence.value = 2
    dut.reject_valid.value = 1
    await Timer(1, unit='ns')
    assert int(dut.reject_ready.value) == 1
    await tick()
    dut.reject_valid.value = 0
    negative = await take_reply(13)
    expected_n = b'a' + struct.pack('<IHBB', 7, 2, 0, 1)
    assert negative == expected_n + struct.pack('<I', zlib.crc32(expected_n))
    assert decode_write_reply(negative, 7) == (2, False)
    assert int(dut.credits.value) == 1
    await drain()
    assert (int(dut.credits.value), int(dut.fault.value)) == (2, 0)

    await start_write(2, True)
    await start_write(3, False)
    dut.reject_sequence.value = 3
    dut.reject_valid.value = 1
    await Timer(1, unit='ns')
    assert int(dut.reject_ready.value) == 1
    await tick()
    dut.reject_valid.value = 0
    for _ in range(3):
        await tick()
        assert int(dut.tx_valid.value) == 0, 'later NAK passed pending ACK'
    dut.commit_sequence.value = 2
    dut.commit_valid.value = 1
    await Timer(1, unit='ns')
    assert int(dut.commit_ready.value) == 1
    await tick()
    dut.commit_valid.value = 0
    ordered_ack = await take_reply(13)
    assert decode_write_reply(ordered_ack, 7) == (2, True)
    await drain()
    ordered_nak = await take_reply(13)
    assert decode_write_reply(ordered_nak, 7) == (3, False)
    await drain()
    assert int(dut.credits.value) == 2

    # More than two W starts without a returned reply credit fail closed.
    await start_write(3, True)
    await start_write(4, True)
    assert int(dut.credits.value) == 0
    await pulse('write_start')
    assert (int(dut.fault.value), int(dut.tx_valid.value),
            int(dut.credits.value)) == (1, 0, 0)

    # A repeated sequence before its first reply drains is ambiguous and
    # must not become a second accepted write or an apparent retry success.
    dut.rst.value = 1
    await tick()
    dut.rst.value = 0
    dut.manifest_result_generation.value = 8
    await pulse('manifest_result_valid')
    await take_reply(11)
    await drain()
    await start_write(0, False, generation=8)
    dut.reject_sequence.value = 0
    dut.reject_valid.value = 1
    await Timer(1, unit='ns')
    assert int(dut.reject_ready.value) == 1
    await tick()
    dut.reject_valid.value = 0
    await start_write(0, False, generation=8)
    assert (int(dut.fault.value), int(dut.tx_valid.value)) == (1, 0)

    async def reset_inputs():
        for name in ('manifest_result_valid', 'write_start', 'write_frame_done',
                     'reject_valid', 'commit_valid', 'rx_errors', 'link_fault',
                     'tx_ready', 'tx_drained'):
            getattr(dut, name).value = 0
        dut.manifest_result_accepted.value = 1
        dut.manifest_result_generation.value = 7
        dut.write_generation.value = 7
        dut.rst.value = 1
        await tick()
        dut.rst.value = 0
        await Timer(1, unit='ns')
        assert (int(dut.fault.value), int(dut.credits.value)) == (0, 0)

    async def activate():
        await reset_inputs()
        await pulse('manifest_result_valid')
        await take_reply(11)
        await drain()
        assert int(dut.credits.value) == 2

    async def failed():
        assert (int(dut.fault.value), int(dut.tx_valid.value),
                int(dut.credits.value)) == (1, 0, 0)

    await activate()
    dut.reject_sequence.value = 99
    await pulse('reject_valid')
    await failed()
    await activate()
    dut.commit_generation.value = 7
    dut.commit_sequence.value = 99
    await pulse('commit_valid')
    await failed()

    # The queue cannot wait forever for an incomplete or uncommitted frame.
    await activate()
    await pulse('write_start')
    for _ in range(22):
        await tick()
    await failed()

    # Both active TX and the post-byte shifter drain have independent bounds.
    await reset_inputs()
    await pulse('manifest_result_valid')
    await wait_tx()
    for _ in range(22):
        await tick()
    await failed()
    await reset_inputs()
    await pulse('manifest_result_valid')
    await take_reply(11)
    for _ in range(22):
        await tick()
    await failed()

    await activate()
    await start_write(0, False)
    dut.reject_sequence.value = 0
    await pulse('reject_valid')
    await wait_tx()
    for _ in range(22):
        await tick()
    await failed()
    await activate()
    await start_write(0, False)
    dut.reject_sequence.value = 0
    await pulse('reject_valid')
    await take_reply(13)
    for _ in range(22):
        await tick()
    await failed()
