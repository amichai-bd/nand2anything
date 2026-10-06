"""Specification-derived nand2linux cache address split and tag-entry layout.

The platform MAS "Caches" section owns the geometry: 16-byte lines, four ways,
and a configured set count whose way (sets x 16 bytes) never exceeds one
4 KiB Sv32 page. Offset is address[3:0], set address[4 +: set_bits], tag every
bit above. A tag-array entry packs {tag[3], ..., tag[0], valid[3:0],
modified[3:0], mru[3:0]}; the data array is addressed by {set, way}.
Oracles derive set/tag/address expectations here, never from RTL slices.
"""

LINE_BYTES = 16
OFFSET_BITS = 4
WAYS = 4
WAY_BITS = 2
ADDRESS_BITS = 32
PAGE_BYTES = 4096


class CacheGeometry:
    def __init__(self, set_bits):
        if not 1 <= set_bits or (1 << set_bits) * LINE_BYTES > PAGE_BYTES:
            raise ValueError(f'set_bits {set_bits}: one way must fit in a 4 KiB page')
        self.set_bits = set_bits
        self.sets = 1 << set_bits
        self.tag_lsb = OFFSET_BITS + set_bits
        self.tag_bits = ADDRESS_BITS - self.tag_lsb
        # Addresses this far apart share a set: the congruent stride
        self.way_bytes = self.sets * LINE_BYTES
        self.size_bytes = self.way_bytes * WAYS
        self.entry_bits = WAYS * (self.tag_bits + 3)

    def __repr__(self):
        return f'CacheGeometry({self.set_bits}: {self.sets} sets, {self.size_bytes} B)'

    def set_of(self, address):
        return (address >> OFFSET_BITS) & (self.sets - 1)

    def tag_of(self, address):
        return address >> self.tag_lsb

    def data_address(self, address, way):
        return (self.set_of(address) << WAY_BITS) | way

    def decode_entry(self, word):
        """Return (valid, modified, mru, tags[way]) of a packed tag entry."""
        assert 0 <= word < 1 << self.entry_bits, (hex(word), self)
        mask = (1 << self.tag_bits) - 1
        tags = [(word >> (3*WAYS + self.tag_bits*way)) & mask for way in range(WAYS)]
        return (word >> 8) & 15, (word >> 4) & 15, word & 15, tags

    def encode_entry(self, tags, valid=0, modified=0, mru=0):
        word = (valid << 8) | (modified << 4) | mru
        for way, tag in enumerate(tags):
            assert 0 <= tag < 1 << self.tag_bits, (tag, self)
            word |= tag << (3*WAYS + self.tag_bits*way)
        return word

    @classmethod
    def from_port(cls, handle):
        """The fixture's constant set-bits port names the configuration under test."""
        return cls(int(handle.value))


# The product (DE2-115) geometry: 256 sets, 16 KiB, tag = Sv32 PPN address[31:12]
PRODUCT = CacheGeometry(8)
# The smallest legal geometry: 64 sets, 4 KiB, tag address[31:10]
SMALLEST = CacheGeometry(6)
