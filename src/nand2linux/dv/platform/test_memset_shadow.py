"""Small synthetic public-commit stream; no Linux boot is needed."""
import json
import cocotb
from cocotb.triggers import Timer
from .memset_probe import CONFIG, decode_shadow


@cocotb.test()
async def shadow_commit_contract(dut):
    pins = json.loads(CONFIG.read_text())
    base = pins['entry_pc']
    cycle = count = 0

    async def step(*, valid=1, rd=0, data=0, write=0, pc=0, instruction=0, trap=0, reset=0):
        nonlocal cycle, count
        record = dict(rf_rd=rd, rf_data=data, rf_write_en=write, pc=pc,
                      instruction=instruction, trap=trap)
        dut.clk.value = 0; dut.rst.value = reset
        dut.cycles.value = cycle; dut.retire_count.value = count
        dut.retire_valid.value = valid
        for name, value in record.items():
            getattr(dut, name).value = value
        await Timer(20, unit='ns')
        dut.clk.value = 1
        await Timer(20, unit='ns')
        cycle = 0 if reset else cycle + 1
        count = 0 if reset else count + valid

    await step(reset=1, rd=13, data=99, write=1)
    assert int(dut.known.value) == 0 and int(dut.entry_seen.value) == 0
    assert int(dut.code_base.value) == base
    assert int(dut.code_end.value) == base + pins['code_bytes']
    await step(valid=0, rd=13, data=99, write=1, pc=base, instruction=0x00050293)
    await step(rd=13, data=99, write=0)
    await step(rd=0, data=99, write=1)
    assert int(dut.known.value) == 0 and int(dut.entry_seen.value) == 0
    for rd, data in [(1, 0xc0001234), (10, 0xc0800000), (11, 0), (12, 4096), (13, 0xc0801000)]:
        await step(rd=rd, data=data, write=1)
    await step(rd=5, data=0xc0800000, write=1, pc=base, instruction=0x00050293)
    assert int(dut.known.value) == 63
    assert int(dut.entry_known.value) == 15
    args = decode_shadow(int(dut.entry_registers.value), 15, ('ra', 'a0', 'a1', 'a2'))
    assert args == dict(ra=0xc0001234, a0=0xc0800000, a1=0, a2=4096)
    assert int(dut.entry_cycle.value) == cycle and int(dut.entry_count.value) == count
    assert ((int(dut.inside_registers.value) >> 32) & 0xffffffff) == 0xc0800000
    await step(rd=5, data=0xc0800080, write=1, pc=base + 0xec, instruction=0x08028293)
    assert ((int(dut.inside_registers.value) >> 32) & 0xffffffff) == 0xc0800080
    assert int(dut.inside_count.value) == count
    snapshot = int(dut.inside_registers.value)
    inside_cycle = int(dut.inside_cycle.value)
    for pc, trap in [(base + pins['code_bytes'], 0), (base - 4, 0), (base + 1, 0), (base, 1)]:
        await step(pc=pc, trap=trap)
        assert int(dut.inside_cycle.value) == inside_cycle
    await step(valid=0, rd=5, write=1, data=0xdeadbeef, pc=base)
    assert int(dut.inside_registers.value) == snapshot
    await step(rd=13, write=1, data=0)
    assert int(dut.known.value) == 63 and int(dut.registers.value) >> 160 == 0
    # Re-enter with a same-edge a0 write: entry operands remain old state,
    # while the separately labelled post-commit snapshot includes that write.
    await step(pc=base, instruction=0x00050293, rd=10, write=1, data=7)
    assert ((int(dut.entry_registers.value) >> 32) & 0xffffffff) == 0xc0800000
    assert ((int(dut.inside_registers.value) >> 64) & 0xffffffff) == 7
    await step(reset=1, rd=5, data=123, write=1, pc=base, instruction=0x00050293)
    assert int(dut.known.value) == 0 and int(dut.inside_known.value) == 0
    assert int(dut.entry_seen.value) == 0 and int(dut.inside_seen.value) == 0
    assert cycle < 128
