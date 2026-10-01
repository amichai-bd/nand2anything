"""Byte-addressed VGA bus oracle from platform MAS/common memory contracts."""
BASE, TEXT, FONT, END = 0x30000000, 0x30001000, 0x30002000, 0x30004000
READ, WRITE = 1, 2
SENTINELS = {0x80000000: (1, 0x11223344), 0x02000000: (2, 0x22334455),
             0x0c000000: (4, 0x33445566), 0x10000000: (8, 0x44556677),
             0x20000100: (16, 0x66778899)}


def lanes(address, data, mask):
    offset = address % 4
    return (mask << offset) & 15, (data << (8 * offset) if mask in (1, 3) else data) & 0xffffffff


def extract(word, address, mask, signed=False):
    # Assemble addressed bytes individually, rather than importing DUT helpers.
    values = word.to_bytes(4, 'little')
    offset = address % 4
    value = sum(values[offset + i] << (8 * i) for i in range(4 - offset) if mask & (1 << i))
    width = 8 if mask == 1 else 16 if mask == 3 else 32
    if signed and width < 32 and value & (1 << (width - 1)):
        value |= 0xffffffff ^ ((1 << width) - 1)
    return value


class Memory:
    def __init__(self):
        self.bytes = {}
        self.reset()

    def reset(self):
        self.ctrl, self.color = 1, 0x70  # RAM deliberately persists.

    def read(self, address):
        word = address & ~3
        if TEXT <= word < FONT + 0x1000:
            assert all(word + lane in self.bytes for lane in range(4)), hex(word)
            return sum(self.bytes[word + lane] << (8 * lane) for lane in range(4))
        if BASE <= word < END:
            return {BASE: self.ctrl, BASE + 4: self.color, BASE + 8: 0,
                    BASE + 12: 0x10081e50}.get(word, 0)
        return SENTINELS[word][1]

    def write(self, address, data, mask):
        enabled, positioned = lanes(address, data, mask)
        word = address & ~3
        if TEXT <= word < FONT + 0x1000:
            for lane in range(4):
                if enabled & (1 << lane):
                    self.bytes[word + lane] = (positioned >> (8 * lane)) & 255
        elif word in (BASE, BASE + 4):
            old = self.ctrl if word == BASE else self.color
            merged = sum((((positioned if enabled & (1 << lane) else old) >> (8 * lane)) & 255)
                         << (8 * lane) for lane in range(4))
            if word == BASE:
                self.ctrl = merged & 1
            else:
                self.color = merged & 255


def check_response(got, expected):
    assert got == expected, (got, expected)


def check_request(sample, *, valid, address, command, data, mask):
    selected = valid and BASE <= address < END
    assert sample['vga_read'] == int(selected and command == READ), sample
    assert sample['vga_write'] == int(selected and command == WRITE), sample
    assert sample['other_core_select'] == (0 if selected or not valid else SENTINELS[address & ~3][0]), sample
    if selected:
        assert sample['vga_word_index'] == (address - BASE) // 4, sample
        enabled, positioned = lanes(address, data, mask)
        assert sample['vga_lanes'] == (enabled if command == WRITE else 0), sample
        assert sample['vga_write_data'] == positioned, sample
