"""Public-port warm-stall placement and exact acceptance/first-retire checks."""
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

# dirty_eviction needs a queued MC writeback and an accepted, unreturned
# D store fill at acceptance: reset must drain both.
LIVE_MASK = {'dirty_eviction': 12, 'lr_sc': 1, 'sv32_walk': 2, 'uart_tx': 0}


def acceptance_check(name, before, count, live):
    assert count == before + 1, (name, 'request not accepted exactly once', before, count)
    mask = LIVE_MASK[name]
    assert live & mask == mask, (name, 'phase absent at actual acceptance', live, mask)


def first_retire_check(seen, record, reset_pc, first_word):
    assert seen, 'no first post-reset retirement captured'
    assert (record['pc'], record['instruction'], record['trap']) == (reset_pc, first_word, 0), record


async def request_when_live(dut, program, address, key, retire_before, console_before):
    """Bounded phase search, one write only; drive before the acceptance edge.

    Live signals are registered state or predicates over registered state.
    Device updates at falling settle before inspection. The fixture snapshots
    actual request_accept and live/model-write values at the following host
    rising edge, before NBA. A changed/disappeared phase fails, never retries.
    """
    mask = LIVE_MASK[program.name]
    for _ in range(program.settle_cycles):
        await FallingEdge(dut.clk)
        await ReadOnly()
        ran = int(dut.retire_count.value) > retire_before
        live = int(dut.warm_live.value)
        uart_seen = program.name != 'uart_tx' or int(dut.console_count.value) > console_before
        if ran and live & mask == mask and uart_seen:
            before = int(dut.warm_accept_count.value)
            await Timer(1, unit='ns')
            dut.host_address.value = address
            dut.host_data.value = key
            dut.host_mask.value = 15
            dut.host_cmd.value = 2
            await RisingEdge(dut.clk)
            await ReadOnly()
            acceptance_check(program.name, before, int(dut.warm_accept_count.value),
                             int(dut.warm_accept_live.value))
            status = int(dut.host_status.value)
            baseline = int(dut.warm_accept_writes.value)
            await FallingEdge(dut.clk)
            await Timer(1, unit='ns')
            dut.host_cmd.value = 0
            if status == 0:
                await RisingEdge(dut.clk)
                await ReadOnly()
                status = int(dut.host_status.value)
            assert status == 1, (program.name, 'accepted write not acknowledged', status)
            return before + 1, baseline
    raise AssertionError(f'{program.name}: live phase not found in {program.settle_cycles} cycles')
