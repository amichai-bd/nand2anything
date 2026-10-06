"""Real bus read-lane sideband and signed/unsigned extraction, without a CPU."""

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def load_byte_mask(d):
    zero_inputs = """clk rst valid advance signed_read command host_command
        address write_data lookup_address byte_enable host_address host_data host_mask""".split()
    for name in zero_inputs:
        getattr(d, name).value = 0

    async def tick(**values):
        d.clk.value = 0
        for name, value in values.items():
            if name == "mem_req_Q103H":
                for port, field in dict(command=value >> 69, address=(value >> 37) & 0xffffffff,
                                       write_data=(value >> 5) & 0xffffffff,
                                       byte_enable=(value >> 1) & 15, signed_read=value & 1).items():
                    getattr(d, port).value = field
            else:
                getattr(d, {"ready_Q103H": "advance", "mem_req_valid_Q103H": "valid"}.get(name, name)).value = value
        await Timer(20, unit="ns")
        before = int(d.ram_read_byte_en_Q103H.value)
        d.clk.value = 1
        await Timer(20, unit="ns")
        return before, (int(d.read_data.value) << 2) | (int(d.response_valid.value) << 1) | int(d.response_error.value)

    await tick(rst=1)
    await tick(rst=0, ready_Q103H=1)
    word = bytes((0xA5, 0x80, 0xFE, 0x81))
    count = 0
    for size, offsets in ((1, range(4)), (2, (0, 2)), (4, (0,))):
        for offset in offsets:
            for signed in (False, True):
                address = 0x80010000 + offset
                mask = (1 << size) - 1
                # Public packed request: cmd2/address32/data32/mask4/signed1.
                request = (1 << 69) | (address << 37) | (mask << 1) | int(signed)
                before, _ = await tick(mem_req_Q103H=request, mem_req_valid_Q103H=1)
                assert before == mask << offset, (size, offset, signed, before)
                before, response = await tick(mem_req_valid_Q103H=0, mem_req_Q103H=0)
                expected = int.from_bytes(word[offset:offset + size], "little", signed=signed) & 0xffffffff
                assert before == 0
                assert response & 3 == 2, ("response valid/error", response)
                assert response >> 2 == expected, (size, offset, signed, response >> 2, expected)
                # Response metadata stays attached while the CPU holds it.
                _, held = await tick(ready_Q103H=0, mem_req_Q103H=(1 << 69))
                assert held == response, ("held load changed", held, response)
                await tick(ready_Q103H=1, mem_req_Q103H=0)
                count += 1
    # A store has positioned write lanes, but no read-byte obligation.
    store = (2 << 69) | (0x80010001 << 37) | (0xCC << 5) | (1 << 1)
    before, _ = await tick(mem_req_valid_Q103H=1, mem_req_Q103H=store)
    assert before == 0
    await tick(mem_req_valid_Q103H=0, mem_req_Q103H=0)
    d._log.info("LOAD_BYTE_MASK PASS seed=175 cases=%d", count)
