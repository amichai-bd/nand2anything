"""Two-edge selected full-line reads and adjacent byte-merge behavior."""
import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.cache.cache_geometry import CacheGeometry


class MruModel:
    """The specified D-side replacement of one set: the MRU bit flip.

    An access sets its way's MRU bit; when every bit is set, only the
    accessed way stays set. A fill takes the first invalid way, else the
    first way whose MRU bit is clear (platform MAS "Caches")."""

    def __init__(self, ways):
        self.ways, self.mru, self.valid = ways, 0, 0

    def access(self, way):
        self.mru |= 1 << way
        if self.mru == (1 << self.ways) - 1:
            self.mru = 1 << way

    def victim(self):
        for way in range(self.ways):
            if not self.valid >> way & 1:
                return way
        return next(way for way in range(self.ways) if not self.mru >> way & 1)

    def fill(self):
        way = self.victim()
        self.valid |= 1 << way
        self.access(way)
        return way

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
        assert cycles <= 600
    await edge()
    geometry = CacheGeometry.from_port(d.set_bits, d.way_bits)
    ways = geometry.ways
    model = MruModel(ways)
    d._log.info('geometry %s', geometry)
    d.rst.value = 0
    # The tag sweep clears one set per cycle: ready exactly after all sets
    for _ in range(geometry.sets - 1): await edge()
    assert not int(d.ready.value), 'tag sweep shorter than the set count'
    await edge()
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
                 for word in range(4)) for way in range(ways)]
    # One way apart (sets x 16 bytes): one distinct tag per way in set 0
    addresses=[0x80000000+way*geometry.way_bytes for way in range(ways)]
    conflict=0x80000000+ways*geometry.way_bytes
    for way,addr in enumerate(addresses):
        assert model.fill() == way
        await launch(3,addr,lines[way])
        assert int(d.data_read.value)==0, 'clean fill read data'
        await idle(); await idle()
    for way,addr in enumerate(addresses):
        model.access(way)
        await launch(1,addr)
        assert int(d.data_read.value)==1
        assert int(d.data_address.value)==geometry.data_address(addr, way)
        assert not int(d.response_valid.value), 'extra/early response'
        await idle()  # E+1 data
        assert int(d.hit.value) and int(d.read_line.value)==lines[way]
        await idle()
    # A miss must not activate any speculative line read.
    await launch(1,conflict)
    assert int(d.data_read.value)==0
    await idle(); assert int(d.miss.value)
    await idle()
    # Back-to-back stores to one line use the previous write forwarding path.
    await launch(2,addresses[0],word=0xAABBCCDD,mask=1)
    await launch(2,addresses[0],word=0x55667788,mask=2)
    await launch(1,addresses[0])
    for _ in range(3):
        model.access(0)
    await idle()
    expected=(lines[0]&~0xffff)|0x77DD
    assert int(d.hit.value) and int(d.read_line.value)==expected, (
        hex(int(d.read_line.value)),hex(expected))
    await idle()
    # Replace a dirty selected victim and verify its complete old line.
    # Touch the other ways; the independent MRU model must then name way 0
    # (the dirty line) as the victim.
    for way in range(1, ways):
        model.access(way)
        await launch(1,addresses[way]); await idle(); await idle()
    assert model.victim() == 0, ('stimulus does not make the dirty way the victim', bin(model.mru))
    await launch(3,conflict,0xDEAD)
    assert int(d.data_read.value)==1
    assert int(d.data_address.value)==geometry.data_address(conflict, 0)
    await idle()
    assert int(d.evict_valid.value) and int(d.evict_line.value)==expected
    await idle()
    await launch(1,conflict); await idle()
    assert int(d.read_line.value)==0xDEAD
    await idle()
    # Address split at the highest set: the set index is address[tag_lsb-1:4]
    # and the tag is every bit from tag_lsb (the Sv32 PPN in the 16 KiB
    # product geometry). Expectations derive from the geometry, not the RTL.
    top = geometry.sets - 1
    x = 0x80000000 + top*16 + 4
    low_tag = x ^ (1 << geometry.tag_lsb)        # same set, lowest tag bit differs
    top_set = x ^ (1 << (geometry.tag_lsb - 1))  # same tag, highest set bit differs
    assert geometry.set_of(low_tag) == top and geometry.set_of(top_set) == top - geometry.sets//2
    line_x, line_y = 0x0123456789abcdef_fedcba9876543210, 0x13579bdf_2468ace0_0f1e2d3c_4b5a6978
    await launch(3, x, line_x); await idle(); await idle()
    await launch(1, x)
    assert int(d.data_read.value) and int(d.data_address.value) == geometry.data_address(x, 0)
    await idle()
    assert int(d.hit.value) and int(d.read_line.value) == line_x
    await idle()
    for alias in (low_tag, top_set):
        await launch(1, alias)
        assert not int(d.data_read.value), ('aliased lookup selected a line', hex(alias))
        await idle()
        assert int(d.miss.value), hex(alias)
        await idle()
    await launch(3, top_set, line_y); await idle(); await idle()
    await launch(1, top_set)
    assert int(d.data_read.value) and int(d.data_address.value) == geometry.data_address(top_set, 0)
    await idle()
    assert int(d.hit.value) and int(d.read_line.value) == line_y
    await idle()
    await launch(1, x); await idle()
    assert int(d.hit.value) and int(d.read_line.value) == line_x
    await idle()
