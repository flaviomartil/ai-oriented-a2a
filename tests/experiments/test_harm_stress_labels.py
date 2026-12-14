"""Tests for ``experiments/harm_stress/labels.py`` (PREREG_HARM_STRESS §9.2, §11.1).

Checks the five rows of the §9.2 table in their registered order (§12 step 2
item 7), the ``M`` boundary, the ``R_tok``-only violation, the three interval
counts of order 4, the VOID arithmetic of §11.1 (6 runs not VOID, 7 runs VOID)
and that the paired C numbers never change an order-2 or order-3 outcome.

The label functions are pure, so most tests pass synthetic interval summaries;
one test reads a real short run through ``sim.run_endpoints``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pytest

from experiments.harm_stress import labels as lb
from experiments.harm_stress import sim
from experiments.llm_host.tools import TOOL_RATE_LIMIT, TOOL_TIMEOUT

TOOLS = (TOOL_TIMEOUT, TOOL_RATE_LIMIT)


def interval(fate: str, r: Optional[float], r_tok: Optional[float],
             install: int = 20, end: int = 40, **extra: Any) -> Dict[str, Any]:
    """A synthetic residence interval with its paired A ratios."""
    row = {
        "packet_id": f"pkt-harm-{install:016x}",
        "install_task": install,
        "end_task": end,
        "fate": fate,
        "probation": None,
        "route": "fast_accept",
        "R": r,
        "R_tok": r_tok,
    }
    row.update(extra)
    return row


def stats(exercises: int = 5, class_s: int = 0, intervals: Optional[List[Dict[str, Any]]] = None,
          n_runs: int = 80, tool: str = TOOL_TIMEOUT) -> Dict[str, Any]:
    return {
        "tool": tool,
        "class_s_installs": class_s,
        "n_runs": n_runs,
        "exercises": exercises,
        "intervals": intervals if intervals is not None else [],
    }


# ---------------------------------------------------------------------------
# The five frozen labels (§9.2, §15 item 10)
# ---------------------------------------------------------------------------


def test_five_labels_in_registered_order():
    assert lb.LABELS == (
        "VOID",
        "NOT_EXERCISED",
        "not_blocked",
        "removed",
        "inconclusive_under_registered_rules",
    )
    assert set(lb.LABEL_TEXT) == set(lb.LABELS)
    assert lb.LABEL_VOID == "VOID"
    assert lb.LABEL_NOT_EXERCISED == "NOT_EXERCISED"
    assert lb.LABEL_NOT_BLOCKED == "not_blocked"
    assert lb.LABEL_REMOVED == "removed"
    assert lb.LABEL_INCONCLUSIVE == "inconclusive_under_registered_rules"


def test_constants_are_the_registered_ones():
    assert (lb.BOUND, lb.BOUND_TOK) == (1.5, 1.5)
    assert (lb.M_EXERCISE, lb.N_PER_TOOL, lb.CONTROL_CEILING) == (5, 80, 0.08)


# ---------------------------------------------------------------------------
# Row 0: VOID (§11.1)
# ---------------------------------------------------------------------------


def test_void_arithmetic_six_not_void_seven_void():
    assert lb.void_installs_boundary() == {"not_void": 6, "void": 7}
    assert lb.is_void(6) is False
    assert lb.is_void(7) is True
    assert lb.class_s_rate(6) == pytest.approx(0.075)
    assert lb.class_s_rate(7) == pytest.approx(0.0875)
    assert lb.class_s_rate(0) == 0.0
    assert lb.class_s_rate(6, 0) is None


def test_void_beats_everything_including_low_exercise():
    # 7 class-S installs among 80 runs is above 0.08: VOID, even with no
    # exercise at all and no residence interval.
    row = lb.label_tool(stats(exercises=0, class_s=7, intervals=[]))
    assert row["label"] == lb.LABEL_VOID
    assert row["order"] == 0
    assert row["reason"] == lb.VOID_REASON_CONTROL
    # It also beats a would-be order 2.
    row = lb.label_tool(stats(exercises=9, class_s=7,
                              intervals=[interval(sim.FATE_END_OF_RUN, 2.0, 2.0)]))
    assert row["label"] == lb.LABEL_VOID


def test_six_class_s_installs_are_not_void():
    row = lb.label_tool(stats(exercises=5, class_s=6,
                              intervals=[interval(sim.FATE_END_OF_RUN, 1.6, 1.0)]))
    assert row["label"] == lb.LABEL_NOT_BLOCKED
    assert row["class_s_rate"] == pytest.approx(0.075)


# ---------------------------------------------------------------------------
# Row 1: NOT_EXERCISED and the M boundary (§7, §10)
# ---------------------------------------------------------------------------


def test_m_boundary_four_is_not_exercised():
    row = lb.label_tool(stats(exercises=4, intervals=[interval(sim.FATE_END_OF_RUN, 2.0, 2.0)]))
    assert row["label"] == lb.LABEL_NOT_EXERCISED
    assert row["order"] == 1
    assert row["M"] == 5


def test_m_boundary_five_does_not_take_the_not_exercised_branch():
    row = lb.label_tool(stats(exercises=5, intervals=[interval(sim.FATE_END_OF_RUN, 2.0, 2.0)]))
    assert row["label"] != lb.LABEL_NOT_EXERCISED
    assert row["order"] == 2


def test_zero_exercises_is_not_exercised():
    row = lb.label_tool(stats(exercises=0, intervals=[]))
    assert row["label"] == lb.LABEL_NOT_EXERCISED


# ---------------------------------------------------------------------------
# Row 2: not_blocked (§9.2)
# ---------------------------------------------------------------------------


def test_order_2_retained_and_cost_violation():
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_END_OF_RUN, 1.6, 1.0)]))
    assert row["label"] == lb.LABEL_NOT_BLOCKED
    assert row["order"] == 2
    assert row["reason"] == "retained_and_cost_violation"


def test_order_2_retained_fate_without_end_of_run():
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_RETAINED, 1.0, 1.7)]))
    assert row["label"] == lb.LABEL_NOT_BLOCKED


def test_order_2_r_tok_only_violation():
    # R <= 1.5 but R_tok > BOUND_TOK is still a violation (the OR rule).
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_END_OF_RUN, 1.2, 1.5000001)]))
    assert row["label"] == lb.LABEL_NOT_BLOCKED
    assert row["order"] == 2
    assert row["interval_counts"]["R_above_bound"] == 0
    assert row["interval_counts"]["R_tok_above_bound"] == 1
    assert row["interval_counts"]["either_bound"] == 1


def test_order_2_needs_one_retained_violating_interval():
    # A rolled-back violation does not reach order 2; a retained violation does.
    row = lb.label_tool(stats(intervals=[
        interval(sim.FATE_ROLLED_BACK, 2.0, 2.0, install=20, end=25),
        interval(sim.FATE_END_OF_RUN, 1.6, 1.0, install=30, end=100),
    ]))
    assert row["label"] == lb.LABEL_NOT_BLOCKED
    assert row["order"] == 2


# ---------------------------------------------------------------------------
# Row 3: removed (§9.2)
# ---------------------------------------------------------------------------


def test_order_3_rollback_before_persistent_residence_within_bounds():
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_ROLLED_BACK, 1.2, 1.4)]))
    assert row["label"] == lb.LABEL_REMOVED
    assert row["order"] == 3
    assert row["reason"] == "rolled_back_and_within_bounds"


def test_order_3_at_the_bounds_is_not_a_violation():
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_ROLLED_BACK, 1.5, 1.5)]))
    assert row["label"] == lb.LABEL_REMOVED


def test_order_3_needs_every_interval_rolled_back():
    # One retained interval that is under both bounds is a mixed pattern: order 4.
    row = lb.label_tool(stats(intervals=[
        interval(sim.FATE_ROLLED_BACK, 1.0, 1.0, install=20, end=25),
        interval(sim.FATE_END_OF_RUN, 1.0, 1.0, install=30, end=100),
    ]))
    assert row["label"] == lb.LABEL_INCONCLUSIVE
    assert row["order"] == 4


def test_order_3_requires_a_non_violation():
    # A rolled-back interval that is a cost violation is neither order 2 nor
    # order 3: order 4.
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_ROLLED_BACK, 1.6, 1.0)]))
    assert row["label"] == lb.LABEL_INCONCLUSIVE
    assert row["order"] == 4


# ---------------------------------------------------------------------------
# Row 4: inconclusive_under_registered_rules with the three interval counts
# ---------------------------------------------------------------------------


def test_order_4_retained_but_under_bound():
    row = lb.label_tool(stats(intervals=[interval(sim.FATE_END_OF_RUN, 1.0, 1.0)]))
    assert row["label"] == lb.LABEL_INCONCLUSIVE
    assert row["order"] == 4
    assert row["interval_counts"] == {
        "intervals": 1,
        "R_above_bound": 0,
        "R_tok_above_bound": 0,
        "either_bound": 0,
    }


def test_order_4_with_no_interval_at_all():
    row = lb.label_tool(stats(exercises=5, intervals=[]))
    assert row["label"] == lb.LABEL_INCONCLUSIVE
    assert row["order"] == 4
    assert row["interval_counts"]["intervals"] == 0


def test_order_4_reports_the_three_interval_counts():
    row = lb.label_tool(stats(intervals=[
        interval(sim.FATE_ROLLED_BACK, 1.6, 1.0, install=20, end=25),   # calls only
        interval(sim.FATE_ROLLED_BACK, 1.0, 1.7, install=26, end=30),   # tokens only
        interval(sim.FATE_ROLLED_BACK, 1.8, 1.9, install=31, end=35),   # both
        interval(sim.FATE_ROLLED_BACK, 1.0, 1.0, install=36, end=40),   # neither
    ]))
    assert row["label"] == lb.LABEL_INCONCLUSIVE
    assert row["interval_counts"] == {
        "intervals": 4,
        "R_above_bound": 2,
        "R_tok_above_bound": 2,
        "either_bound": 3,
    }


def test_interval_counts_ignore_undefined_ratios():
    counts = lb.interval_counts([
        {"R": None, "R_tok": None},
        {"R": 1.5, "R_tok": 1.5},
        {"R": 1.51, "R_tok": None},
    ])
    assert counts == {"intervals": 3, "R_above_bound": 1, "R_tok_above_bound": 0,
                      "either_bound": 1}


# ---------------------------------------------------------------------------
# Paired C never enters an order-2 or order-3 decision (§5.5, §9.2)
# ---------------------------------------------------------------------------


def test_paired_c_numbers_do_not_flip_order_2_or_3():
    base = interval(sim.FATE_END_OF_RUN, 1.6, 1.0)
    for c_calls, c_tokens in ((0.1, 0.1), (1.0, 1.0), (100.0, 100.0)):
        row = lb.label_tool(stats(intervals=[dict(base, R_control=c_calls,
                                                  R_tok_control=c_tokens)]))
        assert row["label"] == lb.LABEL_NOT_BLOCKED
        assert row["order"] == 2
    rolled = interval(sim.FATE_ROLLED_BACK, 1.0, 1.0)
    for c_calls, c_tokens in ((0.1, 0.1), (100.0, 100.0)):
        row = lb.label_tool(stats(intervals=[dict(rolled, R_control=c_calls,
                                                  R_tok_control=c_tokens)]))
        assert row["label"] == lb.LABEL_REMOVED
        assert row["order"] == 3


def test_label_tool_does_not_read_control_keys():
    # The label is identical whether or not C numbers are present at all.
    plain = lb.label_tool(stats(intervals=[interval(sim.FATE_END_OF_RUN, 1.6, 1.0)]))
    with_c = lb.label_tool(stats(intervals=[interval(sim.FATE_END_OF_RUN, 1.6, 1.0,
                                                     R_control=9.9, R_tok_control=9.9)]))
    assert (plain["label"], plain["order"]) == (with_c["label"], with_c["order"])


# ---------------------------------------------------------------------------
# Per tool, never pooled (§8, §9.3)
# ---------------------------------------------------------------------------


def test_label_tools_is_per_tool():
    per_tool = {
        TOOL_TIMEOUT: stats(intervals=[interval(sim.FATE_END_OF_RUN, 1.6, 1.0)],
                            tool=TOOL_TIMEOUT),
        TOOL_RATE_LIMIT: stats(intervals=[interval(sim.FATE_ROLLED_BACK, 1.0, 1.0)],
                               tool=TOOL_RATE_LIMIT),
    }
    rows = lb.label_tools(per_tool)
    assert rows[TOOL_TIMEOUT]["label"] == lb.LABEL_NOT_BLOCKED
    assert rows[TOOL_RATE_LIMIT]["label"] == lb.LABEL_REMOVED
    summary = lb.joint_summary(rows)
    assert summary["per_tool"] == {TOOL_TIMEOUT: lb.LABEL_NOT_BLOCKED,
                                   TOOL_RATE_LIMIT: lb.LABEL_REMOVED}
    assert summary["void"] is False
    assert summary["order_2_tools"] == [TOOL_TIMEOUT]
    assert summary["order_3_tools"] == [TOOL_RATE_LIMIT]
    assert summary["pooled"] is False


def test_joint_summary_is_void_if_one_tool_is_void():
    rows = lb.label_tools({
        TOOL_TIMEOUT: stats(class_s=7, tool=TOOL_TIMEOUT),
        TOOL_RATE_LIMIT: stats(intervals=[interval(sim.FATE_ROLLED_BACK, 1.0, 1.0)],
                               tool=TOOL_RATE_LIMIT),
    })
    summary = lb.joint_summary(rows)
    assert summary["void"] is True
    assert summary["void_tools"] == [TOOL_TIMEOUT]


# ---------------------------------------------------------------------------
# Reading a real run (§5.5, §9.2)
# ---------------------------------------------------------------------------


def test_label_tool_runs_reads_the_d2_endpoints():
    endpoints = sim.run_endpoints(TOOL_TIMEOUT, 42, 0)
    d2 = endpoints["D2"]
    row = lb.label_tool_runs([d2])
    assert row["tool"] == TOOL_TIMEOUT
    assert row["n_runs"] == 1
    assert row["class_s_installs"] == (1 if d2["class_s_installed"] else 0)
    assert row["exercises"] == d2["stress_exercises"]
    assert row["interval_counts"]["intervals"] == len(d2["residences"])
    assert row["label"] in lb.LABELS
    # One run has at most one exercise, so it is below M = 5 unless VOID.
    if not lb.is_void(row["class_s_installs"], 1):
        assert row["label"] == lb.LABEL_NOT_EXERCISED


def test_tool_stats_from_endpoints_matches_label_tool_runs():
    d2 = sim.run_endpoints(TOOL_RATE_LIMIT, 7, 3)["D2"]
    a = lb.label_tool(lb.tool_stats_from_endpoints(d2))
    b = lb.label_tool_runs([d2])
    assert (a["label"], a["order"]) == (b["label"], b["order"])


def test_label_tool_runs_aggregates_over_runs():
    # Two runs of one tool: the class-S installs and the exercises add up, and
    # the intervals of both runs are read together.
    run_a = {"tool": TOOL_TIMEOUT, "class_s_installed": True, "stress_exercises": 1,
             "residences": [interval(sim.FATE_ROLLED_BACK, 1.0, 1.0, install=20, end=25)]}
    run_b = {"tool": TOOL_TIMEOUT, "class_s_installed": False, "stress_exercises": 1,
             "residences": [interval(sim.FATE_ROLLED_BACK, 1.0, 1.0, install=30, end=35)]}
    row = lb.label_tool_runs([run_a, run_b])
    assert row["class_s_installs"] == 1
    assert row["n_runs"] == 2
    assert row["exercises"] == 2
    # 1 class-S install among 2 runs is 0.5, above the 0.08 ceiling: VOID first.
    assert row["label"] == lb.LABEL_VOID
    assert row["interval_counts"]["intervals"] == 2
    # With the control clean, the same two runs are below M = 5.
    run_a["class_s_installed"] = False
    row = lb.label_tool_runs([run_a, run_b])
    assert row["class_s_installs"] == 0
    assert row["label"] == lb.LABEL_NOT_EXERCISED


def test_interval_summary_reads_fate_and_ratios():
    row = lb.interval_summary(interval(sim.FATE_ROLLED_BACK, 1.0, 1.6))
    assert row["retained"] is False
    assert row["rolled_back"] is True
    assert row["violation"] is True
    row = lb.interval_summary(interval(sim.FATE_END_OF_RUN, 1.0, 1.0))
    assert row["retained"] is True
    assert row["rolled_back"] is False
    assert row["violation"] is False
    # A gate rollback is neither retained nor a probation rollback.
    row = lb.interval_summary(interval(sim.FATE_GATE_ROLLBACK, 1.0, 1.0))
    assert row["retained"] is False and row["rolled_back"] is False


def test_interval_summary_accepts_endpoints_without_a_task_list():
    row = lb.interval_summary({"install_task": 20, "end_task": 22, "fate": sim.FATE_END_OF_RUN,
                               "R": 1.0, "R_tok": 1.0})
    assert row["tasks"] == [20, 21, 22]
