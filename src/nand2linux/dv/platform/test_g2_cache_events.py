"""G2 first slice: two images, actual cached SoC and public SDRAM pins only."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .g2_events import BASE, Pins, apply_store, check_write, load_value, one_retirement, read_window
from .g2_programs import (ALLOCATE, ATOMIC, DATA, DIRTY, LEAF_PTE, ROOT_PTE,
                          TRANSLATED, VIRTUAL, program_a, program_b)
from .linux_driver import initialize, load_words, retire
from .test_linux_extensions import compile_program


def memory_image(words):
    return {BASE + 4 * i + b: (word >> (8 * b)) & 255
            for i, word in enumerate(words) for b in range(4)}


def require_load(record, address, size, value):
    """A matching stale payload is not evidence of a committed load."""
    assert record['rf_write_en'] and record['mem_valid'] and not record['mem_write']
    assert record['mem_addr'] == address
    # Retire carries the unshifted access-size mask; the LS word adapter
    # separately shifts mask/data onto physical bus lanes using address[1:0].
    assert record['mem_byte_en'] == (1 << size) - 1
    assert record['rf_data'] == value


def check_a(records, pins, tx, symbols, words, effects):
    memory = memory_image(words)
    cold, r = one_retirement(records, symbols['cold'])
    require_load(r, DATA, 4, load_value(memory, DATA, 4))
    read_window(pins.reads, DATA, -1, cold)
    warm, r = one_retirement(records, symbols['warm'])
    require_load(r, DATA, 4, load_value(memory, DATA, 4))
    read_window(pins.reads, DATA, cold, warm, count=0)
    last = warm
    for name, kind, address, size, value in effects:
        cycle, r = one_retirement(records, symbols[name])
        assert cycle > last
        last = cycle
        assert r['mem_valid'] and r['mem_addr'] == address
        if kind == 'store':
            assert r['mem_write']
            mask = (1 << size) - 1
            assert r['mem_byte_en'] == mask
            assert r['mem_wdata'] == value, (name, r)
            apply_store(memory, address, size, value)
        else:
            require_load(r, address, size, load_value(memory, address, size, kind == 'load_signed'))
    fourth = one_retirement(records, symbols['dirty_3'])[0]
    evict = one_retirement(records, symbols['evict'])[0]
    read_window(pins.reads, ALLOCATE, fourth, evict)
    # Posted victims may drain after the allocation load retires. Bound each
    # physical witness by its own named reload, not by the earlier allocation.
    candidates = [w for w in pins.writes if BASE + w['offset'] in DIRTY and
                  fourth < w['cycle'] < one_retirement(records, symbols[
                      'reload_' + str(DIRTY.index(BASE + w['offset']))])[0]]
    assert candidates, 'no completed dirty candidate burst'
    for victim in candidates:
        check_write(victim, memory)
        reload_name = 'reload_' + str(DIRTY.index(BASE + victim['offset']))
        reloaded = one_retirement(records, symbols[reload_name])[0]
        read_window(pins.reads, BASE + victim['offset'], victim['precharge'], reloaded)
    assert [byte for _, byte in tx] == [65, 66], tx
    assert cold < tx[0][0] < tx[1][0] and reloaded < tx[1][0]
    for name, byte in (('uart_a', 65), ('uart_b', 66)):
        _, r = one_retirement(records, symbols[name])
        assert r['mem_valid'] and r['mem_write'] and r['mem_addr'] == 0x10000000
        assert r['mem_byte_en'] == 1 and r['mem_wdata'] & 255 == byte
    stored, r = one_retirement(records, symbols['scratch_store'])
    assert r['mem_valid'] and r['mem_write'] and r['mem_addr'] == 0x10000007
    assert r['mem_byte_en'] == 1 and r['mem_wdata'] == 165
    loaded, r = one_retirement(records, symbols['scratch_load'])
    assert stored < loaded
    require_load(r, 0x10000007, 1, 165)
    return dict(cold_cycle=cold, warm_cycle=warm, dirty_write=candidates[0],
                dirty_writes=candidates, uart=tx)


def check_b(records, pins, symbols):
    cycles = []
    for name, value in (('atomic_add', 7), ('atomic_lr', 16), ('atomic_sc', 0),
                         ('atomic_load', 27), ('translated', 0x76543210),
                         ('translated_again', 0x76543210)):
        cycle, r = one_retirement(records, symbols[name])
        assert r['rf_write_en'] and r['rf_data'] == value, (name, r)
        cycles.append(cycle)
    assert cycles == sorted(set(cycles))
    for name, address, value in (('atomic_lr', ATOMIC, 16), ('atomic_load', ATOMIC, 27),
                                 ('translated', VIRTUAL, 0x76543210),
                                 ('translated_again', VIRTUAL, 0x76543210)):
        require_load(one_retirement(records, symbols[name])[1], address, 4, value)
    read_window(pins.reads, ATOMIC, -1, cycles[0])
    for name, value in (('atomic_add', 16), ('atomic_sc', 27)):
        _, effect = one_retirement(records, symbols[name])
        assert effect['mem_valid'] and effect['mem_write'] and effect['mem_addr'] == ATOMIC
        assert effect['mem_byte_en'] == 15 and effect['mem_wdata'] == value
    # Data-only MPRV/S Sv32 access: code remains in M-mode physical addressing,
    # so instruction walks cannot masquerade as the named PTE/data reads.
    root = read_window(pins.reads, ROOT_PTE, cycles[3], cycles[4])[0]
    leaf = read_window(pins.reads, LEAF_PTE, root[0], cycles[4])[0]
    data = read_window(pins.reads, TRANSLATED, leaf[0], cycles[4])[0]
    return dict(atomic_cold_before=cycles[0], pte_and_data_reads=[root, leaf, data],
                repeated_load_not_claimed_tlb_hit=True)


async def execute(dut, words, stop):
    await load_words(dut, words)
    pins = Pins()
    records, tx = [], []
    # 24990 + bounded initialization/image-load overhead <25000 per image.
    for cycle in range(24990):
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        await ReadOnly()
        assert int(dut.sdram_pin_clock.value) == 1
        pins.sample(cycle, int(dut.sdram_pin_command.value),
                    int(dut.sdram_pin_bank.value), int(dut.sdram_pin_address.value),
                    int(dut.sdram_pin_data.value), int(dut.sdram_pin_mask.value),
                    selected=bool(int(dut.sdram_pin_cke.value)) and not int(dut.sdram_pin_cs_n.value),
                    event_count=int(dut.sdram_event_count.value))
        before = int(dut.retire_count.value)
        record = retire(dut) if int(dut.retire_valid.value) else None
        if int(dut.tx_valid.value):
            tx.append((cycle, int(dut.tx_byte.value)))
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.retire_count.value) == before + (record is not None)
        if record is not None:
            assert not record['trap'], record
            records.append((cycle, record))
            if record['pc'] == stop:
                signatures = [r for _, r in records if r['mem_valid'] and r['mem_write']
                              and r['mem_addr'] == 0x80003000]
                assert len(signatures) == 1 and signatures[0]['mem_wdata'] == 0x600d0060
                assert pins.pending is None, 'stop before write completion'
                return records, pins, tx
    raise AssertionError('G2 program exceeded25000-cycle image allowance')


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def canonical_cache_events(dut):
    assert int(os.environ['DV_MAX_CYCLES']) == 50000
    assert int(os.environ['DV_CLOCK_HZ']) == 25000000
    assert int(os.environ['DV_SEED']) == 85
    await initialize(dut)
    original = Path.cwd()
    evidence = []
    for label in ('cache', 'atomic_pte'):
        directory = original / label
        directory.mkdir()  # independent compiler artifacts; never overwrite A
        os.chdir(directory)
        try:
            if label == 'cache':
                source, names, effects = program_a()
            else:
                source, names = program_b()
            words, stop, symbols = compile_program(source, names, strict_log=directory / 'compiler.log')
            assert max(symbols.values()) < BASE + 0x400, 'code overlaps dedicated data'
            records, pins, tx = await execute(dut, words, stop)
            (directory / 'observed.json').write_text(json.dumps(dict(reads=pins.reads,
                writes=pins.writes, retirements=records, uart=tx), indent=2) + '\n')
            result = (check_a(records, pins, tx, symbols, words, effects) if label == 'cache'
                      else check_b(records, pins, symbols))
            (directory / 'witness.json').write_text(json.dumps(dict(result=result, reads=pins.reads,
                writes=pins.writes, retirements=records, uart=tx), indent=2) + '\n')
            evidence.append(result)
        finally:
            os.chdir(original)
    assert len(evidence) == 2
    dut._log.info('G2 cache events PASS: two images; byte lanes, BL4 write, MMIO, cold atomic/PTE')
