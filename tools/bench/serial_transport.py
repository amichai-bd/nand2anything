"""Production UART transport; return available bytes promptly, including short ACK tails.

Opening never toggles DTR/RTS intentionally. The owner controls the only
handle, and no transport failure is retried. No project host helper imports.
"""
import time


class SerialTransport:
    def __init__(self, handle):
        self.handle = handle

    def write(self, data):
        if self.handle.write(data) != len(data):
            raise OSError('short serial write')
        self.handle.flush()

    def read(self, size, deadline):
        self.handle.timeout = max(0.0, min(0.05, deadline - time.monotonic()))
        waiting = self.handle.in_waiting
        return self.handle.read(min(size, waiting) if waiting else 1)

    def close(self):
        self.handle.close()


def open_transport(port, baud, timeout=2.0):
    import serial
    handle = serial.Serial(port=None, baudrate=baud, bytesize=8, parity='N', stopbits=1,
                           timeout=0, write_timeout=timeout, exclusive=True,
                           xonxoff=False, rtscts=False, dsrdtr=False)
    try:
        handle.dtr = False
        handle.rts = False
        handle.port = port
        handle.open()
    except BaseException:
        handle.close()
        raise
    return SerialTransport(handle)
