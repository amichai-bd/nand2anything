"""Independent epoch/lifecycle requirements, not an RTL implementation model."""
from dataclasses import dataclass


@dataclass
class ResetModel:
    wait_bound: int
    phase: str = "ready"
    epoch: int = 0
    elapsed: int = 0
    cold_asserted: bool = False

    def __post_init__(self):
        if type(self.wait_bound) is not int or self.wait_bound < 1:
            raise ValueError("finite positive wait bound required")

    def request(self, *, accepted, capability, key_matches, full_word, aligned):
        valid = accepted and capability and key_matches and full_word and aligned
        if self.cold_asserted or self.phase != "ready" or not valid:
            return False
        self.phase, self.elapsed = "quiesce", 0
        return True

    def tick(self, *, safe=False, released=False, memory_ready=False, cold_reset=False):
        if cold_reset:
            if not self.cold_asserted:
                self.epoch += 1
            self.cold_asserted = True
            self.phase, self.elapsed = "reset", 0
            return
        self.cold_asserted = False
        if self.phase in ("ready", "fault"):
            return
        # Completion on the bound is legal; later completion cannot escape fault.
        self.elapsed += 1
        if self.phase == "quiesce" and safe:
            self.epoch += 1
            self.phase, self.elapsed = "reset", 0
        elif self.phase == "reset" and released:
            self.phase, self.elapsed = "initialize", 0
        elif self.phase == "initialize" and memory_ready:
            self.phase, self.elapsed = "ready", 0
        elif self.elapsed >= self.wait_bound:
            self.phase = "fault"

    def completion_visible(self, epoch):
        return not self.cold_asserted and self.phase == "ready" and epoch == self.epoch
