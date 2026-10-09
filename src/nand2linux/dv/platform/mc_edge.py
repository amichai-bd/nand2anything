"""Passive pre-edge CPU-consumer/MC-enqueue comparison for the fast SoC.

The clock oracle uses measured CPU edges, independently of mem_last. Packed
field positions describe the public t_mc_cross_request contract, not flattened
producer register offsets or physical SDC endpoints.
"""
from cocotb.triggers import FallingEdge, ReadOnly, Timer
from cocotb.utils import get_sim_time


class McEdgeContract:
    # fetch/data/fill line requests plus their defined owner/demand metadata.
    READ_BITS = (
        ((321,29),(260,3)), ((292,29),), ((263,29),(257,3),(256,1)))
    WRITE_BITS = (((157,70),),((0,157),))

    def __init__(self, first_cpu_edge_ps, period_ps=40000):
        self.first = first_cpu_edge_ps
        self.period = period_ps
        self.previous = None
        self.rows = []
        self.read_counts = [0,0,0]
        self.write_counts = [0,0]
        self.held_counts = [0,0,0]
        self.held_fetch = None

    @staticmethod
    def fields(packet, positions):
        return tuple((packet >> offset) & ((1 << width)-1)
                     for offset,width in positions)

    def check(self, edge_ps, *, abort, aligned, cpu_offer, fast_offer,
              cpu_reads, fast_reads, cpu_writes, fast_writes,
              cpu_promote, fast_promote, cpu_ready=None, fast_ready=None):
        common = (edge_ps-self.first) % self.period == 0
        if abort:
            self.previous = None
            self.held_fetch = None
            return
        assert bool(aligned) == common, ('MC phase vs measured CPU clock',edge_ps,aligned)
        # A common edge consumes the offer launched after the PREVIOUS CPU
        # edge. Its own post-edge publication belongs to the next period.
        period = (edge_ps-self.first-1) // self.period
        if self.previous is not None and self.previous[0] == period:
            assert cpu_offer == self.previous[1], ('CPU offer changed within slow period',edge_ps)
        self.previous = period,cpu_offer
        assert fast_reads == (cpu_reads if common else 0), (
            'CPU take/MC enqueue mismatch',edge_ps,cpu_reads,fast_reads)
        assert fast_writes == (cpu_writes if common else 0), (
            'CPU post/MC write removal mismatch',edge_ps,cpu_writes,fast_writes)
        assert fast_promote == (cpu_promote if common else 0), (
            'CPU/MC promotion mismatch',edge_ps,cpu_promote,fast_promote)
        if common:
            valid=sum(((cpu_offer >> bit) & 1) << channel
                      for channel,bit in enumerate((349,320,291)))
            held=valid & ~cpu_reads
            fetch=self.fields(cpu_offer,self.READ_BITS[0])
            if self.held_fetch is not None:
                assert fetch==self.held_fetch, ('held fetch owner/address changed',edge_ps)
            self.held_fetch=fetch if held & 1 else None
            if cpu_ready is not None:
                # Auxiliary has no public ready handshake. Preserve its
                # one-owed pulse contract rather than inventing a ready gate.
                assert (cpu_reads & 5)==(valid & cpu_ready & 5), (
                    'TQ outcome differs from old advertised ready',edge_ps)
            for channel in range(3):
                self.held_counts[channel] += bool(held & (1 << channel))
            for channel,positions in enumerate(self.READ_BITS):
                if cpu_reads & (1 << channel):
                    assert self.fields(cpu_offer,positions)==self.fields(fast_offer,positions), (
                        'read owner/payload mismatch',edge_ps,channel)
                    self.read_counts[channel] += 1
            for channel,positions in enumerate(self.WRITE_BITS):
                if cpu_writes & (1 << channel):
                    assert self.fields(cpu_offer,positions)==self.fields(fast_offer,positions), (
                        'write payload mismatch',edge_ps,channel)
                    self.write_counts[channel] += 1
            if cpu_promote:
                assert self.fields(cpu_offer,((227,28),))==self.fields(fast_offer,((227,28),))
            if cpu_reads or cpu_writes or cpu_promote or held:
                self.rows.append(dict(edge_ps=edge_ps,cpu_offer=cpu_offer,fast_offer=fast_offer,
                    cpu_ready=cpu_ready,fast_ready=fast_ready,held=held,
                    reads=cpu_reads,writes=cpu_writes,promote=cpu_promote))


async def observe(dut, source_model):
    assert len(dut.cross_cpu_offer)==350 and len(dut.cross_fast_offer)==350, (
        't_mc_cross_request public shape changed; reconstruct observer fields')
    await source_model.ready.wait()
    scoreboard=McEdgeContract(source_model.contract.first_rising_ps)
    source_model.mc_edges=scoreboard
    while True:
        await FallingEdge(dut.clk_mem)
        await Timer(4999,unit='ps')  # 1ps BEFORE the next actual 10ns edge
        await ReadOnly()
        edge_ps=int(get_sim_time(unit='ps'))+1
        names=('cpu_offer','fast_offer','cpu_read_take','fast_read_take',
               'cpu_write_post','fast_write_post','cpu_promote','fast_promote',
               'cpu_read_ready','fast_read_ready')
        values={name:int(getattr(dut,'cross_'+name).value) for name in names}
        scoreboard.check(edge_ps,abort=bool(int(dut.cross_abort.value)),
            aligned=bool(int(dut.cross_aligned.value)),
            cpu_offer=values['cpu_offer'],fast_offer=values['fast_offer'],
            cpu_reads=values['cpu_read_take'],fast_reads=values['fast_read_take'],
            cpu_writes=values['cpu_write_post'],fast_writes=values['fast_write_post'],
            cpu_promote=values['cpu_promote'],fast_promote=values['fast_promote'],
            cpu_ready=values['cpu_read_ready'],fast_ready=values['fast_read_ready'])
