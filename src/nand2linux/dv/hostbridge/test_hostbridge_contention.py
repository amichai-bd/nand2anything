"""Full frames from real VGA RAM while the core owns the shared read/write port."""
import cocotb
from cocotb.triggers import FallingEdge, Timer
from .test_hostbridge import Driver, WINDOW, hb


@cocotb.test()
async def hostbridge_contention(dut):
    drv = Driver(dut)
    await drv.start()
    words = [0x40000000 | i * 0x10001 for i in range(600)]
    await drv.preload(words)
    assert (await drv.transact(hb.ping(1, 0xabcdef01))).ok
    running, continuous = True, False
    blocked = 0
    accepted = []

    async def core_writer():
        nonlocal blocked
        cycle, held_address = 0, None
        while running:
            await FallingEdge(dut.clk_i)
            # Repeated writes to one visible cell preserve its known value;
            # every other address still has its unique, independently expected word.
            dut.mem_wr_valid_i.value = int(continuous or cycle % 9 < 5)
            dut.mem_wr_index_i.value = 511
            dut.mem_wr_data_i.value = words[511]
            await Timer(1, unit='ns')
            valid = int(dut.host_valid_o.value)
            ready = int(dut.host_ready_o.value)
            address = int(dut.host_address_o.value)
            if valid:
                if held_address is not None:
                    assert address == held_address, 'request changed before admission'
                if not ready:
                    blocked += 1
                    held_address = address
                else:
                    accepted.append(address)
                    held_address = None
            else:
                held_address = None  # abort/timeout is allowed to withdraw
            cycle += 1

    writer = cocotb.start_soon(core_writer())
    start = len(drv.wire.responses)
    await drv.send_wire(hb.request(4, 2, address=WINDOW, data=0x12345678, byte_en=15, version=2))
    for _ in range(15000):
        await drv.tick()
        if len(drv.wire.responses) >= start+11:
            break
    responses = drv.wire.responses[start:]
    assert len(responses) == 11, responses
    captured = []
    for index, reply in enumerate(responses):
        assert (reply.seq, reply.data, reply.byte_en) == (2, 0x12345678, 15), reply
        assert reply.address == WINDOW + min(index*256, 2400), reply
        if index < 10:
            assert reply.ok and len(reply.payload) == (64 if index < 9 else 24), reply
            captured.extend(reply.payload)
        else:
            assert reply.status == 13 and reply.burst == 0, reply
    assert captured == words, next(((i, a, b) for i, (a,b) in enumerate(zip(captured,words)) if a != b), None)
    assert accepted == [WINDOW+4*i for i in range(600)], accepted
    assert blocked > 100, blocked
    # Permanent contention must terminate with a framed error, never publish
    # a stale/partial chunk, and leave the executor able to release ownership.
    continuous = True
    start = len(drv.wire.responses)
    before = len(accepted)
    response = await drv.transact(hb.request(4, 3, address=WINDOW, data=0x87654321, byte_en=15, version=2))
    assert (response.status, response.seq, response.address, response.data, response.burst) == (11, 3, WINDOW, 0x87654321, 0), response
    assert len(drv.wire.responses) == start+1 and len(accepted) == before
    running = False
    await drv.tick(2)
    writer.cancel()
    dut.mem_wr_valid_i.value = 0
    assert (await drv.transact(hb.request(hb.CMD["PING"], 4, address=0xabcdef01, data=0))).ok
    assert int(dut.owned_o.value) == 0
    dut._log.info('REAL_VGA_STREAM PASS 600 exact words, admissions=%d blocked_cycles=%d bounded-error/release cycles=%d', len(accepted), blocked, drv.cycles)
