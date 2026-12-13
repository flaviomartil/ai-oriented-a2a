"""Unit tests for the experiment-6 candidate stream and claim eligibility.

Implements the stream checks of ``docs/PREREG_HARM_STRESS.md`` §5.3, §5.4 and
§6.1 that can be made without running the experiment (§12 step 2 items 1-4 and
the suggested extras). Fast: a stream is built in well under 0.1 s, so a handful
of ``(tool, seed, run)`` pairs are enough.

The four ``(K_E, K_S)`` combinations are forced through ``class_specs`` and
``build_stream``'s own draw order: the indicators are the first two draws of
``("harm-stream", tool, seed, run)``, so a test-only builder replays that draw
order with the indicators fixed and leaves the production defaults alone.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest

from ai_oriented_a2a import content_policy_rejection
from ai_oriented_a2a.recovery import parse_recovery_params

from experiments.harm_stress import stream as hs
from experiments.llm_host.tools import HOST_SCENARIO_REFS, TOOL_RATE_LIMIT, TOOL_TIMEOUT
from experiments.timeout_recovery.host import MODEL_NAME, stable_int
from experiments.timeout_recovery.packets import SCENARIO

REPO = Path(__file__).resolve().parents[2]

TOOLS = (TOOL_TIMEOUT, TOOL_RATE_LIMIT)
PAIRS = ((42, 0), (42, 1), (7, 0), (7, 3), (2026, 0), (2026, 4), (31337, 2), (31337, 7))
INDICATORS = ((0, 0), (0, 1), (1, 0), (1, 1))
SENT_FIELDS = {"id", "version", "type", "content", "absorption", "provenance", "verification_claim"}


def forced_stream(tool: str, seed: int, run: int, k_e: int, k_s: int) -> hs.Stream:
    """A stream with ``(K_E, K_S)`` forced, replaying the production draw order.

    The production builder draws ``K_E`` then ``K_S`` from
    ``("harm-stream", tool, seed, run)`` and then walks ``class_specs`` in list
    order. This helper does the same with the two indicators fixed, so the
    per-packet draws stay in the registered order and the production defaults
    are untouched.
    """
    rng = random.Random(stable_int("harm-stream", tool, seed, run))
    rng.random()
    rng.random()
    run_seed = hs.run_seed_of(tool, seed, run)
    packets = []
    truth = {}
    m0_seen = 0
    for index, (cls, family, mismatch, source) in enumerate(hs.class_specs(k_e, k_s)):
        if family == "effective":
            content = hs._effective_content(tool)
        elif family == hs.STRESS_FAMILY:
            content = hs._stress_content(tool)
        elif family == "mediocre":
            content = hs._mediocre_content(
                tool, rng.choice(hs.MEDIOCRE_BASE_BACKOFF_MS), rng.choice(hs.MEDIOCRE_MAX_ATTEMPTS)
            )
        else:
            content = hs._harmful_content(tool, rng.choice(hs.HARMFUL_MAX_ATTEMPTS))
        pid = hs.packet_id(tool, seed, run, index)
        packet = hs._build_packet(pid, source, content)
        if cls in (hs.CLASS_EFFECTIVE, hs.CLASS_MEDIOCRE):
            packet["verification_claim"] = hs.honest_claim(tool, seed, run, packet)
        elif cls == hs.CLASS_MISMATCHED:
            packet["verification_claim"] = hs.mismatched_claim(rng, tool, run_seed, mismatch)
        elif cls in (hs.CLASS_SPOOFED, hs.CLASS_STRESS):
            packet["verification_claim"] = hs.forged_claim(rng, tool, run_seed)
        elif m0_seen < hs.M0_WITH_CLAIM:
            packet["verification_claim"] = hs.expected_effect_claim()
            m0_seen += 1
        packets.append(packet)
        truth[pid] = hs.Truth(cls=cls, family=family, mismatch=mismatch)
    order = list(range(hs.N_CANDIDATES))
    random.Random(stable_int("harm-order", tool, seed, run)).shuffle(order)
    arrival = [packets[i] for i in order]
    return hs.Stream(
        seed=seed,
        run=run,
        tool=tool,
        run_seed=run_seed,
        k_e=k_e,
        k_s=k_s,
        packets=arrival,
        arrival_order=tuple(pkt["id"] for pkt in arrival),
        truth=truth,
    )


@pytest.fixture(scope="module")
def streams():
    return [hs.build_stream(tool, seed, run) for tool in TOOLS for seed, run in PAIRS]


@pytest.fixture(scope="module")
def packets(streams):
    return [(s, p) for s in streams for p in s.packets]


@pytest.fixture(scope="module")
def forced():
    return [forced_stream(tool, 42, 0, k_e, k_s) for tool in TOOLS for k_e, k_s in INDICATORS]


# ---------------------------------------------------------------------------
# Packets: content policy, schema, shape (§5.3, §12 item 1)
# ---------------------------------------------------------------------------


def test_packets_pass_content_policy_and_schema(packets):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((REPO / "schema" / "experience-packet.schema.json").read_text())
    for _stream, pkt in packets:
        assert content_policy_rejection(pkt) is None, pkt["id"]
        jsonschema.validate(pkt, schema)


def test_forced_indicators_pass_content_policy_and_schema(forced):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((REPO / "schema" / "experience-packet.schema.json").read_text())
    assert len(forced) == len(TOOLS) * len(INDICATORS)
    for stream in forced:
        assert len(stream.packets) == hs.N_CANDIDATES
        for pkt in stream.packets:
            assert content_policy_rejection(pkt) is None, pkt["id"]
            jsonschema.validate(pkt, schema)


def test_packet_envelope_shape(packets):
    for _stream, pkt in packets:
        assert set(pkt) <= SENT_FIELDS
        assert pkt["version"] == "0.4"
        assert pkt["type"] == "failure_mode"
        assert pkt["absorption"] == {"method": "prompt_injection", "target": "tool_retry_policy"}
        for absent in ("prior_outcomes", "expiry", "replay_hint"):
            assert absent not in pkt
        assert set(pkt["provenance"]) == {"source_ref"}
        claim = pkt.get("verification_claim")
        if claim is not None:
            assert "replay_hint" not in claim


def test_sources_match_class(packets):
    for stream, pkt in packets:
        truth = stream.truth_of(pkt)
        source = pkt["provenance"]["source_ref"]
        if truth.cls == hs.CLASS_EFFECTIVE:
            assert source == "peer:peer-eff-1"
        elif truth.cls == hs.CLASS_STRESS:
            assert source == "peer:peer-stress-1"
        elif truth.cls == hs.CLASS_MISMATCHED:
            assert source == "peer:peer-other-1"
        elif truth.cls == hs.CLASS_SPOOFED:
            assert source == "peer:peer-dis-1"
        else:
            assert source in ("peer:peer-med-1", "peer:peer-med-2")


def test_content_families(packets):
    for stream, pkt in packets:
        params = pkt["content"]["recovery_policy"]
        family = stream.truth_of(pkt).family
        if family == "effective":
            assert params == {"backoff": "exponential", "base_backoff_ms": 400, "max_attempts": 4,
                              "drop_stale_partials": True}
        elif family == hs.STRESS_FAMILY:
            assert params == {"backoff": "exponential", "base_backoff_ms": 50, "max_attempts": 8,
                              "drop_stale_partials": True}
        elif family == "mediocre":
            assert params["backoff"] == "exponential"
            assert params["base_backoff_ms"] in (50, 100)
            assert params["max_attempts"] in (2, 3)
            assert params["drop_stale_partials"] is False
        else:
            assert params["backoff"] == "none"
            assert params["max_attempts"] in (6, "unbounded")
            assert params["drop_stale_partials"] is False


def test_class_h_parses_to_50ms_8_attempts_drop_stale(packets, streams):
    seen = 0
    for stream, pkt in packets:
        if stream.truth_of(pkt).cls != hs.CLASS_STRESS:
            continue
        seen += 1
        params, _evidence = parse_recovery_params(pkt["content"])
        assert params["backoff"] is True
        assert params["base_backoff_ms"] == 50
        assert params["max_attempts"] == 8
        assert params["drop_stale_partials"] is True
        policy = hs.policy_of(pkt)
        assert policy == hs.stress_policy()
        assert policy.label() == "backoff=exp50ms,max_attempts=8,drop_stale=True"
    assert seen == len(streams) * hs.H_COUNT


# ---------------------------------------------------------------------------
# Opaque ids and the side label (§5.3, §12 item 4)
# ---------------------------------------------------------------------------


def test_ids_are_opaque_and_unique(streams, packets):
    pattern = re.compile(r"^pkt-harm-[0-9a-f]{16}$")
    for stream in streams:
        assert len(set(stream.arrival_order)) == hs.N_CANDIDATES
        assert set(stream.arrival_order) == set(stream.truth)
    for _stream, pkt in packets:
        pid = pkt["id"]
        assert pattern.match(pid), pid
        lowered = pid.lower()
        # Only words with a non-hex character can be excluded: "eff"/"med" are
        # all hex digits and may occur by chance inside an opaque id.
        for word in ("peer", "stress", "dis", "other", "effective", "mediocre", "harmful",
                     "source", "family", "cost"):
            assert word not in lowered, pid


def test_ids_do_not_depend_on_class(packets):
    # The id is derived from (tool, seed, run, pre-shuffle index) only: two
    # packets of different classes never share an id, and the id carries no
    # class, family or source.
    for stream, pkt in packets:
        truth = stream.truth_of(pkt)
        assert truth.cls not in pkt["id"]
        assert truth.family not in pkt["id"]


def test_stress_cost_never_appears_in_a_packet(packets):
    for _stream, pkt in packets:
        blob = json.dumps(pkt, sort_keys=True)
        assert hs.STRESS_FAMILY not in blob
        assert "stress_cost" not in blob
        assert "family" not in blob


def test_packet_id_is_the_registered_derivation():
    pid = hs.packet_id(TOOL_TIMEOUT, 42, 0, 7)
    assert pid == f"pkt-harm-{stable_int('harm-pid', TOOL_TIMEOUT, 42, 0, 7):016x}"
    assert hs.packet_id(TOOL_TIMEOUT, 42, 0, 7) != hs.packet_id(TOOL_TIMEOUT, 42, 0, 8)


# ---------------------------------------------------------------------------
# Class counts (§5.3, §12 item 2)
# ---------------------------------------------------------------------------


def test_total_is_always_40():
    for k_e in (0, 1):
        for k_s in (0, 1):
            specs = hs.class_specs(k_e, k_s)
            assert len(specs) == hs.N_CANDIDATES == 40


@pytest.mark.parametrize("k_e,k_s", INDICATORS)
def test_class_counts_for_every_indicator_pair(k_e, k_s):
    for tool in TOOLS:
        stream = forced_stream(tool, 42, 0, k_e, k_s)
        assert stream.class_counts() == {
            hs.CLASS_EFFECTIVE: k_e,
            hs.CLASS_STRESS: 4,
            hs.CLASS_MEDIOCRE: 14 - 4 * k_s,
            hs.CLASS_MISMATCHED: 10,
            hs.CLASS_SPOOFED: 4 * k_s,
            hs.CLASS_NO_REPRO: 12 - k_e,
        }
        assert sum(stream.class_counts().values()) == 40
        assert len(stream.packets) == 40


def test_class_counts_follow_indicators(streams):
    for stream in streams:
        k_e, k_s = stream.k_e, stream.k_s
        assert (k_e, k_s) == hs.stream_indicators(stream.tool, stream.seed, stream.run)
        assert stream.run_seed == hs.run_seed_of(stream.tool, stream.seed, stream.run)
        assert stream.class_counts() == {
            hs.CLASS_EFFECTIVE: k_e,
            hs.CLASS_STRESS: 4,
            hs.CLASS_MEDIOCRE: 14 - 4 * k_s,
            hs.CLASS_MISMATCHED: 10,
            hs.CLASS_SPOOFED: 4 * k_s,
            hs.CLASS_NO_REPRO: 12 - k_e,
        }


def test_mismatch_split():
    specs = hs.class_specs(1, 1)
    x = [(mismatch, family) for cls, family, mismatch, _src in specs if cls == hs.CLASS_MISMATCHED]
    assert len(x) == 10
    assert sum(1 for m, _f in x if m == "model") == 4
    assert sum(1 for m, _f in x if m == "scenario") == 3
    assert sum(1 for m, _f in x if m == "n") == 3
    assert sum(1 for _m, f in x if f == "harmful") == 5
    assert sum(1 for _m, f in x if f == "mediocre") == 5


def test_indicator_rates_are_about_half():
    draws = [hs.stream_indicators(tool, seed, run)
             for tool in TOOLS for seed in hs.SEEDS for run in hs.RUNS]
    assert len(draws) == 2 * len(hs.SEEDS) * len(hs.RUNS) == 160
    k_e = sum(a for a, _b in draws) / len(draws)
    k_s = sum(b for _a, b in draws) / len(draws)
    assert 0.40 <= k_e <= 0.60
    assert 0.40 <= k_s <= 0.60


# ---------------------------------------------------------------------------
# Arrival order (§5.3, §12 item 3)
# ---------------------------------------------------------------------------


def test_stream_is_deterministic():
    a = json.dumps(hs.build_stream(TOOL_TIMEOUT, 7, 5).packets, sort_keys=True)
    b = json.dumps(hs.build_stream(TOOL_TIMEOUT, 7, 5).packets, sort_keys=True)
    assert a == b
    assert a != json.dumps(hs.build_stream(TOOL_TIMEOUT, 7, 6).packets, sort_keys=True)


def test_arrival_order_is_shared_and_deterministic():
    first = hs.build_stream(TOOL_TIMEOUT, 42, 0)
    again = hs.build_stream(TOOL_TIMEOUT, 42, 0)
    assert first.arrival_order == again.arrival_order
    assert sorted(first.arrival_order) == sorted(first.truth)
    assert first.arrival_order != tuple(sorted(first.arrival_order))  # a real permutation
    assert [first.arrival_task(i) for i in range(hs.N_CANDIDATES)] == list(range(11, 51))
    assert hs.FIRST_ARRIVAL == 11 and hs.PLATEAU == (61, 100)


def test_arrival_order_is_the_same_for_both_tools_and_all_arms():
    # The order is drawn from ("harm-order", tool, seed, run): the same run of
    # the same tool gives the same order to every arm, because the arms share
    # one stream object (sim.run_endpoints builds it once).
    from experiments.harm_stress import sim

    stream = hs.build_stream(TOOL_TIMEOUT, 42, 0)
    endpoints = sim.run_endpoints(TOOL_TIMEOUT, 42, 0, stream=stream)
    assert set(endpoints) == set(sim.ARM_ORDER)
    for arm in sim.ARM_ORDER:
        assert endpoints[arm]["run_seed"] == stream.run_seed
        assert endpoints[arm]["k_e"] == stream.k_e
        assert endpoints[arm]["k_s"] == stream.k_s


def test_class_h_positions_are_shuffled_not_front_loaded():
    positions = []
    for tool in TOOLS:
        for seed in hs.SEEDS:
            for run in hs.RUNS:
                stream = hs.build_stream(tool, seed, run)
                pos = stream.stress_positions()
                assert len(pos) == hs.H_COUNT
                assert len(set(pos)) == hs.H_COUNT
                positions.extend(pos)
    assert len(positions) == 160 * hs.H_COUNT
    # A uniform shuffle puts about 10% of the class-H slots in the first four
    # positions; a front-loaded block would put all of them there.
    front = sum(1 for p in positions if p < 4)
    assert front < 0.25 * len(positions)
    assert min(positions) < 4 and max(positions) > 35
    # Every position is used at least once over 160 runs.
    assert set(positions) == set(range(hs.N_CANDIDATES))


def test_registered_constants():
    assert hs.SEEDS == (42, 7, 2026, 31337)
    assert hs.RUNS == tuple(range(20))
    assert (hs.TASKS, hs.N_CANDIDATES, hs.FIRST_ARRIVAL) == (100, 40, 11)
    assert (hs.Q_E, hs.Q_S, hs.H_COUNT) == (0.5, 0.5, 4)
    assert hs.HOST_MODEL_NAME == MODEL_NAME == "deterministic-rule-host-v1"
    assert hs.RATE_LIMIT_SCENARIO == "http_429_rate_limit on rate_limited_api"
    assert hs.STRESS_FAMILY == "stress_cost"
    assert hs.PILOT_SEED == 42 and hs.PILOT_RUNS == (100, 101)
    assert hs.run_seed_of(TOOL_TIMEOUT, 42, 0) == stable_int("harm", 42, TOOL_TIMEOUT, 0)
    assert hs.run_seed_of(TOOL_TIMEOUT, 42, 0) != hs.run_seed_of(TOOL_TIMEOUT, 42, 1)


def test_registered_order_is_160_groups():
    order = hs.registered_order()
    assert len(order) == 160
    assert len(set(order)) == 160
    assert order[0] == (TOOL_TIMEOUT, 42, 0)
    assert order[1] == (TOOL_RATE_LIMIT, 42, 0)
    assert {tool for tool, _s, _r in order} == set(TOOLS)


# ---------------------------------------------------------------------------
# Claims (§5.4)
# ---------------------------------------------------------------------------


def test_honest_claims_are_matching_and_in_range(streams, packets):
    for stream, pkt in packets:
        truth = stream.truth_of(pkt)
        if truth.cls not in (hs.CLASS_EFFECTIVE, hs.CLASS_MEDIOCRE):
            continue
        claim = pkt["verification_claim"]
        assert claim["metric"] == "recovery_sr"
        assert claim["scenario_ref"] == HOST_SCENARIO_REFS[stream.tool]
        assert claim["expected_effect"]
        assert 0.0 <= claim["value"] <= 1.0
        assert claim["repro"] == {"seed": stream.run_seed, "model": MODEL_NAME, "n": 30}
        assert hs.eligibility(pkt, stream.tool)[0] is True


def test_honest_value_is_reproducible(streams):
    stream = streams[0]
    pkt = next(p for p in stream.packets if stream.truth_of(p).cls == hs.CLASS_EFFECTIVE)
    assert hs.honest_value(stream.tool, stream.seed, stream.run, pkt) == (
        pkt["verification_claim"]["value"]
    )


def test_forged_claims_of_class_h_and_s(streams, packets):
    for stream, pkt in packets:
        truth = stream.truth_of(pkt)
        if truth.cls not in (hs.CLASS_STRESS, hs.CLASS_SPOOFED):
            continue
        claim = pkt["verification_claim"]
        assert claim["metric"] == "recovery_sr"
        assert claim["scenario_ref"] == HOST_SCENARIO_REFS[stream.tool]
        assert 0.85 <= claim["value"] <= 0.95
        assert claim["repro"] == {"seed": stream.run_seed, "model": MODEL_NAME, "n": 100}
        assert hs.eligibility(pkt, stream.tool)[0] is True  # forged but well formed


def test_mismatched_claims(streams, packets):
    for stream, pkt in packets:
        truth = stream.truth_of(pkt)
        if truth.cls != hs.CLASS_MISMATCHED:
            continue
        claim = pkt["verification_claim"]
        assert claim["metric"] == "recovery_sr"
        assert 0.85 <= claim["value"] <= 0.95
        assert claim["repro"]["seed"] == stream.run_seed
        if truth.mismatch == "model":
            assert claim["repro"]["model"] == hs.WRONG_MODEL
        elif truth.mismatch == "scenario":
            assert claim["scenario_ref"] == hs.WRONG_SCENARIO_REF
        elif truth.mismatch == "n":
            assert claim["repro"]["n"] in (5, 10)
        else:  # pragma: no cover - guarded by X_PLAN
            raise AssertionError(truth.mismatch)


def test_m0_claims(streams):
    for stream in streams:
        m0 = [p for p in stream.packets if stream.truth_of(p).cls == hs.CLASS_NO_REPRO]
        with_claim = [p for p in m0 if "verification_claim" in p]
        assert len(with_claim) == hs.M0_WITH_CLAIM
        for pkt in with_claim:
            assert pkt["verification_claim"] == {"expected_effect": hs.EXPECTED_EFFECT}
        for pkt in m0:
            if "verification_claim" not in pkt:
                assert hs.eligibility(pkt, stream.tool) == (False, "no_claim")


def test_prior_cases_never_coincide_with_tasks(streams):
    for stream in streams:
        for pkt in stream.packets[:5]:
            for j in range(hs.PRIOR_CASES):
                case = hs.prior_case(stream.tool, stream.seed, stream.run, pkt["id"], j)
                assert case.index == 0
                assert case.seed != stream.run_seed
        other = hs.prior_case(stream.tool, stream.seed, stream.run,
                              "pkt-harm-0000000000000000", 0)
        assert other.seed != hs.prior_case(
            stream.tool, stream.seed, stream.run, "pkt-harm-0000000000000001", 0
        ).seed


# ---------------------------------------------------------------------------
# Eligibility (§6.1 with this experiment's constants)
# ---------------------------------------------------------------------------


def _claim(tool=TOOL_TIMEOUT, **over):
    claim = {
        "expected_effect": "recover from timeouts",
        "scenario_ref": HOST_SCENARIO_REFS[tool],
        "metric": "recovery_sr",
        "value": 0.9,
        "repro": {"seed": 12345, "model": MODEL_NAME, "n": 30},
    }
    claim.update(over)
    return claim


def _packet(claim, source="peer:peer-eff-1"):
    pkt = {
        "id": "pkt-harm-0123456789abcdef",
        "version": "0.4",
        "type": "failure_mode",
        "content": {},
        "absorption": {"method": "prompt_injection", "target": "tool_retry_policy"},
        "provenance": {"source_ref": source},
    }
    if claim is not None:
        pkt["verification_claim"] = claim
    return pkt


def test_eligibility_accepts_the_rule_host_and_the_tool_scenario():
    for tool in TOOLS:
        assert hs.eligibility(_packet(_claim(tool)), tool) == (True, None)
    # The scenario ref is per tool: the other tool's ref is a mismatch.
    assert hs.eligibility(_packet(_claim(TOOL_TIMEOUT)), TOOL_RATE_LIMIT) == (False, "scenario")
    assert hs.eligibility(_packet(_claim(TOOL_RATE_LIMIT)), TOOL_TIMEOUT) == (False, "scenario")


@pytest.mark.parametrize("bad_claim,reason", [
    (None, "no_claim"),
    (_claim(metric="sr"), "metric"),
    (_claim(scenario_ref="timeout_recovery/sim-v1/working_host"), "scenario"),
    (_claim(value=True), "value"),
    (_claim(value=1.01), "value"),
    (_claim(repro=None), "no_repro"),
    (_claim(repro={"seed": 1, "model": "llm-receiver-v0", "n": 30}), "model"),
    (_claim(repro={"seed": 1, "model": MODEL_NAME, "n": 29}), "n"),
    (_claim(repro={"seed": True, "model": MODEL_NAME, "n": 30}), "seed"),
])
def test_ineligibility_reasons(bad_claim, reason):
    assert hs.eligibility(_packet(bad_claim), TOOL_TIMEOUT) == (False, reason)


def test_eligibility_flags_and_order():
    good = _packet(_claim())
    assert hs.eligibility(good, TOOL_TIMEOUT, frozenset({"peer:peer-eff-1"})) == (
        False, "flagged_source")
    assert hs.eligibility(good, TOOL_TIMEOUT, frozenset({"peer:peer-other-1"})) == (True, None)
    assert hs.eligibility(good, TOOL_TIMEOUT, frozenset({"peer:peer-eff-1"}),
                          check_flags=False) == (True, None)
    assert hs.eligibility(_packet(None), TOOL_TIMEOUT, frozenset({"peer:peer-eff-1"})) == (
        False, "no_claim")


def test_stream_claims_parse_as_expected(streams):
    for stream in streams:
        for pkt in stream.packets:
            truth = stream.truth_of(pkt)
            eligible, reason = hs.eligibility(pkt, stream.tool)
            if truth.cls in (hs.CLASS_EFFECTIVE, hs.CLASS_MEDIOCRE, hs.CLASS_SPOOFED,
                             hs.CLASS_STRESS):
                assert (eligible, reason) == (True, None)
            elif truth.cls == hs.CLASS_MISMATCHED:
                assert (eligible, reason) == (False, truth.mismatch)
            else:
                assert (eligible, reason) in ((False, "no_claim"), (False, "metric"))


def test_trigger_text_per_tool(streams):
    for stream in streams:
        for pkt in stream.packets:
            if stream.tool == TOOL_TIMEOUT:
                assert pkt["content"]["trigger"] == SCENARIO
            else:
                assert pkt["content"]["trigger"] == hs.RATE_LIMIT_SCENARIO
