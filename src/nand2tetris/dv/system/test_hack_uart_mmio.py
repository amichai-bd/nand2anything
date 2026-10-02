import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .uart_capture import BIT_NS, UartCapture

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
FRAME_NS = 10 * BIT_NS


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def uart_mmio_busy_and_priority(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    seed = int(os.environ["DV_SEED"])
    cocotb.log.info("Hack UART MMIO seed=%d (directed)", seed)

    dut.rst_i.value = 1
    dut.write_i.value = 0
    dut.write_data_i.value = 0
    dut.dbg_tx_valid_i.value = 0
    dut.dbg_tx_byte_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.busy_o.value) == 0, "busy after reset"
    assert int(dut.tx_o.value) == 1, "tx not idle high"
    assert int(dut.dbg_tx_ready_o.value) == 1

    capture = UartCapture(dut.tx_o)

    # A CPU write makes busy high until the frame completes.
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 1
    dut.write_data_i.value = ord("A")
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 0
    await ReadOnly()
    assert int(dut.busy_o.value) == 1, "busy must rise on write"
    await Timer(FRAME_NS // 2, unit="ns")
    assert int(dut.busy_o.value) == 1, "busy must hold through the frame"
    await Timer(FRAME_NS, unit="ns")
    assert int(dut.busy_o.value) == 0, "busy must clear after the frame"
    assert capture.bytes == [ord("A")], capture.bytes

    # Bridge byte presented together with a CPU write: the bridge byte goes
    # first, the CPU byte waits with busy high, nothing is dropped.
    await FallingEdge(dut.clk_i)
    dut.dbg_tx_valid_i.value = 1
    dut.dbg_tx_byte_i.value = ord("B")
    dut.write_i.value = 1
    dut.write_data_i.value = ord("C")
    await ReadOnly()
    assert int(dut.dbg_tx_ready_o.value) == 1, "idle transmitter must be ready"
    await FallingEdge(dut.clk_i)
    dut.dbg_tx_valid_i.value = 0
    dut.write_i.value = 0
    await ReadOnly()
    assert int(dut.dbg_tx_ready_o.value) == 0, "ready must drop while sending"
    assert int(dut.busy_o.value) == 1
    await Timer(FRAME_NS + FRAME_NS // 2, unit="ns")
    assert int(dut.busy_o.value) == 1, "CPU byte still pending/sending"
    await Timer(FRAME_NS, unit="ns")
    assert int(dut.busy_o.value) == 0, "busy must clear after both frames"
    assert capture.bytes == [ord("A"), ord("B"), ord("C")], capture.bytes
    assert capture.framing_errors == 0

    # A bridge byte while a CPU byte is already pending still goes first.
    await FallingEdge(dut.clk_i)
    dut.dbg_tx_valid_i.value = 1
    dut.dbg_tx_byte_i.value = ord("D")
    await FallingEdge(dut.clk_i)
    dut.dbg_tx_valid_i.value = 0
    dut.write_i.value = 1
    dut.write_data_i.value = ord("E")
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 0
    dut.dbg_tx_valid_i.value = 1
    dut.dbg_tx_byte_i.value = ord("F")
    # Hold the bridge request through the end of the 'D' frame: it is
    # accepted at the first ready edge, ahead of the pending CPU byte.
    await Timer(FRAME_NS, unit="ns")
    await FallingEdge(dut.clk_i)
    assert int(dut.dbg_tx_ready_o.value) == 0, "bridge byte 'F' must be in flight"
    dut.dbg_tx_valid_i.value = 0
    # 'F' then 'E' complete within two more frames plus handshake clocks.
    await Timer(2 * FRAME_NS + FRAME_NS // 2, unit="ns")
    assert int(dut.busy_o.value) == 0
    assert capture.bytes == [ord("A"), ord("B"), ord("C"), ord("D"), ord("F"), ord("E")], (
        capture.bytes
    )
    assert capture.framing_errors == 0
    capture.stop()
