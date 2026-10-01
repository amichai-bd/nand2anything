"""Two-edge selected full-line reads and adjacent byte-merge behavior."""
import cocotb
from cocotb.triggers import Timer

@cocotb.test(timeout_time=30, timeout_unit="us")
async def selected_cache_contract(d):
    d.clk.value = 0
    d.rst.value = 1
    for pin in ('valid','op','address','fill_line','write_word','byte_en'):
        getattr(d,pin).value = 0
    cycles = 0
    async def edge():
        nonlocal cycles
        d.clk.value = 0
        await Timer(20, unit='ns')
        d.clk.value = 1
        await Timer(20, unit='ns')
        cycles += 1
        assert cycles <= 300
    await edge()
    d.rst.value = 0
    for _ in range(65): await edge()
    assert int(d.ready.value)
    async def launch(op, addr, line=0, word=0, mask=15):
        d.clk.value = 0
        d.valid.value = 1
        d.op.value = op
        d.address.value = addr
        d.fill_line.value = line
        d.write_word.value = word
        d.byte_en.value = mask
        await Timer(1, unit='ns')
        assert int(d.tag_read.value) == 1
        await edge()  # E: tags
    async def idle():
        d.valid.value = 0
        d.op.value = 0
        await edge()
    lines = [sum(((0x11335577*(way+1)+word)&0xffffffff) << (word*32)
                 for word in range(4)) for way in range(4)]
    addresses=[0x80000000+way*1024 for way in range(4)]
    for way,addr in enumerate(addresses):
        await launch(3,addr,lines[way])
        assert int(d.data_read.value)==0, 'clean fill read data'
        await idle(); await idle()
    for way,addr in enumerate(addresses):
        await launch(1,addr)
        assert int(d.data_read.value)==1
        assert int(d.data_address.value)==way
        assert not int(d.response_valid.value), 'extra/early response'
        await idle()  # E+1 data
        assert int(d.hit.value) and int(d.read_line.value)==lines[way]
        await idle()
    # A miss must not activate any speculative line read.
    await launch(1,0x80001000)
    assert int(d.data_read.value)==0
    await idle(); assert int(d.miss.value)
    await idle()
    # Back-to-back stores to one line use the previous write forwarding path.
    await launch(2,addresses[0],word=0xAABBCCDD,mask=1)
    await launch(2,addresses[0],word=0x55667788,mask=2)
    await launch(1,addresses[0])
    await idle()
    expected=(lines[0]&~0xffff)|0x77DD
    assert int(d.hit.value) and int(d.read_line.value)==expected, (
        hex(int(d.read_line.value)),hex(expected))
    await idle()
    # Replace a dirty selected victim and verify its complete old line.
    # Touch other ways until way0 is first not-MRU; original pseudo-MRU contract.
    for way in (1,2,3):
        await launch(1,addresses[way]); await idle(); await idle()
    await launch(3,0x80001000,0xDEAD)
    assert int(d.data_read.value)==1
    assert int(d.data_address.value)==0
    await idle()
    assert int(d.evict_valid.value) and int(d.evict_line.value)==expected
    await idle()
    await launch(1,0x80001000); await idle()
    assert int(d.read_line.value)==0xDEAD
    await idle()
