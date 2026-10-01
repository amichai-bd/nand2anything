"""Linux stand-ins for the Windows adapter's kernel32 COM queue calls (SetupComm, GetCommProperties)."""

FAKE_COMM = '''
class FakeComm:
    """SetupComm's BOOL result and the GetCommProperties read-back, as the adapter's CommApi returns them."""
    result = 1
    properties = 1          # GetCommProperties BOOL result
    reported = None
    calls = []
    def setup(self, handle, rx, tx):
        FakeComm.calls.append((handle, rx, tx))
        return bool(FakeComm.result)
    def queues(self, handle):
        rx, tx = FakeComm.reported or FakeComm.calls[-1][1:]
        return bool(FakeComm.properties), rx, tx
    def error(self):
        return 87
'''
CALL = 'com_queues(p, CommApi())'


def with_fake_comm(code, setup=''):
    """The embedded adapter source with CommApi replaced by FakeComm; `setup` runs after its definition."""
    if code.count(CALL) != 1:
        raise AssertionError('adapter COM queue call site changed')
    return FAKE_COMM + setup + '\n' + code.replace(CALL, 'com_queues(p, FakeComm())')
