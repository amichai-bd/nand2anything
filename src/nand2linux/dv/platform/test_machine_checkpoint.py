"""Public-port machine vectors and compiled program, with an independent oracle."""
import os
import random

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from .compiled_checkpoint import compile_checkpoint
from .machine_model import Machine
from src.nand2doom.dv.core.rv32im_model import (
    encode_b, encode_csr, encode_i, encode_j, encode_r, encode_s, load_immediate,
)

NOP = 0x13
CSR = encode_csr


class Runner:
    def __init__(self, dut):
        self.dut = dut
        self.cycles = 0
        self.limit = int(os.environ['DV_MAX_CYCLES'])
        self.initialized = False
        assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000

    async def run(self, words, *, stop_pc=None, signature=None, bound=1500):
        from .linux_driver import initialize, load_words, retire, tail, host
        from dataclasses import replace
        dut = self.dut
        if not self.initialized:
            await initialize(dut)
            self.initialized = True
        machine = Machine(words)
        machine.cycles = 1  # first post-reset edge precedes the observation sample
        await load_words(dut, machine.memory)
        observed = []
        for cycle in range(bound):
            await RisingEdge(dut.clk)
            await ReadOnly()
            self.cycles += 1
            assert self.cycles <= self.limit
            wrote_cycle = False
            if int(dut.retire_valid.value):
                raw = retire(dut)
                expected = machine.step()
                # Successor PC is checked by the next retirement, independently
                # of pipeline timing. Trap value is checked by handler CSR reads.
                checks = {'pc':expected.pc, 'instruction':expected.instruction,
                          'rf_write_en':expected.rd_write, 'trap':expected.trap,
                          'mem_valid':expected.memory_valid}
                if expected.rd_write:
                    checks.update(rf_rd=expected.rd_address, rf_data=expected.rd_write_data)
                if expected.trap:
                    checks['trap_cause'] = expected.cause
                    checks['csr_write'] = 0
                else:
                    if expected.memory_valid:
                        checks.update(mem_write=expected.memory_write, mem_addr=expected.memory_address,
                                      mem_byte_en=expected.memory_write_mask or expected.memory_read_mask)
                        checks['mem_wdata' if expected.memory_write else 'mem_rdata'] = (
                            expected.memory_write_data if expected.memory_write else expected.memory_read_data)
                assert all(raw[k] == v for k,v in checks.items()), f'cycle={cycle} expected={checks} got={raw}'
                observed.append(expected)
                addr, f3, src = raw['instruction'] >> 20, (raw['instruction'] >> 12)&7, (raw['instruction'] >> 15)&31
                wrote_cycle = (raw['instruction'] & 127 == 0x73 and not raw['trap']
                               and addr in (0xb00,0xb80) and (f3 in (1,5) or src != 0))
                done = expected.pc == stop_pc or (signature is not None and expected.memory_write and expected.memory_address == 0x300)
                if done:
                    if signature is not None: assert raw['mem_wdata'] == signature
                    break
            if not wrote_cycle:
                machine.cycles = (machine.cycles + 1) & ((1 << 64)-1)
        else:
            raise AssertionError(f'timeout {bound} cycles pc={machine.pc:#x} tail={tail(dut)}')
        await launch_cpu_source(dut,halt=1)
        for _ in range(20):
            await RisingEdge(dut.clk)
            await ReadOnly()
            if int(dut.halted.value): break
        else: raise AssertionError('halt did not drain the pipeline')
        if signature is not None:
            assert (await host(dut,0x300))[1] == signature
        return observed


def terminated(words):
    return words + [encode_j(0, 0)], len(words) * 4


def trap_program(instruction, prefix=(), *, fetch_fault=False, mie=8):
    words = load_immediate(1, 0x203) + [CSR(0x305, 1, 1, 0),
        encode_i(mie, 0, 0, 1), CSR(0x300, 1, 1, 0)] + list(prefix)
    fault_pc = len(words) * 4
    words += [instruction, CSR(0x300, 0, 2, 9)]
    stop_pc = fault_pc + 4
    words += [NOP] * (128 - len(words))
    words += [CSR(0x300, 0, 2, 20), CSR(0x341, 0, 2, 21),
              CSR(0x342, 0, 2, 22), CSR(0x343, 0, 2, 23)]
    words += load_immediate(21, stop_pc) if fetch_fault else [encode_i(4, 21, 0, 21)]
    words += [CSR(0x341, 21, 1, 0), 0x30200073]
    return words, stop_pc


@cocotb.test(timeout_time=4, timeout_unit='ms')
async def machine_vectors(dut):
    seed = int(os.environ['DV_SEED'])
    cocotb.log.info('n2l machine vectors seed=%d', seed)
    run = Runner(dut)
    rng = random.Random(seed)
    boundary = [0, 1, 0xffffffff, 0x80000000, 0x7fffffff, 2, 0xfffffffb]
    pairs = [(a, b) for a in boundary for b in boundary]
    pairs += [(rng.getrandbits(32), rng.getrandbits(32)) for _ in range(32)]
    for start in range(0, len(pairs), 10):
        words = []
        batch = pairs[start:start+10]
        for a, b in batch:
            words += load_immediate(1, a) + load_immediate(2, b)
            words += [encode_r(1, 2, 1, op, 3+op) for op in range(8)]
            words += [encode_r(1, 2, 1, 0, 0)]  # x0 suppression
        words, pc = terminated(words)
        # All nine M instructions per pair may take 34 cycles in
        # the shared core's ordinary execution path; all observation oracles
        # and the aggregate watchdog remain unchanged.
        await run.run(words, stop_pc=pc, bound=1500 + 34 * 9 * len(batch))

    # Every CSR form: old-value result, new-value readback, zero index versus
    # a nonzero register containing zero, and destination/source aliasing.
    for f3 in (1, 2, 3, 5, 6, 7):
        for operand in (0, 3, 31):
            words = [encode_i(0x55, 0, 0, 1), CSR(0x340, 1, 1, 0)]
            words += load_immediate(2, operand)
            words += [CSR(0x340, 2 if f3 < 5 else operand, f3, 2),
                      CSR(0x340, 0, 2, 3), CSR(0x340, 0, 3, 0)]
            words, pc = terminated(words)
            await run.run(words, stop_pc=pc)
    words = [CSR(addr, 0, 2, 5) for addr in (0x300, 0x301, 0x305, 0x340, 0x341, 0x342, 0x343, 0xb00, 0xb80, 0xb02, 0xb82)]
    for addr in (0x300, 0x305, 0x341, 0x342, 0x343, 0xb00, 0xb80, 0xb02, 0xb82):
        words += load_immediate(1, 0xffffffff)
        words += [CSR(addr, 1, 1, 0), CSR(addr, 0, 2, 3), CSR(addr, 0, 5, 0), CSR(addr, 0, 2, 4)]
    # A zero-valued x1 still writes MINSTRET and suppresses that increment.
    words += [encode_i(0, 0, 0, 1), CSR(0xb02, 1, 2, 2), CSR(0xb02, 0, 2, 3),
              CSR(0xb82, 1, 3, 2), CSR(0xb02, 0, 2, 3)]
    words, pc = terminated(words)
    await run.run(words, stop_pc=pc)

    cases = [0, 0xffffffff, 0x73, 0x100073, CSR(0x777, 0, 2, 4),
             CSR(0xf11, 1, 2, 4), CSR(0xf11, 1, 3, 4), # read-only vendor ID: writes still trap
             CSR(0xf11, 0, 1, 0), CSR(0xf11, 0, 5, 0),
             CSR(0x340, 0, 4, 4), 0x30208073, 0x10508073, 0x0000200f,
             encode_i(2, 0, 2, 4, 3), encode_s(2, 4, 0, 2),
             encode_i(1024, 0, 2, 4, 3), encode_s(1024, 4, 0, 2),
             encode_j(2, 4), encode_b(2, 0, 0, 0), encode_i(2, 0, 0, 4, 0x67)]
    for instruction in cases:
        words, pc = trap_program(instruction, [encode_i(0, 0, 0, 1)])
        events = await run.run(words, stop_pc=pc)
        assert sum(x.trap for x in events) == 1
        assert events[-1].rd_write_data == 0x88
        assert any(x.instruction == 0x30200073 and x.next_pc == pc for x in events)
    words, pc = trap_program(encode_j(1024 - 20, 0), fetch_fault=True)
    await run.run(words, stop_pc=pc)
    words, pc = trap_program(0x73, mie=0)
    events = await run.run(words, stop_pc=pc)
    assert events[-1].rd_write_data == 0x80
    # MEPC WARL alignment is applied on write before MRET redirects.
    words, pc = terminated(load_immediate(2,0x1800) + [CSR(0x300,2,1,0), encode_i(27, 0, 0, 1), CSR(0x341, 1, 1, 0), 0x30200073])
    events = await run.run(words, stop_pc=pc)
    assert events[-2].next_pc == 24
    # Read-only CSR reads with the encoded zero source remain legal.
    words, pc = terminated([CSR(0x301, 0, f3, 3) for f3 in (2, 3, 6, 7)])
    await run.run(words, stop_pc=pc)

    # Fixed WARL MISA accepts writes but always reports the implemented ISA.
    for f3 in (1,2,3,5,6,7):
        words = load_immediate(1,0xffffffff) + [CSR(0x301,1,f3,2),CSR(0x301,0,2,3)]
        words,pc=terminated(words)
        await run.run(words,stop_pc=pc)
    # Reserved MPP=2 legalizes to U; legal MPP encodings survive writes.
    for mpp in (0,1,2,3):
        words=load_immediate(1,mpp << 11)+[CSR(0x300,1,1,0),CSR(0x300,0,2,2)]
        words,pc=terminated(words)
        await run.run(words,stop_pc=pc)

    # Store an instruction into the shared RAM, fence.i, then execute it. A
    # noncanonical fence.i proves reserved rd/rs1/imm bits are ignored/preserved.
    for fence in (0x100f, 0xfffF9f8f):
        replacement = encode_i(0x61, 0, 0, 5)
        words = load_immediate(1, replacement) + [encode_s(0x100, 1, 0, 2), fence, encode_j(0x100-16, 0)]
        assert len(words) == 5
        words += [NOP] * (64-len(words)) + [encode_i(0, 0, 0, 5)]
        events = await run.run(words, stop_pc=0x100)
        assert events[-1].instruction == replacement and events[-1].rd_write_data == 0x61
        assert any(x.instruction == fence and not x.rd_write for x in events)
    cocotb.log.info('machine vectors PASS: %d M operand pairs, cycles=%d', len(pairs), run.cycles)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def compiled_machine_checkpoint(dut):
    words = compile_checkpoint()
    cocotb.log.info('compiled machine checkpoint: %d words seed=%s', len(words), os.environ['DV_SEED'])
    run = Runner(dut)
    events = await run.run(words, signature=0x61c0ffee, bound=4000)
    traps = [item for item in events if item.trap]
    assert len(traps) == 1 and traps[0].cause == 11
    assert any(item.instruction == 0x30200073 and item.next_pc == traps[0].pc+4 for item in events)
    assert any(item.instruction == 0x100f for item in events)
    stores = {item.memory_address: item.memory_write_data for item in events if item.memory_write}
    assert [stores[a] for a in (0x304, 0x308, 0x30c, 0x310, 0x314, 0x318, 0x31c)] == [
        11, traps[0].pc, 0, 0xffffff47, 0xfffffff9, 0xfffffffe, 0x88]
    cocotb.log.info('compiled checkpoint PASS: signature=61c0ffee events=%d cycles=%d', len(events), run.cycles)
