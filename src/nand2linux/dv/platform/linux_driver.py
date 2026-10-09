"""Public simulation ports, firmware loading, and architectural retire decoding."""
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from .cpu_source import install as install_cpu_source, launch as launch_cpu_source

FIELDS = [('pc',32),('instruction',32),('rf_write_en',1),('rf_rd',5),('rf_data',32),
          ('mem_valid',1),('mem_write',1),('mem_addr',32),('mem_wdata',32),('mem_rdata',32),
          ('mem_byte_en',4),('csr_valid',1),('csr_write',1),('csr_addr',12),('csr_rdata',32),
          ('csr_wdata',32),('trap',1),('trap_cause',32),('priv',2)]


def retire(dut):
    value=int(dut.retire.value); result={}
    for name,width in reversed(FIELDS):
        result[name]=value & ((1<<width)-1);value >>= width
    assert value==0
    return result


def tail(dut):
    value=int(dut.retire_tail.value)
    return [f'{(value>>(i*64+32))&0xffffffff:08x}:{(value>>(i*64))&0xffffffff:08x}' for i in reversed(range(32))]


async def initialize(dut):
    install_cpu_source(dut)
    dut.rst.value=1;dut.halt.value=1
    dut.rx_valid.value=0;dut.rx_byte.value=0
    dut.host_cmd.value=0;dut.host_address.value=0;dut.host_data.value=0;dut.host_mask.value=15
    dut.image_load.value=0;dut.image_path.value=0
    await Timer(100,unit='ns')


async def load_hex(dut,path):
    path=Path(path).resolve()
    assert path.is_file() and len(str(path).encode())<=512
    await FallingEdge(dut.clk)
    dut.rst.value=1;dut.halt.value=1
    install_cpu_source(dut)
    dut.image_path.value=int.from_bytes(str(path).encode(),'big');dut.image_load.value=1
    await RisingEdge(dut.clk);await ReadOnly()
    assert int(dut.image_loaded.value)==1
    await FallingEdge(dut.clk);dut.image_load.value=0
    await RisingEdge(dut.clk)
    # Launch resume at this CPU edge while cold abort still prohibits work;
    # retain the original reset-deasserting falling edge and zero mcycle origin.
    await launch_cpu_source(dut,halt=0)
    await FallingEdge(dut.clk)
    dut.rst.value=0


async def load_words(dut,words):
    path=Path.cwd()/'program.hex'
    path.write_text('@0\n'+''.join(f'{w:08x}\n' for w in words))
    await load_hex(dut,path)


async def host(dut,address,data=None,mask=15):
    await launch_cpu_source(dut,host_address=address,host_data=0 if data is None else data,
                            host_mask=mask,host_cmd=1 if data is None else 2)
    await RisingEdge(dut.clk);await ReadOnly()
    # Responses to a request are registered; raw RAM read has its own DONE pulse.
    value=int(dut.host_read_data.value);status=int(dut.host_status.value)
    await launch_cpu_source(dut,host_cmd=0)
    if status==0:
        await RisingEdge(dut.clk);await ReadOnly()
        value=int(dut.host_read_data.value);status=int(dut.host_status.value)
    assert status in (1,2),f'host completion missing address={address:#x}'
    return status,value


async def until_pc(dut,pc,bound=5000):
    records=[]
    for _ in range(bound):
        await RisingEdge(dut.clk);await ReadOnly()
        if int(dut.retire_valid.value):
            r=retire(dut);records.append(r)
            if r['pc']==pc:return records
    raise AssertionError(f'timeout pc={pc:#x} tail={tail(dut)}')
