"""Once-only reset consumer; no deployed reset-capable profile is supplied here."""
import hashlib
import json
from pathlib import Path
import re
import secrets

ROOT = Path(__file__).resolve().parents[3]
SOURCE = 'src/nand2linux/sw/warm_reset/request.c'
GUEST = '/tmp/n2lr'
REQUEST = (GUEST + ' --request\n').encode('ascii')
BANNER = b'\r\nn2l-boot N2L1\r\n'
READY = b'N2L_RESET_READY 57520100 00000040\n'
ARMING_WIRE = b'N2L_RESET_ARMING 57520100 00000040\r\n'
DMA_ID = b'N2DMA\x01\x02\n'
# v3: 500 kbaud boot control (earlier DMA fits). v4: the 2 Mbaud-only DMA fit
# selected by cfg/console_dma.json; no host rate change across the reset.
DMA_SCHEMA = 'n2l.warm-reset-deployment.v3'
DMA_2M_SCHEMA = 'n2l.warm-reset-deployment.v4'
DMA_SCHEMAS = (DMA_SCHEMA, DMA_2M_SCHEMA)
DMA_REARM_GUARD_SECONDS = 0.250


def production_dma_sof():
    raw = (ROOT/'src/nand2linux/cfg/console_dma.json').read_text()
    return json.loads(raw)['hardware']['sof_sha256']


def dma_request(nonce):
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('one-time reset nonce must be 32 lowercase hex digits')
    return (GUEST + ' --request-ack ' + nonce + '\n').encode('ascii')


def dma_marker(nonce):
    return ('N2L_RESET_ARMING 57520100 00000040 ' + nonce + '\r\n').encode('ascii')


def dma_commit(nonce):
    return ('N2L_RESET_COMMIT ' + nonce + '\n').encode('ascii')


def digest(data):
    return hashlib.sha256(data).hexdigest()


# The last bitstream qualified before the warm-reset supervisor existed (its retired N2L1 v1
# loader profile is gone); it has no warm-reset consumer, so a deployment naming it is refused.
PRE_RESET_SOF_SHA256 = '330f9ba2e71d6ee9fc932fce5967fdf98d9f071f13f89295137a5cc3792e6de3'
PRE_RESET_SOURCE_HEAD = '053f9c504287e6c647ad9d8e5efb9dcc103b7c82'


def read_plan(arguments):
    """Explicit externally reviewed deployment attestation, never inferred from CAP."""
    if len(arguments) != 3:
        raise ValueError('/warm-reset DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF')
    path, approved, helper = arguments
    if not re.fullmatch('[0-9a-f]{64}', approved):
        raise ValueError('exact reviewed deployment SHA256 required')
    with Path(path).open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384 or digest(raw) != approved:
        raise ValueError('deployment attestation hash/bound mismatch')
    profile = json.loads(raw)
    fields = {'schema', 'port', 'native_identity', 'native_token', 'source_head',
              'sof_sha256', 'rom_bin_sha256', 'kernel_sha256', 'deployment_evidence_sha256',
              'helper_sha256', 'helper_source_sha256', 'capability', 'baud', 'guest'}
    if isinstance(profile, dict) and profile.get('schema') in (
            'n2l.warm-reset-deployment.v2', *DMA_SCHEMAS):
        fields.add('rom_baud')
    if isinstance(profile, dict) and profile.get('schema') in DMA_SCHEMAS:
        fields.add('boot_protocol')
    if not isinstance(profile, dict) or set(profile) != fields:
        raise ValueError('exact reset deployment schema required')
    if profile['schema'] == DMA_2M_SCHEMA:
        if (profile['baud'], profile['rom_baud'], profile['boot_protocol']) != (
                2000000, 2000000, 'N2DMA-v1'):
            raise ValueError('v4 DMA reset requires 2M Linux and 2M boot rates')
        if profile['sof_sha256'] != production_dma_sof():
            raise ValueError('v4 DMA reset must name the selected 2 Mbaud-only DMA SOF')
    elif profile['schema'] == DMA_SCHEMA:
        if (profile['baud'], profile['rom_baud'], profile['boot_protocol']) != (
                2000000, 500000, 'N2DMA-v1'):
            raise ValueError('DMA reset requires explicit 2M Linux and 500k boot rates')
        if profile['sof_sha256'] == production_dma_sof():
            raise ValueError('the 2 Mbaud-only DMA SOF has no 500k boot phase; use v4')
    elif profile['schema'] == 'n2l.warm-reset-deployment.v2':
        if type(profile['rom_baud']) is not int or profile['rom_baud'] != profile['baud']:
            raise ValueError('mixed Linux/ROM reset baud is unsupported')
    elif profile['schema'] != 'n2l.warm-reset-deployment.v1' or profile['baud'] != 115200:
        raise ValueError('new reset deployments require v2 with explicit Linux/ROM baud')
    if (profile['capability'] != 0x57520100 or type(profile['baud']) is not int or
        profile['baud'] not in (115200, 500000, 2000000) or profile['guest'] != GUEST or
        not isinstance(profile['port'], str) or not profile['port'] or
        not isinstance(profile['native_identity'], str) or
        not isinstance(profile['native_token'], str) or
        not re.fullmatch('[0-9a-f]{32}', profile['native_token']) or
        not re.fullmatch(r'[1-9][0-9]*:[0-9a-f]+:' + re.escape(profile['native_token']),
                         profile['native_identity']) or
        not re.fullmatch('[0-9a-f]{40}', profile['source_head'])):
        raise ValueError('unsupported reset deployment identity')
    for key, value in profile.items():
        if key.endswith('_sha256') and (not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value)):
            raise ValueError('invalid deployment hash: ' + key)
    if profile['sof_sha256'] == PRE_RESET_SOF_SHA256 or profile['source_head'] == PRE_RESET_SOURCE_HEAD:
        raise ValueError('old qualified hardware has no admitted warm-reset consumer')
    with Path(helper).open('rb') as stream:
        image = stream.read(32769)
    if not image.startswith(b'\x7fELF') or len(image) > 32768 or digest(image) != profile['helper_sha256']:
        raise ValueError('helper image identity/bound mismatch')
    if digest((ROOT/SOURCE).read_bytes()) != profile['helper_source_sha256']:
        raise ValueError('helper source identity mismatch')
    dma = profile['schema'] in DMA_SCHEMAS
    warning = ('Discards Linux/RAM state; one reset request; fresh DMA load required; never retry reset'
               if dma else
               'Discards Linux/RAM state; one request; ROM only; never retry or reload')
    command = (GUEST + ' --request-ack <one-time nonce>\n'
               if dma else REQUEST.decode('ascii'))
    plan = dict(op='warm-reset', deployment_sha256=approved, profile=profile,
                warning=warning, command=command, seconds=45,
                baud_change=profile['schema'] == DMA_SCHEMA)
    plan['confirmation'] = digest(json.dumps(plan, sort_keys=True).encode())
    return tuple(arguments), plan


def execute(session, arguments, *, confirmation):
    from . import n2l_console as core
    _, plan = read_plan(arguments)  # Rehash after interactive confirmation, before any wire.
    if confirmation != plan['confirmation']:
        raise ValueError('exact reset plan confirmation required')
    profile = plan['profile']
    dma = profile['schema'] in DMA_SCHEMAS
    if len(dma_request('0'*32) if dma else REQUEST)*core.CHAR_DELAY + .5 >= 2:
        raise ValueError('fixed request exceeds paced dispatch admission')

    def admission():
        if (session.status.mode != 'linux' or session.status.baud != profile['baud'] or
            session.t.baudrate != profile['baud'] or session.status.port != profile['port'] or
            getattr(session.t, 'native_identity', None) != profile['native_identity'] or
            getattr(session.t, 'token', None) != profile['native_token']):
            raise core.WrongMode('reset needs verified Linux at the attested Linux baud and exact deployed native owner')
        if session.guest_guard.exists() or session._pending:
            raise core.ConsoleError('reset needs explicit completed handback and empty pending input')
        live = getattr(session, 'live_state', None)
        if live and not live.get('end'):
            raise core.ConsoleError('relay has not completed explicit handback')
        needed = ('drain_dma', 'set_baud') if plan['baud_change'] else ('drain_dma',)
        if dma and any(not callable(getattr(session.t, name, None)) for name in needed):
            raise core.ConsoleError('same-owner DMA reset drain and baud change unavailable')

    def quiet(end):
        if session._pending:
            session.fault('unexpected pending input before reset boundary')
        start = session.clock()
        while session.clock() < start + .1:
            if session.clock() >= end:
                session.fault('reset receive quiescence deadline')
            if session._read_chunk(min(end, start + .2)):
                session.fault('receive boundary not quiet; bytes retained; no request')
            session.sleep(.005)
        session.event('warm-reset-rx-quiescent', seconds=session.clock()-start)

    def await_request_marker(end, request, nonce):
        # Echo alone proves only that Linux received the command line. The
        # helper emits and drains this marker after its readiness checks and
        # before the single MMIO store can reset the UART.
        marker = dma_marker(nonce)
        expected = core.expected_echo(session.prompt, request[:-1].decode('ascii')) + marker
        start = session.clock()
        observed = session._read_until(marker, end, cap=len(expected) + 64)
        if observed != expected or session._pending:
            session.fault('reset helper arming marker/echo mismatch; state unknown')
        session.event('warm-reset-helper-armed', bytes=len(observed), seconds=session.clock()-start)

    def operation():
        admission()
        end = session.clock()+45
        # Single exclusive operation: strict nonce/echo/status/prompt helpers, not nested exec().
        if session._command(':', 'wr_sync', 5):
            session.fault('reset outer-shell sync not empty')
        identity = f'test "$(sha256sum {GUEST} | cut -d\' \' -f1)" = {profile["helper_sha256"]}'
        if session._command(identity, 'wr_id', 10):
            session.fault('unexpected helper identity output')
        if session._command(GUEST+' --check', 'wr_check', 5) != READY:
            session.fault('warm reset capability/status check failed')
        admission()
        quiet(end)
        session._check_stop()
        if session.clock() >= end:
            session.fault('reset aggregate deadline before intent')
        nonce = secrets.token_hex(16) if dma else None
        request = dma_request(nonce) if nonce is not None else REQUEST
        commit = dma_commit(nonce) if nonce is not None else None
        # Existing fsync + O_EXCL port quarantine survives failure/restart. Persist BEFORE byte1.
        facts = dict(state='UNKNOWN', deployment_sha256=plan['deployment_sha256'],
                     profile=profile, command_hex=request.hex())
        if nonce is not None:
            facts['reset_nonce'] = nonce
        session._guest_begin('warm-reset', **facts)
        session.status.mode = 'reset-pending'
        session.event('warm-reset-intent', deployment_sha256=plan['deployment_sha256'])
        session._write(request, min(end, session.clock()+2))
        rom_end = min(end, session.clock()+10)
        if dma:
            # Native write admission is not a wire-drain proof. Keep the
            # verified 2 Mbaud request intact before the reset boundary.
            session.t.drain_dma(deadline=rom_end)
            await_request_marker(rom_end, request, nonce)
            # The helper cannot store until it reads this exact one-time line.
            session._write(commit, min(rom_end, session.clock()+2))
            session.t.drain_dma(deadline=rom_end)
            if plan['baud_change']:
                session.t.set_baud(profile['rom_baud'], deadline=rom_end)
                if session.clock() >= rom_end:
                    session.fault('late DMA reset baud change')
                session.status.baud = profile['rom_baud']
                session.event('warm-reset-boot-baud', baud=profile['rom_baud'])
            # The helper's post-tcdrain 10 ms covers bytes downstream of the
            # 16550. Allow guest scheduling and reset rearm before the sole I.
            session.sleep(DMA_REARM_GUARD_SECONDS)
            if session.clock() >= rom_end:
                session.fault('late DMA reset rearm guard')
            session._write(b'I', rom_end, paced=False)
            reply = session._read_until(DMA_ID, rom_end, cap=64)
            if reply != DMA_ID or session._pending:
                session.fault('fresh DMA boot identity mismatch')
        else:
            session._read_until(BANNER, rom_end, cap=4096)  # Retains echo/truncated bytes too.
            if session._pending:
                session.fault('unsolicited bytes after fresh ROM banner')
            quiet(rom_end)  # No prequeued ACK can satisfy the following single P.
            session._write(b'P', rom_end, paced=False)
            if session._read_until(b'\x06N2L1', rom_end, cap=64) != b'\x06N2L1' or session._pending:
                session.fault('fresh ROM P mismatch')
        session._check_stop()
        if session.clock() >= rom_end:
            session.fault('reset ROM deadline before completion')
        if session.clock() >= end:
            session.fault('reset aggregate deadline')
        proof = (f'fresh DMA boot identity after one I at {profile["rom_baud"]} baud'
                 + ('' if plan['baud_change'] else ' with no host baud change')
                 if dma else
                 'fresh complete N2L1 banner and one exact P response')
        session._guest_complete(proof)
        session.status.mode = 'loader'
        result = {'mode': 'loader', 'deployment_sha256': plan['deployment_sha256'],
                  'linux_running': False}
        if dma:
            result['baud'] = session.status.baud
            session.event('warm-reset-complete', deployment_sha256=plan['deployment_sha256'],
                          mode='loader', baud=session.status.baud, proof=proof)
        else:
            session.event('warm-reset-complete', deployment_sha256=plan['deployment_sha256'],
                          mode='loader')
        return result

    return session._operation(operation, invalidate_bridge=True)
