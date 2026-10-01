"""Registered SAFE_HOLD handshake requirements; no production RTL/timing proof.

This companion to ResetModel begins at an already-established memory-safe
drain boundary and ends at REINIT entry. It cannot establish that drain boundary,
reinitialization completion, clock-domain release, or a whole-SoC deadline.
"""
from dataclasses import dataclass


@dataclass
class RefreshBoundaryModel:
    interval: int
    deadline: int
    trc: int
    age: int = 0
    phase: str = "SAFE_HOLD"
    wait: int = 0
    memory_safe: bool = False
    reset_commit: bool = False
    consumed: bool = False
    cycle: int = 0

    def __post_init__(self):
        for value in (self.interval, self.deadline, self.trc):
            if type(value) is not int or value < 1:
                raise ValueError("positive integer timing inputs required")
        if not 0 < self.interval < self.threshold - 2:
            raise ValueError("refresh interval must leave the registered commit margin")
        if type(self.age) is not int or not 0 <= self.age <= self.deadline:
            raise ValueError("initial age outside supported refresh contract")

    @property
    def threshold(self):
        return self.deadline - (self.trc + 2)

    def step(self, *, pending):
        """Sample cycle-t inputs; return its command, then install cycle-(t+1).

        A registered offer records BOTH safe state and pending intent. A pending
        drop before supervisor acceptance withdraws that offer. After acceptance,
        reset_commit is irrevocable for its one engine edge, even if pending drops.
        """
        if type(pending) is not bool:
            raise ValueError("pending must be boolean")
        if self.reset_commit:
            assert self.phase == "SAFE_HOLD", "commit outside SAFE_HOLD"
            assert not self.consumed, "duplicate commit"
            assert self.age < self.threshold, "commit overlaps mandatory refresh"

        # Both equations use the PRE-edge registers. Qualifying the offer with
        # pending prevents a stale safe bit from crossing an optional refresh.
        safe_next = (self.phase == "SAFE_HOLD" and pending and
                     self.age + 2 < self.threshold and
                     not self.consumed and not self.reset_commit)
        commit_next = (self.memory_safe and pending and
                       not self.consumed and not self.reset_commit)
        phase_next, age_next, wait_next = self.phase, self.age + 1, self.wait
        command = "NONE"
        if self.phase == "SAFE_HOLD":
            if self.reset_commit:
                command, phase_next = "REINIT", "REINIT"
                self.consumed = True
            elif self.age >= self.threshold or (self.age >= self.interval and not pending):
                command, phase_next, age_next, wait_next = "REFRESH", "WAIT", 0, self.trc
        elif self.phase == "WAIT":
            assert self.wait > 0, "invalid refresh wait"
            wait_next -= 1
            if wait_next == 0:
                phase_next = "SAFE_HOLD"
        elif self.phase == "REINIT":
            # This model stops at entry; it does not simulate a reinit sequence.
            age_next = self.age
        else:
            raise AssertionError("unknown boundary phase")
        self.phase, self.age, self.wait = phase_next, age_next, wait_next
        self.memory_safe, self.reset_commit = safe_next, commit_next
        self.cycle += 1
        return command
