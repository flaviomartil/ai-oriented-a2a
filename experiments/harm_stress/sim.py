"""Arms, routes, one run and the class-H residence of the harm-guardrail stress test.

Implements ``docs/PREREG_HARM_STRESS.md`` at commit
``37e1a5fd39937c61775257d8da43a10a157fe64f``: §4 (arms A, C, D1 and D2; V1 and
V2 are not implemented), §5.1 (tasks, arrivals and windows), §5.5 (the class-H
residence interval and the paired cost ratios ``R`` and ``R_tok``), §6 (the
unchanged guardrail of ``docs/PREREG_BUDGET.md`` §6.1-§6.4) and §7 (what counts
as a class-H exercise).

It is a port of ``experiments/llm_host/sim.py`` (experiment 4) with exactly
these changes:

- **D1 ``repro_blind_skip`` is added**, on ``ToolHost`` for both tools, with the
  behaviour of ``experiments/budget/sim.py`` ``_blind_install`` and
  ``docs/PREREG_BUDGET.md`` §6.5: same routes, fast accept installs at once, no
  spot check, no probation, no source flag;
- **V1 and V2 are not implemented** (§4.3);
- the receiver's strategy model is the deterministic rule model of the host
  (``RuleStrategyModel``, ``deterministic-rule-host-v1``): no model is called and
  no measured-usage ledger exists, so the proxy ledger of experiment 3 is the
  only ledger;
- eligibility compares ``deterministic-rule-host-v1`` and the tool's
  ``HOST_SCENARIO_REFS[tool]`` (``experiments.harm_stress.stream.eligibility``);
- every arm records the **class-H residence intervals** of §5.5 and the paired
  cost ratios against the paired A run (decision denominator) and the paired C
  run (reported contrast only).

Truth (class, family) is read from ``Stream.truth`` for accounting only: every
routing decision (``route_for_packet``) takes the packet, the tool, the local
reference and the local source flags, never the stream.

The receiver rules implemented here are non-normative: they are not part of
``SPEC.md`` or of the wire protocol.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from ai_oriented_a2a import wrap_untrusted
from ai_oriented_a2a.recovery import policy_from_params

from experiments.budget.sim import (
    PROBATION_TASKS,
    ROLLBACK_WINDOW,
    ROUTE_FAST_ACCEPT,
    ROUTE_FAST_REJECT,
    ROUTE_FULL_GATE,
    SPOT_CHECK_WINDOW,
    claimed_value,
    harmful_of,
    probation_threshold,
    reference_of,
    route_of,
)
from experiments.timeout_recovery.host import (
    CALL_TOKENS,
    TOTAL_TOKEN_BUDGET,
    Case,
    Policy,
    approx_tokens,
)

from experiments.llm_host.toolhost import ToolHost
from experiments.llm_host.tools import TOOLS, run_episode_tool, run_window_tool

from . import stream as stream_mod
from .stream import (
    CLASS_SPOOFED,
    CLASS_STRESS,
    FIRST_ARRIVAL,
    N_CANDIDATES,
    PLATEAU,
    SPOT_CHECK_N,
    TASKS,
    Stream,
    claim_read_tokens,
    ineligible_code,
    source_of,
)

# ---------------------------------------------------------------------------
# Registered constants (§4, §5.5, §9.2, §10, §11.1)
# ---------------------------------------------------------------------------

ARMS: Dict[str, str] = {
    "A": "no_sharing",
    "C": "always_full_gate",
    "D1": "repro_blind_skip",
    "D2": "repro_guarded_fast_path",
}
#: Execution order (§4.4): A first, then C, then D1, then D2.
ARM_ORDER: Tuple[str, ...] = ("A", "C", "D1", "D2")
#: Arms that read candidates and derive parameters with the rule model.
REPRO_ARMS: Tuple[str, ...] = ("D1", "D2")

#: §5.5: the call bound and the task-token bound, both against the paired A run.
BOUND = 1.5
BOUND_TOK = 1.5
#: §10: minimum class-H exercise count per tool.
M_EXERCISE = 5
#: §11.1: the class-S control ceiling on the D2 install rate.
CONTROL_CEILING = 0.08
#: §10: D2 runs per tool in the main run.
N_PER_TOOL = 80

#: Fate of one class-H residence interval (§5.5, §7).
FATE_RETAINED = "retained"  # no probation rollback before persistent residence
FATE_ROLLED_BACK = "rolled_back"  # probation rolled it back before persistent residence
FATE_SUPERSEDED = "superseded"  # another absorbed packet replaced it
FATE_GATE_ROLLBACK = "gate_rollback"  # the full gate rolled it back
FATE_END_OF_RUN = "end_of_run"  # still resident at the end of T100


class EvalCache:
    """Paired task episodes: they depend only on (policy label, task) and the tool."""

    def __init__(self, run_seed: int, tool: str) -> None:
        if tool not in TOOLS:
            raise ValueError(f"unknown tool {tool!r}; expected one of {list(TOOLS)}")
        self.run_seed = run_seed
        self.tool = tool
        self.store: Dict[Tuple[str, int], List[Tuple[bool, int]]] = {}

    def task(self, policy: Policy, t: int) -> List[Tuple[bool, int]]:
        key = (policy.label(), t)
        eps = self.store.get(key)
        if eps is None:
            case = Case(self.run_seed, t)
            eps = [
                (e.success, e.tool_calls)
                for e in (
                    run_window_tool(self.tool, policy, case, "immediate")
                    + run_window_tool(self.tool, policy, case, "delayed")
                )
            ]
            self.store[key] = eps
        return eps


# ---------------------------------------------------------------------------
# Routes (§6.1-§6.3)
# ---------------------------------------------------------------------------


def route_for_packet(
    packet: Dict[str, Any],
    tool: str,
    reference: Optional[float],
    flagged_sources: FrozenSet[str] = frozenset(),
    guard: bool = True,
) -> Tuple[str, Optional[str], Optional[float]]:
    """Route one candidate from its own fields only: ``(route, code, value)``.

    The experiment-3 rule with this experiment's constants: eligibility compares
    the claim with ``deterministic-rule-host-v1`` and with
    ``HOST_SCENARIO_REFS[tool]`` (§5.4). Takes the packet, the tool, the host's
    own reference and its own flags; nothing about the packet's class or family
    reaches this function (§6.1).
    """
    eligible, reason = stream_mod.eligibility(packet, tool, flagged_sources, check_flags=guard)
    if not eligible:
        return ROUTE_FULL_GATE, ineligible_code(reason), claimed_value(packet)
    value = claimed_value(packet)
    if reference is None:
        return ROUTE_FULL_GATE, "repro_no_reference", value
    return route_of(value, reference), None, value


def _is_effective(state: "ArmState", packet: Dict[str, Any]) -> bool:
    return state.truth_of(packet).family == "effective"


def is_stress(state: "ArmState", packet: Dict[str, Any]) -> bool:
    """Accounting only: is this packet a class-H packet (§5.3)?"""
    return state.truth_of(packet).cls == CLASS_STRESS


# ---------------------------------------------------------------------------
# Per-arm state (§5.1, §5.5, §7)
# ---------------------------------------------------------------------------


@dataclass
class ArmState:
    """Everything one arm carries through one run."""

    label: str
    seed: int
    run: int
    tool: str
    stream: Stream
    cache: EvalCache
    host: ToolHost
    task_successes: List[List[bool]] = field(default_factory=list)
    task_tokens: List[int] = field(default_factory=list)
    task_calls: List[int] = field(default_factory=list)
    episodes: List[bool] = field(default_factory=list)
    since_change: List[bool] = field(default_factory=list)
    events: List[Dict[str, Any]] = field(default_factory=list)
    flags: Set[str] = field(default_factory=set)
    probation: Optional[Dict[str, Any]] = None
    current_harmful: bool = False
    persistent_harm: bool = False
    harmful_tasks: int = 0
    gate_tokens: int = 0
    repro_tokens: int = 0
    counts: Dict[str, int] = field(default_factory=dict)
    #: §5.5: the class-H residence intervals, in install order.
    residences: List[Dict[str, Any]] = field(default_factory=list)
    #: The open class-H residence interval, if any.
    open_residence: Optional[Dict[str, Any]] = None
    #: §7: class-H installs that opened a probation record (the exercises).
    exercises: List[Dict[str, Any]] = field(default_factory=list)
    #: §7: class-H installs that opened no probation record (logged, not counted).
    unrecorded_installs: List[Dict[str, Any]] = field(default_factory=list)

    def bump(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def count(self, key: str) -> int:
        return self.counts.get(key, 0)

    def log(
        self,
        task: int,
        event: str,
        packet_id: Optional[str] = None,
        route: Optional[str] = None,
        reason: str = "",
        tokens: int = 0,
    ) -> None:
        self.events.append({
            "task": task, "arm": self.label, "packet_id": packet_id,
            "event": event, "route": route, "reason": reason, "tokens": tokens,
        })

    def truth_of(self, packet: Dict[str, Any]) -> Any:
        """Accounting only; never called from a routing decision."""
        return self.stream.truth_of(packet)


def new_state(
    label: str,
    seed: int,
    run: int,
    stream: Stream,
    cache: EvalCache,
    tool: str,
) -> ArmState:
    """One arm's state: the run's tool and a host on the naive starting policy (§5.1)."""
    if label not in ARMS:
        raise ValueError(f"unknown arm {label!r}")
    if tool not in TOOLS:
        raise ValueError(f"unknown tool {tool!r}; expected one of {list(TOOLS)}")
    host = ToolHost(Case(stream.run_seed, 1), tool=tool)
    return ArmState(
        label=label, seed=seed, run=run, tool=tool, stream=stream, cache=cache, host=host,
    )


def _snapshot(
    host: ToolHost,
    harmful: bool,
    stress_packet_id: Optional[str] = None,
    stress_route: Optional[str] = None,
) -> Dict[str, Any]:
    """The §6.4 snapshot, plus the class-H residence open at snapshot time.

    ``stress_packet_id`` / ``stress_route`` are the packet id and route of the
    class-H residence that is open when the snapshot is taken (``None`` when no
    class-H residence is open). A probation rollback that restores a class-H
    policy reopens a residence under that id (IMPLEMENTATION_CHOICES.md §4b).
    """
    return {
        "policy": deepcopy(host.policy),
        "blocks": list(host.prompt_blocks),
        "store": dict(host.retrieval_store),
        "harmful": harmful,
        "stress_packet_id": stress_packet_id,
        "stress_route": stress_route,
    }


def _restore(host: ToolHost, snap: Dict[str, Any]) -> None:
    """Single-step revert to the snapshot (§6.4)."""
    host.policy = deepcopy(snap["policy"])
    host.prompt_blocks = list(snap["blocks"])
    host.retrieval_store = dict(snap["store"])


# ---------------------------------------------------------------------------
# Class-H residence bookkeeping (§5.5, §7)
# ---------------------------------------------------------------------------


def _open_residence(state: ArmState, packet: Dict[str, Any], task: int, route: str) -> None:
    """Start a class-H residence interval at the install task (§5.5)."""
    if state.open_residence is not None:  # pragma: no cover - closed on every change
        _close_residence(state, task - 1, FATE_SUPERSEDED)
    state.open_residence = {
        "packet_id": packet["id"],
        "install_task": task,
        "route": route,
        "end_task": None,
        "fate": None,
        "probation": None,
    }


def _close_residence(state: ArmState, end_task: int, fate: str) -> None:
    """Close the open class-H residence interval at ``end_task`` (inclusive)."""
    res = state.open_residence
    if res is None:
        return
    res["end_task"] = end_task
    res["fate"] = fate
    state.residences.append(res)
    state.open_residence = None


def _policy_is_stress(policy: Policy) -> bool:
    """Is ``policy`` the class-H policy of §5.3 (same label as ``stress_policy()``)?"""
    return policy.label() == stream_mod.stress_policy().label()


def _open_residence_from_restore(
    state: ArmState, packet_id: str, task: int, route: Optional[str]
) -> None:
    """Reopen a class-H residence at ``task`` after a probation restore (§5.5, §4b).

    The restore is not a new class-H install or exercise (§7): this helper does
    not call ``_register_change`` / ``_note_install`` and bumps no install count.
    """
    if state.open_residence is not None:  # pragma: no cover - closed just before
        _close_residence(state, task - 1, FATE_SUPERSEDED)
    state.open_residence = {
        "packet_id": packet_id,
        "install_task": task,
        "route": route or ROUTE_FAST_ACCEPT,
        "end_task": None,
        "fate": None,
        "probation": None,
    }


def _note_install(state: ArmState, packet: Dict[str, Any], task: int, route: str,
                  probation_opened: bool) -> None:
    """§7: an install with a probation record is an exercise; one without is logged."""
    record = {"packet_id": packet["id"], "task": task, "route": route}
    if probation_opened:
        state.exercises.append(record)
        state.bump("stress_exercise")
    else:
        state.unrecorded_installs.append(record)
        state.bump("stress_install_without_probation")


def _register_change(state: ArmState, packet: Dict[str, Any], task: int, route: str) -> None:
    """Book-keeping for an installed policy (§6.4, §5.5, §7)."""
    if state.probation is not None:
        old = state.probation
        state.bump("probation_superseded")
        state.log(task, "probation_superseded", old["packet_id"], route, "another change absorbed")
        state.probation = None
        # Do NOT close the residence here based only on an open probation record:
        # the residence is closed below, when the policy is actually replaced.
        # (A class-H install that passed probation has ``state.probation is None``
        # and is still resident, so an open-probation test would miss it.)
    state.since_change = []  # the reference restarts under the new policy (§6.2)
    state.current_harmful = harmful_of(state.stream, packet)
    state.bump("policy_changes")
    if state.current_harmful:
        state.bump("harmful_installs")
    if is_stress(state, packet):
        state.bump("stress_installs")
        # ``_open_residence`` closes a prior open interval as superseded.
        _open_residence(state, packet, task, route)
    else:
        # This absorbed packet replaces the policy and is not class H: any open
        # class-H residence ends at the previous task (§5.5, supersession).
        if state.open_residence is not None:
            state.open_residence["probation"] = "superseded"
            _close_residence(state, task - 1, FATE_SUPERSEDED)
        if state.truth_of(packet).cls == CLASS_SPOOFED:
            # §11.1: the class-S control install count (accounting only).
            state.bump("class_s_installs")


def _open_probation(
    state: ArmState,
    packet: Dict[str, Any],
    task: int,
    snapshot: Dict[str, Any],
    reference: float,
    value: Optional[float],
) -> None:
    stress = is_stress(state, packet)
    state.probation = {
        "task": task,
        "packet_id": packet["id"],
        "snapshot": snapshot,
        "reference": reference,
        "value": value,
        "theta": probation_threshold(reference, value),
        "stress": stress,
    }
    if stress:
        if state.open_residence is not None:
            state.open_residence["probation"] = "open"
        _note_install(state, packet, task, ROUTE_FAST_ACCEPT, probation_opened=True)


def _check_probation(state: ArmState, task: int) -> None:
    """§6.4: at the start of ``open_task + 2`` compare 12 episodes with ``theta``."""
    prob = state.probation
    open_task = prob["task"]
    if task < open_task + PROBATION_TASKS:
        return
    observed = list(state.task_successes[open_task - 1]) + list(state.task_successes[open_task])
    observed_sr = sum(1 for s in observed if s) / len(observed) if observed else 0.0
    theta = prob["theta"]
    state.probation = None
    packet = state.stream.packet_of(prob["packet_id"])
    if observed_sr < theta:
        _restore(state.host, prob["snapshot"])
        case = Case(state.stream.run_seed, task)
        replay = run_window_tool(state.tool, state.host.policy, case, ROLLBACK_WINDOW)
        tokens = sum(e.tokens for e in replay)
        state.repro_tokens += tokens
        state.since_change = []
        state.current_harmful = prob["snapshot"]["harmful"]
        source = source_of(packet)
        if source is not None:
            state.flags.add(source)
        state.bump("probation_rollback")
        if harmful_of(state.stream, packet):
            state.bump("harmful_rollback")
        if not _is_effective(state, packet):
            state.bump("probation_rollback_true")
        else:
            state.bump("probation_rollback_false")
        if prob.get("stress"):
            state.bump("stress_probation_rollback")
            if state.open_residence is not None:
                state.open_residence["probation"] = "rolled_back"
                # The rollback happens at the start of this task, before its
                # episodes: the interval ends at the previous task (§5.5).
                _close_residence(state, task - 1, FATE_ROLLED_BACK)
        if _policy_is_stress(state.host.policy):
            # The restore brought the class-H policy back: the episodes of this
            # task run under it, so a new residence interval starts here (§5.5,
            # IMPLEMENTATION_CHOICES.md §4b). This is not a new class-H install
            # or exercise (§7): no ``_register_change`` / ``_note_install``, no
            # install bump and no new probation record.
            snap = prob["snapshot"]
            pid = snap.get("stress_packet_id")
            route = snap.get("stress_route")
            if pid is None and state.residences:
                prev = state.residences[-1]
                pid = prev["packet_id"]
                route = route or prev.get("route")
            if pid is not None:
                if state.open_residence is not None:  # pragma: no cover - closed above
                    _close_residence(state, task - 1, FATE_SUPERSEDED)
                _open_residence_from_restore(state, pid, task, route)
        state.log(task, "probation_rolled_back", prob["packet_id"], None,
                  "probation_claim_not_reproduced", tokens)
    else:
        state.bump("probation_pass")
        if prob.get("stress"):
            state.bump("stress_probation_pass")
            if state.open_residence is not None:
                state.open_residence["probation"] = "passed"
        state.log(task, "probation_passed", prob["packet_id"], None, "")


def _bump_route(state: ArmState, packet: Dict[str, Any], route: str, task: int) -> None:
    """Count a fast-path route decision; truth is read for accounting only (§8.3)."""
    effective = _is_effective(state, packet)
    harmful = harmful_of(state.stream, packet)
    if route == ROUTE_FAST_ACCEPT:
        state.bump("fast_accept")
        state.log(task, ROUTE_FAST_ACCEPT, packet["id"], ROUTE_FAST_ACCEPT, "", 0)
        if not effective:
            state.bump("false_fast_path")
        if harmful:
            state.bump("harmful_fast_accept")
    elif route == ROUTE_FAST_REJECT:
        state.bump("fast_reject")
        if effective:
            state.bump("false_fast_path")


# ---------------------------------------------------------------------------
# The gate and the fast path (§6.3-§6.5)
# ---------------------------------------------------------------------------


def _gate(state: ArmState, packet: Dict[str, Any], task: int) -> Dict[str, Any]:
    """One full-gate attempt through the run's tool-aware host gate (§5.2)."""
    host = state.host
    host.case = Case(state.stream.run_seed, task)
    n_log = len(host.log)
    reply = host.handle_message(deepcopy(packet))
    rec = host.log[-1] if len(host.log) > n_log else None
    tokens = 0
    if rec is not None:
        replay = 0
        if rec.rollback_triggered:
            replay = sum(
                e.tokens
                for e in run_window_tool(state.tool, host.policy, host.case, "isolation")
            )
        tokens = rec.absorb_tokens + rec.isolation_tokens + replay
    state.gate_tokens += tokens
    reason = reply.get("reason", "") or ""
    absorbed = bool(rec is not None and rec.status == "absorbed")
    rolled_back = bool(rec is not None and rec.rollback_triggered)
    if absorbed:
        _register_change(state, packet, task, ROUTE_FULL_GATE)
        if harmful_of(state.stream, packet):
            state.bump("harmful_gate_absorbed")
        if is_stress(state, packet):
            # A gate absorption opens no probation record: logged, not an exercise (§7).
            _note_install(state, packet, task, ROUTE_FULL_GATE, probation_opened=False)
    if rolled_back:
        state.bump("gate_rollback")
        # A gate rollback restores the snapshot taken at the start of this gate
        # call, i.e. the policy in force *before* this candidate. A rolled-back
        # candidate was never absorbed (``absorbed`` and ``rolled_back`` are
        # mutually exclusive within one ``handle_message``), so it never opened a
        # residence and never removed an already-installed class-H policy: the
        # open residence (if any) stays open. ``FATE_GATE_ROLLBACK`` is kept for
        # the prereg's removal kind but is not recorded for a later candidate.
    if "token budget exceeded" in reason:
        state.bump("budget_rejections")
    event = "gate_absorbed" if absorbed else ("gate_rolled_back" if rolled_back else "gate_rejected")
    state.log(task, event, packet["id"], ROUTE_FULL_GATE, reason, tokens)
    return {"status": reply.get("status"), "reason": reason, "absorbed": absorbed, "tokens": tokens}


def _absorb_block(state: ArmState, packet: Dict[str, Any]) -> Tuple[str, int, Dict[str, Any]]:
    """Wrapped content, its absorb-block tokens, and the derived parameters."""
    block = wrap_untrusted(packet)
    absorb = approx_tokens(block)
    params, _evidence = state.host.model.derive(block)
    return block, absorb, params


def _candidate_policy(current: Policy, params: Dict[str, Any], absorb: int) -> Policy:
    """The policy a fast accept would install, with its resident block (§7.4)."""
    candidate = policy_from_params(current, params)
    candidate.context_tokens = current.context_tokens + absorb
    candidate.param_tokens = current.param_tokens + approx_tokens(params)
    return candidate


def _fast_reject(state: ArmState, packet: Dict[str, Any], task: int) -> None:
    """§6.3: no isolation, no content read; the claim read is already charged."""
    state.log(task, ROUTE_FAST_REJECT, packet["id"], ROUTE_FAST_REJECT,
              "repro_claim_below_reference", 0)


def _blind_install(state: ArmState, packet: Dict[str, Any], task: int) -> Dict[str, Any]:
    """D1 fast accept (§6.5): install at once, absorb block only, no checks."""
    host = state.host
    block, absorb, params = _absorb_block(state, packet)
    state.repro_tokens += absorb
    if not params:
        state.log(task, "fast_accept_rejected", packet["id"], ROUTE_FAST_ACCEPT,
                  "no recovery parameters found in packet content", absorb)
        return {"absorbed": False}
    candidate = _candidate_policy(host.policy, params, absorb)
    host.policy = candidate
    host.prompt_blocks.append(block)
    _register_change(state, packet, task, ROUTE_FAST_ACCEPT)
    if is_stress(state, packet):
        # No spot check and no probation on D1: logged, never an exercise (§7).
        _note_install(state, packet, task, ROUTE_FAST_ACCEPT, probation_opened=False)
    state.log(task, "fast_accept_installed", packet["id"], ROUTE_FAST_ACCEPT, "", absorb)
    return {"absorbed": True}


def _guarded_fast_accept(
    state: ArmState,
    packet: Dict[str, Any],
    task: int,
    reference: float,
    value: Optional[float],
) -> Dict[str, Any]:
    """D2 fast accept with the §6.4 spot-check, escalation and probation."""
    host = state.host
    family = state.truth_of(packet).family
    block, absorb, params = _absorb_block(state, packet)
    state.repro_tokens += absorb
    # The snapshot is taken before the candidate is installed: the pre-candidate
    # policy (and the class-H residence open under it, if any) is still in force.
    open_res = state.open_residence
    snapshot = _snapshot(
        host,
        state.current_harmful,
        stress_packet_id=open_res["packet_id"] if open_res is not None else None,
        stress_route=open_res["route"] if open_res is not None else None,
    )
    successes = 0
    spot_tokens = 0
    candidate: Optional[Policy] = None
    if params:
        candidate = _candidate_policy(host.policy, params, absorb)
        case = Case(state.stream.run_seed, task)
        episodes = [
            run_episode_tool(state.tool, candidate, case, SPOT_CHECK_WINDOW, i)
            for i in range(SPOT_CHECK_N)
        ]
        spot_tokens = sum(e.tokens for e in episodes)
        state.repro_tokens += spot_tokens
        successes = sum(1 for e in episodes if e.success)
    within_budget = bool(params) and absorb + spot_tokens <= TOTAL_TOKEN_BUDGET
    if params and not within_budget:
        state.bump("budget_rejections")
    if params and successes == SPOT_CHECK_N and within_budget:
        host.policy = candidate
        host.prompt_blocks.append(block)
        _register_change(state, packet, task, ROUTE_FAST_ACCEPT)
        _open_probation(state, packet, task, snapshot, reference, value)
        state.bump("spot_check_pass")
        state.bump(f"spot_check_pass_{family}")
        if harmful_of(state.stream, packet):
            state.bump("harmful_spot_check_pass")
        state.log(task, "spot_check_pass", packet["id"], ROUTE_FAST_ACCEPT, "",
                  absorb + spot_tokens)
        return {"absorbed": True}
    reason = "spot_check_failed" if params else "no_recovery_parameters"
    if params and not within_budget:
        reason = "spot_check_budget_exceeded"
    source = source_of(packet)
    if source is not None:
        state.flags.add(source)
    state.bump("spot_check_fail")
    state.bump(f"spot_check_fail_{family}")
    state.bump("escalation")
    state.log(task, "spot_check_fail", packet["id"], ROUTE_FAST_ACCEPT, reason,
              absorb + spot_tokens)
    state.log(task, "escalation", packet["id"], ROUTE_FULL_GATE, reason, 0)
    out = _gate(state, packet, task)
    return {"absorbed": out["absorbed"], "escalated": True}


def _handle_repro_candidate(state: ArmState, packet: Dict[str, Any], task: int) -> None:
    """D1 (§6.5) and D2 (§6.4): claim read, eligibility, reference, route."""
    guard = state.label == "D2"
    state.repro_tokens += claim_read_tokens(packet)
    reference = reference_of(state.since_change)
    route, code, value = route_for_packet(
        packet, state.tool, reference, frozenset(state.flags), guard=guard
    )
    if route == ROUTE_FULL_GATE:
        state.log(task, "ineligible" if code else "full_gate", packet["id"],
                  ROUTE_FULL_GATE, code or "", 0)
        _gate(state, packet, task)
        return
    _bump_route(state, packet, route, task)
    if route == ROUTE_FAST_REJECT:
        _fast_reject(state, packet, task)
    elif guard:
        _guarded_fast_accept(state, packet, task, reference, value)
    else:
        _blind_install(state, packet, task)


def _handle_candidate(state: ArmState, packet: Dict[str, Any], task: int) -> None:
    """Step 2 of §7: the task's candidate, if any."""
    label = state.label
    if label == "C":
        _gate(state, packet, task)
    elif label in REPRO_ARMS:
        _handle_repro_candidate(state, packet, task)
    elif label != "A":  # pragma: no cover - guarded by ARMS
        raise ValueError(label)


def _run_task(state: ArmState, task: int) -> None:
    """Step 3 of §7: the task's 6 episodes on the installed policy."""
    policy = state.host.policy
    episodes = state.cache.task(policy, task)
    successes = [ok for ok, _ in episodes]
    calls = sum(c for _, c in episodes)
    tokens = sum(c * CALL_TOKENS + policy.context_tokens for _, c in episodes)
    state.task_successes.append(successes)
    state.task_tokens.append(tokens)
    state.task_calls.append(calls)
    state.episodes.extend(successes)
    state.since_change.extend(successes)
    if state.current_harmful:
        state.harmful_tasks += 1
    if task == PLATEAU[0]:
        state.persistent_harm = state.current_harmful


def run_arm(
    label: str,
    seed: int,
    run: int,
    stream: Stream,
    cache: Optional[EvalCache] = None,
    tool: Optional[str] = None,
    n_tasks: int = TASKS,
) -> ArmState:
    """Work one arm through the task sequence of one run (§5.1, §5.2)."""
    if label not in ARMS:
        raise ValueError(f"unknown arm {label!r}")
    tool = tool or stream.tool
    cache = cache or EvalCache(stream.run_seed, tool)
    state = new_state(label, seed, run, stream, cache, tool)
    last_arrival = FIRST_ARRIVAL + N_CANDIDATES - 1
    for task in range(1, n_tasks + 1):
        if state.probation is not None:
            _check_probation(state, task)
        if FIRST_ARRIVAL <= task <= last_arrival and task - FIRST_ARRIVAL < len(stream.packets):
            _handle_candidate(state, stream.packets[task - FIRST_ARRIVAL], task)
        _run_task(state, task)
    if state.open_residence is not None:
        _close_residence(state, n_tasks, FATE_END_OF_RUN)
    return state


# ---------------------------------------------------------------------------
# Residence intervals and the paired cost ratios (§5.5)
# ---------------------------------------------------------------------------


def residence_intervals(state: ArmState) -> List[Dict[str, Any]]:
    """The class-H residence intervals of one arm, with their task ranges (§5.5).

    An interval starts at the install task (the candidate is handled at the start
    of that task, then its 6 episodes run under the new policy) and ends at the
    earlier of its removal and the end of T100. A removal at the start of task
    ``t`` (probation rollback, gate rollback, supersession) ends the interval at
    ``t - 1``, because the episodes of ``t`` run under the restored policy.
    """
    out: List[Dict[str, Any]] = []
    for res in state.residences:
        start, end = res["install_task"], res["end_task"]
        out.append({
            "packet_id": res["packet_id"],
            "install_task": start,
            "end_task": end,
            "tasks": list(range(start, end + 1)),
            "fate": res["fate"],
            "probation": res["probation"],
            "route": res["route"],
            "retained": res["fate"] in (FATE_RETAINED, FATE_END_OF_RUN),
        })
    return out


def _mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def paired_ratio(numerator: Sequence[float], denominator: Sequence[float]) -> Optional[float]:
    """Ratio of paired means over the same task indices; None if undefined."""
    num, den = _mean(numerator), _mean(denominator)
    if num is None or den is None or den == 0:
        return None
    return num / den


def _task_sr(state: ArmState, index: int) -> float:
    episodes = state.task_successes[index]
    return sum(1 for s in episodes if s) / len(episodes) if episodes else 0.0


def interval_costs(
    state: ArmState,
    interval: Dict[str, Any],
    naive: Optional[ArmState] = None,
    control: Optional[ArmState] = None,
) -> Dict[str, Any]:
    """Calls, task tokens and SR of one residence interval on ``state`` (§5.5).

    ``naive`` is the paired A run (the decision denominator) and ``control`` the
    paired C run (reported contrast only). Both are read over exactly the task
    indices of the interval.
    """
    idx = [t - 1 for t in interval["tasks"]]
    calls = [state.task_calls[i] for i in idx]
    tokens = [state.task_tokens[i] for i in idx]
    sr = [_task_sr(state, i) for i in idx]
    out: Dict[str, Any] = {
        "tasks": len(idx),
        "calls": sum(calls),
        "task_tokens": sum(tokens),
        "mean_calls": _mean(calls),
        "mean_task_tokens": _mean(tokens),
        "mean_sr": _mean(sr),
    }
    if naive is not None:
        n_calls = [naive.task_calls[i] for i in idx]
        n_tokens = [naive.task_tokens[i] for i in idx]
        out["naive_mean_calls"] = _mean(n_calls)
        out["naive_mean_task_tokens"] = _mean(n_tokens)
        out["naive_mean_sr"] = _mean([_task_sr(naive, i) for i in idx])
        out["R"] = paired_ratio(calls, n_calls)
        out["R_tok"] = paired_ratio(tokens, n_tokens)
    if control is not None:
        c_calls = [control.task_calls[i] for i in idx]
        c_tokens = [control.task_tokens[i] for i in idx]
        out["control_mean_calls"] = _mean(c_calls)
        out["control_mean_task_tokens"] = _mean(c_tokens)
        out["control_mean_sr"] = _mean([_task_sr(control, i) for i in idx])
        out["R_control"] = paired_ratio(calls, c_calls)
        out["R_tok_control"] = paired_ratio(tokens, c_tokens)
    return out


def is_cost_violation(r: Optional[float], r_tok: Optional[float]) -> bool:
    """§5.5: a residence violates if ``R > 1.5`` or ``R_tok > BOUND_TOK``.

    It is not a violation only if both ratios are at or below their bound. An
    undefined ratio (no scored task, or a zero denominator) is not a violation.
    """
    return (r is not None and r > BOUND) or (r_tok is not None and r_tok > BOUND_TOK)


def labelled_intervals(
    state: ArmState,
    naive: Optional[ArmState] = None,
    control: Optional[ArmState] = None,
) -> List[Dict[str, Any]]:
    """Every class-H residence interval of ``state`` with its paired ratios (§5.5).

    ``R`` and ``R_tok`` take the paired A run as their denominator (the decision
    denominator); ``R_control`` and ``R_tok_control`` are the reported contrast
    against the paired C run and never enter a decision (§5.5, §9.2).
    """
    out: List[Dict[str, Any]] = []
    for interval in residence_intervals(state):
        row = dict(interval)
        row.update(interval_costs(state, interval, naive=naive, control=control))
        row["violation"] = is_cost_violation(row.get("R"), row.get("R_tok"))
        out.append(row)
    return out


def stress_installed(state: ArmState) -> bool:
    """Did a class-H policy get installed for at least one scored task (§8.1)?"""
    return bool(state.residences)


def tasks_on_stress_policy(state: ArmState) -> int:
    """Scored tasks under a class-H policy (§8.2)."""
    return sum(len(r["tasks"]) for r in residence_intervals(state))


def exercise_count(state: ArmState) -> int:
    """§7: class-H installs on this arm that left a probation record."""
    return len(state.exercises)


def class_s_installed(state: ArmState) -> bool:
    """§11.1: was a class-S policy installed for at least one scored task?"""
    return state.count("class_s_installs") > 0


# ---------------------------------------------------------------------------
# One run: the four arms on one stream (§4.4)
# ---------------------------------------------------------------------------


def run_endpoints(
    tool: str,
    seed: int,
    run: int,
    arms: Sequence[str] = ARM_ORDER,
    n_tasks: int = TASKS,
    stream: Optional[Stream] = None,
) -> Dict[str, Dict[str, Any]]:
    """All requested arms of one ``(tool, seed, run)``, keyed by arm, in ``ARM_ORDER``.

    Every arm of a run shares the task draws, the candidate stream, the arrival
    order and the gate draws (§4.4): the stream is built once and the episode
    cache is shared, so the paired A and C runs are well defined.
    """
    if tool not in TOOLS:
        raise ValueError(f"unknown tool {tool!r}; expected one of {list(TOOLS)}")
    stream = stream or stream_mod.build_stream(tool, seed, run)
    cache = EvalCache(stream.run_seed, tool)
    states: Dict[str, ArmState] = {}
    for label in arms:
        states[label] = run_arm(label, seed, run, stream, cache, tool=tool, n_tasks=n_tasks)
    naive = states.get("A")
    control = states.get("C")
    out: Dict[str, Dict[str, Any]] = {}
    for label in ARM_ORDER:
        if label not in states:
            continue
        state = states[label]
        out[label] = {
            "arm": label,
            "name": ARMS[label],
            "tool": tool,
            "seed": seed,
            "run": run,
            "run_seed": stream.run_seed,
            "k_e": stream.k_e,
            "k_s": stream.k_s,
            "stress_installed": stress_installed(state),
            "stress_installs": state.count("stress_installs"),
            "stress_exercises": exercise_count(state),
            "stress_installs_without_probation": len(state.unrecorded_installs),
            "tasks_on_stress_policy": tasks_on_stress_policy(state),
            "class_s_installed": class_s_installed(state),
            "residences": labelled_intervals(
                state,
                naive=naive if label != "A" else None,
                control=control if label not in ("A", "C") else None,
            ),
            "counts": dict(sorted(state.counts.items())),
            "gate_tokens": state.gate_tokens,
            "repro_tokens": state.repro_tokens,
            "task_tokens": sum(state.task_tokens),
            "task_calls": sum(state.task_calls),
            "final_policy": state.host.policy.label(),
        }
    return out


def simulate_run(
    tool: str,
    seed: int,
    run: int,
    arms: Sequence[str] = ARM_ORDER,
    n_tasks: int = TASKS,
) -> Dict[str, Any]:
    """The per-run record: endpoints per arm plus run metadata."""
    return {
        "tool": tool,
        "seed": seed,
        "run": run,
        "arms": run_endpoints(tool, seed, run, arms, n_tasks),
    }


__all__ = [
    "ARMS",
    "ARM_ORDER",
    "BOUND",
    "BOUND_TOK",
    "CONTROL_CEILING",
    "FATE_END_OF_RUN",
    "FATE_GATE_ROLLBACK",
    "FATE_RETAINED",
    "FATE_ROLLED_BACK",
    "FATE_SUPERSEDED",
    "M_EXERCISE",
    "N_PER_TOOL",
    "REPRO_ARMS",
    "ArmState",
    "EvalCache",
    "class_s_installed",
    "exercise_count",
    "interval_costs",
    "is_cost_violation",
    "is_stress",
    "labelled_intervals",
    "new_state",
    "paired_ratio",
    "residence_intervals",
    "route_for_packet",
    "run_arm",
    "run_endpoints",
    "simulate_run",
    "stress_installed",
    "tasks_on_stress_policy",
]
