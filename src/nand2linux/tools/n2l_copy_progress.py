"""Measured Copy presentation shared by the TUI and attached CLI; no I/O."""


def copy_progress(state, transfer=None, *, now=None):
    """Keep payload counters separate from later readback/publication operations.

    The small cached snapshot belongs to one file in this Copy state, never a
    remote operation that may subsequently be reused for verification reads.
    Only the Copy state machine's receipts establish operation completion.
    """
    stage = state['stage']
    files, index = state.get('files', []), state.get('index', 0)
    item = files[index] if index < len(files) else None
    payload = state.get('_payload_progress')
    if payload and payload['index'] != index and item is not None:
        payload = None
    transferring = stage in ('upload-wait', 'guest-snapshot-wait')
    expected_verb = 'Uploading' if stage == 'upload-wait' else 'Downloading'
    if transferring and item is not None:
        total = item['size']
        if transfer and transfer['verb'] == expected_verb and transfer['total'] == total:
            acknowledged = min(total, max(0, transfer['acknowledged']))
            payload = dict(index=index, current=acknowledged, total=total,
                           sent=transfer['sent'], rate_bps=transfer.get('recent_rate_bps'),
                           eta_seconds=transfer.get('recent_eta_seconds'),
                           staged=transfer.get('staged') if stage == 'upload-wait' else None,
                           staged_rate_bps=transfer.get('staged_rate_bps'),
                           staged_eta_seconds=transfer.get('staged_eta_seconds'))
            sampled = transfer.get('rate_sampled_at')
            if now is not None and sampled is not None and now - sampled > 5:
                payload.update(rate_bps=None, eta_seconds=None, staged_rate_bps=None, staged_eta_seconds=None)
        elif payload is None:
            payload = dict(index=index, current=0, total=total, sent=0,
                           rate_bps=None, eta_seconds=None)
    elif stage.startswith('replace-') and item is not None:
        # These stages are entered only after the staged upload's checked receipt.
        payload = dict(index=index, current=item['size'], total=item['size'],
                       sent=item['size'], rate_bps=None, eta_seconds=None)
    if payload is not None:
        state['_payload_progress'] = payload
    phase = ('Copying' if transferring else
             'Verifying' if stage in ('replace-inspect-wait', 'replace-hash-wait',
                                      'replace-verify-stat-wait', 'replace-verify-read-wait') else
             'Finishing' if payload is not None else 'Preparing')
    if transferring and payload is not None and payload['current'] == payload['total']:
        phase = 'Verifying'
    staged = payload.get('staged') if payload else None
    if phase == 'Copying' and staged is not None:
        phase = 'Sending' if staged < payload['total'] else 'Awaiting acknowledgement'
    if stage.startswith('cancel'):
        phase = 'Cancelling'
    if stage == 'await-review':
        phase = 'Review'
    measured = phase in ('Copying', 'Sending') and payload is not None
    sending = phase == 'Sending'
    count = f" {min(index + 1, len(files))}/{len(files)}" if files else ''
    message = ('Waiting for FPGA confirmation' if phase == 'Awaiting acknowledgement' else phase) + count
    percent = None
    if payload is not None:
        current, total = payload['current'], payload['total']
        percent = current * 100 / total if total else None
        shown = staged if sending else current
        if measured:
            # Do not round a nearly-complete payload to a displayed 100%.
            message += f": {int(shown * 100 / total) if total else 0}% · {shown}/{total} B"
            if sending:
                message += ' sent'
            rate = payload['staged_rate_bps'] if sending else payload['rate_bps']
            eta = payload['staged_eta_seconds'] if sending else payload['eta_seconds']
            eta_label = 'send ETA' if sending else 'ETA'
            message += (f" · {rate:.0f} B/s · {eta_label} {eta:.1f}s" if rate and eta is not None
                        else ' · Measuring…')
        elif phase == 'Awaiting acknowledgement':
            message += f": {staged}/{total} B sent"
        else:
            message += f": {current}/{total} B transferred"
    else:
        message += ' · Measuring…'
    return dict(current=shown if measured else None,
                total=payload['total'] if measured else None,
                unit='bytes' if measured else None, message=message, phase=phase.lower(),
                basis='staged' if sending else 'acknowledged' if measured else None,
                rate_bps=rate if measured else None,
                eta_seconds=eta if measured else None,
                payload=(dict(current=payload['current'], total=payload['total'],
                              sent=payload['sent'], staged=staged, percent=percent) if payload else None))
