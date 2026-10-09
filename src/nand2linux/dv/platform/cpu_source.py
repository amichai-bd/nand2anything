"""Explicit virtual CPU registered producers for simulation-only halt/host ports.

These ports are not physical registers or SDC endpoints. A source launches a
complete field bundle 1ps after a measured CPU rising edge and holds it through
all subsequent fast edges until another CPU launch. The 1ps settle is simulator
scheduling, not a transport stage. Cold abort may seed fields asynchronously.
"""
from dataclasses import dataclass, field

import cocotb
from cocotb.triggers import Event, First, ReadOnly, RisingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

FIELDS = ('halt', 'host_cmd', 'host_address', 'host_data', 'host_mask')
SETTLE_PS = 1
_MODELS = {}


class SourcePhaseError(AssertionError):
    """A real external source changed outside its registered launch phase."""


@dataclass
class SourceContract:
    period_ps: int
    first_rising_ps: int | None = None
    previous: tuple | None = None
    last_ordinary_change_ps: int | None = None
    records: list = field(default_factory=list)

    def observe(self, time_ps, values, cold_abort=False):
        values = tuple(values)
        # Cold reset aborts the ordinary hold even when no field changes.
        # A reset-only ValueChange must not leave stale launch history behind.
        if cold_abort:
            self.last_ordinary_change_ps = None
        if values == self.previous:
            return
        if cold_abort:
            label = 'async_cold_seed'
        else:
            if self.last_ordinary_change_ps is not None and time_ps-self.last_ordinary_change_ps < self.period_ps:
                raise SourcePhaseError(('short-held virtual CPU source', time_ps, values))
            if self.first_rising_ps is None or (time_ps-self.first_rising_ps) % self.period_ps != SETTLE_PS:
                raise SourcePhaseError(('off-phase virtual CPU source', time_ps, values))
            self.last_ordinary_change_ps = time_ps
            label = 'virtual_cpu_registered_launch'
        self.records.append(dict(time_ps=time_ps, values=values, source_class=label))
        self.previous = values


class CpuSource:
    def __init__(self, dut, *, clock=None, fields=FIELDS, reset=None):
        self.dut = dut
        self.clock = dut.clk if clock is None else clock
        self.fields = tuple(fields)
        self.reset = dut.rst if reset is None else reset
        self.contract = SourceContract(period_ps=40_000)
        self.ready = Event()
        self.clock_probe = cocotb.start_soon(self._measure_clock())
        self.guard = cocotb.start_soon(self._watch_sources())

    def values(self):
        return tuple(int(getattr(self.dut, name).value) for name in self.fields)

    async def _measure_clock(self):
        await RisingEdge(self.clock)
        first = int(get_sim_time(unit='ps'))
        await RisingEdge(self.clock)
        second = int(get_sim_time(unit='ps'))
        assert second-first == self.contract.period_ps, ('virtual source CPU period', first, second)
        self.contract.first_rising_ps = first
        self.ready.set()

    async def _watch_sources(self):
        await Timer(SETTLE_PS, unit='ps')
        self.contract.observe(int(get_sim_time(unit='ps')), self.values(),
                              cold_abort=bool(int(self.reset.value)))
        signals = [getattr(self.dut, name) for name in self.fields] + [self.reset]
        while True:
            await First(*(ValueChange(signal) for signal in signals))
            await ReadOnly()
            self.contract.observe(int(get_sim_time(unit='ps')), self.values(),
                                  cold_abort=bool(int(self.reset.value)))

    async def launch(self, updates):
        assert set(updates) <= set(self.fields), ('unknown virtual source field', updates)
        if all(int(getattr(self.dut,name).value)==value for name,value in updates.items()):
            return
        # Reset seeding is a distinct asynchronous abort class. Ordinary warm
        # requests do not enter this exception.
        if int(self.reset.value):
            await Timer(SETTLE_PS,unit='ps')
            complete=dict(zip(self.fields,self.values()))
            complete.update(updates)
            for name,value in complete.items():getattr(self.dut,name).value=value
            await Timer(SETTLE_PS,unit='ps')
            return
        await self.ready.wait()
        now = int(get_sim_time(unit='ps'))
        phase = (now-self.contract.first_rising_ps) % self.contract.period_ps
        if phase != 0:
            await RisingEdge(self.clock)
        await Timer(SETTLE_PS, unit='ps')
        complete = dict(zip(self.fields, self.values()))
        complete.update(updates)
        for name, value in complete.items():
            getattr(self.dut, name).value = value
        # Return after the atomic field bundle has settled. A second command
        # cannot overwrite the clear/valid launch at this same source edge.
        await Timer(SETTLE_PS, unit='ps')


def install(dut):
    key = id(dut)
    if key not in _MODELS or _MODELS[key].guard.done():
        _MODELS[key] = CpuSource(dut)
    return _MODELS[key]


async def launch(dut, **updates):
    await install(dut).launch(updates)
