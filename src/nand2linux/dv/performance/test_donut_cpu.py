"""Real core, deterministic memory, bounded C workload; no Linux or UART."""

import json
import time
from pathlib import Path
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer
from .donut_program import compile_programs


@cocotb.test(timeout_time=160_000_000, timeout_unit="ns")
async def donut_cpu(dut):
    programs = compile_programs()
    dut.force_hold.value = 0
    dut.rst.value = 1
    dut.load_we.value = 0
    dut.load_index.value = 0
    dut.load_word.value = 0
    dut.unit_rst.value = 1
    dut.unit_req.value = 0
    dut.unit_ready.value = 0
    dut.unit_kill.value = 0
    dut.unit_op.value = 0
    dut.unit_a.value = 0
    dut.unit_b.value = 0
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    results = []
    for program in programs:
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        await FallingEdge(dut.clk)
        dut.load_we.value = 1
        for index, word in enumerate(program["words"]):
            dut.load_index.value = index
            dut.load_word.value = word
            await FallingEdge(dut.clk)
        dut.load_we.value = 0
        dut.rst.value = 0
        start = time.monotonic()
        for _ in range(200):
            await Timer(400_000, unit="ns")
            if int(dut.done.value):
                break
        else:
            raise AssertionError(f"2M cycle bound: pc={int(dut.last_pc.value):08x}")
        result = {
            key: int(getattr(dut, key).value)
            for key in ["digest", "cycles", "retired", "mul_wait", "div_wait"]
        }
        names = ["mul", "mulh", "mulhsu", "mulhu", "div", "divu", "rem", "remu"]
        result["mcounts"] = {
            name: (int(dut.mcounts.value) >> (32 * i)) & 0xFFFFFFFF
            for i, name in enumerate(names)
        }
        result.update(
            name=program["name"],
            wall_seconds=time.monotonic() - start,
            ipc=result["retired"] / result["cycles"],
        )
        assert result["digest"] == program["expected_digest"], result
        assert result["mul_wait"] == 2 * sum(result["mcounts"][n] for n in names[:4]), (
            result
        )
        # Operand-dependent divider latency is checked exactly by the direct
        # arithmetic test. Here the real instruction stream must still match
        # the independent digest and beat the previous 33-wait-cycle divider.
        divides = sum(result["mcounts"][n] for n in names[4:])
        assert divides <= result["div_wait"] <= 34 * divides, result
        if divides:
            assert result["div_wait"] < 33 * divides, result
        assert result["mcounts"]["mul"] > 0 and result["retired"] > 0, result
        results.append(result)
        dut._log.info("DONUT_CPU %s", json.dumps(result))
    Path("donut-cpu.json").write_text(json.dumps(results, indent=2) + "\n")
