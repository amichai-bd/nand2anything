"""Small lossless signal-edge monitors for nand2doom system DV."""

from __future__ import annotations

from cocotb.triggers import ReadOnly, RisingEdge


async def observe_retired_stores(dut, trace, evidence_path=None) -> None:
    """Lossless architectural-store observer, including contiguous valid cycles."""
    try:
        await _retired_store_loop(dut, trace)
    except Exception as error:
        trace.failure = repr(error)
        if evidence_path is not None:
            trace.save(evidence_path)
        raise


async def _retired_store_loop(dut, trace) -> None:
    while True:
        await RisingEdge(dut.observation_memory_write_o)
        while True:
            await ReadOnly()
            if not int(dut.observation_memory_write_o.value):
                break
            trace.retirement(
                int(dut.observation_order_o.value), int(dut.system_tick_o.value),
                int(dut.observation_memory_address_o.value),
                int(dut.observation_memory_write_data_o.value),
                int(dut.observation_memory_write_mask_o.value),
                valid=bool(dut.observation_valid_o.value),
                memory_valid=bool(dut.observation_memory_valid_o.value),
                write=bool(dut.observation_memory_write_o.value),
                trap=bool(dut.observation_trap_o.value),
            )
            await RisingEdge(dut.clk_i)


async def observe_trap_events(dut, state: dict[str, object]) -> None:
    """Record every low-to-high architectural trap pulse."""

    while True:
        await RisingEdge(dut.observation_trap_o)
        await ReadOnly()
        state["traps"].append(
            (int(dut.observation_pc_o.value), int(dut.observation_cause_o.value))
        )


async def observe_completion_events(dut, state: dict[str, object]) -> None:
    """Record every software-visible completion mailbox value change."""

    while True:
        await dut.system_completion_o.value_change
        await ReadOnly()
        state["markers"].add(int(dut.system_completion_o.value))


async def observe_framebuffer_events(
    dut,
    framebuffer: bytearray,
    written: bytearray,
    state: dict[str, object],
) -> None:
    """Capture write bursts after one event wake, including adjacent cycles."""

    while True:
        await RisingEdge(dut.framebuffer_write_valid_o)
        while True:
            await ReadOnly()
            if not int(dut.framebuffer_write_valid_o.value):
                break
            address = int(dut.framebuffer_write_address_o.value)
            data = int(dut.framebuffer_write_data_o.value)
            strobes = int(dut.framebuffer_write_strobe_o.value)
            state["framebuffer_transactions"] += 1
            for lane in range(4):
                if strobes & (1 << lane):
                    byte_address = address + lane
                    assert byte_address < len(framebuffer)
                    framebuffer[byte_address] = (data >> (lane * 8)) & 0xff
                    written[byte_address] = 1
            await RisingEdge(dut.clk_i)
