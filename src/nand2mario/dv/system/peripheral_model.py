"""Peripheral-port oracle for the composed system: the timer and interrupt-flag
models behind the memory model's $FF00-$FF7F hooks, advanced in machine
cycles by the system test so register reads and the timer interrupt are
predicted at the exact tick of each CPU access."""
from ..interrupts.interrupts_model import IF, TIMER, InterruptsModel
from ..timer.timer_model import REGISTERS, TimerModel

OPEN_BUS = 0xFF


class Peripherals:
    def __init__(self):
        self.timer = TimerModel()
        self.flags = InterruptsModel()
        self.ticks = 0
        self.reload_ticks = []

    def advance(self, ticks):
        """Advance the timer to ``ticks`` machine cycles since reset release,
        raising the timer flag on every reload."""
        assert ticks >= self.ticks, 'the oracle never moves backwards'
        while self.ticks < ticks:
            self.ticks += 1
            if self.timer.tick():
                self.reload_ticks.append(self.ticks)
                self.flags.edge(sources=TIMER)

    def read(self, address):
        if address in REGISTERS:
            return self.timer.read(address)
        if address == IF:
            return self.flags.read()
        return OPEN_BUS

    def write(self, address, value):
        if address in REGISTERS:
            self.timer.edge(write=(address, value))
        elif address == IF:
            self.flags.edge(write=value)

    def acknowledge(self, bit):
        self.flags.edge(ack=1 << bit)
