"""Python model of the powered-off DMG APU gateway (audio HAS)."""

REGISTER_START, WAVE_START, WAVE_END = 0xFF10, 0xFF30, 0xFF3F
# Read-back masks with power off; SameBoy Core/apu.c read_mask (MIT).
MASKS = {
    0xFF10: 0x80, 0xFF11: 0x3F, 0xFF12: 0x00, 0xFF14: 0xBF,
    0xFF16: 0x3F, 0xFF17: 0x00, 0xFF19: 0xBF,
    0xFF1A: 0x7F, 0xFF1C: 0x9F, 0xFF1E: 0xBF,
    0xFF21: 0x00, 0xFF22: 0x00, 0xFF23: 0xBF,
    0xFF24: 0x00, 0xFF25: 0x00, 0xFF26: 0x70,
}


class ApuModel:
    def __init__(self):
        self.reset()

    def reset(self):
        self.wave = [0] * 16

    @staticmethod
    def selected(address):
        return REGISTER_START <= address <= WAVE_END

    def read(self, address):
        if WAVE_START <= address <= WAVE_END:
            return self.wave[address & 0xF]
        return MASKS.get(address, 0xFF)

    def write(self, address, data):
        if WAVE_START <= address <= WAVE_END:
            self.wave[address & 0xF] = data & 0xFF
