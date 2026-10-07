"""Directed and adversarial checks of the warm-reset block model.

Pure Python; no HDL or device access. These tests establish the model's
contract only (reset DV "Warm-reset supervisor block"); the RTL target that
compares the real module against this model has not been run.
"""
import itertools
import unittest

from refresh_boundary_model import RefreshBoundaryModel
from reset_model import ResetModel
from warm_reset_block_model import (
    BOARD_PROFILE, CAPABILITY, CAPABILITY_WORD, IDLE, LANES_WORD, PHASES, REQUEST_KEY, REQUEST_WORD,
    SIM_PROFILE, STATUS_BUSY_BIT, STATUS_FAULT_BIT, STATUS_READY_BIT, STATUS_RST_BIT, STATUS_WORD,
    WINDOW_WORDS, Access, WarmResetBlock, derive_bounds, drain_fixed_point, platform_ready, request_access)

BOUNDS = dict(quiesce_bound=8, safe_bound=8, reset_pulse=4, reinit_bound=16, ready_bound=16)
PROFILES = ((160, 195, 3), (62, 97, 3))


def fresh(**overrides):
    return WarmResetBlock(**(BOUNDS | overrides))


def accept(m, **kw):
    out = m.step(cold_ready=True, core=request_access(), **kw)
    return out


class RegisterBlockTests(unittest.TestCase):
    def test_bounds_validation(self):
        for name in BOUNDS:
            for value in (0, -1, True, 1.0, "3", None):
                with self.subTest(name=name, value=repr(value)), self.assertRaises(ValueError):
                    fresh(**{name: value})
        with self.assertRaises(ValueError):
            fresh(reset_pulse=1)
        for bound in (1, 2):
            with self.subTest(safe_bound=bound), self.assertRaises(ValueError):
                fresh(safe_bound=bound)
        self.assertEqual(fresh(safe_bound=3).safe_bound, 3)
        with self.assertRaises(ValueError):
            fresh(reset_pulse=8, reinit_bound=4)
        with self.assertRaises(ValueError):
            WarmResetBlock(phase="BOGUS", **BOUNDS)

    def test_reads_are_side_effect_free_and_exact(self):
        m = fresh()
        for word in range(WINDOW_WORDS):
            for cold_ready in (False, True):
                out = m.step(cold_ready=cold_ready, core=Access(rd_en=True, word_idx=word),
                             host=Access(rd_en=True, word_idx=word))
                expected = {CAPABILITY_WORD: CAPABILITY,
                            STATUS_WORD: (1 << STATUS_READY_BIT) if cold_ready else 0}.get(word, 0)
                self.assertEqual((out["rd_word_Q104H"], out["host_rd_word"]), (expected, expected))
                self.assertEqual(m.phase, "READY")
                self.assertFalse(out["accepted"])
        # A stalled core read keeps the previous Q104H word
        m.step(cold_ready=True, core=Access(rd_en=True, word_idx=CAPABILITY_WORD))
        out = m.step(cold_ready=True, ready_Q103H=False, core=Access(rd_en=True, word_idx=STATUS_WORD))
        self.assertEqual(out["rd_word_Q104H"], CAPABILITY)
        # A host word without rd_en does not update the host word
        out = m.step(cold_ready=True, host=Access(rd_en=False, word_idx=STATUS_WORD))
        self.assertEqual(out["host_rd_word"], 0)

    def test_every_single_field_deviation_is_rejected(self):
        deviations = dict(
            wr_en=False, word_idx=REQUEST_WORD + 1, lane_wr_en=0xE, wr_word=REQUEST_KEY ^ 1)
        for name, value in deviations.items():
            for arm in ("core", "host"):
                m = fresh()
                out = m.step(cold_ready=True, **{arm: request_access(**{name: value})})
                with self.subTest(arm=arm, field=name):
                    self.assertFalse(out["accepted"])
                    self.assertEqual(m.phase, "READY")
        for lanes in range(16):
            if lanes == LANES_WORD:
                continue
            m = fresh()
            self.assertFalse(m.step(cold_ready=True, core=request_access(lane_wr_en=lanes))["accepted"])
        for word in range(WINDOW_WORDS):
            if word == REQUEST_WORD:
                continue
            m = fresh()
            self.assertFalse(m.step(cold_ready=True, core=request_access(word_idx=word))["accepted"])
        # A read of the REQUEST word, a stalled write and a cold-not-ready write never latch
        m = fresh()
        self.assertFalse(m.step(cold_ready=True, core=Access(rd_en=True, word_idx=REQUEST_WORD))["accepted"])
        self.assertFalse(m.step(cold_ready=True, ready_Q103H=False, core=request_access())["accepted"])
        self.assertFalse(m.step(cold_ready=False, core=request_access())["accepted"])
        self.assertEqual(m.phase, "READY")
        # The exact write on either arm is accepted
        for arm in ("core", "host"):
            m = fresh()
            out = m.step(cold_ready=True, **{arm: request_access()})
            self.assertTrue(out["accepted"])
            self.assertEqual((m.phase, out["quiesce_req"]), ("QUIESCE", True))

    def test_held_request_is_one_transaction(self):
        m = fresh()
        for stalled in range(3):
            out = m.step(cold_ready=True, ready_Q103H=False, core=request_access())
            self.assertFalse(out["accepted"], stalled)
        out = accept(m)
        self.assertTrue(out["accepted"])
        # Holding the same write while busy never re-arms
        for _ in range(3):
            out = m.step(cold_ready=True, core=request_access(), host=request_access())
            self.assertFalse(out["accepted"])
        self.assertEqual(m.accepted_count, 1)

    def test_status_word_bits(self):
        m = fresh()
        self.assertEqual(m.status(True), 1 << STATUS_READY_BIT)
        accept(m)
        self.assertEqual(m.status(True), PHASES["QUIESCE"] | (1 << STATUS_BUSY_BIT))
        m.step(producers_stopped=True)
        m.step(memory_safe=True)
        m.step(memory_safe=True)
        self.assertEqual(m.phase, "RESET_HOLD")
        self.assertEqual(m.status(False),
                         PHASES["RESET_HOLD"] | (1 << STATUS_BUSY_BIT) | (1 << STATUS_RST_BIT))
        m = WarmResetBlock(phase="FAULT", **BOUNDS)
        self.assertEqual(m.status(True), PHASES["FAULT"] | (1 << STATUS_BUSY_BIT) | (1 << STATUS_FAULT_BIT))


def run_sequence(m, *, stop_after=1, safe_after=1, reinit_after=6, ready_after=2):
    """Drive one nominal sequence; return the per-cycle output trace."""
    trace = [accept(m)]
    for _ in range(stop_after - 1):
        trace.append(m.step())
    trace.append(m.step(producers_stopped=True))
    for _ in range(safe_after - 1):
        trace.append(m.step())
    trace.append(m.step(memory_safe=True))       # offer sampled
    trace.append(m.step(memory_safe=True))       # commit consumed by the engine
    for _ in range(reinit_after - 1):
        trace.append(m.step())
    trace.append(m.step(reinit_done=True))
    while m.phase == "RESET_HOLD":
        trace.append(m.step())
    for _ in range(ready_after - 1):
        trace.append(m.step())
    trace.append(m.step(cold_ready=True))
    return trace


class SequenceTests(unittest.TestCase):
    def test_nominal_sequence_outputs_per_phase(self):
        m = fresh()
        out = accept(m)
        self.assertEqual(m.phase, "QUIESCE")
        self.assertEqual((out["quiesce_req"], out["mem_quiesce"], out["commit_pending"], out["rst_warm"]),
                         (True, False, False, False))
        out = m.step(producers_stopped=True)
        self.assertEqual(m.phase, "SAFE_WAIT")
        self.assertEqual((out["quiesce_req"], out["mem_quiesce"], out["commit_pending"], out["reset_commit"]),
                         (True, True, True, False))
        out = m.step(memory_safe=True)            # offer sampled with pending
        self.assertEqual((m.phase, out["reset_commit"], out["commit_pending"]), ("SAFE_WAIT", True, False))
        out = m.step(memory_safe=True)            # engine consumes the one-cycle commit
        self.assertEqual((m.phase, out["reset_commit"], out["rst_warm"], out["mem_quiesce"]),
                         ("RESET_HOLD", False, True, False))
        self.assertTrue(out["epoch_blocked"] and out["quiesce_req"])
        for _ in range(BOUNDS["reset_pulse"] - 1):
            out = m.step(reinit_done=True)
            self.assertEqual((m.phase, out["rst_warm"]), ("RESET_HOLD", True))
        out = m.step()
        self.assertEqual((m.phase, out["rst_warm"], out["quiesce_req"], out["epoch_blocked"]),
                         ("RELEASE_WAIT", False, True, True))
        out = m.step(cold_ready=True)
        self.assertEqual((m.phase, out["warm_busy"], out["quiesce_req"], out["epoch_blocked"]),
                         ("READY", False, False, False))
        self.assertEqual(m.accepted_count, 1)

    def test_commit_is_one_shot_and_follows_a_pending_qualified_offer(self):
        m = fresh()
        accept(m)
        m.step(producers_stopped=True)
        # memory_safe without an earlier pending cycle cannot exist for a
        # registered engine, but a spurious offer in the first SAFE_WAIT cycle
        # still meets pending here: the block takes it exactly once.
        outs = [m.step(memory_safe=True) for _ in range(4)]
        self.assertEqual([o["reset_commit"] for o in outs], [True, False, False, False])
        self.assertEqual(m.phase, "RESET_HOLD")

    def test_pulse_waits_for_reinit_and_reinit_waits_for_pulse(self):
        # reinit_done early: release exactly at the pulse length
        m = fresh()
        accept(m); m.step(producers_stopped=True); m.step(memory_safe=True); m.step(memory_safe=True)
        self.assertEqual(m.phase, "RESET_HOLD")
        m.step(reinit_done=True)
        for _ in range(BOUNDS["reset_pulse"] - 2):
            m.step()
            self.assertEqual(m.phase, "RESET_HOLD")
        m.step()
        self.assertEqual(m.phase, "RELEASE_WAIT")
        # reinit_done late: release the edge it is sampled
        m = fresh()
        accept(m); m.step(producers_stopped=True); m.step(memory_safe=True); m.step(memory_safe=True)
        for _ in range(10):
            m.step()
            self.assertEqual(m.phase, "RESET_HOLD")
        m.step(reinit_done=True)
        self.assertEqual(m.phase, "RELEASE_WAIT")

    def test_repeated_epochs(self):
        m = fresh()
        for epoch in range(1, 4):
            trace = run_sequence(m)
            self.assertEqual(m.phase, "READY")
            self.assertEqual(sum(o["reset_commit"] for o in trace), 1)
            self.assertEqual(m.accepted_count, epoch)


class BoundTests(unittest.TestCase):
    def to_phase(self, phase):
        m = fresh()
        accept(m)
        if phase == "QUIESCE":
            return m
        m.step(producers_stopped=True)
        if phase == "SAFE_WAIT":
            return m
        m.step(memory_safe=True); m.step(memory_safe=True)
        if phase == "RESET_HOLD":
            return m
        m.step(reinit_done=True)
        while m.phase == "RESET_HOLD":
            m.step()
        self.assertEqual(m.phase, "RELEASE_WAIT")
        return m

    def test_exit_on_the_bound_is_legal_and_one_later_faults(self):
        cases = (("QUIESCE", "quiesce_bound", dict(producers_stopped=True), "SAFE_WAIT"),
                 ("RESET_HOLD", "reinit_bound", dict(reinit_done=True), "RELEASE_WAIT"),
                 ("RELEASE_WAIT", "ready_bound", dict(cold_ready=True), "READY"))
        for phase, bound_name, event, destination in cases:
            bound = BOUNDS[bound_name]
            with self.subTest(phase=phase):
                m = self.to_phase(phase)
                for _ in range(bound - 1):
                    m.step()
                    self.assertEqual(m.phase, phase)
                m.step(**event)
                self.assertEqual(m.phase, destination)
                late = self.to_phase(phase)
                for _ in range(bound):
                    late.step()
                self.assertEqual(late.phase, "FAULT")
                late.step(**event)
                self.assertEqual(late.phase, "FAULT")

    def test_safe_wait_offer_must_register_before_the_bound(self):
        bound = BOUNDS["safe_bound"]
        # Offer sampled in cycle bound-1 of SAFE_WAIT: the commit registers at
        # the bound edge and exits (the registered commit is the exit event)
        m = self.to_phase("SAFE_WAIT")
        for _ in range(bound - 2):
            m.step()
        out = m.step(memory_safe=True)
        self.assertTrue(out["reset_commit"])
        m.step()
        self.assertEqual(m.phase, "RESET_HOLD")
        # Offer sampled only in the bound-th cycle: fault, no late commit ever
        m = self.to_phase("SAFE_WAIT")
        for _ in range(bound - 1):
            m.step()
        out = m.step(memory_safe=True)
        self.assertEqual((m.phase, out["reset_commit"]), ("FAULT", False))
        for _ in range(3):
            out = m.step(memory_safe=True)
            self.assertFalse(out["reset_commit"])
            self.assertEqual(m.phase, "FAULT")

    def test_fault_outputs_are_fail_closed_and_sticky(self):
        expectations = {"QUIESCE": (True, False, False), "SAFE_WAIT": (True, True, False),
                        "RESET_HOLD": (True, False, True), "RELEASE_WAIT": (True, False, False)}
        for phase, (q, mq, rst) in expectations.items():
            m = self.to_phase(phase)
            bound = m._bound()
            for _ in range(bound):
                m.step()
            self.assertEqual(m.phase, "FAULT", phase)
            for _ in range(4):
                out = m.step(cold_ready=True, producers_stopped=True, memory_safe=True,
                             reinit_done=True, core=request_access(), host=request_access())
                self.assertEqual((out["quiesce_req"], out["mem_quiesce"], out["rst_warm"]), (q, mq, rst), phase)
                self.assertFalse(out["reset_commit"] or out["accepted"])
                self.assertTrue(out["warm_failed"] and out["warm_busy"])
                # quarantine is held only for a fault at or after the commit
                self.assertEqual(out["epoch_blocked"], phase in ("RESET_HOLD", "RELEASE_WAIT"))


class ColdResetTests(unittest.TestCase):
    def test_cold_reset_wins_in_every_phase_and_clears_fault(self):
        for phase in PHASES:
            m = WarmResetBlock(phase=phase, elapsed=3, reset_commit=(phase == "SAFE_WAIT"),
                               fault_rst_warm=True, fault_mem_quiesce=True, rd_word=5, host_rd_word=7, **BOUNDS)
            out = m.step(rst_cold=True, cold_ready=True, producers_stopped=True, memory_safe=True,
                         reinit_done=True, core=request_access())
            with self.subTest(phase=phase):
                self.assertEqual((m.phase, m.elapsed), ("READY", 0))
                self.assertFalse(out["accepted"])
                self.assertEqual({k: v for k, v in out.items() if k != "accepted"},
                                 {k: False for k in ("quiesce_req", "mem_quiesce", "commit_pending", "reset_commit",
                                                     "rst_warm", "epoch_blocked", "warm_failed", "warm_busy")}
                                 | {"rd_word_Q104H": 0, "host_rd_word": 0})
                # Held cold reset: no request lands while it is asserted
                self.assertFalse(m.step(rst_cold=True, cold_ready=True, core=request_access())["accepted"])
                self.assertTrue(m.step(cold_ready=True, core=request_access())["accepted"])


class CompositionTests(unittest.TestCase):
    def test_handshake_with_the_registered_refresh_boundary_model(self):
        """commit_pending -> engine, memory_safe <- engine, one REINIT entry,
        for every initial engine age of both timing profiles."""
        for args in PROFILES:
            for age in range(args[1] + 1):
                engine = RefreshBoundaryModel(*args, age=age)
                block = fresh(safe_bound=4 * args[1])
                accept(block)
                block.step(producers_stopped=True)
                self.assertEqual(block.phase, "SAFE_WAIT")
                commands, commits = [], 0
                for _ in range(4 * args[1]):
                    # Cycle-t values on both sides, then both edges
                    pending = block.commit_pending
                    safe = engine.memory_safe
                    command = engine.step(pending=pending)
                    out = block.step(memory_safe=safe)
                    commands.append(command)
                    commits += out["reset_commit"]
                    if block.phase == "RESET_HOLD":
                        break
                with self.subTest(profile=args, age=age):
                    self.assertEqual(block.phase, "RESET_HOLD")
                    self.assertEqual(commits, 1)
                    self.assertEqual(commands.count("REINIT"), 1)
                    self.assertTrue(engine.consumed)
                    # The engine consumed the commit in the cycle the block's
                    # one-shot was visible: the REINIT command is the last one
                    self.assertEqual(commands[-1], "REINIT")

    def test_safe_bound_minimum_against_the_registered_engine(self):
        """With the registered engine (pending -> offer -> commit, three
        SAFE_WAIT cycles), bound 3 is the smallest committing bound; a model
        that admitted bound 2 would always fault, for both timing profiles."""
        for args in PROFILES:
            for bound, expected in ((3, "RESET_HOLD"), (4, "RESET_HOLD")):
                engine = RefreshBoundaryModel(*args, age=1)
                block = fresh(safe_bound=bound)
                accept(block)
                block.step(producers_stopped=True)
                commits = 0
                for _ in range(bound + 2):
                    pending, safe = block.commit_pending, engine.memory_safe
                    engine.step(pending=pending)
                    commits += block.step(memory_safe=safe)["reset_commit"]
                    if block.phase != "SAFE_WAIT":
                        break
                with self.subTest(profile=args, bound=bound):
                    self.assertEqual((block.phase, commits), (expected, 1))
            # bound 2 replayed on a block whose guard is bypassed: the offer
            # registers in the bound-th cycle and can only fault
            engine = RefreshBoundaryModel(*args, age=1)
            block = fresh(safe_bound=3)
            accept(block)
            block.step(producers_stopped=True)
            block.safe_bound = 2
            for _ in range(2):
                pending, safe = block.commit_pending, engine.memory_safe
                engine.step(pending=pending)
                out = block.step(memory_safe=safe)
            self.assertEqual((block.phase, out["reset_commit"]), ("FAULT", False))

    def test_phases_refine_the_lifecycle_model(self):
        """The block's phases map onto ResetModel's ready/quiesce/reset/initialize/fault."""
        mapping = {"READY": "ready", "QUIESCE": "quiesce", "SAFE_WAIT": "quiesce",
                   "RESET_HOLD": "reset", "RELEASE_WAIT": "initialize", "FAULT": "fault"}
        block = fresh()
        life = ResetModel(64)
        accept(block)
        life.request(accepted=True, capability=True, key_matches=True, full_word=True, aligned=True)
        self.assertEqual(mapping[block.phase], life.phase)
        block.step(producers_stopped=True)
        self.assertEqual(mapping[block.phase], life.phase)
        block.step(memory_safe=True)
        out = block.step(memory_safe=True)
        life.tick(safe=out["rst_warm"])
        self.assertEqual(mapping[block.phase], life.phase)
        block.step(reinit_done=True)
        while block.phase == "RESET_HOLD":
            block.step()
        life.tick(released=True)
        self.assertEqual(mapping[block.phase], life.phase)
        block.step(cold_ready=True)
        life.tick(memory_ready=True)
        self.assertEqual(mapping[block.phase], life.phase)

    def test_three_cycle_input_patterns_never_break_invariants(self):
        """Exhaustive short adversarial input patterns (all 16 input
        combinations over three cycles) from every phase."""
        names = ("cold_ready", "producers_stopped", "memory_safe", "reinit_done")
        for phase in PHASES:
            for pattern in itertools.product(range(16), repeat=3):
                m = WarmResetBlock(phase=phase, **BOUNDS)
                history = [m.outputs()]
                for bits in pattern:
                    kwargs = {n: bool((bits >> i) & 1) for i, n in enumerate(names)}
                    out = m.step(core=request_access(), **kwargs)
                    prev = history[-1]
                    # one-shot commit; commit only after a pending offer in SAFE_WAIT
                    self.assertFalse(out["reset_commit"] and prev["reset_commit"])
                    if out["reset_commit"]:
                        self.assertTrue(prev["commit_pending"])
                    # rst_warm never in the commit cycle; fault sticky
                    self.assertFalse(out["reset_commit"] and out["rst_warm"])
                    if prev["warm_failed"]:
                        self.assertTrue(out["warm_failed"] and out["quiesce_req"])
                    # quarantine covers the reset and the release wait, never the drain
                    if out["rst_warm"] or m.phase == "RELEASE_WAIT":
                        self.assertTrue(out["epoch_blocked"])
                    if m.phase in ("QUIESCE", "SAFE_WAIT", "READY"):
                        self.assertFalse(out["epoch_blocked"])
                    if out["warm_busy"]:
                        self.assertTrue(out["quiesce_req"])
                    history.append(out)


class ComposedSemanticsTests(unittest.TestCase):
    def test_epoch_quarantine_from_commit_through_release(self):
        m = fresh()
        trace = [accept(m), m.step(producers_stopped=True), m.step(memory_safe=True)]
        self.assertTrue(all(not o["epoch_blocked"] for o in trace), "drain responses must not be masked")
        out = m.step(memory_safe=True)
        self.assertEqual((m.phase, out["epoch_blocked"]), ("RESET_HOLD", True))
        out = m.step(reinit_done=True)
        while m.phase == "RESET_HOLD":
            self.assertTrue(out["epoch_blocked"])
            out = m.step()
        self.assertEqual((m.phase, out["epoch_blocked"], out["quiesce_req"], out["rst_warm"]),
                         ("RELEASE_WAIT", True, True, False))
        out = m.step(cold_ready=True)
        self.assertEqual((m.phase, out["epoch_blocked"], out["quiesce_req"]), ("READY", False, False))
        # a fault after the commit keeps the quarantine; a fault before does not
        late = WarmResetBlock(phase="RELEASE_WAIT", **BOUNDS)
        for _ in range(BOUNDS["ready_bound"]):
            out = late.step()
        self.assertEqual((late.phase, out["epoch_blocked"]), ("FAULT", True))
        early = WarmResetBlock(phase="QUIESCE", **BOUNDS)
        for _ in range(BOUNDS["quiesce_bound"]):
            out = early.step()
        self.assertEqual((early.phase, out["epoch_blocked"]), ("FAULT", False))

    def test_pre_commit_failure_never_forces_reset_post_commit_retains(self):
        for phase in ("QUIESCE", "SAFE_WAIT"):
            m = WarmResetBlock(phase=phase, **BOUNDS)
            for _ in range(m._bound()):
                out = m.step(memory_safe=(phase == "SAFE_WAIT" and m.elapsed + 1 >= m._bound()))
                self.assertFalse(out["rst_warm"] or out["reset_commit"] or out["epoch_blocked"])
            self.assertEqual(m.phase, "FAULT")
            self.assertTrue(out["quiesce_req"] and not out["rst_warm"])
        held = WarmResetBlock(phase="RESET_HOLD", **BOUNDS)
        for _ in range(BOUNDS["reinit_bound"]):
            out = held.step()
        self.assertEqual((held.phase, out["rst_warm"], out["epoch_blocked"], out["quiesce_req"]),
                         ("FAULT", True, True, True))
        for _ in range(3):
            out = held.step(reinit_done=True, cold_ready=True, core=request_access())
            self.assertTrue(out["rst_warm"] and not out["accepted"])

    def test_host_polls_during_quiesce_never_delay_the_commit(self):
        """Compose the block with the bus host arm's in-flight rule: a poll
        refused while quiesced (quiesce_req high) is never admitted, so the
        drain term ignores it and the commit happens on the drained cycle."""
        def host_inflight(admitted_now, admitted_last):
            return admitted_now or admitted_last   # done/error/read replies land one cycle after admission
        m = fresh()
        accept(m)
        admitted_last = False
        for cycle in range(BOUNDS["quiesce_bound"]):
            poll = True                                # the host reads STATUS every cycle
            admitted_now = poll and not m.quiesce_req  # the bus refuses while quiesced
            stopped = not host_inflight(admitted_now, admitted_last) and cycle >= 1   # the caches/MC drain in one cycle
            out = m.step(producers_stopped=stopped, host=Access(rd_en=True, word_idx=STATUS_WORD))
            admitted_last = admitted_now
            if m.phase != "QUIESCE":
                break
        self.assertEqual(m.phase, "SAFE_WAIT", "polling while quiesced delayed the drain")
        m.step(memory_safe=True)
        out = m.step(memory_safe=True)
        self.assertEqual((m.phase, out["rst_warm"]), ("RESET_HOLD", True))
        # counterexample: a bus that counted refused polls would never drain
        m = fresh()
        accept(m)
        for _ in range(BOUNDS["quiesce_bound"]):
            m.step(producers_stopped=False, host=Access(rd_en=True, word_idx=STATUS_WORD))
        self.assertEqual((m.phase, m.rst_warm), ("FAULT", False))

    def test_readiness_composition(self):
        for bits in itertools.product((False, True), repeat=3):
            ready = platform_ready(icache_init_done=bits[0], dcache_init_done=bits[1], engine_ready=bits[2])
            self.assertEqual(ready, all(bits))
        # not ready refuses and does not latch; ready accepts
        m = fresh()
        self.assertFalse(m.step(cold_ready=platform_ready(icache_init_done=True, dcache_init_done=True,
                                                          engine_ready=False), core=request_access())["accepted"])
        self.assertTrue(m.step(cold_ready=platform_ready(icache_init_done=True, dcache_init_done=True,
                                                         engine_ready=True), core=request_access())["accepted"])

    def test_bound_derivation_for_both_profiles(self):
        # v5 §1-2 estimates: 50 operations x 19 cycles, drain 986 (sim) / 1030 (board)
        expected_fixed = {id(SIM_PROFILE): 986, id(BOARD_PROFILE): 1030}
        for profile in (SIM_PROFILE, BOARD_PROFILE):
            b = derive_bounds(profile)
            with self.subTest(profile=profile):
                self.assertEqual((b["n_read"], b["n_write"], b["t_op"], b["t_ops"]), (29, 21, 19, 950))
                fixed = drain_fixed_point(b["t_ops"], b["t_refresh"], profile.refresh_interval, profile.refresh_deadline)
                self.assertEqual(fixed, expected_fixed[id(profile)])
                # the closed-form post-fixed bound dominates the exact fixed point
                self.assertGreaterEqual(b["t_drain"], fixed)
                self.assertLessEqual(b["t_drain"] - fixed, b["t_refresh"] * 2)
                self.assertEqual(b["t_reinit"], 38)
                self.assertEqual(b["quiesce_bound"], 2 * b["t_drain"])
                self.assertGreaterEqual(b["safe_bound"], 3)
                self.assertGreaterEqual(b["reinit_bound"], b["reset_pulse"])
                # the derived bounds elaborate the block model
                WarmResetBlock(**{k: b[k] for k in ("quiesce_bound", "safe_bound", "reset_pulse", "reinit_bound", "ready_bound")})
        self.assertEqual(derive_bounds(SIM_PROFILE)["t_drain"], 990)
        self.assertEqual(derive_bounds(BOARD_PROFILE)["t_drain"], 1034)
        # One read capture (CL - 1) for simulation and boards: equal read terms
        self.assertEqual(SIM_PROFILE.read_capture, BOARD_PROFILE.read_capture)
        self.assertEqual(derive_bounds(SIM_PROFILE)["t_read"], 16)
        self.assertEqual(derive_bounds(BOARD_PROFILE)["t_read"], 16)
        # Release readiness covers one tag sweep of the configured set count
        self.assertEqual(derive_bounds(SIM_PROFILE)["ready_bound"], 2 * (256 + 8))
        self.assertEqual(derive_bounds(SIM_PROFILE, icache_num_set=64, dcache_num_set=64)["ready_bound"], 2 * (64 + 8))
        # Per side: the two sweeps run in parallel, so the larger set count binds
        self.assertEqual(derive_bounds(SIM_PROFILE, icache_num_set=1024)["ready_bound"], 2 * (1024 + 8))
        self.assertEqual(derive_bounds(SIM_PROFILE, icache_num_set=64)["ready_bound"], 2 * (256 + 8))


if __name__ == "__main__":
    unittest.main()
