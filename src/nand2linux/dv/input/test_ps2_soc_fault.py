"""PS/2 window through the whole canonical SoC: precise faults before any request.

Runs on n2l_halt_fixture (the unchanged n2l_soc over the pin-level SDRAM model, public
ports only, PS/2 pins idle) with a literal-word RV32IMA program, so no toolchain is
needed. The program installs a trap handler that skips the faulting instruction and
then performs every illegal shape of the input/HAS.md "Outer adapter" contract against
the PS/2 window; the retire record must show exactly the expected mcause sequence and
the legal word accesses must retire without a trap with the expected values. Registry
target n2l_ps2_soc_fault (seed 85, 25 MHz).
"""
import importlib.util
import os
import re
import unittest
from pathlib import Path

from src.nand2linux.dv.input.ps2_bus_model import BASE, CONTROL, DATA, SIZE, STATUS, access_legal, expected_cause

ROOT = Path(__file__).resolve().parents[4]
CLOCK_NS = 40
STARTUP_MARGIN_CYCLES = 1500   # the halt regression's fixed allowance after the SDRAM power-up
PROGRAM_BOUND = 3000           # 30 instructions, 10 traps, cold caches over the SDRAM model
LOAD_OVERHEAD_CYCLES = 8
STOP_PC = 0x8000_0058
HANDLER_PC = 0x8000_0060
CSR_MTVEC, CSR_MEPC = 0x305, 0x341
X0, T0, T1, A0, A1, A2, A3, A4, A5, A6, A7 = 0, 5, 6, 10, 11, 12, 13, 14, 15, 16, 17
# First word above the PS/2 (+0x000), warm-reset (+0x100) and mailbox (+0x200, hostbridge/HAS.md)
# windows: genuinely unmapped on the n2l platform, so a load there is an access fault (mcause 5).
UNMAPPED_OFFSET = 0x300


def n2l_regions_containing(address):
    """Names of the canonical (non-legacy) cfg/memory_map.yaml regions that contain `address`."""
    from src.nand2linux.tools.tests.test_memory_map_regions import extent, load_regions
    return [r['name'] for r in load_regions()
            if r.get('platform') != 'legacy' and extent(r)[0] <= address < extent(r)[1]]


def sdram_powerup_cycles():
    text = (ROOT / 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
    match = re.search(r'localparam int SDRAM_POWERUP_CYCLES\s*=\s*(\d+)\s*;', text)
    if match is None:
        raise AssertionError('SDRAM_POWERUP_CYCLES not found in n2l_sdram_pkg.sv')
    return int(match.group(1))


def cycle_budget(startup):
    return startup + PROGRAM_BOUND + LOAD_OVERHEAD_CYCLES


# --- A minimal RV32 encoder for the handful of shapes the program needs ------------
def _s(value, bits):
    value &= (1 << bits) - 1
    return value


def i_type(opcode, rd, funct3, rs1, imm):
    return (_s(imm, 12) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def s_type(opcode, funct3, rs1, rs2, imm):
    imm = _s(imm, 12)
    return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | ((imm & 0x1f) << 7) | opcode


def u_type(opcode, rd, imm20):
    return (_s(imm20, 20) << 12) | (rd << 7) | opcode


def lui(rd, imm20): return u_type(0x37, rd, imm20)
def auipc(rd, imm20): return u_type(0x17, rd, imm20)
def addi(rd, rs1, imm): return i_type(0x13, rd, 0, rs1, imm)
def lb(rd, rs1, imm): return i_type(0x03, rd, 0, rs1, imm)
def lh(rd, rs1, imm): return i_type(0x03, rd, 1, rs1, imm)
def lw(rd, rs1, imm): return i_type(0x03, rd, 2, rs1, imm)
def sb(rs1, rs2, imm): return s_type(0x23, 0, rs1, rs2, imm)
def sw(rs1, rs2, imm): return s_type(0x23, 2, rs1, rs2, imm)
def csrrw(rd, csr, rs1): return i_type(0x73, rd, 1, rs1, csr)
def csrrs(rd, csr, rs1): return i_type(0x73, rd, 2, rs1, csr)
def jal(rd, imm):
    imm = _s(imm, 21)
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3ff) << 21) | (((imm >> 11) & 1) << 20) | (((imm >> 12) & 0xff) << 12) | (rd << 7) | 0x6f
def amoswap_w(rd, rs2, rs1): return (0b00001 << 27) | (rs2 << 20) | (rs1 << 15) | (2 << 12) | (rd << 7) | 0x2f
MRET = 0x3020_0073
NOP = addi(X0, X0, 0)


def program():
    """(words, expected trap causes in retire order, {pc: expected rf_data of a legal load})."""
    words = [
        lui(A0, 0x20000),                    # 00 a0 = PS/2 window base
        auipc(T0, 0),                        # 04 t0 = 0x80000004
        addi(T0, T0, HANDLER_PC - 0x8000_0004),  # 08 t0 = handler
        csrrw(X0, CSR_MTVEC, T0),            # 0c
        lw(A1, A0, STATUS),                  # 10 legal: STATUS -> 2 (empty)
        addi(A2, X0, 1),                     # 14
        sw(A0, A2, CONTROL),                 # 18 legal: CONTROL = enable
        lw(A3, A0, CONTROL),                 # 1c legal: -> 1
        lb(A4, A0, DATA),                    # 20 byte load: 5
        lh(A4, A0, STATUS),                  # 24 halfword load: 5
        lw(A4, A0, DATA + 1),                # 28 misaligned word: 4 (misalignment first)
        sw(A0, A2, DATA),                    # 2c word store to DATA: 7
        sb(A0, A2, CONTROL),                 # 30 byte store to CONTROL: 7
        addi(A5, X0, 8),                     # 34
        sw(A0, A5, CONTROL),                 # 38 reserved bit: 7
        lw(A4, A0, 0x58),                    # 3c unknown offset inside the window: 5
        addi(A6, A0, CONTROL),               # 40
        amoswap_w(A4, A2, A6),               # 44 AMO on CONTROL: 7
        lw(A4, A0, DATA),                    # 48 legal: DATA empty -> 0
        lw(A7, A0, UNMAPPED_OFFSET),         # 4c beyond PS2, warm AND mailbox windows: 5
        lw(A7, A0, SIZE - 4),                # 50 last word of the window, not a register: 5
        lw(A7, A0, SIZE),                    # 54 legal warm CAPABILITY, not a PS2 pop
        jal(X0, 0),                          # 58 stop
        NOP,                                # 5c
        csrrs(T1, CSR_MEPC, X0),             # 60 handler: mepc += 4; mret
        addi(T1, T1, 4),                     # 64
        csrrw(X0, CSR_MEPC, T1),             # 68
        MRET,                                # 6c
    ]
    assert words[0x58 // 4] == jal(X0, 0) and words[HANDLER_PC - 0x8000_0000 >> 2] == csrrs(T1, CSR_MEPC, X0)
    traps = [expected_cause(BASE + DATA), expected_cause(BASE + STATUS), expected_cause(BASE + DATA + 1, misaligned_width=4),
             expected_cause(BASE + DATA, write=True), expected_cause(BASE + CONTROL, write=True),
             expected_cause(BASE + CONTROL, write=True), expected_cause(BASE + 0x58),
             expected_cause(BASE + CONTROL, write=True), 5, expected_cause(BASE + SIZE - 4)]
    assert not n2l_regions_containing(BASE + UNMAPPED_OFFSET), n2l_regions_containing(BASE + UNMAPPED_OFFSET)
    legal = {0x8000_0010: 2, 0x8000_001c: 1, 0x8000_0048: 0, 0x8000_0054: 0x57520100}
    return words, traps, legal


@unittest.skipUnless(importlib.util.find_spec('yaml'), 'PyYAML not installed')
class ProgramTests(unittest.TestCase):
    def test_encodings(self):
        self.assertEqual(lui(A0, 0x20000), 0x2000_0537)
        self.assertEqual(lw(A1, A0, STATUS), 0x0505_2583)
        self.assertEqual(sw(A0, A2, CONTROL), 0x04c5_2a23)
        self.assertEqual(lb(A4, A0, DATA), 0x04c5_0703)
        self.assertEqual(csrrw(X0, CSR_MTVEC, T0), 0x3052_9073)
        self.assertEqual(csrrs(T1, CSR_MEPC, X0), 0x3410_2373)
        self.assertEqual(jal(X0, 0), 0x0000_006f)
        self.assertEqual(amoswap_w(A4, A2, A6), 0x08c8_272f)
        self.assertEqual(MRET, 0x3020_0073)

    def test_every_illegal_shape_is_illegal_and_every_legal_one_legal(self):
        words, traps, legal = program()
        self.assertEqual(len(traps), 10)
        self.assertEqual(traps, [5, 5, 4, 7, 7, 7, 5, 7, 5, 5])
        self.assertTrue(access_legal(BASE + STATUS) and access_legal(BASE + CONTROL, write=True, wr_data=1)
                        and access_legal(BASE + DATA))
        self.assertFalse(access_legal(BASE + DATA, word=False) or access_legal(BASE + DATA + 1)
                         or access_legal(BASE + DATA, write=True, wr_data=1)
                         or access_legal(BASE + CONTROL, write=True, wr_data=8)
                         or access_legal(BASE + 0x58) or access_legal(BASE + CONTROL, atomic=True)
                         or access_legal(BASE + SIZE - 4))
        self.assertEqual(len(words), (HANDLER_PC - 0x8000_0000) // 4 + 4)
        self.assertEqual(sorted(legal), [0x8000_0010, 0x8000_001c, 0x8000_0048, 0x8000_0054])
        self.assertEqual(words[0x4c//4], lw(A7,A0,0x300))
        self.assertEqual(words[0x54//4], lw(A7,A0,0x100))

    def test_unmapped_probe_is_outside_every_n2l_region(self):
        # 0x2000_0200 is the mailbox (CAPABILITY reads 0x4d420100, no fault); the probe must
        # stay outside every canonical window so the expected mcause 5 is architectural.
        self.assertEqual(n2l_regions_containing(BASE + 0x200), ['n2l_mailbox'])
        self.assertEqual(n2l_regions_containing(BASE + 0x100), ['n2l_warm_reset'])
        self.assertEqual(n2l_regions_containing(BASE + UNMAPPED_OFFSET), [])

    def test_budget_terms(self):
        self.assertEqual(cycle_budget(sdram_powerup_cycles() + STARTUP_MARGIN_CYCLES), 5000 + 1500 + 3000 + 8)


try:
    import cocotb
except ImportError:
    cocotb = None

if cocotb is not None:
    @cocotb.test()
    async def ps2_soc_fault(dut):
        from cocotb.triggers import Timer
        from src.nand2linux.dv.platform.linux_driver import initialize, load_words
        from .software_console_driver import edge
        seed = int(os.environ.get('DV_SEED', '85'))
        limit = int(os.environ['DV_MAX_CYCLES'])
        startup = sdram_powerup_cycles() + STARTUP_MARGIN_CYCLES
        budget = cycle_budget(startup)
        dut._log.info('seed=%d startup=%d program_bound=%d load_overhead=%d budget=%d max_cycles=%d clock=%dns',
                      seed, startup, PROGRAM_BOUND, LOAD_OVERHEAD_CYCLES, budget, limit, CLOCK_NS)
        assert limit == budget, (limit, budget)

        async def watchdog():
            await Timer(limit * CLOCK_NS, unit='ns')
            raise AssertionError(f'ps2 soc fault whole-test cycle watchdog ({limit} cycles)')

        timer=cocotb.start_soon(watchdog())
        await initialize(dut)
        words, traps, legal = program()
        await load_words(dut, words)
        records=[]
        try:
            for cycle in range(startup+PROGRAM_BOUND):
                sample=await edge(dut,first=cycle==0)
                if sample['raw'] is not None:
                    records.append(sample['raw'])
                    if sample['raw']['pc']==STOP_PC:break
            else:raise AssertionError('PS2 precise-fault completion bound')
        finally:timer.cancel()
        observed = [r['trap_cause'] for r in records if r['trap']]
        dut._log.info('trap record: %s', [(hex(r['pc']), r['trap_cause']) for r in records if r['trap']])
        assert observed == traps, f'trap causes observed {observed} expected {traps}'
        trapped_pcs = [r['pc'] for r in records if r['trap']]
        assert trapped_pcs == [0x8000_0020, 0x8000_0024, 0x8000_0028, 0x8000_002c, 0x8000_0030, 0x8000_0038,
                               0x8000_003c, 0x8000_0044, 0x8000_004c, 0x8000_0050], [hex(p) for p in trapped_pcs]
        for pc, value in legal.items():
            hits = [r for r in records if r['pc'] == pc and not r['trap']]
            assert len(hits) == 1 and hits[0]['rf_write_en'] and hits[0]['rf_data'] == value, (hex(pc), hits)
            assert hits[0]['rf_rd']==(words[(pc-0x80000000)//4]>>7)&31
        # No PS/2 request was ever issued for an illegal shape: every trapping record carries no
        # memory transaction, and the three legal accesses carry exactly one word each
        assert not any(r['mem_valid'] for r in records if r['trap'])
        legal_mem = [r for r in records if r['mem_valid'] and BASE <= r['mem_addr'] < BASE + SIZE]
        assert [r['mem_addr'] for r in legal_mem] == [BASE + STATUS, BASE + CONTROL, BASE + CONTROL, BASE + DATA]
        assert all(r['mem_byte_en'] == 0xf for r in legal_mem)
        warm=[r for r in records if r['mem_valid'] and r['mem_addr']==BASE+SIZE]
        assert len(warm)==1 and not warm[0]['mem_write'] and warm[0]['mem_byte_en']==15
        assert warm[0]['mem_rdata']==0x57520100
        assert all(r['instruction']==words[(r['pc']-0x80000000)//4] for r in records)
        cocotb.log.info('PS2 window precise faults (%s) and legal word accesses PASS on the canonical SoC', traps)


if __name__ == '__main__':
    unittest.main()
