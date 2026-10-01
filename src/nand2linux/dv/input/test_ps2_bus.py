"""Canonical PS/2 window contract through the real n2l_bus and n2l_plic.

Offline unit tests enumerate the legality oracle; the cocotb test drives only the
public ports of n2l_ps2_bus_fixture (a core-protocol player around the unchanged
product bus, PLIC and peripheral) at the board's 12.5 MHz. Scheduled execution:
Verilator: registry target n2l_ps2_bus_contract, seed 74, 80 ns clock, 1ns/1ps.
"""
import unittest

from src.common.dv.ps2.timing import contract_timing
from src.nand2linux.dv.input.ps2_bus_model import (BASE, CONTROL, DATA, PLIC_SOURCE, SIZE, STATUS,
                                                   access_legal, expected_cause, register_select)
from src.nand2linux.dv.input.ps2_model import Queue

PLIC_BASE = 0x0c00_0000
PLIC_PRIORITY = lambda source: PLIC_BASE + 4 * source
PLIC_PENDING = PLIC_BASE + 0x1000
PLIC_ENABLE0 = PLIC_BASE + 0x2000
PLIC_THRESHOLD0 = PLIC_BASE + 0x200000
PLIC_CLAIM0 = PLIC_BASE + 0x200004
CMD_READ, CMD_WRITE = 1, 2
HOST_DONE, HOST_ERROR = 1, 2
# reset/HAS.md owns the adjacent decoded window; outside PS2 is not synonymous
# with outside the platform map. The fixture's warm read data is tied to zero.
# 0x2000_0200 is the mailbox (hostbridge/HAS.md), so the first unmapped
# word above the PS/2, warm-reset and mailbox windows is 0x2000_0300.
WARM_BASE = 0x2000_0100
UNMAPPED_BOUNDARIES = (BASE - 4, 0x2000_0300, 0x2000_1000)


def check_adjacent_read(response, ps2_presented):
    assert response == (0, 0) and ps2_presented == 0, (response, ps2_presented)


class LegalityOracleTests(unittest.TestCase):
    def test_activity_survives_drain_disable_and_clears_explicitly(self):
        q = Queue()
        q.step(control=1)
        q.step(received=(0x11, False, False))
        self.assertEqual(q.step(pop=True), 0x11)
        self.assertEqual(q.status(), 0x802)  # empty plus sticky activity
        q.step(received=(0x5b, False, False))
        q.step(control=0)
        self.assertEqual(q.status(), 0x809)  # valid/count1 plus activity
        self.assertFalse(q.pending())  # disable masks IRQ, not the byte
        q.step(control=5)
        self.assertEqual(q.status(), 9)  # clear_errors clears activity, keeps byte
        self.assertEqual(q.step(pop=True), 0x5b)
        self.assertEqual(q.status(), 2)
        q.step(received=(0x66, False, False))
        q.__init__()
        self.assertEqual(q.status(), 2)

    def test_adjacent_window_is_not_ps2_or_unmapped(self):
        self.assertEqual(BASE + SIZE, WARM_BASE)
        self.assertNotIn(WARM_BASE, UNMAPPED_BOUNDARIES)
        with self.assertRaises(ValueError): access_legal(WARM_BASE)
        check_adjacent_read((0, 0), 0)
        for response, presented in [((0, 1), 0), ((1, 0), 0), ((0, 0), 1)]:
            with self.assertRaises(AssertionError): check_adjacent_read(response, presented)

    def test_every_word_offset_of_the_window(self):
        legal_reads = {DATA, STATUS, CONTROL}
        for offset in range(0, SIZE, 4):
            address = BASE + offset
            self.assertEqual(access_legal(address), offset in legal_reads, hex(offset))
            self.assertEqual(access_legal(address, write=True, wr_data=1), offset == CONTROL, hex(offset))
            for shift in (1, 2, 3):
                self.assertFalse(access_legal(address + shift))
                self.assertFalse(access_legal(address + shift, write=True, wr_data=1))
            self.assertFalse(access_legal(address, word=False))
            self.assertFalse(access_legal(address, atomic=True))
            self.assertFalse(access_legal(address, pte=True))
        self.assertEqual([register_select(BASE + o) for o in (DATA, STATUS, CONTROL, 0x58, 0)], [0, 1, 2, 3, 3])

    def test_control_write_reserved_bits(self):
        for value in range(8):
            self.assertTrue(access_legal(BASE + CONTROL, write=True, wr_data=value))
        for value in (8, 0x10, 0x100, 0x8000_0000, 0xffff_fff8, 0xf):
            self.assertFalse(access_legal(BASE + CONTROL, write=True, wr_data=value), hex(value))
        self.assertFalse(access_legal(BASE + DATA, write=True, wr_data=0))
        self.assertFalse(access_legal(BASE + STATUS, write=True, wr_data=0))

    def test_outside_window_is_not_a_legality_question(self):
        with self.assertRaises(ValueError):
            access_legal(BASE + SIZE)
        with self.assertRaises(ValueError):
            access_legal(BASE - 4)

    def test_causes(self):
        self.assertEqual(expected_cause(BASE + DATA), 5)
        self.assertEqual(expected_cause(BASE + DATA, write=True), 7)
        self.assertEqual(expected_cause(BASE + DATA + 1, misaligned_width=4), 4)
        self.assertEqual(expected_cause(BASE + DATA + 2, write=True, misaligned_width=4), 6)
        self.assertEqual(expected_cause(BASE + DATA + 1, misaligned_width=1), 5)
        self.assertEqual(PLIC_SOURCE, 2)


try:
    import cocotb
except ImportError:
    cocotb = None

if cocotb is not None:
    @cocotb.test()
    async def ps2_bus_contract(dut):
        from cocotb.triggers import Timer
        import os
        clock_hz = int(os.environ["DV_CLOCK_HZ"])
        half_period_ns, timeout = contract_timing(clock_hz)
        await Timer(1, unit="ns")
        assert int(dut.configured_clock_hz_o.value) == clock_hz
        limit = int(os.environ.get("DV_MAX_CYCLES", "120000"))
        cycles = 0
        model = Queue()
        dut._log.info("seed=%s clock_hz=%d period_ns=%d timeout_cycles=%d limit=%d",
                      os.environ.get("DV_SEED", "74"), clock_hz, 2 * half_period_ns, timeout, limit)

        async def cycle(n=1, pins=None, phase=3):
            nonlocal cycles
            assert n >= 0 and 0 < phase < half_period_ns
            for i in range(n):
                cycles += 1
                assert cycles <= limit, f"cycle budget {cycles}/{limit}"
                dut.clk_i.value = 0
                await Timer(phase, unit="ns")
                if i == 0 and pins:
                    for name, value in pins.items():
                        getattr(dut, name).value = value
                await Timer(half_period_ns - phase, unit="ns")
                dut.clk_i.value = 1
                await Timer(half_period_ns, unit="ns")

        def drive_check(address, write=False, word=True, wr_data=0, atomic=False, pte=False):
            dut.data_addr_Q102H_i.value = address
            dut.data_write_Q102H_i.value = write
            dut.data_word_Q102H_i.value = word
            dut.data_wr_data_Q102H_i.value = wr_data
            dut.data_atomic_Q102H_i.value = atomic
            dut.data_pte_Q102H_i.value = pte

        async def fault(address, **shape):
            """The combinational Q102H verdict the core traps on (no clock edge needed)."""
            drive_check(address, **shape)
            await Timer(1, unit="ns")
            return bool(int(dut.data_access_fault_Q102H_o.value))

        def drive_request(valid, address=0, cmd=CMD_READ, wr_data=0, byte_en=0xf, signed=False):
            dut.req_valid_Q103H_i.value = valid
            dut.req_cmd_Q103H_i.value = cmd
            dut.req_address_Q103H_i.value = address
            dut.req_wr_data_Q103H_i.value = wr_data
            dut.req_byte_en_Q103H_i.value = byte_en
            dut.req_is_signed_Q103H_i.value = signed

        async def access(address, cmd=CMD_READ, wr_data=0, byte_en=0xf, stall=0, held=None):
            """One core access as the pipeline issues it: the Q102H check must admit it, the
            Q103H request advances on one ready edge, the response is read in Q105H after a second advancing edge. With
            `stall`, ready stays low for that many cycles after the advance while `held`
            (address, cmd) is presented as the next, held request: the bus must accept it
            zero times (ps2_req_valid_o low) and the response must hold."""
            assert not await fault(address, write=(cmd == CMD_WRITE), word=(byte_en == 0xf), wr_data=wr_data), hex(address)
            drive_request(1, address, cmd, wr_data, byte_en)
            dut.ready_Q103H_i.value = 1
            await Timer(1, unit="ns")
            presented = int(dut.ps2_req_valid_o.value)
            await cycle()
            drive_request(0)
            await cycle()  # Q104 peripheral result aligns with Q105 response
            if held is None:
                drive_request(0)
            else:
                drive_request(1, held[0], held[1])
            dut.ready_Q103H_i.value = 0 if stall else 1
            await Timer(1, unit="ns")
            assert int(dut.resp_valid_Q105H_o.value)
            result = (int(dut.resp_rd_data_Q105H_o.value), int(dut.resp_error_Q105H_o.value))
            for _ in range(stall):
                assert not int(dut.ps2_req_valid_o.value), "held request accepted during a stall"
                await cycle()
                await Timer(1, unit="ns")
                assert (int(dut.resp_rd_data_Q105H_o.value), int(dut.resp_error_Q105H_o.value)) == result, "response not held"
                assert int(dut.resp_valid_Q105H_o.value)
            if stall:
                dut.ready_Q103H_i.value = 1
            return result, presented

        async def read(address, **kw):
            (value, error), _ = await access(address, CMD_READ, **kw)
            assert not error, hex(address)
            return value

        async def write(address, value, **kw):
            (_, error), _ = await access(address, CMD_WRITE, wr_data=value, **kw)
            assert not error, hex(address)

        async def host(address, data=None, mask=0xf):
            dut.host_address_i.value = address
            dut.host_data_i.value = 0 if data is None else data
            dut.host_mask_i.value = mask
            dut.host_cmd_i.value = CMD_READ if data is None else CMD_WRITE
            await cycle()
            dut.host_cmd_i.value = 0
            await Timer(1, unit="ns")
            status, value = int(dut.host_status_o.value), int(dut.host_rd_data_o.value)
            assert int(dut.host_ready_o.value)
            await cycle()
            return status, value

        async def serial_bit(value, phase=3):
            await cycle(8, {"ps2_data_i": value, "ps2_clk_i": 1}, phase)
            await cycle(8, {"ps2_clk_i": 0}, phase)
            # This stimulus provides a settled falling edge even if no complete
            # byte follows; activity is not inferred from the later timeout.
            model.step(activity=True)

        async def send(value, parity_bad=False, stop=1, phase=3):
            data = [(value >> i) & 1 for i in range(8)]
            for bit in [0, *data, 1 ^ (sum(data) & 1) ^ int(parity_bad), stop]:
                await serial_bit(bit, phase)
            dut.ps2_clk_i.value = 1
            await cycle(8)
            model.step((value, parity_bad, stop == 0))

        async def reset():
            dut.reset_i.value = 1
            dut.ps2_clk_i.value = 1
            dut.ps2_data_i.value = 1
            drive_request(0)
            drive_check(0x8000_0000)
            dut.fetch_addr_Q100H_i.value = 0x8000_0000
            dut.ready_Q103H_i.value = 1
            dut.host_cmd_i.value = 0
            dut.host_address_i.value = 0
            dut.host_data_i.value = 0
            dut.host_mask_i.value = 0xf
            dut.uart_irq_i.value = 0
            await cycle(4)
            dut.reset_i.value = 0
            await cycle(4)
            model.__init__()

        def check_status(expected_mask=0xfff):
            return model.status() & expected_mask

        # --- Reset state and the pre-handshake platform check --------------------
        await reset()
        assert not int(dut.fetch_access_fault_Q101H_o.value)
        assert await read(BASE + STATUS) == 2
        assert await read(BASE + CONTROL) == 0
        assert await read(BASE + DATA) == 0
        assert not int(dut.ps2_irq_o.value)
        checks = 0
        for offset in range(0, SIZE, 4):
            for shift in (0, 1, 2, 3):
                address = BASE + offset + shift
                for shape in ({}, {"write": True, "wr_data": 1}, {"write": True, "wr_data": 8},
                              {"word": False}, {"atomic": True}, {"pte": True}, {"write": True, "wr_data": 0}):
                    assert await fault(address, **shape) == (not access_legal(address, **shape)), (hex(address), shape)
                    checks += 1
        assert not await fault(0x8000_0000) and not await fault(0x1000_0000) and not await fault(PLIC_BASE)
        for address in UNMAPPED_BOUNDARIES:
            assert await fault(address), hex(address)
        assert not await fault(WARM_BASE)
        response, presented = await access(WARM_BASE)
        check_adjacent_read(response, presented)
        # A rejected DATA shape produced no request and no pop: still empty, no error latched
        assert await read(BASE + STATUS) == 2
        dut._log.info("Q102H legality matrix: %d shapes agree with the oracle", checks)

        # --- Enable, receive make/break/extended bytes, drain in order -----------
        await write(BASE + CONTROL, 1)
        model.step(control=1)
        assert await read(BASE + CONTROL) == 1
        for value in (0x1c, 0xf0, 0x1c, 0xe0, 0x75, 0xe0, 0xf0, 0x75):
            await send(value)
        assert int(dut.ps2_irq_o.value)
        assert await read(BASE + STATUS) == check_status()  # full: valid, full, count 8
        for value in (0x1c, 0xf0, 0x1c, 0xe0, 0x75, 0xe0, 0xf0):
            assert await read(BASE + DATA) == model.step(pop=True)
        assert int(dut.ps2_irq_o.value)
        assert await read(BASE + DATA) == model.step(pop=True)  # final byte: level drops
        await Timer(1, unit="ns")
        assert not int(dut.ps2_irq_o.value)
        assert await read(BASE + STATUS) == check_status()
        assert await read(BASE + DATA) == 0  # empty read: defined zero, no underflow

        # --- One-shot acceptance: held request under a stall, then back-to-back --
        for value in (0x11, 0x22, 0x33):
            await send(value)
        (status, error), presented = await access(BASE + STATUS, stall=5, held=(BASE + DATA, CMD_READ))
        assert presented and not error and status == check_status()
        # the held DATA request is now accepted exactly once (ready high again)
        await Timer(1, unit="ns")
        assert int(dut.ps2_req_valid_o.value)
        await cycle()
        drive_request(1, BASE + DATA, CMD_READ)  # a distinct, consecutive DATA request
        await Timer(1, unit="ns")
        assert int(dut.ps2_req_valid_o.value)
        await cycle()
        drive_request(0)
        await Timer(1, unit="ns")
        assert int(dut.resp_rd_data_Q105H_o.value) == model.step(pop=True) == 0x11
        assert not int(dut.ps2_req_valid_o.value)
        await cycle()
        assert int(dut.resp_rd_data_Q105H_o.value) == model.step(pop=True) == 0x22
        assert await read(BASE + DATA) == model.step(pop=True) == 0x33
        # Draining never clears the sticky activity bit (input/HAS.md).
        assert await read(BASE + STATUS) == check_status() == 0x802

        # --- Host access is explicitly unsupported: ERROR, no pop, no side effect --
        await send(0x44)
        assert await host(BASE + DATA) == (HOST_ERROR, 0)
        assert await host(BASE + CONTROL, 0) == (HOST_ERROR, 0)
        assert await host(BASE + STATUS) == (HOST_ERROR, 0)
        assert await read(BASE + CONTROL) == 1
        assert await read(BASE + STATUS) == check_status()
        assert await read(BASE + DATA) == model.step(pop=True) == 0x44
        # other windows keep answering the host
        assert await host(PLIC_PRIORITY(1)) == (HOST_DONE, 0)

        # --- Parity / stop errors travel with the byte; sticky diagnostics --------
        await send(0x1c, parity_bad=True)
        await send(0x2a, stop=0)
        await send(0x3b, parity_bad=True, stop=0)
        assert await read(BASE + STATUS) == check_status()
        for _ in range(3):
            assert await read(BASE + DATA) == model.step(pop=True)
        assert await read(BASE + STATUS) == check_status()
        await write(BASE + CONTROL, 5)  # enable + clear_errors (clears activity too)
        model.step(control=5)
        assert await read(BASE + STATUS) == check_status() == 2

        # --- Incomplete frame: timeout diagnostic, no byte ------------------------
        for bit in [0, 1, 0, 1, 1]:
            await serial_bit(bit)
        await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": 1})
        await cycle(timeout + 4)
        model.step(timeout=True)
        assert await read(BASE + STATUS) == check_status()
        assert check_status() & 0x400
        await write(BASE + CONTROL, 5)
        model.step(control=5)

        # --- Buffer full and overflow: the ninth byte is dropped, flagged ---------
        for value in range(1, 10):
            await send(value)
        assert await read(BASE + STATUS) == check_status()
        assert check_status() & 0x84 == 0x84
        for value in range(1, 9):
            assert await read(BASE + DATA) == model.step(pop=True) == value
        assert await read(BASE + DATA) == 0
        await write(BASE + CONTROL, 5)
        model.step(control=5)

        # --- IRQ delivery through the PLIC: source 2 beside the UART's source 1 ---
        await write(PLIC_PRIORITY(PLIC_SOURCE), 1)
        await write(PLIC_PRIORITY(1), 1)
        await write(PLIC_ENABLE0, (1 << PLIC_SOURCE) | (1 << 1))
        await write(PLIC_THRESHOLD0, 0)
        assert not int(dut.ctx_eip_o.value) & 1
        await send(0x5a)
        await send(0x5b)
        await Timer(1, unit="ns")
        assert int(dut.ps2_irq_o.value) and (int(dut.ctx_eip_o.value) & 1)
        assert await read(PLIC_PENDING) == (1 << PLIC_SOURCE)
        assert await read(PLIC_CLAIM0) == PLIC_SOURCE
        await Timer(1, unit="ns")
        assert not int(dut.ctx_eip_o.value) & 1  # in service: no second interrupt
        assert await read(BASE + DATA) == model.step(pop=True) == 0x5a
        await write(PLIC_CLAIM0, PLIC_SOURCE)  # complete: still nonempty, pends again
        await Timer(1, unit="ns")
        assert int(dut.ctx_eip_o.value) & 1
        await write(BASE + CONTROL, 0)  # disable masks the level, keeps the byte
        model.step(control=0)
        await Timer(1, unit="ns")
        assert not int(dut.ps2_irq_o.value) and not int(dut.ctx_eip_o.value) & 1
        assert await read(BASE + STATUS) == check_status() == 0x809
        await write(BASE + CONTROL, 1)
        model.step(control=1)
        await Timer(1, unit="ns")
        assert int(dut.ps2_irq_o.value) and (int(dut.ctx_eip_o.value) & 1)
        assert await read(BASE + DATA) == model.step(pop=True) == 0x5b
        await Timer(1, unit="ns")
        assert not int(dut.ctx_eip_o.value) & 1
        # UART source 1 is untouched by the PS/2 source
        dut.uart_irq_i.value = 1
        await Timer(1, unit="ns")
        assert int(dut.ctx_eip_o.value) & 1
        assert await read(PLIC_CLAIM0) == 1
        dut.uart_irq_i.value = 0
        await write(PLIC_CLAIM0, 1)
        await Timer(1, unit="ns")
        assert not int(dut.ctx_eip_o.value) & 1

        # --- Reset: cancels a posted response, empties the FIFO, disables --------
        await send(0x66)
        await send(0x67)
        drive_request(1, BASE + DATA, CMD_READ)
        await cycle()
        drive_request(0)
        dut.reset_i.value = 1
        await cycle(2)
        dut.reset_i.value = 0
        await Timer(1, unit="ns")
        assert not int(dut.resp_valid_Q105H_o.value) and not int(dut.ps2_irq_o.value)
        await cycle(2)
        model.__init__()
        assert await read(BASE + STATUS) == 2
        assert await read(BASE + CONTROL) == 0
        assert await fault(BASE + DATA, word=False)
        assert not await fault(BASE + DATA)
        dut._log.info("PS2 canonical bus contract PASS cycles=%d limit=%d clock_hz=%d period_ns=%d timeout_cycles=%d",
                      cycles, limit, clock_hz, 2 * half_period_ns, timeout)


if __name__ == "__main__":
    unittest.main()
