"""Physical timing for the two explicitly supported PS/2 contract clocks."""


def contract_timing(clock_hz):
    if type(clock_hz) is not int or clock_hz not in (25_000_000, 12_500_000):
        raise ValueError("PS/2 contract requires explicit 25MHz or 12.5MHz")
    half_period_ns = 1_000_000_000 // (2 * clock_hz)
    timeout_cycles = (clock_hz * 200 + 999_999) // 1_000_000
    return half_period_ns, timeout_cycles
