"""Full boot-loader protocol over the real4:1 crossing and timed x32 pins."""
import cocotb
from cocotb.triggers import Timer
from src.nand2linux.dv.memory.sdram_io_window import PAD_MIN_PS, PAD_MAX_PS
from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE
from src.nand2linux.dv.memory.test_boot_dma_pin_25mhz import PinDriver25, boot_dma_pin_campaign


class FastPinDriver(PinDriver25):
    def __init__(self,dut):
        super().__init__(dut)
        self.device=Device(1,clock_hz=100_000_000)
        self.model_cycle=0
        self.tasks=[cocotb.start_soon(self.device_edges()),cocotb.start_soon(self.drive_direction())]

    async def drive_direction(self):
        # Fast clock rises5+10k; release device DQ before a WRITE is sampled.
        await Timer(5100,unit='ps')
        while True:
            command=int(self.d.dram_ras_n.value)*4+int(self.d.dram_cas_n.value)*2+int(self.d.dram_we_n.value)
            self.d.device_drive.value=int(command!=WRITE and self.device.write is None)
            await Timer(10000,unit='ps')

    async def publish(self,value):
        # Device-edge-relative ISSI/board bounds plus fitted pad-to-D bounds;
        # earliest transition +3.1 ns, latest valid +11 ns. Terminal FF and
        # clock terms are qualified separately by the input-budget audit.
        earliest = 1700 + PAD_MIN_PS
        latest = 7000 + PAD_MAX_PS
        await Timer(earliest,unit='ps')
        self.d.device_data.value=POISON
        await Timer(latest-earliest,unit='ps')
        self.d.device_data.value=value

    async def device_edges(self):
        # Device edge12+10k is7ns after the preceding memory edge.
        # This startup phase is not the data propagation maximum.
        await Timer(12000,unit='ps')
        while True:
            if int(self.d.dram_cke.value) and not int(self.d.dram_cs_n.value):
                self.model_cycle+=1
                command=int(self.d.dram_ras_n.value)*4+int(self.d.dram_cas_n.value)*2+int(self.d.dram_we_n.value)
                data=self.device.pins(self.model_cycle,command,int(self.d.dram_addr.value),
                    int(self.d.dram_bank.value),int(self.d.dram_data.value),int(self.d.dram_dqm.value))
            else:data=POISON
            cocotb.start_soon(self.publish(data))
            await Timer(10000,unit='ps')

    async def step(self,reset=False):
        await Timer(15,unit='ns')
        self.d.clk.value=1
        await Timer(1,unit='ns')
        self.cycles+=1
        assert self.cycles<=self.max_cycles
        if int(self.d.cpu_run.value):assert not int(self.d.boot_rx_valid.value)
        await Timer(19,unit='ns')
        self.d.clk.value=0
        await Timer(5,unit='ns')
        self.levels.append(int(self.d.serial_tx.value))


@cocotb.test(timeout_time=12,timeout_unit='ms')
async def boot_dma_fast_pin(dut):
    await boot_dma_pin_campaign(dut,FastPinDriver)
