"""Host-side 8-N-1 UART transmit stimulus paced by Timer at bit boundaries."""
from cocotb.triggers import Timer

from .uart_capture import BIT_NS


async def send_byte(signal, value: int) -> None:
    """Drive one 8-N-1 frame (LSB first) on the receiver's rx pin."""
    assert 0 <= value <= 0xFF, value
    bits = [0, *((value >> index) & 1 for index in range(8)), 1]
    for bit in bits:
        signal.value = bit
        await Timer(BIT_NS, unit="ns")


async def send_bytes(signal, data: bytes) -> None:
    for value in data:
        await send_byte(signal, value)
