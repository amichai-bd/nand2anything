"""Cold common discovery, exact windows, and irrevocable legacy boot ownership."""
import zlib

import cocotb
from cocotb.triggers import Timer


def frame(command, address=0, payload=b"", length=None):
    body = bytes((1, command, 7)) + address.to_bytes(4, "little") + (
        len(payload) if length is None else length).to_bytes(2, "little")
    crc = 0
    for byte in body:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (7 if crc & 128 else 0)) & 255
    result = b"\xa8" + body + bytes((crc,)) + payload
    return result + (zlib.crc32(payload).to_bytes(4, "little") if payload else b"")


@cocotb.test()
async def cold_link(dut):
    dut.clk.value = 0
    for name in ("rst runtime runtime_idle bench_session admission_blocked tx_block rx_byte "
                 "rx_valid rx_error tx_ready project_tx_byte project_tx_valid held req_ready "
                 "rsp_valid rsp_error rsp_data").split():
        getattr(dut, name).value = 0
    received, forwarded, accesses = bytearray(), bytearray(), []
    memory = {}
    pending = None

    async def tick(**values):
        nonlocal pending
        dut.clk.value = 0
        for name, value in values.items():
            getattr(dut, name).value = value
        dut.rsp_valid.value = int(pending is not None)
        dut.rsp_data.value = pending or 0
        pending = None
        await Timer(20, unit="ns")
        if dut.tx_valid.value and dut.tx_ready.value:
            received.append(int(dut.tx_byte.value))
        if dut.project_rx_valid.value:
            forwarded.append(int(dut.project_rx_byte.value))
        if dut.req_valid.value and dut.req_ready.value:
            address = int(dut.req_address.value)
            write = bool(dut.req_write.value)
            accesses.append((address, write))
            if write:
                memory[address] = int(dut.req_data.value)
            pending = memory.get(address, 0)
        dut.clk.value = 1
        await Timer(20, unit="ns")

    async def exchange(command, address=0, payload=b"", length=None, status=0):
        received.clear()
        for byte in frame(command, address, payload, length):
            await tick(rx_valid=1, rx_byte=byte)
            await tick(rx_valid=0)
        for _ in range(400):
            await tick()
            if len(received) >= 6:
                size = int.from_bytes(received[4:6], "little")
                if len(received) == 11 + size:
                    assert received[:4] == bytes((0x8a, 1, command | 128, 7))
                    assert received[6 + size] == status
                    assert int.from_bytes(received[-4:], "little") == zlib.crc32(received[1:-4])
                    return bytes(received[6:6 + size])
        raise AssertionError(f"response timeout: {received.hex()}")

    await tick(rst=1)
    await tick(rst=0, tx_ready=1, req_ready=1)
    identity = await exchange(1)
    words = [int.from_bytes(identity[i:i+4], "little") for i in range(0, len(identity), 4)]
    assert words[0:2] == [0x4d41324e, 0x206c326e]
    assert words[3] == 0x80200000
    assert words[5:] == [0x80001000, 0x03fff000, 3, 0x30000000, 0x4000, 6]
    assert not forwarded and not dut.legacy_owned.value
    await tick(held=1)
    await exchange(2)
    await exchange(0x10, 0x80200000, b"\xa8\x42\x55\x99")
    assert await exchange(0x11, 0x80200000, length=4) == b"\xa8\x42\x55\x99"
    before = list(accesses)
    await exchange(0x10, 0x80000ffc, b"12345678", status=5)
    await exchange(0x10, 0x83fffffc, b"12345678", status=5)
    await exchange(0x10, 0xfffffffc, b"12345678", status=5)
    assert accesses == before
    await exchange(4, 0x80200004, status=5)
    await exchange(4, 0x80000000, status=5)
    await exchange(3)
    await tick(held=0, runtime=1, runtime_idle=1)
    await exchange(0x11, 0x30001000, length=4)
    await exchange(0x10, 0x80200000, b"1234", status=7)
    await exchange(4, 0x80200000, status=7)
    # Cold legacy ownership survives arbitrary quiet and embedded common SOF.
    await tick(rst=1, runtime=0)
    await tick(rst=0)
    forwarded.clear()
    await tick(rx_valid=1, rx_byte=ord("I"))
    await tick(rx_valid=0)
    for _ in range(40):
        await tick()
    assert dut.legacy_owned.value
    payload = b"BMa\xa8\x01\xa8\x00"
    for byte in payload:
        await tick(rx_valid=1, rx_byte=byte)
        await tick(rx_valid=0)
    assert forwarded == b"I" + payload
    assert dut.legacy_owned.value
