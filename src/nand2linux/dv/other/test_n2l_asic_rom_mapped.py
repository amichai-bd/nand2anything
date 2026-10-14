"""Exhaustive image and directed clock behavior on the exact mapped ROM cone."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def exhaustive_contents_and_clock(dut):
    assert int(os.environ.get('DV_CLOCK_HZ', '25000000')) == 25000000
    assert int(os.environ.get('DV_MAX_CYCLES', '131585')) >= 131585
    words = [int(x, 16) for x in json.loads(Path(os.environ['MAPPED_ROM_EXPECTED']).read_text())]
    assert len(words) == 256
    previous = None
    observations = 0
    reads = 0
    covered = set()
    transitions = set()
    last_address = None

    def check(expected, phase, address):
        nonlocal observations
        actual = int(dut.read_data_o.value)
        assert actual == expected, (f'{phase} address={address:02x} read={reads} '
                                    f'expected={expected:032x} actual={actual:032x}')
        observations += 1

    dut.clk_i.value = 0
    dut.address_i.value = 0
    await Timer(10, unit='ns')
    dut.clk_i.value = 1
    await Timer(10, unit='ns')
    previous = words[0]
    last_address = 0
    check(previous, 'initial rising edge', 0)

    async def read(address):
        nonlocal previous, reads, last_address
        # Change the address while HIGH: only a rising edge may change output.
        dut.address_i.value = address
        await Timer(5, unit='ns')
        check(previous, 'high-phase hold', address)
        dut.clk_i.value = 0
        await Timer(5, unit='ns')
        check(previous, 'falling-edge hold', address)
        # Glitch/change all address bits while LOW, and then restore the sample.
        dut.address_i.value = address ^ 255
        await Timer(5, unit='ns')
        check(previous, 'low-phase alternate-address hold', address)
        dut.address_i.value = address
        await Timer(5, unit='ns')
        check(previous, 'low-phase sample-address hold', address)
        dut.clk_i.value = 1
        await Timer(20, unit='ns')
        reads += 1
        check(words[address], 'positive-edge read', address)
        previous = words[address]
        covered.add(address)
        transitions.add((last_address, address))
        last_address = address

    # Each address, changing on consecutive edges, including the padded tail.
    for address in range(256):
        await read(address)
    for address in reversed(range(256)):
        await read(address)
    # Every ordered address pair includes unchanged addresses and all 8-bit
    # transitions. The oracle never derives a word from the mapped netlist.
    for source in range(256):
        for destination in range(256):
            await read(source)
            await read(destination)
    assert covered == set(range(256))
    assert len(transitions) == 65536
    result = {'status': 'pass', 'distinct_words': len(covered), 'distinct_image_bits': 32768,
              'distinct_ordered_address_pairs': len(transitions), 'rising_edge_reads': reads,
              'full_word_observations': observations, 'clock_hz': 25000000,
              'clock_behavior': ['positive-edge read', 'high-phase hold', 'falling-edge hold',
                                 'low-phase alternate-address hold', 'low-phase sample-address hold'],
              'enable_reset_ports': 'none in original ROM interface',
              'scope': 'zero-delay exact mapped ROM cut-boundary; not full SoC boot/equivalence'}
    Path(os.environ['MAPPED_ROM_COVERAGE']).write_text(json.dumps(result, indent=2) + '\n')
    dut._log.info('MAPPED_ROM_PASS %s', json.dumps(result, sort_keys=True))
