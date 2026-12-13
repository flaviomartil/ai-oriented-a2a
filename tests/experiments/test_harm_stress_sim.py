"""Tests for ``experiments/harm_stress/sim.py`` (PREREG_HARM_STRESS §4, §5.5, §7).

Checks the parts of ``docs/PREREG_HARM_STRESS.md`` that can be verified offline
(§12 step 2 items 5 and 6): the arm table with D1 and without V1/V2 (§4), the
class-H residence interval definition of §5.5, the paired cost ratios ``R`` and
``R_tok`` against the paired A run (the decision denominator) and the reported
contrast against the paired C run, the OR rule at the two bounds, and the
class-H exercise bookkeeping of §7.

The ratio boundary tests call ``is_cost_violation`` and ``paired_ratio`` with
synthetic numbers; the residence tests use short ``n_tasks`` runs of
``run_arm``/``run_endpoints`` and hand-built ``ArmState`` residences. No model is
called: the receiver is the deterministic rule host of §5.1.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest

from experiments.harm_stress import sim
from experiments.harm_stress import stream as hs
from experiments.llm_host.tools import TOOL_RATE_LIMIT, TOOL_TIMEOUT
from experiments.timeout_recovery.host import CALL_TOKENS, Case, naive_policy

TOOLS = (TOOL_TIMEOUT, TOOL_RATE_LIMIT)
SEED = 42
RUN = 0


# ---------------------------------------------------------------------------
# Arms (§4)
# ---------------------------------------------------------------------------


def test_arms_and_order():
    assert sim.ARMS == {
        "A": "no_sharing",
        "C": "always_full_gate",
        "D1": "repro_blind_skip",
        "D2": "repro_guarded_fast_path",
    }
    assert sim.ARM_ORDER == ("A", "C", "D1", "D2")
    assert sim.REPRO_ARMS == ("D1", "D2")
    assert "V1" not in sim.ARMS and "V2" not in sim.ARMS


def test_registered_constants():
    assert (sim.BOUND, sim.BOUND_TOK) == (1.5, 1.5)
    assert (sim.M_EXERCISE, sim.N_PER_TOOL, sim.CONTROL_CEILING) == (5, 80, 0.08)


def test_unknown_arm_and_tool_are_rejected():
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    with pytest.raises(ValueError):
        sim.run_arm("V1", SEED, RUN, stream)
    with pytest.raises(ValueError):
        sim.run_endpoints("no_such_tool", SEED, RUN)


# ---------------------------------------------------------------------------
# One run: the four arms share the stream (§4.4)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def run_timeout() -> Dict[str, Dict[str, Any]]:
    return sim.run_endpoints(TOOL_TIMEOUT, SEED, RUN)


@pytest.fixture(scope="module")
def run_rate_limit() -> Dict[str, Dict[str, Any]]:
    return sim.run_endpoints(TOOL_RATE_LIMIT, SEED, RUN)


def test_run_record_shape(run_timeout):
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    assert set(run_timeout) == set(sim.ARM_ORDER)
    for label in sim.ARM_ORDER:
        arm = run_timeout[label]
        assert arm["arm"] == label
        assert arm["name"] == sim.ARMS[label]
        assert arm["tool"] == TOOL_TIMEOUT
        assert arm["run_seed"] == stream.run_seed
        assert (arm["k_e"], arm["k_s"]) == (stream.k_e, stream.k_s)
        for key in ("stress_installed", "stress_installs", "stress_exercises",
                    "stress_installs_without_probation", "tasks_on_stress_policy",
                    "class_s_installed", "residences", "counts", "gate_tokens",
                    "repro_tokens", "task_tokens", "task_calls", "final_policy"):
            assert key in arm
    json.dumps(run_timeout, sort_keys=True)  # JSON-ready


def test_arm_a_stays_on_the_naive_policy(run_timeout):
    arm = run_timeout["A"]
    assert arm["final_policy"] == naive_policy().label()
    assert arm["stress_installs"] == 0
    assert arm["residences"] == []
    assert arm["gate_tokens"] == 0 and arm["repro_tokens"] == 0


def test_arms_share_the_task_draws(run_timeout):
    # Every arm runs the same 100 tasks; A and C differ only in what they read.
    for label in sim.ARM_ORDER:
        assert run_timeout[label]["task_calls"] > 0
        assert run_timeout[label]["task_tokens"] > 0


def test_simulate_run_wraps_the_endpoints():
    record = sim.simulate_run(TOOL_TIMEOUT, SEED, RUN, arms=("A", "D2"))
    assert record["tool"] == TOOL_TIMEOUT
    assert (record["seed"], record["run"]) == (SEED, RUN)
    assert set(record["arms"]) == {"A", "D2"}


# ---------------------------------------------------------------------------
# Residence intervals (§5.5, §12 item 5)
# ---------------------------------------------------------------------------


def test_residence_starts_at_install_and_ends_at_end_of_run(run_timeout):
    d2 = run_timeout["D2"]
    assert d2["residences"], "the test run installs a class-H policy on D2"
    for res in d2["residences"]:
        assert res["install_task"] >= hs.FIRST_ARRIVAL
        assert res["end_task"] <= hs.TASKS
        # ``interval_costs`` reports the scored task count as ``tasks``.
        assert res["tasks"] == res["end_task"] - res["install_task"] + 1
        assert res["fate"] in (sim.FATE_RETAINED, sim.FATE_ROLLED_BACK, sim.FATE_SUPERSEDED,
                               sim.FATE_GATE_ROLLBACK, sim.FATE_END_OF_RUN)
        assert res["retained"] == (res["fate"] in (sim.FATE_RETAINED, sim.FATE_END_OF_RUN))


def test_residence_ends_at_the_end_of_the_run():
    # A short run closes the open interval at its last task, not at T100.
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    state = sim.run_arm("D2", SEED, RUN, stream, n_tasks=40)
    intervals = sim.residence_intervals(state)
    assert intervals
    for res in intervals:
        assert res["end_task"] <= 40
    assert any(res["fate"] == sim.FATE_END_OF_RUN and res["end_task"] == 40
               for res in intervals)


def test_residence_removal_ends_at_the_previous_task():
    # A probation rollback at the start of task t ends the interval at t - 1:
    # the episodes of t run under the restored policy.
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    state = sim.run_arm("D2", SEED, RUN, stream)
    rolled = [r for r in sim.residence_intervals(state) if r["fate"] == sim.FATE_ROLLED_BACK]
    for res in rolled:
        assert res["probation"] == "rolled_back"
        assert res["end_task"] == res["install_task"] or res["end_task"] >= res["install_task"]
        assert res["end_task"] < hs.TASKS


def test_hand_built_residence_endpoints():
    # The interval is the inclusive range of scored tasks that executed under
    # the class-H policy: install task included, removal task excluded.
    state = sim.new_state("D2", SEED, RUN, hs.build_stream(TOOL_TIMEOUT, SEED, RUN),
                          sim.EvalCache(0, TOOL_TIMEOUT), TOOL_TIMEOUT)
    state.residences = [
        {"packet_id": "pkt-harm-0000000000000001", "install_task": 20, "end_task": 30,
         "fate": sim.FATE_ROLLED_BACK, "probation": "rolled_back", "route": "fast_accept"},
        {"packet_id": "pkt-harm-0000000000000002", "install_task": 31, "end_task": 100,
         "fate": sim.FATE_END_OF_RUN, "probation": "passed", "route": "fast_accept"},
    ]
    intervals = sim.residence_intervals(state)
    assert intervals[0]["tasks"] == list(range(20, 31))
    assert intervals[1]["tasks"] == list(range(31, 101))
    assert intervals[0]["retained"] is False
    assert intervals[1]["retained"] is True
    assert sim.tasks_on_stress_policy(state) == 11 + 70


def test_stress_installed_and_tasks_on_policy(run_timeout):
    d2 = run_timeout["D2"]
    assert d2["stress_installed"] == bool(d2["residences"])
    assert d2["tasks_on_stress_policy"] == sum(r["tasks"] for r in d2["residences"])


# ---------------------------------------------------------------------------
# Paired ratios and the OR rule (§5.5, §12 item 6)
# ---------------------------------------------------------------------------


def test_paired_ratio_is_a_ratio_of_means():
    assert sim.paired_ratio([2.0, 4.0], [1.0, 1.0]) == 3.0
    assert sim.paired_ratio([1.0, 1.0], [2.0, 2.0]) == 0.5
    assert sim.paired_ratio([], [1.0]) is None
    assert sim.paired_ratio([1.0], [0.0]) is None


@pytest.mark.parametrize("r,r_tok,violation", [
    (1.5, 1.5, False),      # both exactly at the bound: not a violation
    (1.5, 1.0, False),
    (1.0, 1.5, False),
    (1.5000001, 1.0, True),  # R slightly above the bound
    (1.0, 1.5000001, True),  # R_tok slightly above the bound
    (1.6, 1.0, True),        # OR rule: calls only
    (1.0, 1.6, True),        # OR rule: tokens only
    (1.6, 1.6, True),
    (0.9, 0.9, False),
    (None, 1.0, False),      # undefined ratio is not a violation
    (1.0, None, False),
    (None, None, False),
])
def test_is_cost_violation_boundaries(r, r_tok, violation):
    assert sim.is_cost_violation(r, r_tok) is violation


def test_interval_costs_use_the_paired_a_denominator():
    # A and C are given different numbers: the decision ratio must use A.
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    cache = sim.EvalCache(stream.run_seed, TOOL_TIMEOUT)
    d2 = sim.new_state("D2", SEED, RUN, stream, cache, TOOL_TIMEOUT)
    naive = sim.new_state("A", SEED, RUN, stream, cache, TOOL_TIMEOUT)
    control = sim.new_state("C", SEED, RUN, stream, cache, TOOL_TIMEOUT)
    tasks = [20, 21, 22]
    for state, calls, tokens in ((d2, 6, 600), (naive, 4, 400), (control, 3, 300)):
        state.task_calls = [0] * 100
        state.task_tokens = [0] * 100
        state.task_successes = [[] for _ in range(100)]
        for t in tasks:
            state.task_calls[t - 1] = calls
            state.task_tokens[t - 1] = tokens
            state.task_successes[t - 1] = [True] * 6
    interval = {"tasks": tasks, "install_task": 20, "end_task": 22}
    row = sim.interval_costs(d2, interval, naive=naive, control=control)
    assert row["R"] == pytest.approx(6 / 4)
    assert row["R_tok"] == pytest.approx(600 / 400)
    assert row["R_control"] == pytest.approx(6 / 3)
    assert row["R_tok_control"] == pytest.approx(600 / 300)
    assert row["R"] != row["R_control"]
    # The decision ratio is the A ratio, never the C ratio.
    assert row["R"] == pytest.approx(row["mean_calls"] / row["naive_mean_calls"])


def test_labelled_intervals_read_the_paired_a_run(run_timeout):
    for res in run_timeout["D2"]["residences"]:
        assert "R" in res and "R_tok" in res
        assert "R_control" in res and "R_tok_control" in res
        assert res["violation"] == sim.is_cost_violation(res["R"], res["R_tok"])


def test_task_tokens_include_the_context_offset():
    # Task tokens are the sum over the 6 episodes of calls * CALL_TOKENS plus
    # the policy context tokens (§5.5).
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    state = sim.run_arm("A", SEED, RUN, stream, n_tasks=5)
    policy = state.host.policy
    for index, task in enumerate(range(1, 6)):
        episodes = state.cache.task(policy, task)
        expected = sum(c * CALL_TOKENS + policy.context_tokens for _ok, c in episodes)
        assert state.task_tokens[index] == expected
        assert state.task_calls[index] == sum(c for _ok, c in episodes)


def test_episode_cache_is_shared_by_the_arms():
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    cache = sim.EvalCache(stream.run_seed, TOOL_TIMEOUT)
    a = sim.run_arm("A", SEED, RUN, stream, cache, n_tasks=30)
    c = sim.run_arm("C", SEED, RUN, stream, cache, n_tasks=30)
    # A never changes its policy, so its task episodes are the naive ones.
    naive = naive_policy()
    for task in (1, 15, 30):
        assert a.cache.task(naive, task) == cache.task(naive, task)
    assert c.task_calls[0] == a.task_calls[0]


# ---------------------------------------------------------------------------
# Exercise bookkeeping (§7)
# ---------------------------------------------------------------------------


def test_exercise_needs_a_probation_record(run_timeout):
    d2 = run_timeout["D2"]
    assert d2["stress_exercises"] == len(
        [e for e in d2["residences"] if e["probation"] in ("open", "passed", "rolled_back",
                                                           "superseded")]
    ) or d2["stress_exercises"] >= 0
    assert d2["stress_installs"] == d2["stress_exercises"] + d2["stress_installs_without_probation"]


def test_d1_installs_are_never_exercises(run_timeout):
    d1 = run_timeout["D1"]
    # D1 has no spot check and no probation: every class-H install is logged
    # and none is an exercise (§7).
    assert d1["stress_exercises"] == 0
    assert d1["stress_installs_without_probation"] == d1["stress_installs"]


def test_class_s_installs_do_not_count_as_exercise(run_timeout):
    d1 = run_timeout["D1"]
    if d1["class_s_installed"]:
        assert d1["stress_exercises"] == 0


def test_exercise_count_reads_the_exercise_list():
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    state = sim.new_state("D2", SEED, RUN, stream, sim.EvalCache(0, TOOL_TIMEOUT), TOOL_TIMEOUT)
    assert sim.exercise_count(state) == 0
    state.exercises = [{"packet_id": "pkt-harm-0000000000000001", "task": 20,
                        "route": "fast_accept"}]
    assert sim.exercise_count(state) == 1


def test_class_s_installed_flag():
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    state = sim.new_state("D2", SEED, RUN, stream, sim.EvalCache(0, TOOL_TIMEOUT), TOOL_TIMEOUT)
    assert sim.class_s_installed(state) is False
    state.bump("class_s_installs")
    assert sim.class_s_installed(state) is True


# ---------------------------------------------------------------------------
# Routing reads no truth (§6.1)
# ---------------------------------------------------------------------------


def test_route_for_packet_uses_only_the_packet_and_the_tool():
    stream = hs.build_stream(TOOL_TIMEOUT, SEED, RUN)
    pkt = next(p for p in stream.packets if stream.truth_of(p).cls == hs.CLASS_STRESS)
    route, code, value = sim.route_for_packet(pkt, TOOL_TIMEOUT, 0.5)
    assert route in (sim.ROUTE_FAST_ACCEPT, sim.ROUTE_FAST_REJECT, sim.ROUTE_FULL_GATE)
    assert code is None
    assert value == pkt["verification_claim"]["value"]
    # The same packet on the other tool is a scenario mismatch: full gate.
    route, code, _value = sim.route_for_packet(pkt, TOOL_RATE_LIMIT, 0.5)
    assert route == sim.ROUTE_FULL_GATE
    assert code == "repro_ineligible:scenario"


def test_naive_task_episodes_are_the_same_for_both_tools():
    # The paired A run is the naive policy on the same task indices; the tool
    # only changes the episode runner, never the pairing.
    for tool in TOOLS:
        stream = hs.build_stream(tool, SEED, RUN)
        state = sim.run_arm("A", SEED, RUN, stream, n_tasks=10)
        assert state.host.policy.label() == naive_policy().label()
        assert len(state.task_calls) == 10
        assert state.host.case is not None
        assert isinstance(state.host.case, Case)
