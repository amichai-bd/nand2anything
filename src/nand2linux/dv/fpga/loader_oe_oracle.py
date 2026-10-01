"""Architectural retirement witness for pinned loader's observed-OE park."""
import hashlib
import struct

ROM_SHA = 'c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c'
BIN_SHA = '74124649b6e1a5cd5d02f98ff1adced960e0dd7a0a11b0698b7039acf4462c64'
LSR_PC, STICKY_PC, PARK_PC = 0x800000a0, 0x800000b8, 0x800000c0
LSR, RBR, STICKY = 0x10000005, 0x10000000, 0x80100400
ANCHORS = {LSR_PC:0x0007c783, STICKY_PC:0x40f70023, PARK_PC:0x0000006f}
PHASE_ANCHORS = {0x80000448:0xca9ff0ef,0x80000450:0xca1ff0ef,
                 0x80000458:0xc99ff0ef,0x80000460:0xc91ff0ef,
                 0x80000128:0xf71ff0ef,0x800000f8:0xfa1ff0ef,
                 0x8000051c:0x0007cd83,0x8000053c:0xbddff0ef}
TERMINAL_PATH = {0x800000a4:0x80100737,0x800000a8:0x40074683,
                 0x800000ac:0x0ff7f513,0x800000b0:0x0027f793,
                 0x800000b4:0x00d7e7b3,STICKY_PC:0x40f70023,
                 0x800000bc:0x00078463,PARK_PC:0x0000006f}
FIELDS = ('pc','instruction','rf_write_en','rf_rd','rf_data','mem_valid',
          'mem_write','mem_addr','mem_wdata','mem_rdata','mem_byte_en','trap')


def check_binary(binary):
    assert hashlib.sha256(binary).hexdigest() == BIN_SHA
    for pc,word in {**ANCHORS,**TERMINAL_PATH,**PHASE_ANCHORS}.items():
        assert struct.unpack_from('<I',binary,pc-0x80000000)[0] == word


class Witness:
    def __init__(self):
        self.oe_cycle = self.sticky_cycle = self.park_cycle = None
        self.park_count = 0
        self.last_cycle = -1
        self.events = []
        self.next_pc = LSR_PC+4
        self.lsr_value = None

    def observe(self, cycle, event):
        assert cycle > self.last_cycle, 'duplicate/reordered commit'
        self.last_cycle = cycle
        assert not event['trap'], 'unexpected trap'
        pc = event['pc']
        if self.oe_cycle is not None:
            # The pinned function can execute only its mask/or/store/branch
            # then terminal loop; no future command or MMIO effects admitted.
            assert LSR_PC < pc <= PARK_PC, 'left observed-OE terminal path'
            assert pc == self.next_pc and event['instruction'] == TERMINAL_PATH[pc]
            self.next_pc = min(pc+4,PARK_PC)
            expected_rf = {0x800000a4:(14,0x80100000),0x800000a8:(13,0),
                           0x800000ac:(10,self.lsr_value),0x800000b0:(15,2),
                           0x800000b4:(15,2)}.get(pc)
            if expected_rf:
                assert event['rf_write_en'] and (event['rf_rd'],event['rf_data']) == expected_rf
            else:
                assert not event['rf_write_en']
            assert bool(event['mem_valid']) == (pc in (0x800000a8,STICKY_PC))
            if event['mem_valid']:
                if event['mem_write']:
                    assert self.sticky_cycle is None and pc == STICKY_PC
                    assert event['instruction'] == ANCHORS[STICKY_PC]
                    assert event['mem_addr'] == STICKY and event['mem_byte_en'] == 1
                    assert event['mem_wdata'] == 2 and not event['rf_write_en']
                    self.sticky_cycle = cycle
                else:
                    # One existing software-sticky LBU precedes OR/store.
                    assert self.sticky_cycle is None and pc == 0x800000a8
                    assert event['instruction'] == 0x40074683
                    assert event['mem_addr'] == STICKY and event['mem_byte_en'] == 1
                    assert event['rf_write_en'] and event['rf_rd'] == 13
                    assert event['mem_rdata'] == event['rf_data'] == 0
            if pc == PARK_PC:
                assert self.sticky_cycle is not None and event['instruction'] == ANCHORS[PARK_PC]
                assert not event['mem_valid'] and not event['rf_write_en']
                self.park_cycle = self.park_cycle or cycle
                self.park_count += 1
            assert cycle-self.oe_cycle <= 6000000
            self.events.append(dict(cycle=cycle,**event))
        elif pc == PARK_PC:
            raise AssertionError('park without observed OE')
        elif pc == LSR_PC:
            assert event['instruction'] == ANCHORS[LSR_PC]
            assert event['mem_valid'] and not event['mem_write']
            assert event['mem_addr'] == LSR and event['mem_byte_en'] == 1
            assert event['rf_write_en'] and event['rf_rd'] == 15
            # Bus already extracts/zero-extends LBU; WB publishes that same
            # dmem_rd_data in rf_data and mem_rdata. Do not shift twice.
            assert 0 <= event['rf_data'] <= 255
            assert event['mem_rdata'] == event['rf_data']
            if event['rf_data'] & 2:
                self.oe_cycle = cycle
                self.lsr_value = event['rf_data']
                self.events.append(dict(cycle=cycle,**event))
        assert len(self.events) <= 100000, 'bounded witness storage'

    def finish(self, cycle, queued_end):
        assert self.oe_cycle is not None and self.sticky_cycle is not None
        assert self.park_cycle is not None and self.park_count >= 64
        assert self.oe_cycle < self.sticky_cycle < self.park_cycle
        assert self.park_cycle-self.oe_cycle <= 200000
        assert cycle >= max(self.park_cycle,queued_end)+20000
        assert cycle <= 6000000
        return dict(oe=self.oe_cycle,sticky=self.sticky_cycle,park=self.park_cycle,
                    park_commits=self.park_count,finish=cycle,queued_end=queued_end)


class PhaseWitness(Witness):
    """Positive caller/architectural-address discriminator, never inferred from silence."""
    def __init__(self,phase):
        super().__init__()
        assert phase in ('w_receive','late_r')
        self.phase=phase;self.main_pc=None;self.poll=None;self.read_address=None
        self.phase_events=[];self.phase_at_oe=None

    def observe(self,cycle,event):
        if self.oe_cycle is None:
            pc=event['pc']
            if 0x80000338 <= pc <= 0x80000578:self.main_pc=pc
            if pc in PHASE_ANCHORS:
                assert event['instruction']==PHASE_ANCHORS[pc]
                if pc!=0x8000051c:
                    assert event['rf_write_en'] and event['rf_rd']==1 and event['rf_data']==pc+4
                    assert not event['mem_valid']
                if pc in (0x800000f8,0x80000128):self.poll=pc
                if pc==0x8000051c:
                    assert event['mem_valid'] and not event['mem_write'] and event['mem_byte_en']==1
                    assert event['rf_write_en'] and event['rf_rd']==27
                    assert event['mem_rdata']==event['rf_data'] and 0<=event['rf_data']<=255
                    self.read_address=event['mem_addr']
                self.phase_events.append(dict(cycle=cycle,**event))
                self.phase_events=self.phase_events[-128:]
        previous=self.oe_cycle
        super().observe(cycle,event)
        if previous is None and self.oe_cycle is not None:
            if self.phase=='w_receive':
                assert self.main_pc in (0x80000448,0x80000450,0x80000458,0x80000460),'OE outside W payload receive'
                assert self.poll==0x800000f8,'OE not RX polling'
            else:
                assert self.poll==0x80000128,'OE not R transmit polling'
                assert self.read_address is not None and 0x824003e8<=self.read_address<0x82400400,'OE before late R payload'
                assert self.main_pc==0x8000053c,'OE outside R payload transmit'
            self.phase_at_oe=dict(phase=self.phase,main_pc=self.main_pc,poll=self.poll,read_address=self.read_address)

    def finish(self,cycle,queued_end):
        result=super().finish(cycle,queued_end)
        assert self.phase_at_oe is not None
        return dict(result,phase=self.phase_at_oe)
