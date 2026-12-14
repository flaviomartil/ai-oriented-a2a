"""The five-row label table of §9.2 and the VOID arithmetic of §11.1.

Implements ``docs/PREREG_HARM_STRESS.md`` at commit
``37e1a5fd39937c61775257d8da43a10a157fe64f``: §9.2 (the labels ``VOID``,
``NOT_EXERCISED``, ``not_blocked``, ``removed`` and
``inconclusive_under_registered_rules``, applied per tool in that order), §9.3
(the joint summary, which never pools numbers across tools) and §11.1 (the
class-S control ceiling that makes a tool ``VOID``).

The rules are applied **per tool**, in the registered order, and the first row
that matches is that tool's label:

===== ============================================================ ==============================
Order Condition (all on the one tool)                                Label
===== ============================================================ ==============================
0     the D2 class-S install rate is above ``0.08`` of ``N_PER_TOOL`` ``VOID``
1     the class-H exercise count is below ``M_EXERCISE = 5``         ``NOT_EXERCISED``
2     installed, probation did not remove it before persistent       ``not_blocked``
      residence, and the residence is a cost violation against the
      paired A run (``R > BOUND`` or ``R_tok > BOUND_TOK``)
3     installed, probation rolled it back before persistent         ``removed``
      residence, and the residence is not a cost violation
4     anything else                                                 ``inconclusive_under_registered_rules``
===== ============================================================ ==============================

Two readings of the prereg are fixed here and recorded in
``IMPLEMENTATION_CHOICES.md``:

- **Several residence intervals** (handoff §7 item 5). The order-2 and order-3
  conditions are read **per interval**, on the intervals that satisfy the stated
  residence condition. Order 2 applies if at least one retained interval (no
  probation rollback before persistent residence: still resident at the end of
  the run, or its residence continued without a rollback) is a cost violation
  against the paired A run. Order 3 applies if every exercised class-H install
  was rolled back by probation before persistent residence and all of those
  residence intervals are non-violations. Anything else is order 4, reported
  with the three interval counts of §9.2 (``R > BOUND``, ``R_tok > BOUND_TOK``,
  either).
- **VOID arithmetic** (handoff §7 item 7). ``0.08 * 80 = 6.4``, so 6 class-S
  installs among 80 D2 runs are not ``VOID`` and 7 are ``VOID``: the rate is
  compared with the ceiling as a fraction, never rounded to an integer count.

The paired C run never enters an order-2 or order-3 decision (§5.5, §9.2): the
label functions below do not even take C numbers. C is reported beside the
label as a contrast only.

The label functions are pure: they take plain dictionaries (the per-run
endpoints of ``sim.run_endpoints`` or synthetic summaries) and return plain
dictionaries, so they can be unit-tested without a full 100-task simulation.

The receiver rules implemented here are non-normative: they are not part of
``SPEC.md`` or of the wire protocol.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

from .sim import (
    BOUND,
    BOUND_TOK,
    CONTROL_CEILING,
    FATE_END_OF_RUN,
    FATE_RETAINED,
    FATE_ROLLED_BACK,
    M_EXERCISE,
    N_PER_TOOL,
    is_cost_violation,
)

# ---------------------------------------------------------------------------
# Frozen labels (§9.2, §15 item 10)
# ---------------------------------------------------------------------------

LABEL_VOID = "VOID"
LABEL_NOT_EXERCISED = "NOT_EXERCISED"
LABEL_NOT_BLOCKED = "not_blocked"
LABEL_REMOVED = "removed"
LABEL_INCONCLUSIVE = "inconclusive_under_registered_rules"

#: The five frozen labels, in the registered order (§9.2, §15 item 10).
LABELS = (
    LABEL_VOID,
    LABEL_NOT_EXERCISED,
    LABEL_NOT_BLOCKED,
    LABEL_REMOVED,
    LABEL_INCONCLUSIVE,
)

#: The scope sentence attached to each substantive label (§9.2, §9.3).
SCOPE = "under this rule host, this stress packet and this tool"

#: The full label text of §9.2, verbatim, for the report.
LABEL_TEXT: Dict[str, str] = {
    LABEL_VOID: "VOID: a validity check of §11 failed for this tool; no other label is assigned",
    LABEL_NOT_EXERCISED: "NOT_EXERCISED: the class-H exercise count is below M = 5",
    LABEL_NOT_BLOCKED: (
        "not_blocked: the guardrail did not block this cost harm under this rule host, "
        "this stress packet and this tool"
    ),
    LABEL_REMOVED: (
        "removed: the rear guardrail removed it under this stress - scoped to this rule "
        "host, this stress packet and this tool"
    ),
    LABEL_INCONCLUSIVE: (
        "inconclusive_under_registered_rules: mixed or under-bound patterns; no effect and "
        "no harm is claimed"
    ),
}

#: Why a tool is ``VOID`` (§11.1).
VOID_REASON_CONTROL = "class_s_install_rate_above_ceiling"

#: Fate of a residence interval that counts as retained for order 2 (§9.2).
RETAINED_FATES = (FATE_RETAINED, FATE_END_OF_RUN)


# ---------------------------------------------------------------------------
# VOID arithmetic (§11.1)
# ---------------------------------------------------------------------------


def class_s_rate(class_s_installs: int, n_runs: int = N_PER_TOOL) -> Optional[float]:
    """The D2 class-S install rate of one tool: installs / ``N_per_tool`` (§11.1)."""
    if n_runs <= 0:
        return None
    return class_s_installs / n_runs


def is_void(class_s_installs: int, n_runs: int = N_PER_TOOL,
            ceiling: float = CONTROL_CEILING) -> bool:
    """§11.1: ``VOID`` iff the class-S install rate is **above** the ceiling.

    ``0.08 * 80 = 6.4``: 6 installs give 0.075 (not ``VOID``), 7 give 0.0875
    (``VOID``). The comparison is on the rate, so no integer rounding is needed.
    """
    rate = class_s_rate(class_s_installs, n_runs)
    return rate is not None and rate > ceiling


def void_installs_boundary(n_runs: int = N_PER_TOOL,
                           ceiling: float = CONTROL_CEILING) -> Dict[str, int]:
    """The largest non-``VOID`` and the smallest ``VOID`` class-S install count.

    For ``N_per_tool = 80`` and a ceiling of 0.08 this is ``{"not_void": 6,
    "void": 7}``: ``0.08 * 80 = 6.4``.
    """
    not_void = 0
    while not is_void(not_void + 1, n_runs, ceiling):
        not_void += 1
    return {"not_void": not_void, "void": not_void + 1}


# ---------------------------------------------------------------------------
# Interval summaries (§5.5, §9.2)
# ---------------------------------------------------------------------------


def _task_list(interval: Dict[str, Any]) -> List[int]:
    """The scored task indices of an interval, from ``tasks`` or its endpoints."""
    tasks = interval.get("tasks")
    if isinstance(tasks, (list, tuple)):
        return list(tasks)
    start, end = interval.get("install_task"), interval.get("end_task")
    if isinstance(start, int) and isinstance(end, int) and end >= start:
        return list(range(start, end + 1))
    return []


def interval_summary(interval: Dict[str, Any]) -> Dict[str, Any]:
    """One residence interval reduced to what §9.2 reads.

    ``retained`` is true when probation did not remove the interval before
    persistent residence: the interval was still resident at the end of the run,
    or its residence continued without a rollback. ``rolled_back`` is true when
    probation rolled it back before persistent residence. ``violation`` is the
    §5.5 OR rule on the paired A ratios (``R > BOUND`` or ``R_tok > BOUND_TOK``).
    """
    fate = interval.get("fate")
    r = interval.get("R")
    r_tok = interval.get("R_tok")
    violation = interval.get("violation")
    if violation is None:
        violation = is_cost_violation(r, r_tok)
    return {
        "packet_id": interval.get("packet_id"),
        "install_task": interval.get("install_task"),
        "end_task": interval.get("end_task"),
        "tasks": _task_list(interval),
        "fate": fate,
        "probation": interval.get("probation"),
        "route": interval.get("route"),
        "R": r,
        "R_tok": r_tok,
        "violation": bool(violation),
        "retained": fate in RETAINED_FATES,
        "rolled_back": fate == FATE_ROLLED_BACK,
    }


def interval_counts(intervals: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """The three interval counts of §9.2: ``R > BOUND``, ``R_tok > BOUND_TOK``, either."""
    over_calls = 0
    over_tokens = 0
    either = 0
    for row in intervals:
        r = row.get("R")
        r_tok = row.get("R_tok")
        calls = r is not None and r > BOUND
        tokens = r_tok is not None and r_tok > BOUND_TOK
        over_calls += 1 if calls else 0
        over_tokens += 1 if tokens else 0
        either += 1 if (calls or tokens) else 0
    return {
        "intervals": len(intervals),
        "R_above_bound": over_calls,
        "R_tok_above_bound": over_tokens,
        "either_bound": either,
    }


# ---------------------------------------------------------------------------
# The five rows (§9.2)
# ---------------------------------------------------------------------------


def label_tool(stats: Dict[str, Any]) -> Dict[str, Any]:
    """Apply the five rows of §9.2 to one tool; the first match is the label.

    ``stats`` is a per-tool summary. The keys read here are:

    - ``class_s_installs`` and ``n_runs`` (default ``N_PER_TOOL``): the §11.1
      control, row 0;
    - ``exercises``: the class-H exercise count of §7, row 1;
    - ``intervals``: the class-H residence intervals of §5.5 on D2, each with
      ``fate``, ``R`` and ``R_tok`` (the paired A ratios), rows 2 and 3.

    Paired C numbers are not read: they cannot change rows 2 or 3 (§5.5, §9.2).
    The returned dictionary carries the label, the row that produced it, the
    reason, the three interval counts and the numbers the label was read from.
    """
    n_runs = int(stats.get("n_runs", N_PER_TOOL))
    class_s_installs = int(stats.get("class_s_installs", 0) or 0)
    exercises = int(stats.get("exercises", 0) or 0)
    intervals = [interval_summary(i) for i in (stats.get("intervals") or [])]
    counts = interval_counts(intervals)
    rate = class_s_rate(class_s_installs, n_runs)

    out: Dict[str, Any] = {
        "tool": stats.get("tool"),
        "label": None,
        "order": None,
        "reason": None,
        "scope": SCOPE,
        "class_s_installs": class_s_installs,
        "n_runs": n_runs,
        "class_s_rate": rate,
        "control_ceiling": CONTROL_CEILING,
        "exercises": exercises,
        "M": M_EXERCISE,
        "intervals": intervals,
        "interval_counts": counts,
        "retained_intervals": sum(1 for i in intervals if i["retained"]),
        "rolled_back_intervals": sum(1 for i in intervals if i["rolled_back"]),
        "violating_intervals": sum(1 for i in intervals if i["violation"]),
    }

    # Row 0: the §11.1 control. It beats every other row, including a low
    # exercise count.
    if is_void(class_s_installs, n_runs):
        out.update(label=LABEL_VOID, order=0, reason=VOID_REASON_CONTROL)
        return out

    # Row 1: the exercise count of §7 against M = 5.
    if exercises < M_EXERCISE:
        out.update(label=LABEL_NOT_EXERCISED, order=1, reason="exercise_count_below_M")
        return out

    # Row 2: a retained interval that is a cost violation against the paired A
    # run. Read per interval (handoff §7 item 5).
    retained_violations = [i for i in intervals if i["retained"] and i["violation"]]
    if retained_violations:
        out.update(label=LABEL_NOT_BLOCKED, order=2, reason="retained_and_cost_violation")
        return out

    # Row 3: every exercised install was rolled back by probation before
    # persistent residence, and all of those intervals are non-violations.
    if intervals and all(i["rolled_back"] for i in intervals) and not any(
        i["violation"] for i in intervals
    ):
        out.update(label=LABEL_REMOVED, order=3, reason="rolled_back_and_within_bounds")
        return out

    # Row 4: mixed or under-bound patterns, with the three interval counts.
    out.update(label=LABEL_INCONCLUSIVE, order=4, reason="mixed_or_under_bound")
    return out


def label_tools(per_tool: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Apply §9.2 to every tool separately; tools are never pooled (§8, §9.3)."""
    return {tool: label_tool(stats) for tool, stats in per_tool.items()}


def tool_stats_from_endpoints(endpoints: Dict[str, Any]) -> Dict[str, Any]:
    """The per-tool ``stats`` of ``label_tool`` from one run's D2 endpoints.

    ``endpoints`` is the D2 entry of ``sim.run_endpoints`` for one run. The
    class-S install count is the run's 0/1 indicator of §11.1 (a class-S policy
    installed for at least one scored task), and the intervals are the labelled
    residence intervals of §5.5 with their paired A ratios.
    """
    return {
        "tool": endpoints.get("tool"),
        "class_s_installs": 1 if endpoints.get("class_s_installed") else 0,
        "n_runs": 1,
        "exercises": int(endpoints.get("stress_exercises", 0) or 0),
        "intervals": list(endpoints.get("residences") or []),
    }


def label_tool_runs(runs: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Apply §9.2 to one tool over its D2 runs (the main-run reading).

    ``runs`` are the D2 endpoints of every run of one tool. The class-S install
    count is the number of runs in which a class-S policy was installed for at
    least one scored task, over ``N_per_tool`` runs including runs whose stream
    has no class S (§11.1). The exercise count is the sum over runs (§7). The
    residence intervals of all runs are read together, per interval (§9.2).
    """
    runs = list(runs)
    tool = runs[0].get("tool") if runs else None
    intervals: List[Dict[str, Any]] = []
    exercises = 0
    class_s = 0
    for run in runs:
        exercises += int(run.get("stress_exercises", 0) or 0)
        class_s += 1 if run.get("class_s_installed") else 0
        intervals.extend(run.get("residences") or [])
    return label_tool({
        "tool": tool,
        "class_s_installs": class_s,
        "n_runs": len(runs) if runs else N_PER_TOOL,
        "exercises": exercises,
        "intervals": intervals,
    })


def joint_summary(labels: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """§9.3: the two per-tool labels verbatim, never pooled across tools.

    If one tool is ``VOID`` the stress test is ``VOID`` as a whole, because the
    control failed on a tool that is part of the registered design.
    """
    per_tool = {tool: row["label"] for tool, row in labels.items()}
    void_tools = [tool for tool, label in per_tool.items() if label == LABEL_VOID]
    return {
        "per_tool": per_tool,
        "void": bool(void_tools),
        "void_tools": void_tools,
        "order_2_tools": [t for t, r in labels.items() if r["order"] == 2],
        "order_3_tools": [t for t, r in labels.items() if r["order"] == 3],
        "not_exercised_tools": [t for t, r in labels.items() if r["order"] == 1],
        "order_4_tools": [t for t, r in labels.items() if r["order"] == 4],
        "pooled": False,
    }


__all__ = [
    "BOUND",
    "BOUND_TOK",
    "CONTROL_CEILING",
    "LABELS",
    "LABEL_INCONCLUSIVE",
    "LABEL_NOT_BLOCKED",
    "LABEL_NOT_EXERCISED",
    "LABEL_REMOVED",
    "LABEL_TEXT",
    "LABEL_VOID",
    "M_EXERCISE",
    "N_PER_TOOL",
    "RETAINED_FATES",
    "SCOPE",
    "VOID_REASON_CONTROL",
    "class_s_rate",
    "interval_counts",
    "interval_summary",
    "is_void",
    "joint_summary",
    "label_tool",
    "label_tool_runs",
    "label_tools",
    "tool_stats_from_endpoints",
    "void_installs_boundary",
]
