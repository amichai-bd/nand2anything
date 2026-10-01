"""Focused cacheless platform checks before attempting external software.

`platform_register_checks` is the shared non-halt oracle (issue #102 C6 port):
the retained `platform_smoke` calls it with the default bounds, and the cached
SoC target `n2l_platform_registers` calls it with a start-up allowance
on the first fetch bound only. Every assertion value is the retained one.
"""
import cocotb
from cocotb.triggers import FallingEdge, Timer
from .linux_driver import initialize, load_words, until_pc, host
from .halt_checks import halt_regression

FORWARD_BOUND=100   # cycles for the four-instruction program to reach its loop (retained)
HALT_ACK_NS=800     # 20 cycles at 25 MHz for the resident loop to acknowledge halt (retained)
MTIME_GAP_NS=400    # 10 cycles between the two mtime reads (retained)
HOST_CALLS=10       # unmapped 1 + msip 3 + mtime 2 + SCR 2 + PLIC 2 public host operations

async def platform_register_checks(dut,*,startup=0):
    """Forwarding, unmapped-bus error, CLINT, 16550 and PLIC register paths through the
    public ports. `startup` extends only the first fetch bound (cold I-cache after an
    SDRAM power-up on the cached SoC); every expected value is unchanged."""
    # RV32 architectural addi, dependency forwarding, and a stable jump loop.
    await load_words(dut,[0x00700093,0x00908113,0x002081b3,0x0000006f])
    records=await until_pc(dut,0x8000000c,FORWARD_BOUND+startup)
    assert [(r['pc'],r['rf_rd'],r['rf_data']) for r in records[:3]]==[
        (0x80000000,1,7),(0x80000004,2,16),(0x80000008,3,23)]
    assert not any(r['trap'] for r in records)
    await FallingEdge(dut.clk);dut.halt.value=1
    await Timer(HALT_ACK_NS,unit='ns');assert int(dut.halted.value)
    # Device windows and unmapped errors, observed through the public bus.
    assert (await host(dut,0x40000000))[0]==2
    assert (await host(dut,0x02000000,1))[0]==1
    assert (await host(dut,0x02000000))[1]==1
    await host(dut,0x02000000,0)
    t0=(await host(dut,0x0200bff8))[1]
    await Timer(MTIME_GAP_NS,unit='ns')
    t1=(await host(dut,0x0200bff8))[1]
    assert t1-t0>=10
    await host(dut,0x10000007,0x5a,1)
    # Host returns raw aligned lanes; SCR occupies lane 3 of the register word.
    assert (await host(dut,0x10000007,mask=1))[1]>>24==0x5a
    await host(dut,0x0c000004,3)
    assert (await host(dut,0x0c000004))[1]==3
    cocotb.log.info('platform arithmetic/forwarding, map errors, CLINT, PLIC, 16550 PASS')

@cocotb.test()
async def platform_smoke(dut):
    await initialize(dut)
    await platform_register_checks(dut)
    await halt_regression(dut)
    cocotb.log.info('halt/resume architectural equivalence: 117 variants PASS')
