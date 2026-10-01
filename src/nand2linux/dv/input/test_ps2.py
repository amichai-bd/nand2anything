"""Offline specification vectors. These tests do not execute SystemVerilog."""
import unittest
from src.nand2linux.dv.input.ps2_model import Queue, decode_frame, timeout_cycles
from src.common.dv.ps2.timing import contract_timing


class ProtocolTests(unittest.TestCase):
    def test_incomplete_clock_activity_and_timeout_are_separate(self):
        q = Queue()
        q.step(control=1)
        for _ in range(5):
            q.step(activity=True)
            self.assertEqual(q.status(), 0x802)
        self.assertFalse(q.pending())
        self.assertEqual(list(q.items), [])
        q.step(timeout=True)
        self.assertEqual(q.status(), 0xc02)
        q.step(control=5)
        self.assertEqual(q.status(), 2)
        q.step(timeout=True)
        self.assertEqual(q.status(), 0x402)  # timeout does not fabricate activity

    def test_disabled_edges_and_reset_do_not_create_activity(self):
        q = Queue()
        q.step(activity=True, timeout=True)
        self.assertEqual(q.status(), 2)
        q.step(control=1)
        q.step(activity=True)
        q.step(control=0)
        q.step(activity=True)
        self.assertEqual(q.status(), 0x802)  # disable preserves old activity
        q.step(control=4)
        q.step(activity=True, timeout=True)
        self.assertEqual(q.status(), 2)
        q.__init__()
        self.assertEqual(q.status(), 2)

    def test_control_aborts_coincident_activity_and_receive(self):
        for control in range(8):
            for old_activity in (False, True):
                with self.subTest(control=control, old_activity=old_activity):
                    q = Queue()
                    q.step(control=1)
                    q.step(activity=old_activity)
                    q.step(received=(0x31, True, True), activity=True,
                           timeout=True, control=control)
                    self.assertEqual(q.status(), 0x802 if old_activity and not control & 4 else 2)
                    self.assertEqual(q.enabled, bool(control & 1))
                    self.assertEqual(list(q.items), [])

    def test_all_bytes_and_error_tags(self):
        for value in range(256):
            data = [(value >> i) & 1 for i in range(8)]
            bits = [0, *data, 1 ^ (sum(data) & 1), 1]
            self.assertEqual(decode_frame(bits), (value, False, False))
            bits[9] ^= 1
            self.assertEqual(decode_frame(bits), (value, True, False))
            bits[10] = 0
            self.assertEqual(decode_frame(bits), (value, True, True))
            bits[0] = 1
            self.assertIsNone(decode_frame(bits))

    def test_clock_derivation(self):
        self.assertEqual(timeout_cycles(12500000), 2500)
        self.assertEqual(timeout_cycles(25000000), 5000)
        self.assertEqual(timeout_cycles(12500001), 2501)
        with self.assertRaises(ValueError):
            timeout_cycles(0)

    def test_contract_clock_and_timeout(self):
        self.assertEqual(contract_timing(25_000_000), (20, 5000))
        self.assertEqual(contract_timing(12_500_000), (40, 2500))
        for hz in (25_000_000, 12_500_000):
            half_ns, cycles = contract_timing(hz)
            self.assertEqual(2 * half_ns * cycles, 200_000)
            self.assertEqual(cycles, timeout_cycles(hz))
        for invalid in (None, True, 0, 12_500_001, 12_500_000.0, "12500000"):
            with self.assertRaises(ValueError):
                contract_timing(invalid)

    def test_raw_prefixes_and_tags(self):
        q = Queue()
        q.step(control=1)
        for b in (0xe0, 0xf0, 0x75):
            q.step((b, False, False))
        q.step((0x1c, True, True))
        self.assertEqual([q.step(pop=True) for _ in range(4)], [0xe0, 0xf0, 0x75, 0x31c])
        self.assertEqual(q.status() & 0x700, 0x700)

    def test_full_pop_push_and_drop(self):
        q = Queue()
        q.step(control=1)
        for b in range(8):
            q.step((b, False, False))
        self.assertEqual(q.step((8, False, False), pop=True), 0)
        q.step((9, False, False))
        self.assertEqual(list(q.items), list(range(1, 9)))
        self.assertTrue(q.status() & 0x80)
        self.assertEqual([q.step(pop=True) for _ in range(8)], list(range(1, 9)))
        self.assertEqual(q.step(pop=True), 0)

    def test_control_priority_disable_and_timeout(self):
        q = Queue()
        q.step(control=1)
        q.step((1, False, False))
        q.step((2, True, True), control=6)
        self.assertEqual(q.status(), 2)
        q.step((3, False, False), timeout=True)
        self.assertEqual(q.status(), 2)
        q.step(control=1)
        q.step(timeout=True)
        self.assertEqual(q.status(), 0x402)
        with self.assertRaises(ValueError):
            q.step(control=8)

    def test_irq_enable_preserves_queue(self):
        q = Queue()
        self.assertFalse(q.pending())
        q.step((1, False, False))
        self.assertEqual(q.status(), 2)
        q.step(control=1)
        q.step((1, False, False))
        self.assertTrue(q.pending())
        q.step(control=0)
        self.assertFalse(q.pending())
        self.assertEqual(list(q.items), [1])
        q.step(control=1)
        self.assertTrue(q.pending())


# Optional simulator entry point; unittest remains independent of cocotb.
try:
    import cocotb
except ImportError:
    cocotb = None

if cocotb is not None:
    @cocotb.test()
    async def public_port_fifo(dut):
        from cocotb.triggers import Timer
        import os
        clock_hz = int(os.environ["DV_CLOCK_HZ"])
        half_period_ns, timeout = contract_timing(clock_hz)
        await Timer(1, unit="ns")  # settle the fixture's public configuration output
        assert int(dut.configured_clock_hz_o.value) == clock_hz
        limit = int(os.environ.get("DV_MAX_CYCLES", "250000"))
        cycles = 0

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

        async def transaction(reg, write=False, data=0, strobe=15, stall=0):
            dut.request_register_i.value = reg
            dut.request_write_i.value = write
            dut.request_data_i.value = data
            dut.request_strobe_i.value = strobe
            dut.request_valid_i.value = 1
            dut.response_ready_i.value = 0
            await cycle()
            dut.request_valid_i.value = 0
            await Timer(1, unit="ns")
            assert int(dut.response_valid_o.value)
            result = (int(dut.response_data_o.value), int(dut.response_error_o.value))
            for _ in range(stall):
                await cycle()
                assert not int(dut.request_ready_o.value)
                assert result == (int(dut.response_data_o.value), int(dut.response_error_o.value))
            dut.response_ready_i.value = 1
            await cycle()
            return result

        async def serial_bit(value, phase=3):
            await cycle(8, {"ps2_data_i": value, "ps2_clk_i": 1}, phase)
            await cycle(8, {"ps2_clk_i": 0}, phase)

        async def send(value, parity_bad=False, stop=1, phase=3):
            data = [(value >> i) & 1 for i in range(8)]
            for bit in [0, *data, 1 ^ (sum(data) & 1) ^ int(parity_bad), stop]:
                await serial_bit(bit, phase)
            dut.ps2_clk_i.value = 1
            await cycle(8)

        dut.reset_i.value = 1
        dut.ps2_clk_i.value = 1
        dut.ps2_data_i.value = 1
        dut.request_valid_i.value = 0
        dut.request_write_i.value = 0
        dut.request_register_i.value = 0
        dut.request_data_i.value = 0
        dut.request_strobe_i.value = 0
        dut.response_ready_i.value = 0
        await cycle(4)
        dut.reset_i.value = 0
        await cycle(4)
        assert await transaction(1) == (2, 0)

        assert await transaction(2, True, 1, 1) == (0, 1)
        assert await transaction(2, True, 1) == (0, 0)
        expected = [0xe0, 0xf0, 0x75, 0, 1, 2, 3, 4]
        for value in expected:
            await send(value)
        await send(5)
        assert int(dut.data_pending_o.value)
        status, error = await transaction(1)
        assert not error and status & 0xff == 0xc5
        assert await transaction(2, True, 0) == (1, 0)
        assert not int(dut.data_pending_o.value)
        for value in expected:
            assert await transaction(0, stall=4) == (value, 0)
        assert await transaction(0) == (0, 0)
        assert await transaction(2, True, 7) == (0, 0)
        await send(0x1c, parity_bad=True, stop=0)
        assert await transaction(0) == (0x31c, 0)
        dut.reset_i.value = 1
        await cycle(2)
        dut.reset_i.value = 0
        await cycle(2)
        assert await transaction(1) == (2, 0)

        # Reserved/lane errors cannot disable, clear FIFO, or clear diagnostics.
        await transaction(2, True, 7)
        await send(0x42, parity_bad=True)
        before = await transaction(1)
        for strobe in range(15):
            assert await transaction(2, True, 6, strobe) == (1, 1)
            assert await transaction(1) == before
        for reserved in (8, 0x80000000):
            assert await transaction(2, True, reserved | 6) == (1, 1)
            assert await transaction(1) == before
        assert await transaction(3) == (0, 1)
        assert await transaction(0) == (0x142, 0)
        await transaction(2, True, 7)
        assert await transaction(1) == (2, 0)  # clears activity as well as errors

        # Fill and consume a serial stop on the same rising edge as a full FIFO
        # DATA pop. Two public synchronizers consume the raw edge on cycle3.
        for value in range(8):
            await send(value, phase=19)
        data = [(8 >> i) & 1 for i in range(8)]
        for bit in [0, *data, 1 ^ (sum(data) & 1)]:
            await serial_bit(bit, phase=1)
        await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": 1}, phase=1)
        await cycle(2, {"ps2_clk_i": 0}, phase=1)
        dut.request_register_i.value = 0
        dut.request_write_i.value = 0
        dut.request_valid_i.value = 1
        dut.response_ready_i.value = 0
        await cycle()
        dut.request_valid_i.value = 0
        assert int(dut.response_valid_o.value)
        assert int(dut.response_data_o.value) == 0
        assert not int(dut.response_error_o.value)
        dut.response_ready_i.value = 1
        await cycle(8, {"ps2_clk_i": 1})
        status, error = await transaction(1)
        assert not error and status & 0xff == 0x45  # still full, no overflow
        for value in range(1, 9):
            assert await transaction(0, stall=2) == (value, 0)

        # A held request while ready=0 causes no acceptance; two valid/ready
        # cycles deliberately denote two distinct accepted local transactions.
        for value in (0x11, 0x22, 0x33):
            await send(value, phase=7)
        dut.request_register_i.value = 1
        dut.request_valid_i.value = 1
        dut.response_ready_i.value = 0
        await cycle()  # occupy response with STATUS
        held_status = int(dut.response_data_o.value)
        dut.request_register_i.value = 0
        await cycle(5)  # valid held, ready low: no DATA pop
        assert not int(dut.request_ready_o.value)
        assert int(dut.response_data_o.value) == held_status
        dut.response_ready_i.value = 1
        await cycle()  # accept DATA11
        assert int(dut.response_data_o.value) == 0x11
        await cycle()  # accept distinct DATA22
        assert int(dut.response_data_o.value) == 0x22
        dut.request_valid_i.value = 0
        await cycle()
        assert await transaction(0) == (0x33, 0)
        assert await transaction(0) == (0, 0)

        # CONTROL acceptance on the consumed STOP edge has priority over both
        # byte publication and diagnostics. Keep an older good byte queued so
        # all eight enable/clear_fifo/clear_errors policies are distinguishable.
        for control in range(8):
            await transaction(2, True, 7)
            await send(0x55)
            data = [(0xaa >> i) & 1 for i in range(8)]
            bad_parity = sum(data) & 1  # even rather than odd parity
            for bit in [0, *data, bad_parity]:
                await serial_bit(bit, phase=19)
            await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": 0}, phase=19)
            await cycle(2, {"ps2_clk_i": 0}, phase=19)
            # Third edge consumes the synchronized malformed stop AND CONTROL.
            dut.request_register_i.value = 2
            dut.request_write_i.value = 1
            dut.request_data_i.value = control
            dut.request_strobe_i.value = 15
            dut.request_valid_i.value = 1
            dut.response_ready_i.value = 0
            await cycle()
            dut.request_valid_i.value = 0
            assert int(dut.response_valid_o.value)
            assert int(dut.response_data_o.value) == 1  # old enable readback
            assert not int(dut.response_error_o.value)
            dut.response_ready_i.value = 1
            await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": 1})
            await cycle(timeout + 4)  # no delayed publication or ghost timeout
            retained = not bool(control & 2)
            activity = not bool(control & 4)
            expected_status = (9 if retained else 2) | (0x800 if activity else 0)
            assert await transaction(1) == (expected_status, 0), control
            assert await transaction(2) == (control & 1, 0), control
            assert int(dut.data_pending_o.value) == int(retained and bool(control & 1))
            assert await transaction(0) == (0x55 if retained else 0, 0), control
            assert await transaction(0) == (0, 0), control

        # Reset, disabling and enabled CONTROL abort every partial frame phase.
        frame = [0, 0, 1, 0, 1, 1, 0, 1, 0, 1, 1]  # byte5a, odd parity
        for boundary in range(11):
            for action in ("reset", "disable", "abort"):
                await transaction(2, True, 7)
                for bit in frame[:boundary]:
                    await serial_bit(bit, phase=7)
                if action == "reset":
                    dut.reset_i.value = 1
                    await cycle(4)
                    dut.reset_i.value = 0
                    await cycle(4)
                else:
                    await transaction(2, True, 0 if action == "disable" else 1)
                await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": 1})
                await cycle(timeout + 4)
                status, error = await transaction(1)
                assert not error and status & 0x7ff == 2, (boundary, action, status)
                await transaction(2, True, 1)
                await send(0x69)
                assert await transaction(0) == (0x69, 0)
        dut._log.info("wrapper boundary matrix PASS cycles=%d limit=%d clock_hz=%d period_ns=%d timeout_cycles=%d",
                      cycles, limit, clock_hz, 2 * half_period_ns, timeout)


if __name__ == "__main__":
    unittest.main()
