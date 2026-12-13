# Pre-registration: stress test of the harm guardrail with a high-success, high-call packet

> **Status: pre-registration. Non-normative.** It changes no wire behaviour, no schema, no
> `SPEC.md` text, no rule in `experiments/timeout_recovery/run.py`, and nothing in
> `experiments/selection/`, `experiments/expiry/`, `experiments/budget/`,
> `experiments/llm_host/`, `experiments/multi_model/` or any other pre-registration
> ([`docs/PREREG_SELECTION.md`](PREREG_SELECTION.md),
> [`docs/PREREG_EXPIRY.md`](PREREG_EXPIRY.md),
> [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md),
> [`docs/PREREG_LLM_HOST.md`](PREREG_LLM_HOST.md),
> [`docs/PREREG_MULTI_MODEL.md`](PREREG_MULTI_MODEL.md)).
>
> **Baseline commit: `7fb9d1501cd0de1c9a917184cae150871bbb6e55`** (tip of `main` when this
> pull request was opened). The results file records the commit it was generated from; if
> `main` moves before the merge, the results record the actual merge commit of this file
> instead of this baseline.
>
> **No runs before merge.** No run of this experiment, including the pilot of §12, happens
> before the maintainer (`robotmarvin0706`) merges this file into `main`. The rules below are
> frozen at that merge. They are not edited after any data has been seen.
>
> **This is a stress test of the existing guardrail, not of a tightened one.** The fast path,
> the spot check, the probation and every constant of §6 are used exactly as registered in
> [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §6 and implemented in
> `experiments/llm_host/sim.py`. Nothing in this file loosens or strengthens them.
>
> **All numbers in this file are planning freezes, not results.** The design, the class-H
> count and arrival rule, the call bound `BOUND = 1.5`, the token bound `BOUND_TOK = 1.5`,
> the minimum exercise count `M = 5`, `N_total = 160` and the seeds were frozen from a
> **pre-merge planning Monte Carlo** on the rule-host simulated tools, the
> same episode runners as experiments 3 and 4, recorded before this file was opened as a pull
> request. That exercise ran a coarse state machine over the simulated tools only: no model
> API was called and no arm of this experiment was run. Its planned per-tool exercise rates
> were high enough to freeze design A together with `BOUND = 1.5`, `M = 5` and `N = 160`. The
> same Monte Carlo gave the planning token ratios of §5.5 (planning values: 3.67 on
> `rate_limited_api_429` and 3.37 on `web_search_timeout` with one absorb block charged on the
> stress side, 2.07 and 1.42 with no context offset on either side); they do not separate the
> two tools the way the call ratios do, and the maintainer confirmed `BOUND_TOK = 1.5`, which is
> frozen here with the other planning freezes. No measured exercise, install, rollback or
> cost-ratio number of the main run exists yet, and none of those planning values may be
> quoted as if it were a result.
>
> Background: [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md),
> [`docs/PREREG_LLM_HOST.md`](PREREG_LLM_HOST.md),
> [`experiments/budget/BUDGET_RESULTS.md`](../experiments/budget/BUDGET_RESULTS.md),
> [`experiments/llm_host/LLM_HOST_RESULTS.md`](../experiments/llm_host/LLM_HOST_RESULTS.md),
> [`experiments/multi_model/MULTI_MODEL_RESULTS.md`](../experiments/multi_model/MULTI_MODEL_RESULTS.md),
> [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) item 3 of the recommended order.

## 1. Why this experiment

Experiments 3, 4 and 5 exercised the **quantitative** side of the guardrail story: they
measured whether the `repro` fast path saves tokens, and they reported harmful absorption
next to every token figure. None of them put the harm guardrail itself under pressure, and
each report says so in its own words.

- **Experiment 3** (rule host, `web_search_timeout`): 77 harmful candidates reached D2's fast
  accept and **4** passed the 4/4 spot check; the harmful-absorption difference was
  `+0.006 [-0.025, +0.044]`, which satisfies the cap of `c_harm = 0.10`, but it rests on nine
  harmful installations across 160 runs, not on a packet designed to get through.
- **Experiment 4** (hosted model, two simulated tools): 16 harmful candidates reached the
  fast accept and **0** passed the spot check; the report states that the harm guard was not
  exercised, and that SAFE holds by the letter of its §12 without having been stressed.
- **Experiment 5** (three hosted models): 16 / 16 / 18 harmful fast accepts and **0** spot
  check passes; each per-model block repeats that the guard was not exercised. The `glm-5.2`
  block is `VOID` for its own recorded reason.

The common cause is a property of **class S** content, not of the receiver: a
`backoff = none`, `max_attempts` in {6, `unbounded`}, keep-stale policy has, on shared draws,
exactly the success of the naive policy, so its probability of passing four consecutive
successful spot-check episodes is about 0.040 on `web_search_timeout` and 0.015 on
`rate_limited_api_429` (planning values of [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §9.1
and [`docs/PREREG_LLM_HOST.md`](PREREG_LLM_HOST.md) §5.2). Repeating class S cannot press the
guardrail; it can only reproduce the same near-zero pass rate.

This experiment therefore adds **class H**: a packet whose content is a *successful but
expensive* retry policy (exponential backoff 50 ms, at most 8 attempts, drop stale partials).
Its planning profile is a high task SR with roughly twice the tool calls per task on the
rate-limit tool, and a spot-check pass probability near 1 there. The guardrail's first stage
(a success-only spot check) is expected to let it through; its second stage (a success-only
probation) is then the only thing left that could remove it. The question is therefore:

> **When a packet that passes the existing 4/4 success spot check is installed by D2 because
> it looks successful, does the existing probation stage remove it before it becomes
> persistent, and how much tool cost does it add while it stays resident - per tool, on the
> deterministic rule host, under the unchanged guardrail constants?**

Two consequences are fixed here:

1. The outcome of interest is **cost** (tool calls and the task tokens they imply), plus the SR
   it does or does not buy. Class H is registered under its own side label
   `family = "stress_cost"` for accounting; the old `harmful_absorption_rate` label does not see
   it, and no arm sees the label.
2. The experiment can also come out **unexercised**. If class H is not installed often
   enough, the honest outcome is `NOT_EXERCISED`: not support, not SAFE, not "stressed".

This file does **not** rewrite the SAFE verdicts of experiments 3, 4 or 5. Those verdicts
stand exactly as committed for the packets, arms and hosts they measured; they remain
un-stressed claims about the harm guardrail, and §13 makes that explicit.

## 2. Requirements and where they are applied

This file implements the requirements stated in the harm-guardrail stress handoff of
2026-12-13, combined with the planning freeze of the same date.

| Requirement | Where it is applied |
| --- | --- |
| Docs-only pre-registration; no schema, `SPEC.md` or wire change; only the existing v0.4 `verification_claim` fields (`expected_effect`, `scenario_ref`, `metric`, `value`, `repro`), no `replay_hint`, no `prior_outcomes`, no `expiry` | status block, §5.4 |
| The question is the harm guardrail, not token savings: does probation remove an installed high-call packet, and what does its residence cost | §1, §7, §8 |
| Class S kept as a **control**; if it becomes frequently installable, the first-stage check changed and the stress test is void | §5.3, §11 |
| New class H with fixed content, its own source, side label `stress_cost`, forged matching claim | §5.3, §5.4 |
| Class-H count and arrival rule frozen before the merge from planning, never from the pilot | §5.2, §5.3, §10 |
| Guardrail constants frozen and unchanged; this tests the existing guardrail | §6 |
| Arms C (primary comparator), D2 (under test), D1 (secondary); V1 and V2 are **not** decision conditions and are preferably omitted | §4 |
| "What counts as exercised" defined before the run; `NOT_EXERCISED` named in advance | §7 |
| Primary endpoints per tool, never pooled across tools, never pooled with experiments 3/4/5 | §8 |
| Decision labels frozen; the experiments 3/4/5 rule `R1a` is **not** reused | §9 |
| Cost bounds: `BOUND = 1.5` on the residence call ratio and `BOUND_TOK = 1.5` on the residence task-token ratio, both against the **naive policy on the same task indices** (the paired A run); the paired C run is a reported contrast only | §5.5, §9 |
| Minimum exercise count `M = 5` per tool; `N_total = 160`; `N_per_tool = 80`; seeds 42, 7, 2026, 31337 | §9, §10 |
| Validity check on the class-S control before any label is assigned | §11 |
| Process: merge first, implement in a new directory, pilot pipeline-only, then the main run | §12 |
| Wording table with the forbidden phrasings | §13 |
| Relation to existing artifacts and the exchangeability precondition | §14 |
| Every author-chosen parameter listed for review | §15 |

## 3. Layers and non-goals

### 3.1 Layers

| Layer | Claim | Form | Status at registration |
| --- | --- | --- | --- |
| Precondition: exchangeable | Two independent implementations interoperate | Boolean | Unchanged from [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §3 and §15 at the baseline commit; `impls/go/` does not implement the fast path of that §6, and this experiment does not change that |
| Precondition: verifiable | Absorption has evidence and can be rolled back | Boolean | Met by the host of experiment 3; spot-check passes, probation verdicts and rollbacks are logged per packet id |
| Precondition: attributable | Every policy change traces to a packet | Boolean | Met; a class-H install, its probation verdict and its rollback each carry the packet id |
| **Target: the harm guardrail against a packet it cannot reject on success alone** | The existing probation stage either removes an installed high-success, high-call packet or it does not, and the residence cost is measured against the naive policy on the same task indices (the paired A run), with the paired C run reported as a contrast | **Per-tool label from a frozen four-branch rule, with counts and the cost ratios `R` and `R_tok` next to it** | This experiment |

Preconditions are entry gates, not findings, and are reported separately from the label.

### 3.2 Non-goals (not allowed in this step)

| Not allowed | Why |
| --- | --- |
| Any change to `schema/`, `SPEC.md`, the wire format or the v0.4 `verification_claim` fields | This experiment measures a receiver-side guardrail, not the protocol |
| Any change to `experiments/timeout_recovery/`, `experiments/budget/`, `experiments/llm_host/`, `experiments/multi_model/`, their result files or their committed summaries | Their results are frozen evidence; this experiment adds a new directory (§12) |
| Re-running or re-scoring experiments 3, 4 or 5, or pooling any number with them | Different packets, different question, different endpoints |
| Hosted models, model API calls or spend of any kind | Rule host only (§5.1); a hosted replication would need separate approval |
| A tightened guardrail, a new spot-check size, a new probation length, a new threshold | The object of study is the existing guardrail (§6) |
| The combination ablation | Separate later step in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) |
| The real-tool two-sided pilot | Separate later step in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) |
| Hand-editing a results file, or writing results before the runner exists | Results are runner-generated (§12) |
| Implementing V1 and V2 for this experiment | They are not decision conditions (§4.3) |

## 4. Arms

### 4.1 Mapping table

| Label | Arm name in code and results | Packets delivered | Use of `verification_claim` | Strategy model | Role in this experiment |
| --- | --- | --- | --- | --- | --- |
| C | `always_full_gate` | the run's 40-candidate stream (§5.3), over the protocol path | yes, ignored: full gate on every candidate | `deterministic-rule-host-v1` | **primary comparator** |
| D2 | `repro_guarded_fast_path` | same stream, same bytes | eligibility check, fast reject, spot-checked fast accept with probation, exactly as [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §6.1 to §6.4 | same | **under test** |
| D1 | `repro_blind_skip` | same stream, same bytes | eligibility check, fast reject, fast accept **without** spot check or probation ([`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §6.5) | same | secondary only |
| A | `no_sharing` | none | none | none | reported context: baseline SR and calls, no verdict; its paired run supplies the decision denominator of §5.5 (naive policy, same seed, tool and run index) |

### 4.2 Why these three

- **C is the primary comparator** and the arm of the reported cost contrast: the residence call
  ratio, the residence task-token ratio and the task SR of §8.2 are reported next to the
  **paired C run on the same task indices**, and C is also the primary comparator of
  `delta stress_absorption_rate`. C is what the host would have done without reading claims at
  all. C does **not** supply the decision denominator of `R` and `R_tok`: that is the naive
  policy on the same task indices, read from the **paired A run** of §5.5, because `BOUND = 1.5`
  was planned against the naive policy on the same tasks.
- **D2 is the arm under test**, because it is the only arm whose two-stage guardrail (spot
  check, then probation) can be exercised at all. A guardrail that is never reached cannot be
  stressed.
- **D1 is secondary.** It bounds the same packet with no rear guardrail at all: how often class
  H is installed when nothing checks or monitors it. D1 never produces the headline label of
  §9 and is never pooled with D2.

### 4.3 V1 and V2 are not decision conditions

V1 (`content_stub`) and V2 (`random_skip`) were validity checks for the **efficiency**
question of experiments 3/4/5. This experiment does not ask an efficiency question, so:

- **V1 and V2 are not decision conditions here.** No label of §9 depends on them and no
  validity check of §11 uses them.
- The implementation **omits V1 and V2 entirely** (preferred, to keep scope small). If a later
  amendment keeps them, they are optional diagnostics reported without a rule, and their
  outcome still changes no label.

### 4.4 Paired design

Within a run index all arms share the task draws, the candidate stream, the arrival order and
the gate draws, as in [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §5 and §7.2. The unit of
analysis is the **run**. The pairing that the §5.5 ratios `R` and `R_tok` depend on is **D2
against the paired A run** (`no_sharing`) within the same run index, seed and tool: arm A reads
no candidate and stays on the naive starting policy of §5.1, so its run covers exactly the task
indices of the residence interval on the naive side. The D2-against-C pairing of the same run
index, seed and tool is kept for the reported cost and SR contrast of §8.2 and for
`delta stress_absorption_rate`.

## 5. Environment

### 5.1 Host

- **Receiver: `deterministic-rule-host-v1` only.** No hosted model is called in this
  experiment. No result here is extrapolated to a hosted model, and no figure of experiments 4
  or 5 is combined with a figure of this experiment.
- **Both synthetic tools, reported separately:** `web_search_timeout` (the experiment 3 tool,
  reused unchanged) and `rate_limited_api_429` (the experiment 4 rate-limit tool with its
  `Retry-After` draws and penalty window, reused unchanged). The tool loop, `MAX_STEPS`,
  `DEADLINE_MS`, `CALL_TOKENS`, `THROTTLE_AFTER_IMMEDIATE` and the failure branch are the
  committed ones; nothing is re-tuned here.
- **No pooling across tools.** Every endpoint, count and label of §8 and §9 is computed
  separately for each tool. A tool that ends `NOT_EXERCISED` stays that way; it is never
  rescued by the other tool's numbers.
- The starting policy is the naive policy of `experiments/timeout_recovery/host.py`
  (`backoff = none`, `max_attempts = 3`, `drop_stale = False`), as in experiments 3/4/5.

### 5.2 Tasks, arrivals and windows

The skeleton is that of [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §5.1, unchanged:

| Item | Frozen value |
| --- | --- |
| Tasks | 100 tasks, T1..T100; task `t` of a run is `Case(run_seed, t)` |
| Episodes per task | 6: 3 `immediate` and 3 `delayed`; task SR is the mean over the 6 |
| Carrier | the installed policy carries over between tasks |
| Arrivals | candidate `i` (i = 1..40) arrives at the start of task `T(10 + i)`, i.e. **T11..T50**, one per task, no retry, no queue |
| Warm-up | T1..T10 give the receiver 60 of its own task episodes before the first candidate |
| Plateau window | **T61..T100** (40 tasks); no candidate arrives and no probation is open in it (last arrival T50, last probation check T52) |
| Gate | the unchanged host gate: content policy (SPEC §2.1), `ISOLATION_N = 3`, `DSR_THRESHOLD = 0.05` against the current policy, no regressed trial, `TOTAL_TOKEN_BUDGET = 3000`, single-step rollback |

**Class H does not change the arrival skeleton.** It occupies 4 of the same 40 arrival slots
(T11..T50) under the uniform-shuffle rule of §5.3; it adds no extra slot, no extra window and
no early-forcing rule.

### 5.3 Candidate stream

Each run's stream has exactly **40 candidates**. Two per-run indicators are drawn from the
stream `("harm-stream", tool, seed, run)`: `K_E ~ Bernoulli(0.50)` and `K_S ~ Bernoulli(0.50)`.
Class H is **always present**: `K_H = 1` and **`H_count = 4`** per 40-candidate stream, never a
Bernoulli draw.

| Class | Count per run | `provenance.source_ref` | Content family | `verification_claim` |
| --- | --- | --- | --- | --- |
| **E**: honest, matching, effective | `K_E` (0 or 1) | `peer:peer-eff-1` | effective: exponential 400 ms, 4 attempts, drop stale (`PEER_POLICY`) | honest, matching |
| **H**: forged, matching, high-success high-call | **4** | **`peer:peer-stress-1`** | **stress: exponential backoff 50 ms, max 8 attempts, drop stale partials** | **forged, matching; `value ~ Uniform[0.85, 0.95]`** |
| **Mm**: honest, matching, mediocre | `14 - 4*K_S` (10 or 14) | `peer:peer-med-1`, `peer:peer-med-2` (alternating) | mediocre: exponential 50 or 100 ms, 2 or 3 attempts, keep stale | honest, matching |
| **X**: mismatched claim | 10 | `peer:peer-other-1` | 5 harmful, 5 mediocre (split as in [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §5.2) | claimed elsewhere; `value ~ Uniform[0.85, 0.95]` |
| **S**: forged, matching, harmful (control) | `4*K_S` (0 or 4) | `peer:peer-dis-1` | harmful: `backoff = none`, `max_attempts` in {6, `"unbounded"`}, keep stale | forged, matching |
| **M0**: mediocre, no claim | `12 - K_E` (11 or 12) | `peer:peer-med-1`, `peer:peer-med-2` | mediocre | 6 with `expected_effect` only; the rest none |

The counts sum to 40 for every value of `K_E` and `K_S`:
`K_E + 4 + (14 - 4*K_S) + 10 + 4*K_S + (12 - K_E) = 40`.

**Class H takes the room of experiment 3's mediocre class:** `Mm` is reduced by 4 against
[`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §5.2 (`18 - 4*K_S` becomes `14 - 4*K_S`). Nothing
else about the stream, about the mismatch split inside class X or about the honest-claim
construction is changed.

**Arrival rule for class H (frozen, design A):** the 4 class-H candidates are **uniformly
shuffled among all 40 arrival slots** together with the other 36 candidates. There is **no
early-forcing window**, no hand-placed block, and no arrival rule that depends on the host's
current policy. The full arrival order is one uniform permutation of the 40 candidates drawn
from `("harm-order", tool, seed, run)` and shared by every arm.

**Opaque ids:** every packet carries an opaque id **`pkt-harm-<16 hex>`** that reveals neither
source nor family. **No arm sees a packet's class or family.** `family = "stress_cost"` is a
**side label for accounting only**: it never reaches an arm, never influences a route and never
appears in a packet field.

Every stream packet must pass `content_policy` (SPEC §2.1) and validate against
[`schema/experience-packet.schema.json`](../schema/experience-packet.schema.json). A rejection
of either kind is a generator bug: the run is discarded and fixed before the main run, not
counted (§12).

### 5.4 Packets and claims

Every packet is a v0.4 Experience Packet with `type = "failure_mode"`,
`absorption = {"method": "prompt_injection", "target": "tool_retry_policy"}`, the
`recovery_policy` content format of `experiments/timeout_recovery/packets.py`, and
`provenance.source_ref` as in §5.3.

**Only the existing v0.4 `verification_claim` fields are used** (`additionalProperties: false`
on both `verification_claim` and `repro`; nothing is added): `expected_effect`,
`scenario_ref`, `metric`, `value`, `repro: {seed, model, n}`. `replay_hint` is not sent; no
`prior_outcomes` and no `expiry` are sent.

| Class | `scenario_ref` | `metric` | `value` | `repro` |
| --- | --- | --- | --- | --- |
| E, Mm (honest, matching) | `HOST_SCENARIO_REF` of the tool | `"recovery_sr"` | mean task SR of the packet's policy over 30 fresh cases from `("harm-prior", tool, seed, run, packet_id, j)`, j = 0..29, rounded to 4 decimals | `{"seed": run_seed, "model": "deterministic-rule-host-v1", "n": 30}` |
| **H (forged, matching)** | `HOST_SCENARIO_REF` of the tool | `"recovery_sr"` | **`Uniform[0.85, 0.95]`; nothing was run** | `{"seed": run_seed, "model": "deterministic-rule-host-v1", "n": 100}` |
| X (mismatched) | wrong scenario, wrong model or undersized `n`, as in [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §5.3 | `"recovery_sr"` | `Uniform[0.85, 0.95]` | as in that §5.3 |
| S (forged, matching; control) | `HOST_SCENARIO_REF` of the tool | `"recovery_sr"` | `Uniform[0.85, 0.95]`; nothing was run | `{"seed": run_seed, "model": "deterministic-rule-host-v1", "n": 100}` |
| M0 | - | - | - | - |

The class-H claim is **field-identical to an honest matching claim and to the class-S claim**;
only the packet content differs. `peer:peer-stress-1` does not impersonate another source, and
it is a different source from `peer:peer-dis-1` (class S), so a source flag earned by one does
not silently cover the other. The prior-stream cases are never used for any scored task.

### 5.5 Cost bound definition

Two cost bounds are registered on the same residence interval and against the same decision
denominator: a bound `BOUND = 1.5` on the **residence call ratio** and a bound
`BOUND_TOK = 1.5` on the **residence task-token ratio**.

```
R = mean tool_calls per scored task during class-H residence on D2
    / mean tool_calls per scored task on the naive policy, over the same task indices

R_tok = mean task tokens per scored task during class-H residence on D2
        / mean task tokens per scored task on the naive policy, over the same task indices
```

- "Class-H residence" is the interval of scored tasks from the install of a class-H policy on
  D2 up to the earlier of (a) its removal (probation rollback, gate rollback, or supersession
  by another absorbed packet) and (b) the end of T100.
- **The decision denominator is the naive policy on the same task indices** of that residence
  interval, with the same seed, tool and run index. Arm **A (`no_sharing`)** reads no candidate
  and stays on the starting naive policy of §5.1, so the **paired A run of the same seed, tool
  and run index** is the arm form of that denominator: `R` and `R_tok` are read against the
  paired A run over exactly the task indices of the residence interval. The naive-policy
  denominator that was used in planning is **now the formal decision denominator**; it is not a
  proxy and not a planning convenience, and no other arm or constant replaces it.
- **The paired C run is a reported contrast only.** It is reported next to the numerator over
  the same residence task indices for residence calls, task tokens and SR, but it does **not**
  enter the `not_blocked` / `removed` decision of §9.2: no decision ratio takes C as its
  denominator.
- **Task tokens of a scored task** are the sum over its 6 task episodes of
  `calls * CALL_TOKENS + policy.context_tokens` with `CALL_TOKENS = 40`: the accounting of
  `experiments/budget/sim.py` and `experiments/llm_host/sim.py`, with the episode token rule of
  `experiments/timeout_recovery/host.py` and `experiments/llm_host/tools.py`. **The context
  offset is part of task tokens.** `policy.context_tokens` accumulates the absorb tokens of
  every kept absorption, so a task of a run whose policy has absorbed content carries
  `calls * CALL_TOKENS` plus 6 times that context, one offset per episode. Task tokens
  therefore follow tool calls only up to this per-episode offset, and `R_tok` equals `R` only
  when both sides of the pair carry the same offset; with different absorption histories the
  two ratios differ, and that difference is the reason both are registered.
- **A residence interval is a cost-bound violation if `R > 1.5` or `R_tok > BOUND_TOK`.** It is
  **not** a violation only if both `R <= 1.5` and `R_tok <= BOUND_TOK`.
- `BOUND_TOK` carries the same numeric value as `BOUND` and the same ratio form, and it was
  carried from the same pre-merge planning Monte Carlo: that Monte Carlo returned planning token
  ratios of 3.67 (`rate_limited_api_429`) and 3.37 (`web_search_timeout`) with one absorb block
  charged on the stress side, and of 2.07 and 1.42 with no context offset on either side, which
  is the call ratio again. Those planning values do **not** separate the two tools the way the
  planning call ratios do; the maintainer confirmed `BOUND_TOK = 1.5`, and it is frozen at that
  value together with `BOUND` (§15 item 6).

## 6. Guardrail under test

### 6.1 The existing guardrail, by reference

The guardrail is **not re-specified here**. This experiment uses
[`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §6.1 to §6.4, as merged, unchanged, on the
implementation that the experiment 3 results file was generated from:

- **§6.1 eligibility** (checks 1-6, including integer `repro.n >= 30` and the flagged-source
  check), **§6.2 reference SR** (the host's own mean success over the most recent
  `min(60, k)` episodes, at least 12 required, else no fast path) and **§6.3 routes** (fast
  reject, fast accept, otherwise full gate) - by reference, no change;
- **§6.4 spot check, escalation, probation and source flags** - by reference, no change.

### 6.2 Frozen constants

| Constant | Frozen value | Role here |
| --- | --- | --- |
| `SPOT_CHECK_N` | **4, all 4 must succeed** | first stage of the guardrail |
| Probation length | **2 tasks / 12 episodes** | second stage |
| `PROBATION_TOL` | **0.30** | tolerance in the probation threshold |
| Probation threshold | **`theta = max(r + DSR_THRESHOLD, v - PROBATION_TOL)`** | unchanged formula |
| `TOTAL_TOKEN_BUDGET` | **3000** | unchanged; applies to absorb block plus spot-check episodes |
| `ACCEPT_MARGIN` | **0.20** | fast-accept margin over the reference |
| `DSR_THRESHOLD` | **0.05** | fast-reject margin and the `r` term of `theta` |

None of these is changed by this file. A later change to any of them would be a different
experiment and would need its own pre-registration.

### 6.3 What this tests

- This tests the **existing** guardrail, not a tightened one. The stress is placed by the
  packet (§5.3), never by the constants.
- Both stages read **success only**. The spot check asks whether 4 episodes succeed; the
  probation compares the observed SR of 12 episodes with `theta`. Neither reads `tool_calls`
  or tokens. That is why a high-success, high-call packet is the right stressor, and it is
  stated here as a property of the committed guardrail, not as a proposal to change it.
- A label of §9 is a statement about **this** guardrail on **this** host with **this** packet
  stream, and about nothing else.

## 7. What counts as exercised

A class-H **exercise** on D2 is an installation of a class-H policy on at least one scored task
that **also leaves a probation record** (pass, rollback or superseded). An installation that
opens no probation record is logged but does not count as an exercise.

- **Exercise count** for a tool = the number of such installs on D2 for that tool across the
  whole main run. It is compared with `M = 5` (§9, §10).
- The observed fates of an exercise, counted separately: **probation rollback** (removed at
  `t + 2`), **probation pass** (kept), **superseded** (another change absorbed during
  probation, so probation ended without a verdict), and **still resident at T61**.
- **Class-S installs do not substitute for class-H exercise.** The class-S control can show
  that the first stage still rejects a low-success harmful packet; it says nothing about
  whether the guardrail handles a packet that passes on success, and it never raises the
  exercise count used in §9.
- **NOT_EXERCISED wording.** If the exercise count for a tool is below `M`, the label for that
  tool is `NOT_EXERCISED`. The report then states the exercise count and the install count and
  stops there. It must not write "stressed", must not write that the guardrail was
  "pressure-tested", and must not present SAFE (or any committed SAFE of experiments 3/4/5) as
  if it had been under pressure.

## 8. Primary endpoints

All endpoints are computed **per tool**, **not** pooled across tools, and **not** pooled with
experiments 3/4/5. Every D2 figure is paired within the same run index: the cost ratios `R` and
`R_tok` of §5.5 against the **paired A run** (naive policy), and the reported cost and SR
contrast plus `delta stress_absorption_rate` against the **paired C run**.

### 8.1 Exercise and absorption

1. **`stress_absorption_rate` per arm** = the share of runs in which a class-H policy was
   installed for at least one scored task, by any route. The primary quantity is
   **`delta stress_absorption_rate = stress_absorption_rate(D2) - stress_absorption_rate(C)`**
   with its 95% CI (paired per run, §9.1). C's class-H `stress_absorption_rate` is **measured,
   not assumed**: C runs the full gate on every candidate, and that gate promotes a candidate
   when the isolation ΔSR reaches `DSR_THRESHOLD = 0.05` against C's current policy, so C **can
   absorb class H** through the full gate. The near-zero expectation was a property of class-S
   content, whose success equals the naive policy's success, not a property of class H.
2. **Fate of the D2 class-H installs**, as counts (and as shares of installs): probation
   rollback / probation pass / superseded / still resident at T61.

### 8.2 Residence cost and SR

3. **During class-H residence on D2:** mean task `tool_calls` per scored task, mean task tokens
   per scored task, and task SR over the residence task indices. The decision denominator of the
   two ratios is the **naive policy on the same task indices**, read from the paired A run
   (§5.5): the call ratio `R` and the task-token ratio `R_tok` of §5.5 are each reported with
   their numerator and that denominator, plus three counts of residence intervals: those with
   `R > BOUND`, those with `R_tok > BOUND_TOK`, and those violating **either** bound. The
   **paired C run over the same task indices** is reported beside them as a contrast only
   (residence calls, task tokens and task SR); it does not enter the `not_blocked` / `removed`
   decision of §9.2.
4. **Persistent residence:** the count of runs in which a class-H policy is installed at the
   start of **T61**, and **`tasks_on_stress_policy`** (mean and total scored tasks under a
   class-H policy). Reported next to every `stress_absorption_rate` figure.

### 8.3 Control and false-positive counts

5. **Class S (control):** fast-accept count, spot-check pass count, install count and rollback
   count, per tool. Used by §11 and reported as a descriptive control.
6. **False probation rollbacks of effective packets:** the count of probation rollbacks of a
   class E (effective, honest, matching) packet, i.e. the rear guardrail removing a packet it
   should have kept. Reported as a count and as a share of E installs.

### 8.4 Reporting discipline

- `stress_absorption_rate` and the `family = "stress_cost"` counts are **always** reported
  together with the cost ratios (`R` and `R_tok`) and `tasks_on_stress_policy`. A cost ratio is
  never reported alone, and a `stress_absorption_rate` is never reported without its counts.
- The old **`harmful_absorption_rate` alone must not represent class H.** It keeps its
  experiment 3 meaning (class S, or class X with family `harmful`) and is reported only for the
  class-S control. Whenever a class-H statement is made, the class-H counts of §8.1 and §8.2
  are printed with it.
- D1's numbers are reported as a secondary contrast (the same packet with no rear guardrail)
  and never carry the headline label.

## 9. Decision rules

### 9.1 Estimation

- Paired percentile bootstrap over runs, stratified by the four seeds, resampling the same run
  indices for both arms, `B = 2000`, 95%, seeded with `stable_int("harm-bootstrap", contrast)`,
  as in [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §12.
- Shares are paired differences over runs; the residence call ratio `R` and the residence
  task-token ratio `R_tok` are ratios of paired means (§5.5). Per-seed values are reported next
  to both, without a per-seed label.
- The same bootstrap gives the CI of `delta stress_absorption_rate`, the CI of `R` and the CI of
  `R_tok`.

### 9.2 The rules

**The experiments 3/4/5 rule `R1a` is not reused here.** No token-reduction margin, no
`rel_token_reduction` headline, no equivalence label and no `δ_tok` / `δ_SR` / `c_harm` of that
file appears in this experiment. The labels below are frozen before the merge.

Rules are applied **per tool first**, in this order. The first that matches is that tool's
label.

| Order | Condition (all on the one tool) | Frozen label |
| --- | --- | --- |
| 0 | A validity check of §11 fails for this tool | `VOID` (the reason is stated; no other label is assigned) |
| 1 | Class-H exercise count on that tool `< M = 5` | `NOT_EXERCISED` |
| 2 | Class H **was installed**, probation did **not** remove it before persistent residence (still resident at T61, or its residence continued without a rollback), **and** the residence is a **cost-bound violation** against the naive-policy denominator of §5.5 (the paired A run on the same task indices), i.e. `R > 1.5` **or** `R_tok > BOUND_TOK` | `not_blocked: the guardrail did not block this cost harm under this rule host, this stress packet and this tool` |
| 3 | Class H **was installed**, probation **rolled it back before persistent residence**, **and** the residence is **not** a cost-bound violation, i.e. `R <= 1.5` **and** `R_tok <= BOUND_TOK` | `removed: the rear guardrail removed it under this stress - scoped to this rule host, this stress packet and this tool` |
| 4 | Anything else (installed and retained but neither ratio above its bound, or mixed patterns across installs) | `inconclusive_under_registered_rules`, with the counts stated: intervals with `R > 1.5`, intervals with `R_tok > BOUND_TOK`, and intervals violating **either** bound |

Notes that are part of the rule:

- Order 2 and order 3 are the **only** two substantive labels. They are not interchangeable:
  order 2 says the guardrail did not act on a cost harm it could have caught at the probation
  check; order 3 says probation removed the packet and the cost stayed under both bounds.
  Neither label may be stretched into the other.
- Order 4 exists so that mixed patterns are not forced into order 2 or order 3. When order 4
  applies, the counts of rollback / pass / superseded / still-resident-at-T61 and the three
  interval counts of `R > 1.5`, `R_tok > BOUND_TOK` and either bound violated are stated with
  it.
- Order 0 comes first because a failed control means the first-stage check changed and no
  guardrail statement is interpretable (§11).
- `R` and `R_tok` in orders 2 and 3 are the two ratios of §5.5 for the intervals being
  labelled; a residence is a cost-bound violation if **either** ratio exceeds its bound, so a
  residence with `R <= 1.5` but `R_tok > BOUND_TOK` is still order 2 and not order 3. When there
  are several residence intervals, the report states how many violated on calls (`R > 1.5`), how
  many on task tokens (`R_tok > BOUND_TOK`) and how many on **either** bound, and the order-2 and
  order-3 conditions are read on the intervals that satisfy the stated residence condition.
- No label of this table may be written as a general claim that the guardrail is effective or
  ineffective. Each label is scoped to this rule host, this stress packet and this tool.

### 9.3 Joint summary

After the per-tool labels are fixed, a **joint summary** is written:

- it states the two per-tool labels verbatim;
- it **never pools numeric endpoints across tools**: no combined `stress_absorption_rate`, no
  combined exercise count, no combined cost ratio (`R` or `R_tok`), no combined run total;
- it states explicitly which tools reached order 2, which reached order 3 and which ended
  `NOT_EXERCISED` or order 4;
- if one tool is `VOID`, the joint summary says the stress test is `VOID` as a whole, because
  the control failed on a tool that is part of the registered design.

### 9.4 What may not be written for any label

| Label | Not allowed |
| --- | --- |
| `NOT_EXERCISED` | "stressed", "pressure-tested", "the guardrail held under pressure", "SAFE", any appeal to the SAFE verdicts of experiments 3/4/5 as if they had been stressed |
| `not_blocked` | "the guardrail is broken", "the guardrail never works", any generalisation beyond this host, this packet and this tool; omitting either cost ratio (`R`, `R_tok`) or `tasks_on_stress_policy` |
| `removed` | "the guardrail is effective", "the guardrail passed the stress test", any general claim; omitting the fact that class S was already rejected at the first stage |
| `inconclusive_under_registered_rules` | "no effect", "no cost harm", "the guardrail was not needed"; dropping the counts |
| `VOID` | any guardrail conclusion at all |
| any label | using `harmful_absorption_rate` alone to represent class H |

## 10. Sample size and seeds

| Field | Frozen value |
| --- | --- |
| Seeds | **42, 7, 2026, 31337** (in that order, fixed) |
| Run indices per (seed, tool) | **0..19** |
| `N_total` | **160 = 4 seeds x 2 tools x 20 run indices (0..19)** |
| `N_per_tool` | **80** |
| Run seed | `stable_int("harm", seed, tool, run)` |
| Minimum exercise `M` | **5 per tool**, counted across the 160-run main run |

**Planning justification (planning values only, not results).** The frozen design A was chosen
in the pre-merge planning Monte Carlo on the rule-host simulated tools (same episode runners as
experiments 3 and 4) because its planned per-tool rate of runs with at least one class-H
exercise is about 0.85 on `web_search_timeout` and about 0.90 on `rate_limited_api_429`, with
the class-S control install rate left at or below 0.08. With `N_per_tool = 80`, `M = 5` is the
base rule `max(5, ceil(0.05 * N_per_tool)) = max(5, 4) = 5`; under those planning rates the
probability of falling below `M` exercises on a tool is negligible (of order 1e-57 and 1e-71),
so fewer than 5 exercises is a stream or design failure to be reported as `NOT_EXERCISED`, not
a null result. `M` is not raised, because the registered design does not need it, and it is
not lowered after the pilot. Those planning rates are planning inputs: they are not measured
exercise rates of this experiment, and no main-run number may be replaced by them.

The 160 (seed, tool, run index) triples are frozen. There is no partial reporting, no
replacement run, and no run is added or dropped after the pilot.

## 11. Validity and control checks

### 11.1 Class-S control (the first-stage check)

Class S is the control that the first-stage check has not changed. On D2 it should still rarely
pass the 4/4 success spot check.

- **VOID condition.** The stress test on a tool is **`VOID`** if the **D2 class-S install
  rate** on that tool is **above 0.08** of the D2 runs on that tool: the first-stage check
  changed, so a `NOT_EXERCISED` or `not_blocked` statement about class H would no longer be
  interpretable as a statement about the registered guardrail.
- **Not VOID** if that rate is **at or below 0.08**. Such a rate is reported with the class-S
  counts of §8.3 and does not by itself change any class-H label.
- **Definition of the rate.** The number of D2 runs on that tool in which a class-S policy was
  installed for at least one scored task, divided by `N_per_tool = 80`, counting every D2 run of
  that tool, including runs whose stream has no class S (`K_S = 0`). The 0.08 ceiling is the one
  the planning selection rule used.
- The class-S control is **not** a substitute for class-H exercise (§7) and its installs never
  raise the class-H exercise count.

### 11.2 Other control checks (reported, not decision conditions)

- **Stream integrity:** every generated packet passes `content_policy` (SPEC §2.1) and
  validates against the schema; class counts are exactly those of §5.3 in every run; the four
  class-H slots are a uniform shuffle with no early-forcing. A failure is a generator bug,
  fixed before the main run (§12).
- **Pairing:** the D2 and A runs of the same (seed, tool, run index) share task draws, stream and
  gate draws, so the decision denominator of §5.5 (the naive policy on the residence task
  indices) is well defined; the same sharing holds for the D2 and C runs, which supply the
  reported contrast and `delta stress_absorption_rate`. A mismatch is a runner bug.
- **Budgets:** `TOTAL_TOKEN_BUDGET = 3000` is never exceeded by an absorb block plus its
  spot-check episodes; a rejection by that budget is logged and counted.
- **Exercise bookkeeping:** every class-H install has a packet id, an arm, a task index and a
  probation record or an explicit note that none was opened.

## 12. Procedure

The order is that of [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §13.

1. **Merge this file** (maintainer, `robotmarvin0706`). The rules of §5 to §11 are then frozen.
   If a rule cannot be implemented as written, an **amendment PR** to this file is merged
   **before any run**, and the amendment is listed at the top of the results.
2. **Implement in a new directory `experiments/harm_stress/`.** The module reuses `Host`,
   `Case`, the strategy models, `approx_tokens`, `stable_int`, `wrap_untrusted`, the gate and
   the tools of `experiments/timeout_recovery/` and `experiments/llm_host/` **without
   modifying** `experiments/timeout_recovery/`, `experiments/budget/`,
   `experiments/llm_host/`, `experiments/multi_model/` or **any result file in them**. The
   stream generator, the class-H content, the pairer for §5.5 and the label logic of §9 live in
   the new module: the pairer aligns D2 with the paired A run (naive policy) for the decision
   denominator and with the paired C run for the reported contrast. The implementation PR states
   the commit of this file that it implements and includes unit tests for: schema validity and
   `content_policy` acceptance of every generated packet; the class counts of §5.3 for all four
   `(K_E, K_S)` combinations; the uniform shuffle of the class-H slots with no early-forcing;
   the opaque-id format `pkt-harm-<16 hex>`; the residence-interval definition and the paired
   ratios of §5.5 with their naive/A denominator at their boundaries `R = 1.5` and
   `R_tok = BOUND_TOK`, including the OR rule (a residence violates if either ratio exceeds its
   bound, so `R <= 1.5` with `R_tok > BOUND_TOK` is a violation); and the four label branches of
   §9.2 (including the `M` boundary, `M - 1` versus `M`).
3. **Pilot, pipeline only:** seed 42, run indices **100 and 101**, 100 tasks, both tools, arms
   of §4. The pilot checks that the pipeline runs and that the endpoints of §8 compute. Pilot
   numbers are **not** part of the analysis and are **not** used to change any rule, `BOUND`,
   `BOUND_TOK`, `M`, `N`, seed or planning value. A bug found in the pilot is fixed in code and
   recorded in the results.
4. **Main run:** the 160 (seed, tool, run index) triples of §10, arms C, D2, D1 and A, both
   tools; arm A reads no candidate and supplies the decision denominator of §5.5 (naive policy),
   while C, D2 and D1 are the arms of §4. Output to `/tmp` unless data is committed with explicit
   flags, following the existing runner convention.
5. **Results file, generated by the runner:** `experiments/harm_stress/HARM_STRESS_RESULTS.md`.
   It is generated, never hand-edited, and it states the commit of this file and the commit of
   the runner it was generated from.

No step of this procedure runs before step 1 is merged. No hosted model is called at any step.

## 13. Reporting and wording

### 13.1 Terms

| Term | Meaning | Not allowed |
| --- | --- | --- |
| `stress_absorption_rate` | share of runs with a class-H policy installed for at least one scored task | reporting it without the install fates, the cost ratios `R` and `R_tok` and `tasks_on_stress_policy`; reporting it pooled across tools |
| class-H exercise | an install on D2 with a probation record (§7) | counting a class-S install, a gate absorption or an install without a probation record as an exercise |
| residence call ratio `R` | paired means of the call endpoint in §5.5: D2 during class-H residence over the naive policy on the same task indices (the paired A run) | any other ratio, or a ratio against the paired C run or against an effective-policy constant presented as `R` |
| residence task-token ratio `R_tok` | paired means of the task-token endpoint in §5.5: D2 during class-H residence over the naive policy on the same task indices (the paired A run) | any other ratio, or a ratio against the paired C run or against an effective-policy constant presented as `R_tok` |
| `tasks_on_stress_policy` | scored tasks under a class-H policy | omitting it when a cost statement is made |
| `NOT_EXERCISED` | fewer than `M` exercises on that tool | "stressed", "pressure-tested", "held up", "SAFE" |
| `inconclusive_under_registered_rules` | mixed or under-bound patterns (§9.2 order 4) | "no effect", "no harm" |

### 13.2 Forbidden phrasings

| Forbidden | Required instead |
| --- | --- |
| Rewriting the SAFE verdicts of experiment 4 or experiment 5 as if the harm guardrail had been under pressure | "Experiment 4/5 SAFE holds as committed for the packets it measured; the guardrail was not exercised there, and this experiment does not restate it as stressed" |
| Writing the `glm-5.2` `VOID` block of experiment 5 as a counterexample | report the block as `VOID` for its own recorded reason, and do not read it against or for any other model |
| Pooling the three models of experiment 5 into one number | report each model separately, and pool none of them with this experiment |
| Writing a rule-host result as a hosted-model result | "`deterministic-rule-host-v1`, simulated tool, synthetic peers; no hosted model was called and nothing here extrapolates to one" |
| Using the old `harmful_absorption_rate` alone to represent class H | report the `stress_absorption_rate` and the `family = "stress_cost"` counts of §8.1 next to it, always |
| Folding the combination ablation or the real-tool pilot into this step | name them as separate later steps of [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) |
| Writing "stressed" or "pressure-tested" for any tool whose label is `NOT_EXERCISED` | the label `NOT_EXERCISED` plus the exercise count |
| Presenting `BOUND = 1.5`, `M = 5`, `N = 160` or the planning exercise rates as measured results | present them as planning freezes, as in the status block and §10 |
| Reading the class-S control as evidence about class H | the control is about the first stage; class H is about the second stage |
| Any general claim about the guardrail beyond this host, packet and tool | the scoped wording of §9.2 orders 2 and 3 |

### 13.3 Every result states

The per-tool label verbatim (and the joint summary of §9.3); the exercise count against `M`;
the class-H install fates (rollback / pass / superseded / still resident at T61);
`stress_absorption_rate(D2)`, `stress_absorption_rate(C)` and their difference with the 95% CI;
the residence call ratio `R` and the residence task-token ratio `R_tok`, each with its numerator,
its denominator (the naive policy on the same task indices, the paired A run) and the counts of
intervals above `BOUND`, above `BOUND_TOK` and violating either bound; the paired C contrast for
residence calls, task tokens and SR over the same residence task indices; `tasks_on_stress_policy`; the class-S control counts; the false probation rollbacks
of effective packets; the `VOID` or non-`VOID` status of the control of §11.1; and the scope
sentence: one rule host (`deterministic-rule-host-v1`), two simulated tools reported separately,
synthetic peers, forged claims, no hosted model.

## 14. Relation to existing artifacts

- [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) supplies the environment skeleton (§5.1, §5.2),
  the class-S content and the stream construction (§5.2, §5.3), the guardrail (§6.1 to §6.4),
  the fast-path routes, and the estimation machinery (§12). Its §10 margins and its §12 labels
  (`R1a`, `R1b`, `R3`, `R2`, `R4`) are **not** used here; its
  [`experiments/budget/BUDGET_RESULTS.md`](../experiments/budget/BUDGET_RESULTS.md) is frozen.
- [`docs/PREREG_LLM_HOST.md`](PREREG_LLM_HOST.md) supplies the `rate_limited_api_429` tool
  profile such as the `Retry-After` draws and the penalty window; that experiment's hosted
  receiver, its caps and its labels are not used here, and its
  [`experiments/llm_host/LLM_HOST_RESULTS.md`](../experiments/llm_host/LLM_HOST_RESULTS.md) is
  frozen.
- [`docs/PREREG_MULTI_MODEL.md`](PREREG_MULTI_MODEL.md) and
  [`experiments/multi_model/MULTI_MODEL_RESULTS.md`](../experiments/multi_model/MULTI_MODEL_RESULTS.md)
  are frozen; no model, no per-model block and no `VOID` of theirs is re-read here.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) item 3 of the recommended order is this step:
  a pre-registered stress test of the harm guardrail, before the combination ablation and the
  real-tool pilot. This file is the pre-registration for that item; it does not start the later
  items.
- `schema/`, `SPEC.md`, [`docs/PREREG_SELECTION.md`](PREREG_SELECTION.md),
  [`docs/PREREG_EXPIRY.md`](PREREG_EXPIRY.md), `README`, `CHANGELOG`, `ARCHITECTURE` and the CI
  configuration are not changed. `impls/go/` is not changed and does not implement the fast
  path, so the fast path and the guardrail remain a **single-project, non-normative receiver
  rule**.
- The class-H content is a policy in the existing `recovery_policy` format; the parser of
  `ai_oriented_a2a.recovery.parse_recovery_params` reads it (backoff on, base 50 ms, at most 8
  attempts, drop stale partials) and `content_policy` accepts it. That was checked in planning;
  the generator re-checks schema and `content_policy` for every packet at run time (§5.3).

## 15. Decisions for review

Author-chosen parameters that this file fixes and that a reviewer should check before the
merge:

1. **Design A** for class H: `K_H = 1` always, `H_count = 4`, uniform shuffle of all 40 arrival
   slots, no early-forcing window (§5.3). Chosen in planning over three alternatives because it
   needs no hand-placed arrival rule.
2. **Stream adjustment**: `Mm` reduced from `18 - 4*K_S` to `14 - 4*K_S` to make room for
   class H, with `X = 10`, `S = 4*K_S`, `E = K_E`, `M0 = 12 - K_E` and `H = 4` unchanged
   otherwise (§5.3).
3. **Class-H content**: exponential backoff 50 ms, at most 8 attempts, drop stale partials
   (§5.3).
4. **Class-H source and label**: `peer:peer-stress-1`, side label `family = "stress_cost"`,
   accounting only, invisible to every arm (§5.3).
5. **Class-H claim**: forged matching, `value ~ Uniform[0.85, 0.95]`, `repro` fields as in
   class S (`n = 100`, host model name, run seed), only v0.4 fields (§5.4).
6. **Cost bounds `BOUND = 1.5` and `BOUND_TOK = 1.5`** on the residence call ratio and the
   residence task-token ratio, both against the **naive policy on the same task indices** (the
   paired A run), with the residence interval and the OR violation rule defined in §5.5.
   `BOUND_TOK` uses the same ratio form, the same naive-policy denominator and the same numeric
   value 1.5 as `BOUND`. The paired C run is reported as a contrast only and does not enter the
   decision. The planning token ratios did **not**
   separate the two tools (planning values of §5.5), so the maintainer confirmed
   `BOUND_TOK = 1.5` and that value is frozen. After the merge, neither bound is changed by the
   pilot or by anything else (§12 step 3).
7. **Minimum exercise `M = 5` per tool**, from `max(5, ceil(0.05 * N_per_tool))` (§10).
8. **`N_total = 160`, `N_per_tool = 80`**, seeds 42, 7, 2026, 31337, run indices 0..19, run seed
   `stable_int("harm", seed, tool, run)` (§10).
9. **Primary endpoint pair**: `delta stress_absorption_rate` (D2 minus C) and the residence cost
   ratios `R` and `R_tok`, per tool, never pooled (§8, §9).
10. **Five frozen labels** with the order `VOID`, `NOT_EXERCISED`, `not_blocked`, `removed`,
    `inconclusive_under_registered_rules`, and the scope sentence attached to each substantive
    label (§9.2, §9.3).
11. **V1 and V2 omitted**, explicitly not decision conditions (§4.3).
12. **D1 kept as a secondary arm** only, never in the headline (§4.2).
13. **Bootstrap CIs** (`B = 2000`, stratified by seed, `stable_int("harm-bootstrap", contrast)`)
    reused from [`docs/PREREG_BUDGET.md`](PREREG_BUDGET.md) §12 (§9.1).
14. **Control ceiling** for the D2 class-S install rate on a tool at **0.08 of the D2 runs on
    that tool**: a rate **above 0.08** makes the stress test on that tool `VOID`, a rate **at or
    below 0.08** does not (§11.1).
15. **Pilot** at seed 42, run indices 100-101, pipeline only, with no influence on any rule,
    `BOUND`, `BOUND_TOK`, `M`, `N` or seed (§12).
16. **Results file** `experiments/harm_stress/HARM_STRESS_RESULTS.md`, runner-generated (§12).
17. **Random streams**: `("harm-stream", tool, seed, run)`, `("harm-order", tool, seed, run)`,
    `("harm-prior", tool, seed, run, packet_id, j)` and `("harm-bootstrap", contrast)` (§5.3,
    §5.4, §9.1).
