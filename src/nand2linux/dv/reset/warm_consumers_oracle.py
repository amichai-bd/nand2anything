"""HAS boot defaults, independent queue nonvacuity and pixel-edge recurrence."""
from .warm_reset_block_model import SdramProfile, derive_bounds

PROFILE=SdramProfile(refresh_interval=62,refresh_deadline=97,read_capture=2)
BOUNDS=derive_bounds(PROFILE)
BANNER=b'\r\nn2l-boot N2L1\r\n'
BIT_CLOCKS=108
PS2_HALF=32
# One cold boot and one four-byte W to PS2 CONTROL per phase case. The receive
# and transmit frames are counted serially, never credited as overlapping work.
ROM_FRAMES=len(BANNER)+(9+4+4)+(1+4)
ROM_WORK=16384  # unchanged per-response work allowance, not cold initialization
# Qualification allowance, NOT a proved microarchitectural worst-case bound.
# CRC construction alone retires256*(2+8*7+4)=15872 instructions, plus257 BSS
# clears and cache/branch/refresh waits. Prior same-ROM first byte finished29694
# (platform-ready5040); the old22504 deadline rejected that known-good schedule.
ROM_STARTUP_WORK=32768  # additional, first cold-banner byte only
HOST_OPERATIONS=128
COLD_STARTUP=6500
# 640+16+96+48 by480+10+2+33 raster; two pixel edges per SoC cycle.
# Two settings CDC edges + one frame-latch edge + one phase-alignment edge,
# then one host sampling edge. Actual frame commit remains mandatory.
FRAME_PIXELS=(640+16+96+48)*(480+10+2+33)
FRAME_WAIT=(FRAME_PIXELS+4+1)//2+1
WARM_BOUND=sum(BOUNDS[k] for k in ('quiesce_bound','safe_bound','reinit_bound','ready_bound'))
CASE_BUDGET=(COLD_STARTUP+ROM_STARTUP_WORK+ROM_WORK+FRAME_WAIT+ROM_FRAMES*10*BIT_CLOCKS+
             HOST_OPERATIONS*3+2*11*2*PS2_HALF+5*10*BIT_CLOCKS+
             2*10*BIT_CLOCKS+2*PROFILE.refresh_deadline+WARM_BOUND+512)
MAX_CYCLES=2*CASE_BUDGET

def refresh_tx_delay(refresh_period,write_to_offer,bit_clks):
    """Place the second byte's queued pre-edge on an observed REFRESH phase.

    A drained public THR write reaches the PHY after the measured latency.
    The paced mux offers its next byte ten bit periods later; that byte is
    queued for the following consuming edge. Zero modulo period means use
    the next period, since the anchor's falling edge has already been sampled.
    """
    assert 0<refresh_period<=PROFILE.refresh_deadline
    assert 0<write_to_offer<refresh_period and bit_clks>=2
    return (-(write_to_offer+10*bit_clks+1))%refresh_period or refresh_period

def byte_deadline(start, startup=False):
    return start+(ROM_STARTUP_WORK if startup else ROM_WORK)+10*BIT_CLOCKS

def check_byte_wait(cycle, deadline):
    assert cycle<deadline, ('ROM byte deadline',cycle,deadline)

class StartupObservation:
    """Bounded diagnostic records, never a replacement for the wire oracle."""
    def __init__(self):
        self.record=dict(first_retire=None,first_rom_retire=None,first_phy_byte=None,
                         retired=0,checkpoints=[],last=None)

    def step(self,cycle,pre,post,frame=None):
        r=self.record
        if r['first_phy_byte'] is not None:return
        if pre['retire_valid'] and not pre['rst_func']:
            row=dict(cycle=cycle,pc=pre['retire_pc'],instruction=pre['retire_instruction'],trap=pre['retire_trap'])
            r['retired']+=1
            if r['first_retire'] is None:r['first_retire']=row
            if r['first_rom_retire'] is None and row['pc']==0x80000000:r['first_rom_retire']=row
        r['last']=dict(cycle=cycle,pc=pre['retire_pc'],retire_valid=pre['retire_valid'],
            rst_func=post['rst_func'],platform_ready=post['platform_ready'],
            phy_tx=post['phy_tx'],phy_tx_busy=post['phy_tx_busy'],
            console_bit_clks=post['console_bit_clks'],retired=r['retired'])
        if cycle%2048==0 and len(r['checkpoints'])<32:r['checkpoints'].append(dict(r['last']))
        if frame is not None:r['first_phy_byte']=dict(frame)

DEFAULTS=dict(uart_rx_count=0,uart_tx_count=0,phy_tx_count=0,
              phy_tx_busy=0,phy_rx_busy=0,phy_rx_valid=0,phy_frame_errors=0,
              ps2_enabled=0,ps2_count=0,ps2_pending=0,ps2_response=0,ps2_diagnostics=0,
              clint_msip=0,clint_mtime=0,clint_compare=0xffffffffffffffff,
              plic_priority=0,plic_enable=0,plic_threshold=0,plic_claimed=0,
              plic_pending=0,plic_enable_s=0,plic_threshold_s=0,
              vga_ctrl=1,vga_color=0x70,host_status=0)

def reset_defaults(post):
    for key,value in DEFAULTS.items():
        assert post[key]==value,(key,post[key],value)
    assert post['phy_tx']==1

def seeded(pre):
    assert pre['uart_rx_count']>=1 and pre['uart_tx_count']>=1
    assert pre['phy_tx_busy'] and pre['phy_tx_count']>=1
    assert pre['ps2_count']>=1 and pre['ps2_enabled'] and pre['ps2_pending']
    assert pre['ps2_diagnostics']==16  # actual clock activity, no malformed byte
    assert pre['clint_msip']==1 and pre['clint_compare']==0
    assert pre['clint_mtime']>0
    assert (pre['plic_priority'],pre['plic_enable'],pre['plic_threshold'])==(3,6,1)
    assert (pre['plic_enable_s'],pre['plic_threshold_s'])==(6,1)
    assert pre['plic_claimed'] & 4 and pre['plic_pending'] & 2
    assert (pre['vga_ctrl'],pre['vga_color'])==(0,0x2e)
    assert pre['pixel_settings_sync']==0x2e
    assert pre['pixel_settings_active']==0x2e
    assert pre['pixel_x'] or pre['pixel_y']

def pixel_step(pre,post):
    assert post['pixel_meta']==pre['rst_func']
    assert post['pixel_reset']==pre['pixel_meta']
    if pre['pixel_reset']:
        assert (post['pixel_x'],post['pixel_y'])==(0,0)
        assert all(post[k]==0x170 for k in ('pixel_settings_meta','pixel_settings_sync','pixel_settings_active'))
    else:
        x=(pre['pixel_x']+1)%800
        y=(pre['pixel_y']+int(x==0))%525
        assert (post['pixel_x'],post['pixel_y'])==(x,y)
        assert post['pixel_settings_meta']==((pre['vga_ctrl']&1)<<8 | pre['vga_color']&0xff)
        assert post['pixel_settings_sync']==pre['pixel_settings_meta']
        assert post['pixel_settings_active']==(pre['pixel_settings_sync'] if pre['pixel_x']==pre['pixel_y']==0 else pre['pixel_settings_active'])

def acceptance(pre,post,kind,device_refresh):
    assert pre['warm_request_accept'] and pre['platform_ready'] and not pre['rst_func']
    assert pre['warm_phase']==0 and not pre['warm_busy']
    assert post['warm_accept_count']==pre['warm_accept_count']+1
    assert post['warm_phase']==1 and post['warm_busy']
    seeded(pre)
    if kind=='response':
        assert (pre['host_status'],pre['host_read_data'])==(1,0x2e)
        assert pre['host_inflight'] and not pre['producers_stopped']
    elif kind=='refresh':
        assert device_refresh, 'no actual REFRESH command at acceptance edge'
    else:raise AssertionError('unknown coincidence')
