"""Host-side 8-N-1 capture of a UART TX pin paced by Timer at bit centers."""
import cocotb
from cocotb.triggers import FallingEdge, Timer

CLOCK_PERIOD_NS = 40
CLKS_PER_BIT = 217
BIT_NS = CLKS_PER_BIT * CLOCK_PERIOD_NS


class UartCapture:
    def __init__(self, signal) -> None:
        self.signal = signal
        self.bytes: list[int] = []
        self.framing_errors = 0
        self._task = cocotb.start_soon(self._run())

    async def _run(self) -> None:
        while True:
            await FallingEdge(self.signal)
            await Timer(BIT_NS // 2, unit="ns")
            if int(self.signal.value) != 0:
                self.framing_errors += 1
                continue
            value = 0
            for index in range(8):
                await Timer(BIT_NS, unit="ns")
                value |= int(self.signal.value) << index
            await Timer(BIT_NS, unit="ns")
            if int(self.signal.value) != 1:
                self.framing_errors += 1
            self.bytes.append(value)

    def stop(self) -> None:
        self._task.cancel()
