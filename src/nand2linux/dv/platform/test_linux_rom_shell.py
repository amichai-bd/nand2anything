"""Actual pinned ROM -> OpenSBI -> full unchanged Linux shell acceptance."""
import json
import os
from pathlib import Path
import struct
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from .linux_driver import retire
from .rom_handoff import checked_rom, HandoffWitness, BANNER, ACK, protocol_end
from .shell_image import checked_image
from .test_linux_shell import shell_checks


async def observe_handoff(dut, witness):
    # load_hex releases reset on a falling edge of this fixed25MHz fixture.
    # WB is combinational: after a rising edge it exposes the NEXT Q104 record,
    # while the fixture count/tail have just committed the PRE-edge record.
    # Capture1ns before the next posedge, then verify its actual count/tail
    # update. Never attach a post-edge record to the previous commit count.
    await FallingEdge(dut.rst)
    await ReadOnly()
    assert int(dut.clk.value) == 0 and int(dut.retire_count.value) == 0, 'observer missed reset release'
    previous_count = 0
    while not witness.done:
        await Timer(19, unit='ns')
        await ReadOnly()
        assert not int(dut.rst.value), 'reset during ROM handoff'
        before_count, before_cycle = int(dut.retire_count.value), int(dut.cycles.value)
        assert before_count == previous_count, 'unobserved commit between sampling windows'
        record = retire(dut) if int(dut.retire_valid.value) else None
        await RisingEdge(dut.clk)
        await ReadOnly()
        count, cycle = int(dut.retire_count.value), int(dut.cycles.value)
        assert not int(dut.rst.value), 'reset on ROM commit edge'
        assert cycle == before_cycle + 1, 'ROM observer clock phase mismatch'
        assert count == before_count + (record is not None), 'ROM commit count/valid phase mismatch'
        if record is not None:
            committed = int(dut.retire_tail.value) & ((1 << 64) - 1)
            assert committed == (record['pc'] << 32) | record['instruction'], 'ROM committed tail/record mismatch'
        witness.observe(cycle, count, record)
        previous_count = count
        if not witness.done:
            await FallingEdge(dut.clk)


async def prepare_rom(dut, text, pins, witness, observer):
    assert int(dut.boot_rom_enabled.value) == 1, 'ROM overlay disabled'
    bound = pins['handoff_max_cycles']

    def bounded():
        assert int(dut.cycles.value) < bound, 'ROM protocol cycle bound'

    async def prefix(expected):
        while len(text) < len(expected):
            bounded()
            await Timer(40_000, unit='ns')
        assert ''.join(text[:len(expected)]) == expected, 'ROM banner/ACK mismatch'

    async def send(payload):
        for byte in payload:
            bounded()
            await FallingEdge(dut.clk)
            dut.rx_byte.value = byte
            dut.rx_valid.value = 1
            await FallingEdge(dut.clk)
            dut.rx_valid.value = 0
            await Timer(40_000, unit='ns')

    await prefix(BANNER)
    await send(b'B' + struct.pack('<H', pins['divisor']))
    await prefix(BANNER + ACK)
    while int(dut.console_bit_clks.value) != pins['bit_clks']:
        bounded()
        await Timer(40_000, unit='ns')
    witness.arm(int(dut.cycles.value))
    await send(b'G' + struct.pack('<II', pins['entry'], pins['dtb']))
    await prefix(BANNER + ACK + ACK)
    await observer
    assert witness.done, 'missing public ROM jump witness'
    bounded()
    return protocol_end(text)


@cocotb.test()
async def canonical_rom_filesystem_shell(dut):
    images, manifest, image_pins = checked_image(os.environ.get('N2L_SHELL_IMAGES'))
    rom = os.environ.get('N2L_ROM_INPUTS')
    pins = checked_rom(rom, images, Path.cwd() / 'n2l_boot_rom.hex')
    limit = int(os.environ['DV_MAX_CYCLES'])
    assert int(os.environ['DV_CLOCK_HZ']) == image_pins['clock_hz'] == 25_000_000
    assert limit == image_pins['max_cycles'] == 300_000_000
    assert int(os.environ['DV_SEED']) == 85
    witness = HandoffWitness(pins)
    observer = cocotb.start_soon(observe_handoff(dut, witness))
    outcome = 'failed_or_cancelled'

    async def prepare(dut, text):
        return await prepare_rom(dut, text, pins, witness, observer)

    def final_check():
        checked_image(images)
        checked_rom(rom, images, Path.cwd() / 'n2l_boot_rom.hex')

    cocotb.log.info('ROM shell seed=85 clock=25000000 max_cycles=%d; byte UART, no bulk transfer or physical baud proof', limit)
    try:
        await shell_checks(dut, images, manifest, limit,
                           composition='canonical-ROM-N2L1-G-preloaded-SDRAM',
                           final_check=final_check, boot_prepare=prepare)
        outcome = 'passed'
    finally:
        observer.cancel()
        report = witness.report()
        report.update(shell_outcome=outcome, cycle=int(dut.cycles.value),
                      retirement_sampling='pre-edge record; post-edge count and committed tail checked',
                      rom_sha256=pins['rom_hex_sha256'],
                      memory_sha256=image_pins['memory_sha256'])
        (Path.cwd() / 'linux-shell.rom.json').write_text(json.dumps(report, indent=2) + '\n')
