"""Specification-derived byte memory and tag-word decoding for cache probes."""


class ByteMemory:
    def __init__(self):
        self.bytes = {}

    def byte(self, address):
        word = (address & ~3) ^ 0x13579bdf
        return self.bytes.get(address, (word >> (8*(address & 3))) & 255)

    def read(self, address, size=4):
        return sum(self.byte(address+i) << (8*i) for i in range(size))

    def store(self, address, value, mask):
        assert address % 4 == 0 and 0 <= mask < 16
        for lane in range(4):
            if mask & (1 << lane):
                self.bytes[address+lane] = (value >> (8*lane)) & 255

    def line(self, address):
        return self.read(address & ~15, 16)


def selected_data_address(address, operation, tag_word, geometry):
    """Return {set,way}, or None: packed tag word is {tags,valid,dirty,mru}.

    Reads and partial writes select a matching valid way. A fill reads only a
    dirty victim, choosing first invalid then first non-MRU as specified.
    This decodes RAM contents independently of the RTL hit/way signals, for
    the configured geometry (src/nand2linux/dv/cache/cache_geometry.py).
    """
    valid, dirty, mru, tags = geometry.decode_entry(tag_word)
    matches = [way for way in range(geometry.ways) if valid & (1 << way) and tags[way] == geometry.tag_of(address)]
    assert len(matches) <= 1, ('duplicate valid tags', address, tags, valid)
    if operation in (1, 2):
        way = matches[0] if matches else None
    elif operation == 3:
        invalid = [way for way in range(geometry.ways) if not valid & (1 << way)]
        victims = invalid or [way for way in range(geometry.ways) if not mru & (1 << way)]
        assert victims, ('no fill victim', tag_word)
        victim = victims[0]
        way = victim if valid & dirty & (1 << victim) else None
    else:
        way = None
    return None if way is None else geometry.data_address(address, way)
