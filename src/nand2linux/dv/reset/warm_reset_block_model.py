"""Cycle model of the n2l_warm_reset register block and sequencer.

This is the reference for the RTL block's public ports (reset MAS "Warm-reset
supervisor block"), written from the specification, not from the RTL text. It
is NOT RTL evidence: only the Verilator target that drives the real module
against this model establishes RTL behaviour, and that target has not been run.

Edge semantics: every quantity in ``self`` is the value visible during the
current cycle (a registered value). ``step`` samples the cycle-t inputs and
installs the cycle-(t+1) registers, returning the outputs visible in t+1.
Bound rule: an exit condition sampled in the BOUND-th cycle of a phase still
exits; without it the phase enters FAULT at that edge.

The lifecycle requirements model (``reset_model.ResetModel``) and the engine
handshake model (``refresh_boundary_model.RefreshBoundaryModel``) stay the
oracles for their contracts; this block model composes with the latter in the
unit tests through ``commit_pending`` / ``memory_safe``.
"""
from dataclasses import dataclass, field

REQUEST_KEY = 0x5741524D          # "WARM"
CAPABILITY = 0x57520100           # proposal only (reset MAS "Register block")
CAPABILITY_WORD = 0x00 >> 2
STATUS_WORD = 0x04 >> 2
REQUEST_WORD = 0x08 >> 2
WINDOW_WORDS = 0x100 // 4
LANES_WORD = 0xF

PHASES = {"READY": 0, "QUIESCE": 1, "SAFE_WAIT": 2, "RESET_HOLD": 3,
          "RELEASE_WAIT": 4, "FAULT": 15}
STATUS_BUSY_BIT = 4
STATUS_FAULT_BIT = 5
STATUS_READY_BIT = 6
STATUS_RST_BIT = 7

OUTPUT_NAMES = ("quiesce_req", "mem_quiesce", "commit_pending", "reset_commit",
                "rst_warm", "epoch_blocked", "warm_failed", "warm_busy",
                "rd_word_Q104H", "host_rd_word")


@dataclass(frozen=True)
class Access:
    """One n2l_bus device-window word request (window-local word index,
    positioned byte lanes), the t_mem_word_req shape."""
    wr_en: bool = False
    rd_en: bool = False
    word_idx: int = 0
    lane_wr_en: int = 0
    wr_word: int = 0

    def is_request(self, key):
        return (self.wr_en and self.word_idx == REQUEST_WORD
                and self.lane_wr_en == LANES_WORD and self.wr_word == key)


IDLE = Access()


def request_access(key=REQUEST_KEY, **overrides):
    """The exactly-valid REQUEST write, optionally perturbed in one field."""
    fields = dict(wr_en=True, rd_en=False, word_idx=REQUEST_WORD,
                  lane_wr_en=LANES_WORD, wr_word=key)
    fields.update(overrides)
    return Access(**fields)


def _positive(name, value):
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")


@dataclass
class WarmResetBlock:
    quiesce_bound: int
    safe_bound: int
    reset_pulse: int
    reinit_bound: int
    ready_bound: int
    request_key: int = REQUEST_KEY
    capability: int = CAPABILITY
    phase: str = "READY"
    elapsed: int = 0
    reset_commit: bool = False
    reinit_seen: bool = False
    fault_mem_quiesce: bool = False
    fault_rst_warm: bool = False
    fault_epoch: bool = False
    rd_word: int = 0
    host_rd_word: int = 0
    cycle: int = 0
    accepted_count: int = field(default=0)

    def __post_init__(self):
        for name in ("quiesce_bound", "safe_bound", "reset_pulse", "reinit_bound", "ready_bound"):
            _positive(name, getattr(self, name))
        if self.reset_pulse < 2:
            raise ValueError("reset_pulse must cover a two-stage synchroniser")
        # Registered engine recurrence: pending seen (1), offer registered (2),
        # commit registered (3); the commit is the SAFE_WAIT exit event
        if self.safe_bound < 3:
            raise ValueError("safe_bound must cover the registered offer and commit (>= 3)")
        if self.reinit_bound < self.reset_pulse:
            raise ValueError("reinit_bound must not be shorter than reset_pulse")
        if self.phase not in PHASES:
            raise ValueError(f"unknown phase {self.phase!r}")

    # -- current-cycle (registered) outputs ---------------------------------

    @property
    def busy(self):
        return self.phase != "READY"

    @property
    def quiesce_req(self):
        # Admission stays stopped from acceptance through readiness and in FAULT
        return self.busy

    @property
    def epoch_blocked(self):
        # Old-epoch quarantine from the commit through complete release; never
        # during the pre-commit drain
        return self.phase in ("RESET_HOLD", "RELEASE_WAIT") or (self.phase == "FAULT" and self.fault_epoch)

    @property
    def mem_quiesce(self):
        return self.phase == "SAFE_WAIT" or (self.phase == "FAULT" and self.fault_mem_quiesce)

    @property
    def commit_pending(self):
        return self.phase == "SAFE_WAIT" and not self.reset_commit

    @property
    def rst_warm(self):
        return self.phase == "RESET_HOLD" or (self.phase == "FAULT" and self.fault_rst_warm)

    def accepting(self, cold_ready):
        return self.phase == "READY" and bool(cold_ready)

    def status(self, cold_ready):
        word = PHASES[self.phase]
        word |= int(self.busy) << STATUS_BUSY_BIT
        word |= int(self.phase == "FAULT") << STATUS_FAULT_BIT
        word |= int(self.accepting(cold_ready)) << STATUS_READY_BIT
        word |= int(self.rst_warm) << STATUS_RST_BIT
        return word

    def read(self, word_idx, cold_ready):
        """Combinational word for a window-local index; never a side effect."""
        if word_idx == CAPABILITY_WORD:
            return self.capability
        if word_idx == STATUS_WORD:
            return self.status(cold_ready)
        return 0

    def outputs(self):
        return {
            "quiesce_req": self.quiesce_req,
            "mem_quiesce": self.mem_quiesce,
            "commit_pending": self.commit_pending,
            "reset_commit": self.reset_commit,
            "rst_warm": self.rst_warm,
            "epoch_blocked": self.epoch_blocked,
            "warm_failed": self.phase == "FAULT",
            "warm_busy": self.busy,
            "rd_word_Q104H": self.rd_word,
            "host_rd_word": self.host_rd_word,
        }

    # -- one clock edge -----------------------------------------------------

    def _bound(self):
        return {"QUIESCE": self.quiesce_bound, "SAFE_WAIT": self.safe_bound,
                "RESET_HOLD": self.reinit_bound, "RELEASE_WAIT": self.ready_bound}.get(self.phase)

    def step(self, *, cold_ready=False, producers_stopped=False, memory_safe=False,
             reinit_done=False, ready_Q103H=True, core=IDLE, host=IDLE, rst_cold=False):
        """Sample cycle-t inputs, install cycle-(t+1) state, return its outputs
        plus ``accepted`` (a REQUEST landed at this edge)."""
        for name, value in (("cold_ready", cold_ready), ("producers_stopped", producers_stopped),
                            ("memory_safe", memory_safe), ("reinit_done", reinit_done),
                            ("ready_Q103H", ready_Q103H), ("rst_cold", rst_cold)):
            if type(value) is not bool:
                raise ValueError(f"{name} must be boolean")
        self.cycle += 1
        if rst_cold:
            self.phase, self.elapsed = "READY", 0
            self.reset_commit = self.reinit_seen = False
            self.fault_mem_quiesce = self.fault_rst_warm = self.fault_epoch = False
            self.rd_word = self.host_rd_word = 0
            out = self.outputs()
            out["accepted"] = False
            return out

        # Register reads land at this edge from the pre-edge state
        next_rd = self.read(core.word_idx, cold_ready) if ready_Q103H else self.rd_word
        next_host_rd = self.read(host.word_idx, cold_ready) if host.rd_en else self.host_rd_word

        core_request = ready_Q103H and core.is_request(self.request_key)
        host_request = host.is_request(self.request_key)
        accepted = self.accepting(cold_ready) and (core_request or host_request)

        phase, elapsed = self.phase, self.elapsed
        bound = self._bound()
        timeout = bound is not None and elapsed + 1 >= bound
        next_phase, next_elapsed = phase, min(elapsed + 1, 0xFFFFFFFF)
        next_commit, next_reinit_seen = False, self.reinit_seen
        next_fault_mq, next_fault_rst = self.fault_mem_quiesce, self.fault_rst_warm
        next_fault_epoch = self.fault_epoch

        if phase == "READY":
            next_elapsed, next_reinit_seen = 0, False
            if accepted:
                next_phase = "QUIESCE"
        elif phase == "QUIESCE":
            if producers_stopped:
                next_phase, next_elapsed = "SAFE_WAIT", 0
            elif timeout:
                next_phase, next_fault_mq, next_fault_rst = "FAULT", False, False
        elif phase == "SAFE_WAIT":
            next_commit = memory_safe and self.commit_pending and not self.reset_commit
            if self.reset_commit:
                next_phase, next_elapsed = "RESET_HOLD", 0
            elif timeout:
                next_phase, next_commit = "FAULT", False
                next_fault_mq, next_fault_rst = True, False
        elif phase == "RESET_HOLD":
            next_reinit_seen = self.reinit_seen or reinit_done
            if elapsed + 1 >= self.reset_pulse and next_reinit_seen:
                next_phase, next_elapsed = "RELEASE_WAIT", 0
            elif timeout:
                next_phase, next_fault_mq, next_fault_rst = "FAULT", False, True
                next_fault_epoch = True
        elif phase == "RELEASE_WAIT":
            if cold_ready:
                next_phase, next_elapsed = "READY", 0
            elif timeout:
                next_phase, next_fault_mq, next_fault_rst = "FAULT", False, False
                next_fault_epoch = True
        elif phase == "FAULT":
            next_elapsed = elapsed
        else:
            raise AssertionError("unknown phase")

        self.phase, self.elapsed = next_phase, next_elapsed
        self.reset_commit, self.reinit_seen = next_commit, next_reinit_seen
        self.fault_mem_quiesce, self.fault_rst_warm = next_fault_mq, next_fault_rst
        self.fault_epoch = next_fault_epoch
        self.rd_word, self.host_rd_word = next_rd, next_host_rd
        if accepted:
            self.accepted_count += 1
        out = self.outputs()
        out["accepted"] = accepted
        return out


# ---------------------------------------------------------------------------
# Composed platform semantics (reset MAS "Integration"): readiness and the
# derived per-phase bounds n2l_soc computes from the pinned capacities.

def platform_ready(*, icache_init_done, dcache_init_done, engine_ready):
    """cold_ready of the composed SoC: both tag sweeps complete and the SDRAM
    command engine in IDLE after its (re)initialisation; `initialized` alone
    (MODE entry) is not readiness."""
    return bool(icache_init_done and dcache_init_done and engine_ready)


@dataclass(frozen=True)
class SdramProfile:
    """The SDRAM constants a bound derivation needs (n2l_sdram_pkg plus the
    instance's refresh/capture parameters)."""
    refresh_interval: int
    refresh_deadline: int
    read_capture: int
    trcd: int = 2
    trp: int = 2
    trc: int = 3
    twr: int = 2
    tmrd: int = 2
    burst_beats: int = 8
    ratio: int = 1


# The two profiles differ in refresh only: simulation and boards share the
# package read capture CL - 1 (platform MAS "SDRAM device clock and read capture")
SIM_PROFILE = SdramProfile(refresh_interval=160, refresh_deadline=195, read_capture=1)
BOARD_PROFILE = SdramProfile(refresh_interval=62, refresh_deadline=97, read_capture=1)
FAST_PROFILE = SdramProfile(refresh_interval=640, refresh_deadline=781, read_capture=3, trc=7, burst_beats=4, ratio=4)
CACHE_NUM_TQ_ENTRY = 4
DCACHE_NUM_TQ_ENTRY = 8
# Product D-side set count (n2l_soc DCACHE_SET_ADRS_WIDTH default 8: 256
# sets); the release-readiness bound covers the D-side tag sweep (one set per
# cycle). The I side clears its flop valid bits in one cycle (no sweep).
DCACHE_NUM_SET = 256
MC_WB_DEPTH = 4
RESET_PULSE = 16
BOUND_K = 2


def drain_fixed_point(t_ops, t_refresh, interval, deadline, limit=64):
    """Exact iteration of T = T_ops + T_ref x (1 + ceil((T + a0) / I)) with the
    worst start a0 = deadline (v5 §2); raises if it does not settle."""
    t = t_ops
    for _ in range(limit):
        n = 1 + -(-(t + deadline) // interval)
        t_next = t_ops + t_refresh * n
        if t_next == t:
            return t
        t = t_next
    raise ArithmeticError("drain fixed point did not settle")


def derive_bounds(profile, dcache_num_set=DCACHE_NUM_SET):
    """The n2l_soc localparams: a post-fixed-point drain bound and the
    per-phase bounds; estimates to validate, not proven limits."""
    t_read = 1 + profile.trcd + (profile.read_capture + profile.burst_beats) + 1 + profile.trp + 1
    t_write = 1 + profile.trcd + profile.burst_beats + profile.twr + 1 + profile.trp + 1
    ratio = profile.ratio
    ceil_slow = lambda cycles: -(-cycles // ratio)
    interval = profile.refresh_interval // ratio
    deadline = ceil_slow(profile.refresh_deadline)
    t_op = ceil_slow(max(t_read, t_write)) + (5 if ratio == 4 else 2)
    n_read = 3 + 2 + 2 + 1 + (DCACHE_NUM_TQ_ENTRY + 1) + CACHE_NUM_TQ_ENTRY + (5 + 2 + 1)
    n_write = 3 + 2 + 2 + (DCACHE_NUM_TQ_ENTRY + 1) + MC_WB_DEPTH + 1
    t_ops = (n_read + n_write) * t_op
    t_refresh = ceil_slow(1 + profile.trc)
    denominator = interval - t_refresh
    n_refresh = -(-(2 * interval + t_ops + deadline) // denominator)
    t_drain = t_ops + t_refresh * n_refresh
    t_reinit = ceil_slow(1 + profile.trp + 8 * (1 + profile.trc) + 1 + profile.tmrd) + (2 if ratio == 4 else 0)
    bounds = dict(
        t_read=t_read, t_write=t_write, t_op=t_op, n_read=n_read, n_write=n_write, t_ops=t_ops,
        t_refresh=t_refresh, n_refresh=n_refresh, t_drain=t_drain, t_reinit=t_reinit,
        quiesce_bound=BOUND_K * t_drain,
        safe_bound=BOUND_K * (t_op + 2 * t_refresh + 4),
        reset_pulse=RESET_PULSE,
        reinit_bound=BOUND_K * (t_reinit + RESET_PULSE),
        ready_bound=BOUND_K * (max(1, dcache_num_set) + 8),
    )
    return bounds
