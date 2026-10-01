import cocotb
from cocotb.triggers import Timer


@cocotb.test(timeout_time=1, timeout_unit="us")
async def assignment_contract(dut):
    dut.clk_i.value = 0
    words = [0x34, 0x56]
    previous = 0x12
    for cycle, (reset, index, data) in enumerate(
        [(1, 0, 0xFF), (0, 0, 0x21), (0, 1, 0x43),
         (0, 0, 0x65), (1, 1, 0xFF), (0, 1, 0x87)]
    ):
        dut.reset_i.value = reset
        dut.index_i.value = index
        dut.data_i.value = data
        await Timer(20, unit="ns")
        dut.clk_i.value = 1
        await Timer(1, unit="ns")
        if reset:
            expected = (0x12, 0, 0, 0)
            words, previous = [0x34, 0x56], 0x12
        else:
            expected = (data, previous, words[index], data)
            words[index], previous = data, data
        observed = tuple(int(getattr(dut, name).value) for name in
                         ("q_o", "old_q_o", "array_old_o", "priority_o"))
        assert observed == expected, (
            f"cycle={cycle} reset={reset} index={index} "
            f"expected={expected} observed={observed}"
        )
        dut.clk_i.value = 0
        await Timer(19, unit="ns")
