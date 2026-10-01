"""Public pre-edge offers qualified by committed count/tail; no hidden signals."""
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.linux_driver import retire
from src.nand2linux.dv.platform.canonical_baremetal import check_commit


async def edge(dut,*,first=False,halt=None,command=None,address=0):
    if not first:await FallingEdge(dut.clk)
    if halt is not None:dut.halt.value=halt
    if command is not None:
        dut.host_cmd.value=command;dut.host_address.value=address
        dut.host_data.value=0;dut.host_mask.value=15
    await Timer(1,unit='ns');await ReadOnly()
    before=int(dut.retire_count.value);old_tail=int(dut.retire_tail.value)
    raw=retire(dut) if int(dut.retire_valid.value) else None
    cycle=int(dut.cycles.value)
    response=(int(dut.host_status.value),int(dut.host_read_data.value))
    if first:assert cycle==before==old_tail==0 and raw is None
    if int(dut.halted.value):assert raw is None
    await RisingEdge(dut.clk);await ReadOnly()
    after=int(dut.retire_count.value);new_tail=int(dut.retire_tail.value)
    assert int(dut.cycles.value)==cycle+1
    check_commit(before,after,old_tail,new_tail,raw)
    return dict(cycle=cycle+1,raw=raw,counts=[before,after],tails=[old_tail,new_tail],
                halted=int(dut.halted.value),response=response)
