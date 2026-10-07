"""Specification-derived nand2linux cache address split and tag-entry layout.

The platform MAS "Caches" section owns the geometry. Each side has its own
16-byte-line geometry: a configured set count and way count. The D-cache keeps
one way (sets x 16 bytes) within a 4 KiB Sv32 page; the physically indexed
I-cache has no page rule. Offset is address[3:0], set address[4 +: set_bits],
tag every bit above. A tag-array entry packs {tag[W-1], ..., tag[0],
valid[W-1:0], modified[W-1:0], mru[W-1:0]} for W ways; the data array is
addressed by {set, way}. Oracles derive set/tag/address expectations here,
never from RTL slices.
"""

LINE_BYTES = 16
OFFSET_BITS = 4
ADDRESS_BITS = 32
PAGE_BYTES = 4096


class CacheGeometry:
    def __init__(self, set_bits, way_bits=2, data_side=True):
        if not 1 <= set_bits or not 1 <= way_bits:
            raise ValueError(f'set_bits {set_bits}, way_bits {way_bits}: at least two sets and two ways')
        if data_side and (1 << set_bits) * LINE_BYTES > PAGE_BYTES:
            raise ValueError(f'set_bits {set_bits}: one D-cache way must fit in a 4 KiB page')
        self.set_bits = set_bits
        self.way_bits = way_bits
        self.data_side = data_side
        self.ways = 1 << way_bits
        self.sets = 1 << set_bits
        self.tag_lsb = OFFSET_BITS + set_bits
        self.tag_bits = ADDRESS_BITS - self.tag_lsb
        # Addresses this far apart share a set: the congruent stride
        self.way_bytes = self.sets * LINE_BYTES
        self.size_bytes = self.way_bytes * self.ways
        self.entry_bits = self.ways * (self.tag_bits + 3)

    def __repr__(self):
        side = 'D' if self.data_side else 'I'
        return f'CacheGeometry({side} {self.set_bits}/{self.way_bits}: {self.sets} sets x {self.ways} ways, {self.size_bytes} B)'

    def set_of(self, address):
        return (address >> OFFSET_BITS) & (self.sets - 1)

    def tag_of(self, address):
        return address >> self.tag_lsb

    def data_address(self, address, way):
        return (self.set_of(address) << self.way_bits) | way

    def decode_entry(self, word):
        """Return (valid, modified, mru, tags[way]) of a packed tag entry."""
        assert 0 <= word < 1 << self.entry_bits, (hex(word), self)
        w, mask, field = self.ways, (1 << self.tag_bits) - 1, (1 << self.ways) - 1
        tags = [(word >> (3*w + self.tag_bits*way)) & mask for way in range(w)]
        return (word >> 2*w) & field, (word >> w) & field, word & field, tags

    def encode_entry(self, tags, valid=0, modified=0, mru=0):
        w = self.ways
        word = (valid << 2*w) | (modified << w) | mru
        for way, tag in enumerate(tags):
            assert 0 <= tag < 1 << self.tag_bits, (tag, self)
            word |= tag << (3*w + self.tag_bits*way)
        return word

    def tree_plru(self):
        return TreePlru(self.way_bits)

    @classmethod
    def from_port(cls, handle, way_handle=None, data_side=True):
        """The fixture's constant set-bits (and way-bits) ports name the configuration under test."""
        way_bits = 2 if way_handle is None else int(way_handle.value)
        return cls(int(handle.value), way_bits, data_side)


class TreePlru:
    """The I-cache replacement of one set (platform MAS "Caches"): tree-PLRU.

    ways - 1 bits in heap order; node n has children 2n+1 and 2n+2 and the
    leaves after the last node are the ways. A clear bit sends the victim
    search left, a set bit right; an access points every node on its path
    away from itself. A fill takes the first invalid way, else the tree
    victim. Unwritten bits are unknown (the array is not cleared)."""

    def __init__(self, way_bits):
        self.way_bits = way_bits
        self.ways = 1 << way_bits
        self.bits = [None] * (self.ways - 1)
        self.valid = 0

    def victim(self):
        for way in range(self.ways):
            if not self.valid >> way & 1:
                return way
        node = 0
        for _ in range(self.way_bits):
            assert self.bits[node] is not None, ('victim from an unwritten tree bit', self.bits)
            node = 2 * node + 1 + self.bits[node]
        return node - (self.ways - 1)

    def touch(self, way):
        node = 0
        for level in range(self.way_bits):
            bit = way >> (self.way_bits - 1 - level) & 1
            self.bits[node] = 1 - bit
            node = 2 * node + 1 + bit

    def fill(self, way):
        self.valid |= 1 << way
        self.touch(way)

    def invalidate(self):
        self.valid = 0


# Back-compatible names for the default four-way product layout
WAYS = 4
WAY_BITS = 2
# The product D geometry (DE2-115): 256 sets x 4 ways, 16 KiB, tag = Sv32 PPN
# address[31:12]
PRODUCT = CacheGeometry(8)
# The product I geometry (D2): 512 sets x 8 ways, 64 KiB, physically indexed
I_PRODUCT = CacheGeometry(9, way_bits=3, data_side=False)
# The small eviction-pressure profile: 64 sets, 4 KiB, tag address[31:10]
SMALLEST = CacheGeometry(6)
