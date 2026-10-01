"""Public async-assert/two-rising-edge-release contract, no internal stages."""
MAX_CYCLES = 10
SEED = 102


def schedule():
    # 25 MHz, first rising edge at20ns. Three assertions: two complete releases
    # with an additional reassertion interrupting the second release attempt.
    events = {t: {'clk': int(t % 40 == 20)} for t in range(20, 361, 20)}
    for t, value in ((7, 1), (67, 0), (151, 1), (167, 0), (191, 1), (207, 0)):
        events[t] = {'async_reset': value}
    # Observe stability immediately before selected edges, as well as after
    # every drive. These samples do not change any input.
    for t in (18, 98, 138, 178, 218, 258, 358):
        events[t] = {}
    return sorted(events.items())


def expected():
    clk = reset = 0
    release_edges = 0
    rows = []
    for t, changes in schedule():
        old_clk = clk
        clk = changes.get('clk', clk)
        reset = changes.get('async_reset', reset)
        if reset:
            release_edges = 0
        elif not old_clk and clk:
            release_edges += 1
        rows.append(dict(ns=t+1, clk=clk, async_reset=reset,
                         rst=int(reset or release_edges < 2)))
    return rows


def check(rows):
    assert rows == expected(), (expected(), rows)
    by_time = {row['ns']: row for row in rows}
    assert [by_time[t]['rst'] for t in (8, 68, 101, 139, 141)] == [1, 1, 1, 1, 0]
    assert [by_time[t]['rst'] for t in (152, 168, 181, 192, 208, 221, 259, 261, 361)] == [1, 1, 1, 1, 1, 1, 1, 0, 0]
    return dict(samples=len(rows), assertions=3, completed_releases=2,
                interrupted_releases=1, rising_edges=9, elapsed_ns=361)
