"""Independent -7 SDRAM read timing budget, in picoseconds.

ISSI 42-45R-S_86400D-16320D-32160D datasheet: CL2, tAC <=5.4 ns,
tOH >=2.7 ns (-7). External budgets conservatively use max6+1 and min2.7-1
for board skew. Internal delay/skew and register setup/hold are fit evidence,
not facts inferred from a Verilator PASS. This model requires explicit bounds.
"""
from dataclasses import dataclass

# Outward bounds qualified against all 384 input transitions of fitted
# source09de996. Pad propagation excludes the terminal register timing arc.
# Clock terms separately cover network skew, uncertainty and pessimism removal.
PAD_MIN_PS = 1400
PAD_MAX_PS = 4000
SETUP_TERMINAL_MAX_PS = 250
HOLD_TERMINAL_MIN_PS = 110
SETUP_CLOCK_LOWER_PS = -1010
HOLD_CLOCK_LOWER_PS = 190
SETUP_GUARD_PS = SETUP_TERMINAL_MAX_PS - SETUP_CLOCK_LOWER_PS
HOLD_GUARD_PS = -(HOLD_TERMINAL_MIN_PS + HOLD_CLOCK_LOWER_PS)


@dataclass(frozen=True)
class ReadWindow:
    accepted: int
    launched: int
    latest_valid: int
    earliest_next: int

    def contains(self, capture, *, setup_ps, hold_ps):
        return (capture - setup_ps >= self.latest_valid and
                capture + hold_ps <= self.earliest_next)

    def margins(self, capture, *, setup_ps=SETUP_GUARD_PS, hold_ps=HOLD_GUARD_PS):
        """Signed setup/hold margins; a qualification requires both >0.

        The hold guard is signed: the positive fitted terminal hold arc and
        clock correction reduce the required D-input hold interval. Neither
        is included in pad propagation or the external ISSI/board budget.
        """
        return (capture - setup_ps - self.latest_valid,
                self.earliest_next - capture - hold_ps)


def window(*, read_ps=0, beat=0, period_ps=10000, shift_ps=-3000,
           external_min_ps=1700, external_max_ps=7000,
           internal_min_ps, internal_max_ps):
    if not (period_ps > 0 and 0 <= beat < 4 and
            0 <= external_min_ps <= external_max_ps and
            0 <= internal_min_ps <= internal_max_ps):
        raise ValueError('invalid clock, beat or propagation envelope')
    # Commands launched at C0 miss the preceding (-3ns) device edge and
    # are accepted at the following (+7ns) edge. CL2 launch is one edge later.
    accepted = read_ps + (shift_ps % period_ps or period_ps)
    launched = accepted + (1 + beat) * period_ps
    return ReadWindow(accepted, launched,
        launched + external_max_ps + internal_max_ps,
        launched + period_ps + external_min_ps + internal_min_ps)
