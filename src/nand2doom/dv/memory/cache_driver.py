from __future__ import annotations

from dataclasses import dataclass, field

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from .cache_model import read_line, write_line


@dataclass
class LineResponder:
    dut: object
    memory: bytearray
    latency: int = 2
    cycle: int = 0
    pending: tuple[bool, int, int, int, int] | None = None
    held: tuple[int, int, int, int] | None = None
    transactions: list[tuple[bool, int, int, int]] = field(default_factory=list)
    fail_read_addresses: set[int] = field(default_factory=set)
    fail_write_addresses: set[int] = field(default_factory=set)

    async def run(self) -> None:
        self.dut.line_request_ready_i.value = 0
        self.dut.line_response_valid_i.value = 0
        self.dut.line_response_data_i.value = 0
        self.dut.line_response_error_i.value = 0
        while True:
            await FallingEdge(self.dut.clk_i)
            ready = int(self.cycle % 4 != 1 and self.pending is None)
            self.dut.line_request_ready_i.value = ready
            response_now = self.pending is not None and self.pending[4] == 0
            self.dut.line_response_valid_i.value = int(response_now)
            if self.pending is not None:
                write, address, data, byte_enable, _ = self.pending
                self.dut.line_response_data_i.value = read_line(self.memory, address)
                self.dut.line_response_error_i.value = int(
                    address in (self.fail_write_addresses if write else self.fail_read_addresses)
                )
            await ReadOnly()
            if int(self.dut.line_request_valid_o.value):
                payload = (
                    int(self.dut.line_request_write_o.value),
                    int(self.dut.line_request_address_o.value),
                    int(self.dut.line_request_write_data_o.value),
                    int(self.dut.line_request_byte_enable_o.value),
                )
                if self.held is not None:
                    assert payload == self.held, f"line request changed under backpressure: {self.held} -> {payload}"
                if ready:
                    assert self.pending is None
                    self.transactions.append((bool(payload[0]), payload[1], payload[2], payload[3]))
                    self.pending = (*payload, self.latency - 1)
                    self.held = None
                else:
                    self.held = payload
            else:
                self.held = None
            await RisingEdge(self.dut.clk_i)
            if response_now and self.pending is not None:
                write, address, data, byte_enable, _ = self.pending
                if write and address not in self.fail_write_addresses:
                    assert byte_enable == 0xFFFF
                    write_line(self.memory, address, data)
                self.pending = None
            elif self.pending is not None:
                self.pending = (*self.pending[:4], self.pending[4] - 1)
            self.cycle += 1


async def reset_cache(dut) -> None:
    dut.rst_i.value = 1
    dut.cpu_request_valid_i.value = 0
    dut.maintenance_valid_i.value = 0
    if hasattr(dut, "cpu_request_write_i"):
        dut.cpu_request_write_i.value = 0
        dut.cpu_request_write_data_i.value = 0
        dut.cpu_request_byte_enable_i.value = 0
    await RisingEdge(dut.clk_i)
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0


async def cpu_access(
    dut,
    address: int,
    *,
    write: bool = False,
    write_data: int = 0,
    byte_enable: int = 0,
    limit: int = 80,
    expected_cycles: int | None = None,
) -> tuple[int, bool]:
    await FallingEdge(dut.clk_i)
    dut.cpu_request_valid_i.value = 1
    dut.cpu_request_address_i.value = address
    if hasattr(dut, "cpu_request_write_i"):
        dut.cpu_request_write_i.value = int(write)
        dut.cpu_request_write_data_i.value = write_data
        dut.cpu_request_byte_enable_i.value = byte_enable
    accepted = False
    for _ in range(limit):
        await ReadOnly()
        if int(dut.cpu_request_ready_o.value):
            accepted = True
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if accepted:
            break
        await FallingEdge(dut.clk_i)
    assert accepted, f"CPU request was not accepted: address={address:#x}"
    await FallingEdge(dut.clk_i)
    dut.cpu_request_valid_i.value = 0
    for cycle in range(limit):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if int(dut.cpu_response_valid_o.value):
            if expected_cycles is not None:
                assert cycle + 1 == expected_cycles, (
                    f"address={address:#x} response latency expected={expected_cycles} "
                    f"observed={cycle + 1}"
                )
            return int(dut.cpu_response_data_o.value), bool(dut.cpu_response_error_o.value)
        await FallingEdge(dut.clk_i)
    raise AssertionError(f"CPU response timeout: address={address:#x} limit={limit}")


async def maintain(dut, *, limit: int = 1400) -> bool:
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 1
    while True:
        await ReadOnly()
        accepted = int(dut.maintenance_ready_o.value)
        await RisingEdge(dut.clk_i)
        if accepted:
            break
        await FallingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 0
    for _ in range(limit):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if int(dut.maintenance_done_o.value):
            return bool(int(getattr(dut, "maintenance_error_o", 0).value)) if hasattr(dut, "maintenance_error_o") else False
        await FallingEdge(dut.clk_i)
    raise AssertionError("maintenance did not complete within bound")
