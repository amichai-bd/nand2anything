"""Reset HAS/MAS oracle over actual pre-consumption and post-edge DV ports."""
from .warm_reset_block_model import SdramProfile, derive_bounds

PROFILE = SdramProfile(refresh_interval=62, refresh_deadline=97, read_capture=2)
BOUNDS = derive_bounds(PROFILE)
FIELDS = ('rst','rst_func','warm_busy','warm_failed','platform_ready','warm_phase',
          'warm_request_accept','warm_accept_count','epoch_retire_count',
          'epoch_first_seen','epoch_first_pc','epoch_first_instruction','epoch_first_trap',
          'retire_valid','retire_pc','retire_instruction','retire_trap',
          'phy_tx_busy','phy_rx_busy','phy_rx_valid','phy_frame_errors','phy_tx',
          'console_bit_clks','dram_cke_o','retire_mem_valid','retire_mem_write',
          'retire_mem_addr','retire_mem_wdata','retire_mem_byte_en')

class EpochWitness:
    def __init__(self, first_word):
        self.first_word=first_word
        self.last_cycle=-1
        self.active=None
        self.epochs=[]
        self.events=[]
        self.phase_start=0
        self.phase=None

    def step(self, cycle, pre, post):
        assert cycle==self.last_cycle+1, 'missing or duplicate observation'
        self.last_cycle=cycle
        assert not post['warm_failed'], 'warm reset fault'
        for sample in (pre,post):
            assert sample['rst_func']==int(bool(sample['rst']) or sample['warm_phase']==3)
            assert sample['warm_busy']==int(sample['warm_phase']!=0)
        if not pre['rst']:
            assert post['warm_phase'] in (pre['warm_phase'], {0:1,1:2,2:3,3:4,4:0}[pre['warm_phase']])
        if not pre['rst']:
            assert pre['dram_cke_o'] and post['dram_cke_o'], 'CKE dropped'
        expected_accept=0 if pre['rst'] else pre['warm_accept_count']+pre['warm_request_accept']
        assert post['warm_accept_count']==expected_accept
        if not pre['rst'] and pre['warm_request_accept']:
            assert self.active is None and pre['warm_phase']==0 and pre['platform_ready']
            assert post['warm_busy'] and post['warm_phase']==1
            index=len(self.epochs)
            assert index<2
            if index==0: assert pre['phy_frame_errors']>0, 'RX reset would be vacuous'
            else: assert pre['phy_tx_busy'], 'TX not active at REQUEST acceptance'
            self.active=dict(index=index,accepted=cycle,reset_edges=0,
                             tx_busy_at_accept=pre['phy_tx_busy'],
                             errors_before=pre['phy_frame_errors'])
            self.events.append(dict(event='accept',cycle=cycle,index=index))
        if pre['rst_func']:
            assert post['epoch_retire_count']==0 and not post['epoch_first_seen']
            assert post['epoch_first_pc']==post['epoch_first_instruction']==0
            assert not post['phy_tx_busy'] and not post['phy_rx_busy']
            assert not post['phy_rx_valid'] and post['phy_frame_errors']==0
            assert post['phy_tx']==1
            if self.active is not None:
                if self.active['reset_edges']==0:
                    if self.active['index']==1:
                        assert pre['phy_tx_busy'], 'TX finished before reset reached PHY'
                    self.active['reset_start']=cycle
                    self.events.append(dict(event='reset',cycle=cycle,index=self.active['index']))
                self.active['reset_edges']+=1
        else:
            assert post['epoch_retire_count']==pre['epoch_retire_count']+pre['retire_valid']
            if not pre['epoch_first_seen'] and pre['retire_valid']:
                assert post['epoch_retire_count']==1 and post['epoch_first_seen']
                assert (post['epoch_first_pc'],post['epoch_first_instruction'],post['epoch_first_trap'])==(
                    pre['retire_pc'],pre['retire_instruction'],pre['retire_trap'])
                assert pre['retire_pc']==0x80000000 and pre['retire_instruction']==self.first_word
                assert not pre['retire_trap']
                if self.active is not None:
                    assert self.active['reset_edges']>=BOUNDS['reset_pulse']
                    assert pre['platform_ready'] and not pre['warm_busy']
                    self.active['first_retire']=cycle
                    self.epochs.append(self.active)
                    self.events.append(dict(event='first',cycle=cycle,index=self.active['index']))
                    self.active=None
            elif pre['epoch_first_seen']:
                for field in ('epoch_first_seen','epoch_first_pc','epoch_first_instruction','epoch_first_trap'):
                    assert post[field]==pre[field], 'first-retire witness overwritten'
        phase=pre['warm_phase']
        if phase!=self.phase: self.phase=phase;self.phase_start=cycle
        limits={1:BOUNDS['quiesce_bound'],2:BOUNDS['safe_bound'],
                3:BOUNDS['reinit_bound'],4:BOUNDS['ready_bound']}
        assert phase in (0,1,2,3,4)
        if phase in limits: assert cycle-self.phase_start<limits[phase]
        assert len(self.events)<=6

    def finish(self):
        assert self.active is None and len(self.epochs)==2
        return dict(epochs=self.epochs,events=self.events,bounds=BOUNDS,
                    phy_rx_error_reset=True,phy_active_tx_reset=True)

class WireReceiver:
    """Cycle-sampled 8N1 receiver. Only an observed reset may abort a frame."""
    def __init__(self):
        self.previous=1;self.frame=None;self.frames=[];self.aborted=[]
    def step(self,cycle,line,reset,period):
        byte=None
        if reset:
            if self.frame is not None:
                self.aborted.append(dict(self.frame,reset_cycle=cycle))
            self.frame=None;self.previous=1
        elif self.frame is None:
            if self.previous==1 and line==0:
                assert period>=2
                self.frame=dict(start=cycle,period=period,index=-1,value=0)
        else:
            f=self.frame
            target=f['start']+f['period']//2+(f['index']+1)*f['period']
            if cycle==target:
                if f['index']==-1: assert line==0, 'short UART start'
                elif f['index']<8: f['value']|=line<<f['index']
                else:
                    assert line==1, 'UART stop not high without reset'
                    byte=f['value'];self.frames.append(dict(f,finish=cycle));self.frame=None
                if self.frame is not None:f['index']+=1
            elif cycle>target:raise AssertionError('missed wire midpoint')
        self.previous=line
        assert len(self.frames)<512 and len(self.aborted)<=2
        return byte
