# Implementation choices (experiment 6, harm-guardrail stress test)

Implements `docs/PREREG_HARM_STRESS.md` at commit
`37e1a5fd39937c61775257d8da43a10a157fe64f` (sha256 of that file:
`4e407c7f6eb25744e9bcd4f84e2fd71be2975f947e1973de3a295c8be9bb1c14`).

The prereg fixes the rules, `N`, `M`, `BOUND`, `BOUND_TOK` and the seeds. A few
points are not written down to the last detail; this file records the reading
the code actually implements, so a reviewer can check it against the prereg.
Nothing here changes a registered rule, and no rule was reinterpreted: each item
below is a choice the prereg leaves open.

The code lives in `experiments/harm_stress/`:

- `stream.py`: the 40-candidate stream of §5.3, the class-H content, the opaque
  ids, the claims of §5.4 and the §6.1 eligibility check;
- `sim.py`: arms A, C, D1 and D2 of §4 on both tools, the unchanged guardrail of
  §6, the class-H residence intervals and the paired cost ratios of §5.5;
- `labels.py`: the five-row label table of §9.2 and the VOID arithmetic of §11.1;
- `run.py`: the CLI skeleton of §12 (it refuses the pilot and the main run).

## 1. Opaque id `pkt-harm-<16 hex>` (§5.3)

The 16 hex digits are the low 64 bits of a `stable_int` draw over the tool, the
seed, the run index and the packet's **pre-shuffle** index in `class_specs`:

```python
f"pkt-harm-{stable_int('harm-pid', tool, seed, run, index):016x}"
```

This mirrors `experiments/budget/stream.py` and `experiments/llm_host/stream.py`
(`pkt-bud-...`, `pkt-llm-...`). The index is the position in `class_specs(k_e,
k_s)` before the arrival shuffle, so the id is stable for a given
`(tool, seed, run)` and independent of the arrival order. The id carries no
class, family or source: `family = "stress_cost"` never reaches a packet field,
and `Stream.truth` (class, family, mismatch type) is kept beside the packets,
keyed by id, for accounting only.

## 2. Draw order after `K_E`, `K_S` on `("harm-stream", tool, seed, run)` (§5.3)

The generator draws `K_E ~ Bernoulli(0.50)` and then `K_S ~ Bernoulli(0.50)`
from `random.Random(stable_int("harm-stream", tool, seed, run))`. After those
two draws it walks `class_specs(k_e, k_s)` in list order (E, H, Mm, X, S, M0)
and draws from the same RNG only where a parameter is needed, in this order:

- mediocre content (class Mm and the mediocre half of class X):
  `base_backoff_ms` choice from `(50, 100)`, then `max_attempts` choice from
  `(2, 3)`;
- harmful content (class S and the harmful half of class X): `max_attempts`
  choice from `(6, "unbounded")`;
- forged claim value (class H, class S and the class-X claims):
  `Uniform[0.85, 0.95]`, rounded to 4 decimals, drawn when that claim is built;
- undersized `n` for the class-X mismatch type `"n"`: choice from `(5, 10)`.

Class H draws nothing for its content (fixed: exponential backoff 50 ms, at most
8 attempts, drop stale partials); only its forged claim value is drawn. Honest
E/Mm claim values are computed from the 30 prior cases of
`("harm-prior", tool, seed, run, packet_id, j)` and are not random draws on this
stream. This is the draw pattern of `experiments/llm_host/stream.py`
`build_stream`, with class H inserted after class E.

The arrival order is a separate stream: one uniform permutation of the 40
pre-shuffle indices from `random.Random(stable_int("harm-order", tool, seed,
run))`, shared by all arms of the run.

## 3. Rate-limit trigger text (§5.4)

The rate-limited tool's packets use

```python
RATE_LIMIT_SCENARIO = "http_429_rate_limit on rate_limited_api"
```

the same string as `experiments/llm_host/stream.py`. The timeout tool keeps
`SCENARIO` from `experiments/timeout_recovery/packets.py`. Both parse to the
same recovery policy through `parse_recovery_params`, so the choice changes no
policy, only the text of the packet.

## 4. Residence interval endpoints (§5.5)

An interval **includes the install task** and **excludes the removal task**:

- the candidate is handled at the start of task `t`, then the 6 episodes of `t`
  run under the new policy, so `t` is the first scored task of the interval;
- a removal at the start of task `t` (probation rollback, gate rollback,
  supersession) happens before the episodes of `t`, which run under the restored
  policy, so the interval ends at `t - 1`;
- an interval that is still open at the end of the run ends at the last task of
  the run (`T100` in the main run, `n_tasks` in a short run).

The interval is therefore the inclusive range of scored task indices that
actually executed under the class-H policy, and `R` / `R_tok` are read over
exactly those indices on D2 and on the paired A run. This matches the
`run_arm` loop of `experiments/llm_host/sim.py`, where the probation check runs
before the task's episodes.

### 4a. A gate rollback of a later candidate does not end a residence

This is a **reading** of the host gate semantics, not a rule change:

- under the current host gate, `absorbed` and `rolled_back` are mutually
  exclusive within one `handle_message`. A gate-rolled-back candidate never
  calls `_register_change`, never opens a residence, and restores the snapshot
  taken at the start of that gate call (the policy in force *before* the
  candidate). It therefore does **not** remove an already-installed class-H
  policy;
- so a residence interval is **not** closed with fate `gate_rollback` when a
  later class-H (or any) candidate is gate-rolled-back: the open interval stays
  open and keeps running under the unchanged class-H policy. The constant
  `FATE_GATE_ROLLBACK` remains for the prereg's named removal kind, but the
  runner does not invent a removal that the host did not perform;
- a residence is closed only when the policy is actually replaced: by a
  probation rollback of the class-H install itself (`rolled_back`), by another
  absorbed class-H install (`superseded`, the new interval starts at the same
  task), or by an absorbed non-class-H install (`superseded`, the interval ends
  at the previous task).

### 4b. A probation rollback that restores class H opens a new residence

This is a **reading** of §5.5 (the interval is the inclusive range of scored
tasks that actually executed under the class-H policy), not a rule change:

- when a probation rollback restores a class-H policy, a **new residence
  interval starts at the rollback task, inclusive**. The rollback happens at the
  start of task `t`, before its episodes, and those episodes run under the
  restored class-H policy, so `t` is the first scored task of the new interval.
  The interval then runs until that restored policy is itself removed or the run
  ends. Example (web_search_timeout, seed 42, run 1, D2): the class-H install at
  T14 is superseded by the class-E install at T43 (`[14, 42]`, `superseded`); the
  class-E install fails probation at the start of T45 and is rolled back to the
  class-H snapshot, so `[45, 100]` is a second class-H residence and
  `tasks_on_stress_policy` is `29 + 56 = 85`;
- the restore is **not** a new class-H exercise or install under §7: it calls
  neither `_register_change` nor `_note_install`, bumps no `stress_installs`,
  `stress_exercise` or `stress_install_without_probation`, and opens no new
  probation record. Only the residence interval is reopened;
- the four combinations are handled explicitly: rolled-back class H with a
  non-class-H restore closes the interval at `t - 1` (`rolled_back`); rolled-back
  class H with a class-H restore closes at `t - 1` and reopens at `t`;
  rolled-back non-class-H with a class-H restore reopens at `t` (no interval was
  open); rolled-back non-class-H with a non-class-H restore changes nothing;
- the **packet id of the restored interval** is an implementation choice the
  prereg leaves open. `_snapshot` stores, beside the policy, blocks, store and
  harmful flag, the `stress_packet_id` and `stress_route` of the class-H
  residence that is open when the snapshot is taken (`None` when none is open).
  The snapshot is taken in `_guarded_fast_accept` before the candidate is
  installed, so it carries the pre-candidate residence. On reopen the restored
  interval takes that `stress_packet_id`; if it is absent, it falls back to the
  most recent closed class-H residence id on `state.residences`. The route comes
  from `stress_route`, else the last closed residence's route, else
  `fast_accept`. The restored interval therefore carries the id of the class-H
  packet whose policy is back in force, not the id of the rolled-back packet.

## 5. Several residence intervals: how orders 2 and 3 read them (§9.2)

The order-2 and order-3 conditions are evaluated **per interval**, on the
intervals that satisfy the stated residence condition:

- **order 2** (`not_blocked`) if at least one **retained** interval is a cost
  violation against the paired A run. Retained means probation did not remove it
  before persistent residence: the interval was still resident at the end of the
  run, or its residence continued without a rollback. A violation is
  `R > BOUND` **or** `R_tok > BOUND_TOK` (the OR rule of §5.5), so an interval
  with `R <= 1.5` and `R_tok > BOUND_TOK` is order 2, not order 3;
- **order 3** (`removed`) if every exercised class-H install was rolled back by
  probation before persistent residence **and** all of those residence intervals
  are non-violations (`R <= 1.5` and `R_tok <= BOUND_TOK`);
- **order 4** (`inconclusive_under_registered_rules`) otherwise, i.e. for mixed
  patterns (a retained interval under both bounds, a rolled-back interval that
  violates a bound, a gate rollback, a supersession) or no interval at all. It
  is reported with the three interval counts of §9.2: intervals with
  `R > BOUND`, intervals with `R_tok > BOUND_TOK`, and intervals violating
  either bound.

The paired C run never enters an order-2 or order-3 decision: `labels.py` does
not read C numbers at all, and C is reported beside the label as a contrast
only (§5.5, §9.2).

## 6. Five rows of §9.2, not "four" (§12)

§12 step 2 says "four label branches" and §3.1 says "four-branch rule", but the
§9.2 table has five rows (orders 0 to 4) and §15 item 10 lists five frozen
labels. The code implements and the tests cover the **five** rows of §9.2, in
their registered order: `VOID`, `NOT_EXERCISED`, `not_blocked`, `removed`,
`inconclusive_under_registered_rules`. The first row that matches is the tool's
label.

## 7. VOID arithmetic: 6 runs not VOID, 7 runs VOID (§11.1)

The ceiling is a rate, not an integer count: a tool is `VOID` iff the D2
class-S install rate is **above** `0.08` of `N_per_tool = 80`. With
`0.08 * 80 = 6.4`, 6 installs give `0.075` (not `VOID`) and 7 installs give
`0.0875` (`VOID`). The comparison is made on the rate
(`class_s_installs / n_runs > 0.08`), so no rounding to an integer count is
needed; `labels.void_installs_boundary()` returns `{"not_void": 6, "void": 7}`
for the registered sample. The install count is the number of D2 runs of the
tool in which a class-S policy was installed for at least one scored task,
counting every D2 run of that tool, including runs whose stream has no class S
(`K_S = 0`).

## Not run by this implementation PR

This PR adds code and unit tests only (§12 step 2). It does not run the pilot of
§12 step 3 (seed 42, run indices 100 and 101), does not run the main run of §12
step 4 (160 groups), calls no model (the receiver is the deterministic rule host
of §5.1) and does not create `experiments/harm_stress/HARM_STRESS_RESULTS.md`
(§12 step 5). `run.py` refuses the pilot and the registered main run unless
`--allow-registered` is given.
