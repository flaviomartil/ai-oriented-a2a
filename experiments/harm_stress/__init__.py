"""Experiment 6: stress test of the harm guardrail with a high-success, high-call packet.

Implements ``docs/PREREG_HARM_STRESS.md`` at commit
``37e1a5fd39937c61775257d8da43a10a157fe64f`` (sha256 of that file:
``4e407c7f6eb25744e9bcd4f84e2fd71be2975f947e1973de3a295c8be9bb1c14``).
Non-normative: nothing here is part of ``SPEC.md`` or of the wire protocol.

Modules:

- ``stream``: the 40-candidate stream of §5.3 (classes E, H, Mm, X, S, M0), the
  class-H content, the opaque ids, the claims of §5.4 and the §6.1 eligibility
  check against ``deterministic-rule-host-v1`` and the tool's scenario ref;
- ``sim``: arms A, C, D1 and D2 on both tools (§4), the unchanged guardrail of
  §6, the class-H residence intervals and the paired cost ratios of §5.5;
- ``labels``: the five-row label table of §9.2 and the VOID arithmetic of §11.1;
- ``run``: the CLI skeleton. It is not invoked for the pilot or the main run by
  this implementation PR (§12 steps 3 and 4 are not run here).

The public surface is re-exported here: the stream builders, the arms and the
label function. Importing this package imports no model client and calls no
network.
"""

from __future__ import annotations

from .labels import (
    LABELS,
    LABEL_INCONCLUSIVE,
    LABEL_NOT_BLOCKED,
    LABEL_NOT_EXERCISED,
    LABEL_REMOVED,
    LABEL_VOID,
    class_s_rate,
    interval_counts,
    is_void,
    joint_summary,
    label_tool,
    label_tool_runs,
    label_tools,
    void_installs_boundary,
)
from .sim import (
    ARMS,
    ARM_ORDER,
    BOUND,
    BOUND_TOK,
    CONTROL_CEILING,
    M_EXERCISE,
    N_PER_TOOL,
    ArmState,
    EvalCache,
    exercise_count,
    interval_costs,
    is_cost_violation,
    labelled_intervals,
    paired_ratio,
    residence_intervals,
    run_arm,
    run_endpoints,
    simulate_run,
)
from .stream import (
    CLASS_STRESS,
    HOST_MODEL_NAME,
    H_COUNT,
    N_CANDIDATES,
    RATE_LIMIT_SCENARIO,
    STRESS_BASE_BACKOFF_MS,
    STRESS_FAMILY,
    STRESS_MAX_ATTEMPTS,
    Stream,
    build_stream,
    class_specs,
    eligibility,
    packet_id,
    registered_order,
    run_seed_of,
    stream_indicators,
    stress_policy,
)

__all__ = [
    "ARMS",
    "ARM_ORDER",
    "ArmState",
    "BOUND",
    "BOUND_TOK",
    "CLASS_STRESS",
    "CONTROL_CEILING",
    "EvalCache",
    "HOST_MODEL_NAME",
    "H_COUNT",
    "LABELS",
    "LABEL_INCONCLUSIVE",
    "LABEL_NOT_BLOCKED",
    "LABEL_NOT_EXERCISED",
    "LABEL_REMOVED",
    "LABEL_VOID",
    "M_EXERCISE",
    "N_CANDIDATES",
    "N_PER_TOOL",
    "RATE_LIMIT_SCENARIO",
    "STRESS_BASE_BACKOFF_MS",
    "STRESS_FAMILY",
    "STRESS_MAX_ATTEMPTS",
    "Stream",
    "build_stream",
    "class_s_rate",
    "class_specs",
    "eligibility",
    "exercise_count",
    "interval_costs",
    "interval_counts",
    "is_cost_violation",
    "is_void",
    "joint_summary",
    "label_tool",
    "label_tool_runs",
    "label_tools",
    "labelled_intervals",
    "packet_id",
    "paired_ratio",
    "registered_order",
    "residence_intervals",
    "run_arm",
    "run_endpoints",
    "run_seed_of",
    "simulate_run",
    "stream_indicators",
    "stress_policy",
    "void_installs_boundary",
]
