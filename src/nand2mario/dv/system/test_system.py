"""First n2m_system smoke: a locally built program runs out of RTL memory with
the real timebase, every retirement matches the independent CPU oracle over
the Python memory map, and the final WRAM/HRAM signature is exact."""
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from ..core.cpu_model import CPU
from ..core.test_cpu import unpack
from ..memory.memory_model import GameBoyMemory

CLOCK_PERIOD_NS = 40
MACHINE_CYCLE_EDGES = 390625 / 16384   # exact 25 MHz / 1,048,576 Hz ratio
INSTRUCTION_BOUND = 1200


def compare_signature(observed, expected, label):
    """Exact byte comparison with the first mismatch reported."""
    assert len(observed) == len(expected), (label, len(observed), len(expected))
    for offset, (got, want) in enumerate(zip(observed, expected)):
        assert got == want, f'{label}[{offset:04x}] observed {got:02x} expected {want:02x}'


def load_image():
    root = Path(__file__).resolve().parents[4]
    image_arg = os.environ.get('N2M_SYSTEM_IMAGE')
    assert image_arg, 'set N2M_SYSTEM_IMAGE to the locally built system program'
    image = (root / image_arg).resolve()
    assert image.is_relative_to(root / 'workdir') and image.is_file(), 'image must exist below repository workdir'
    data = image.read_bytes()
    assert len(data) == 32768, 'the direct-entry image is exactly 32 KiB'
    return data


def store_bytes(array):
    return bytes(int(array[index].value) for index in range(len(array)))


def defined_signature(observed, memory, name):
    """The program-defined bytes of one store as observed/expected byte strings."""
    pairs = memory.defined_bytes(name)
    return bytes(observed[offset] for offset, _ in pairs), bytes(value for _, value in pairs)


def power_up(dut, rng):
    """Stores have no power-up value: fill them with seeded nonzero garbage
    through the simulator before the first edge, so only bytes the program
    defines can match the oracle."""
    for store in (dut.u_memory.u_rom, dut.u_memory.u_vram, dut.u_memory.u_wram,
                  dut.u_memory.u_oam, dut.u_memory.u_hram):
        for index in range(len(store.memory)):
            store.memory[index].value = rng.randrange(1, 256)


@cocotb.test(timeout_time=20, timeout_unit='ms')
async def system_smoke(dut):
    seed = int(os.environ['DV_SEED'])
    bound = int(os.environ['DV_MAX_CYCLES'])
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    cocotb.log.info('n2m_system smoke seed=%d (directed) bound=%d', seed, bound)
    image = load_image()
    cycles = 0
    power_up(dut, random.Random(seed))

    dut.reset_i.value = 1
    dut.rom_load_write_i.value = 0
    dut.rom_load_address_i.value = 0
    dut.rom_load_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit='ns').start())
    await RisingEdge(dut.clk_i)

    # Preload the ROM through the load port while the system is in reset.
    for address, byte in enumerate(image):
        await FallingEdge(dut.clk_i)
        dut.rom_load_write_i.value = 1
        dut.rom_load_address_i.value = address
        dut.rom_load_data_i.value = byte
        await RisingEdge(dut.clk_i)
        cycles += 1
    await FallingEdge(dut.clk_i)
    dut.rom_load_write_i.value = 0
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0

    memory = GameBoyMemory(image)   # strict: the oracle may not read an undefined byte
    model = CPU(mem=memory)
    retirements, machine_cycles = 0, 0
    first_edge = last_edge = None
    halted = False
    while not halted:
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        cycles += 1
        assert cycles <= bound, f'finite bound exceeded after {retirements} retirements'
        assert not int(dut.fault_o.value), 'unexpected bus fault'
        assert not int(dut.locked_o.value), 'unexpected illegal-opcode lock'
        assert not int(dut.stopped_o.value), 'unexpected STOP'
        record = unpack(int(dut.retirement_o.value))
        if not record['valid']:
            continue
        expected, instruction_cycles, _ = model.step()
        mismatch = {k: (record[k], v) for k, v in expected.items() if record[k] != v}
        assert not mismatch, (f'retirement {retirements} pc={expected["pc_before"]:04x}', mismatch)
        retirements += 1
        assert retirements <= INSTRUCTION_BOUND, 'program did not halt within the instruction bound'
        if first_edge is None:
            first_edge = cycles
        else:
            machine_cycles += instruction_cycles
        last_edge = cycles
        halted = bool(record['halted'])
    for _ in range(4):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
    assert int(dut.halted_o.value) == 1, 'CPU must report HALT after the halting retirement'

    # Composed timing: retirement spacing follows the real 23/24-edge
    # machine-cycle cadence with no memory stalls (one cycle of latency fits).
    expected_edges = machine_cycles * MACHINE_CYCLE_EDGES
    observed_edges = last_edge - first_edge
    assert abs(observed_edges - expected_edges) < MACHINE_CYCLE_EDGES, (
        f'edges between first and last retirement {observed_edges} expected about {expected_edges:.1f}')

    # Exact memory signature: every byte the program defined, read back from
    # the RTL stores. Bytes the program never wrote have no expected value.
    stores = {'wram': dut.u_memory.u_wram.memory, 'hram': dut.u_memory.u_hram.memory,
              'vram': dut.u_memory.u_vram.memory, 'oam': dut.u_memory.u_oam.memory}
    signatures = {}
    for name, array in stores.items():
        observed, expected = defined_signature(store_bytes(array), memory, name)
        compare_signature(observed, expected, name.upper())
        signatures[name] = (observed, expected)
    assert int(dut.u_memory.interrupt_enable_o.value) == memory.interrupt_enable()
    assert len(signatures['wram'][0]) >= 16 and len(signatures['hram'][0]) == 127, (
        'the program must define a WRAM signature and every HRAM byte')

    # Negative control: the signature comparison rejects a single flipped byte.
    corrupted = bytearray(signatures['wram'][1])
    corrupted[0] ^= 0x01
    try:
        compare_signature(signatures['wram'][0], bytes(corrupted), 'WRAM-negative')
    except AssertionError:
        pass
    else:
        raise AssertionError('signature comparison accepted a corrupted expectation')
    cocotb.log.info('n2m_system smoke passed: retirements=%d machine_cycles=%d edges=%d total_cycles=%d',
                    retirements, machine_cycles, observed_edges, cycles)
    cocotb.log.info('defined signature bytes: %s', {k: len(v[0]) for k, v in signatures.items()})
