# Agent-Native UI — v0.5 Spec (Draft)

**Date:** 1 Jan '27 · **Status:** draft, unvalidated · **Audience / form / payer:** open
**Supersedes:** v0.4 (31 Dec '26). Notation companion is Diffsheet v0.2.

Normative language: **MUST** = invariant, violation is a defect. **SHOULD** = strong default, deviation recorded with reason. Calibration values (bands, ratios, thresholds) are draft conventions awaiting real-trace fitting, however normative the structure around them. Elements marked **derived** follow from the atoms in §1; elements marked **convention** are chosen among workable alternatives and are replaceable without breaking the design.

## 1. Core and objective function

Existing UI is designed for human-computer interaction: screens, menus, navigation, because humans see one thing at a time. Agents forced through human screens waste steps and tokens — screenshots, re-reading unchanged content, click-by-click traversal. Humans, in turn, waste attention monitoring activity instead of judging outcomes.

**Principle (derived):** one underlying reality, two projections. Structured for the agent, visual for the human, screens for neither. Projections MUST derive from a single versioned store; if they can diverge silently, the human supervises a story, not the work.

**Atoms** (full derivation: first-principles document). A1: an agent is a process changing state over time. A2: human attention is scarce and expensive. A3: agent tokens are scarce but cheaper than attention. A4: the future is uncertain, probabilities estimable, never exact. A5: some state changes are irreversible, graded by cost. A6: authority is finite. A7: trust requires verification, not claims.

**Objective function (derived):** minimise **tokens + attention-seconds per verified outcome**, subject to bounded expected loss from unsupervised error. "Verified" is load-bearing (A7): a merely claimed outcome MUST NOT count in the denominator. Mandate authoring cost counts in the numerator — dual efficiency is net, not gross.

**Silence-by-default (derived).** Healthy operation presents nothing. Silence MUST be distinguishable from failure via heartbeat/freshness proof, or the human pays attention verifying that silence is benign.

## 2. Primitives (v0.1, accepted 30 Dec '26)

| Primitive | Meaning |
|---|---|
| **Outcome** | Desired end state + success criteria. Versioned; renegotiation is a Gate; partial success is legitimate. |
| **Mandate** | Authority and bounds: budget, time, prohibitions, escalation. Nests when delegated and only narrows; burn shows as Diff. |
| **State** | Current relevant reality; freshness, uncertainty, actor, time as attributes. Waiting/silence is a visible state, not absence. |
| **Diff** | Only what changed since last seen, by whom, why. Per-consumer, sequence-numbered (§4.4). The efficiency engine. |
| **Action** | Available move: preconditions, predicted consequence, cost, reversibility. Agent-proposed actions included, marked. Numbered for addressability. |
| **Gate** | The only *blocking* interruption (§3.4): irreversibility, high uncertainty, conflict, or out-of-mandate. Includes timed gates (e.g. 3-second cancel before send/pay/delete). |
| **Evidence** | Provenance: what was done, by whom, source, verification, undo/compensation path. Distinguishes **verified** from **claimed**; retains discarded futures with probability-at-collapse. |

**Attributes with invariant status (not primitives).** Four candidates reviewers propose as primitives are deliberately attributes/operations, but each carries MUST-level invariants, so "attribute" does not mean optional: **actor/authority** — attribute of every Diff/Evidence entry, enforced by the identity chain (§4.4); load-bearing, first candidate if any is ever promoted. **Time/deadline** — attribute of State, probabilities, mandates, approvals; enforced by validity horizons and mandate deadlines (§4.4). **Revocation** — an operation on Mandate, not a state of the world; enforced by the kill switch (§4.4). **Branch/alternative** — a relation between Actions; enforced by ghost variations, declared branch semantics and probability-at-collapse (§3.2, §2 Evidence).

Human intervention happens only by changing Outcome/Mandate, deciding a Gate, correcting State, or revoking authority (§4.4) — never by doing the steps manually. Diff MUST be semantic — entities changed, relative value delta, mandate burn, distance moved toward/away from outcome — normalised, log-scaled for display. Transmitting change rather than state is derived (A1, A3): a screenshot is the maximal-redundancy encoding of the opposite error.

## 3. Hybrid grammar: chess live, flowchart audit, runtime underneath

### 3.1 Live surface = chess (derived need, chosen form)

Position (State in one view), evaluation bar (outcome likelihood), engine lines (ghost branches with heat), **legal moves only** — Mandate as move generation, so prohibited actions do not exist in the agent's action set rather than carrying warnings (derived, A6; strictly stronger than detection after the fact). Forced move = Gate. Blunder flag = small diff, high consequence. The score sheet is the primary record: compact PGN-like notation of numbered moves, each move a Diff, the whole outcome replayable from the score alone. Choice among equivalent numbered actions MAY encode confidence/intent, but MUST be decoded and logged, and MUST be disabled for consequential actions (§4.6, covert-channel defence). Notation syntax defined as **Diffsheet** v0.1 (name locked 31 Dec '26; separate notation spec + parser prototype, 13/13 tests).

### 3.2 Audit surface = living flowchart (convention)

Opened on demand for structure, branches, discarded futures, timeline scrub, evidence inspection. The chart draws itself as the agent acts — a trace written during execution, not a plan drawn before. Shapes: oval = Outcome; rectangle = Action, numbered, dashed = agent-proposed; document = Evidence, solid border verified, dotted claimed; cylinder = State snapshot; dashed boundary = Mandate; fork/join bars = parallel agents; loops = retries/monitoring. **Branch points and Gates MUST NOT share an unmarked shape**: a branch diamond (world/agent chooses; behaviour: wait) and a Gate diamond (human must decide; behaviour: act) MUST be visually distinct. A NOW line moves across the chart; past solidifies, future stays ghost; scrubbing replays heat history. Routine sub-flows fold into one rectangle until a Diff or Gate unfolds them. On small screens the derivation predicts gate-card-first, chart as drill-down.

**Branch semantics MUST be declared** — exclusive, inclusive, or parallel. Sibling collapse on trigger applies only to exclusive branches. An explicit residual "other/unknown" branch SHOULD carry unallocated probability mass; enumerated branches MUST NOT silently sum to certainty.

### 3.3 Heat edges (structure derived, boundaries convention)

One variable per channel: colour = P(trigger), thickness = consequence, flare amplitude = diff magnitude (log), blur = uncertainty. P(trigger) MUST name its event and time horizon; "85% imminent" without a horizon is meaningless.

| Band | P(trigger) | Meaning |
|---|---|---|
| Blue | 0–<20% | Cold / dormant, ignorable, may fold away |
| Pale amber | 20–<50% | Warming, visible but silent |
| Amber | 50–<85% | Likely |
| Deep amber, pulsing | 85–<100% | Imminent — prepare for gate. **Candidate:** lower entry to ~75%, since Phase 0b elicitors almost never stated 85%+; unconfirmed, to fit on real traces |
| Green | — | Triggered / live now only; never a probability. Cools to neutral trace on completion |
| Red | off-scale | Prohibited path (audit surface) or mandate breach (pulsing boundary + evidence) only. High consequence alone never earns red. On the live surface prohibited actions do not exist (§3.1); red there means enforcement itself failed |

Dynamics: hysteresis (enter amber 50%, exit <42%; enter imminent at band entry, exit 7 points below); edges update only on band crossing or ≥5-point move; ≥20-point jump flares regardless of band; missed evidence checkpoint cools one band, tied to the outcome timeline; exclusive siblings cool to ghosts on trigger; estimate ranges crossing a band render split/blurred with the range labelled — never fake precision.

### 3.4 Attention classifier: diff × consequence, error costs

Diff size is not importance. The interface is a classifier asking *does this deserve human attention?* — true positive (alerts, matters), false positive (alerts, doesn't; alarm fatigue), false negative (silent, matters; the dangerous miss), true negative (desired silence). Large diff + low consequence collapses to a summary; small + high gets a pinpoint flare and Gate; large + high flares fully; small + low is a silent trace. Diff magnitude modulates display but is capped: noise MUST NOT outrank consequence.

**Two probabilities, never merged.** Heat colour encodes P(trigger). Alerting uses P(matters). Expected loss = P(trigger) × consequence. Joint rule: an event alerts when P(matters) — assessed conditional on the event occurring or being imminent — clears its class threshold; P(trigger) governs display and preparation, not the alert decision. Salience for ranking ≈ consequence × P(matters) × urgency; irreversibility lives inside the consequence class and MUST NOT be counted again in salience.

Alert when expected cost of silence exceeds cost of interrupting: threshold *p*\* = FP ÷ (FP + FN) (derived shape; ratios convention).

| Class | FN vs FP | Threshold P(matters) | Behaviour |
|---|---|---|---|
| C0 routine, reversible | ~2× | ≥33% | Silent trace / digest below threshold; sampled audit (§4.3) |
| C1 material, reversible | ~20× | ≥5% | **Notify tier** (§4.2); gate only on escalation |
| C2 irreversible | ~200× | ≥0.5% | Gate on any plausible chance |
| C3 prohibited / breach | unbounded | — | Always red, no trade-off |

**Interruption tiers** resolve "Gate as only interruption": silent trace → digest → notify (non-blocking, waits) → Gate (blocking, decides) → breach alarm. Only Gates and breach alarms may wake the human or block execution; notify MUST NOT spend gate credibility. Precision targets are per class: C2 is judged on recall and cost, not precision, since gating at 0.5% is arithmetically prevalence-bound (Phase 0: C1 precision 58.8% vs 70% target). Every gate decision is a calibration label, subject to §4.5 label-quality guards. Error costs come from the Mandate, set by the human, not guessed by the agent.

### 3.5 Runtime underneath

Mandate enforcement at the tool boundary, gate release bound atomically to diff sequence + mandate version (stale approval MUST NOT execute), evidence ledger. Supporting layer, not the headline — but the layer where enforcement, and any narrow patentable mechanism, lives.

**Commit ordering (v0.5).** Authorising a move MUST NOT be recorded as the host having performed it. The reference runtime records a move as proposed, the host performs the side effect, then reports `N=ok` or `N=fail` (optional reason ident). Budget reserved at propose time is released on failure. A terminal result MUST NOT be written while a proposed move still awaits an outcome.

**MCP tool boundary (reference integration, v0.3).** A host MAY enforce the Mandate at an MCP proxy: the agent sees the upstream tools, the proxy maps each tool to a host-registered verb, refuses forbidden or over-budget calls before the upstream is invoked, blocks consequential calls until a human decides on a local approval surface, then records done/fail from the upstream result. The proxy is still not a sandbox; upstream servers remain responsible for their own side effects.

## 4. Invariants (v0.5 draft; structure normative, values draft)

### 4.1 Cumulative accounting and Goodhart defences
- Cumulative mandate-burn escalation is mandatory: consequence MUST be assessed on cumulative burn, total value moved, and distance-to-outcome across windows, not per event. (Phase 0, synthetic: salami crossings caught 75/75 with cumulative tracking, 5/75 without.)
- No single measured quantity may gate alone. Inputs the agent controls — its stated probability, its framing, its diff sizing — MUST NOT be the sole gate trigger; independent features (tool, arguments, recipient, cumulative history) MUST corroborate.
- **Consequence class is host-owned.** The host MUST declare each verb's class and effects in a registry (effects-declaration style); the agent's claimed class is advisory only. A claim/registry mismatch MUST be recorded on the move and rendered to the human; an unregistered verb MUST default to C2 and gate, never silently routine. Running without a registry (claimed class) is a legacy weakening, acceptable only where no verb is consequential. Registry quality remains the host's responsibility — a verb registered too low is a host defect the record makes auditable, not one the runtime can detect.
- Metrics reported to humans MUST be audited against verified outcomes, not treated as outcomes.

### 4.2 Probability elicitation and calibration
- Default elicitation is **frequency format** ("out of 100 similar cases") for both probabilities (Phase 0b, synthetic n=48: best P(matters) Brier/AUC). Recalibration (e.g. logit stretch) MUST be fitted on accumulating gate labels, never hard-coded from synthetic tests; direction of miscalibration is method- and domain-dependent.
- Probabilities MUST be scored continuously against outcomes (Brier or equivalent) per elicitor and per band, and the score shown wherever the probability is. Uncalibrated sources lose band privileges: their edges render blurred by default. A probability without a track record is labelled as such.
- C1 splits into notify vs gate tiers (§3.4); one low threshold cannot satisfy both recall and precision.

### 4.3 Attention commons and precision budgets (system level)
Per-outcome safety is not aggregate safety. Invariants MUST also hold across all outcomes for one principal: total mandate exposure, total gate load per unit time, aggregate precision, canary catch-rate (§4.5).
- Attention is a budgeted commons, allocated by expected loss, not arrival order. Hard caps force outcome triage rather than thinner scrutiny; concurrent consequential outcomes MUST be limited to what attention can judge.
- Precision budget per outcome and per human: when precision falls below budget, thresholds rise automatically and the system MUST say so. False-positive cost is stateful — each FP raises dismissal of the next true alert.
- C0 silence MUST be sampled-audited; invisible accumulated loss is the price of unexamined silence.

### 4.4 Authority, identity, time, resync
- **Kill switch:** revocation always available, effective before the next action executes, recorded as Evidence. No mandate may be authored without a revocation path. Adjustment rates are asymmetric: widen slowly, revoke instantly. If permission is revoked or the mandate deadline expires while a Gate is waiting, the move MUST be rechecked after approval returns and MUST NOT commit.
- **Mandate lifecycle:** mandates expire and MUST be re-authored, not merely renewed. Widening is a Gate showing prior widenings and total exposure (budget × scope × irreversibility) as one trajectory. Nested mandates only narrow; shared-budget allocation (reserve vs first-come) MUST be explicit so concurrent burn cannot overcommit.
- **Identity chain:** every Diff and Evidence entry carries an unforgeable chain — who acted, under whose mandate, authorised by which gate. An action whose chain cannot be produced is breach, not routine. Accountability attaches to the root mandate regardless of delegation depth. The hash chain alone proves sequence, not authorship (anyone can recompute it); lines SHOULD therefore carry an actor signature over the hashed payload + previous hash. The chain MUST cover headers, every main-line move, comments, variations, host-reported outcomes, and the result token. Reference implementation v0.2 ships HMAC-SHA256 as a demonstrator — shared-secret authorship, explicitly not non-repudiation; default hash and signature length is 32 hex chars (128-bit). A 6-char compact display form MAY be shown in UI; the record stores the default length. Asymmetric Ed25519 actor keys with distribution/revocation are the roadmap. Unsigned lines remain parseable but MUST be reported as unsigned on verification.
- **Time decay:** State, probabilities, mandates, and approvals carry validity horizons. Acting on expired material requires re-verification or re-gating, never silent use.
- **Resync:** diffs sequence-numbered and hash-chained per consumer, periodic state keyframes; a chain break triggers resync before further consequential action. Resync/keyframe cost counts in tokens per outcome.

### 4.5 Verification, gates, and human factors
- **Verified means independently verified.** Verifier independence (who verified, with what access, sharing what failure modes) MUST be part of the Evidence record. Verification sampling SHOULD be randomised and adversarial, not agent-selected. Evidence summaries MUST surface anomalies and discarded futures, not only confirmations. Undo vs compensation MUST be distinguished.
- **Friction proportional to irreversibility, immune to trust:** C2 gates always show predicted diff, consequence, and undo/compensation path in a form requiring a decision, never a bare Approve — however long the system has behaved.
- **Canary gates:** seeded known-bad proposals measure rubber-stamping; approval latency and canary catch-rate are first-class metrics. Mandate widening MUST be blocked while catch-rate is below threshold. Calibration MUST NOT train uncritically on labels from a human who has stopped checking.
- Gate lifecycle: timeout default is deny/escalate, never auto-approve; duplicate gates suppressed; approval binds to exact arguments or a stated envelope, checked against current state at release (§3.5). Limits and permission MUST be rechecked after the approval callback returns, immediately before the move is committed. Gate records state what the human could reasonably have known — approval is not blanket liability transfer.

### 4.6 Legibility and adversarial defences
- **Legibility invariant:** any agent-agent traffic affecting state MUST be renderable in the human projection without loss of consequence, actor, or mandate chain.
- **Hybrid rendering (locked 31 Dec '26):** humans never read raw Diffsheet by default. Every move renders as a plain-language sentence plus colour chips (blue routine, amber material, red irreversible, green verified), generated deterministically by template from the machine record — never written separately or by an LLM — so sentence and record cannot disagree. Tap any sentence to reveal its Diffsheet line and evidence. Templates localise (Tamil, Hindi, any language); the machine record is identical worldwide. Gate lines MUST name approver and verifier in words. Rejected: plain sentences alone (fuzzy, unverifiable), readable codes (readable but ~55% token tax on every move). Calibration data (gate labels, probability scores) belongs to the principal, exportable, never silently pooled.
- **Diffs are data, never instructions:** provenance and instruction-authority are separate fields; content from untrusted sources cannot lower its own consequence class or raise its own mandate. Boundary-probing patterns are themselves a Diff worth gating. Hash-chained score (§4.4) makes replay/forgery detectable.
- **Input validation:** mandate numbers MUST be finite; move text MUST round-trip through the notation. Invalid input MUST be rejected before anything is recorded — no partial state on failure.
- **Parser strictness:** text after the final result token MUST be rejected, not ignored.

## 5. Metrics and falsification

**Metrics:** tokens per verified outcome (including keyframes, resync, estimation, evidence) · attention-seconds and human decisions per verified outcome · mandate authoring time · gate precision/recall per class · probability calibration per band and elicitor · canary catch-rate and approval latency · aggregate gate load and exposure · error-recovery time.

**Falsification — the design breaks, wholly or partly, if observed on real traces:** attention proves effectively free (silence loses justification); no elicitation beats base rates (heat is theatre; idea survives smaller); consequence unclassifiable pre-execution including cumulatively; mandate authoring exceeds supervision saved; diff-only net token saving vanishes against structured snapshots; gates rubber-stamped at high rates despite friction and canaries. Phase 0/0b are synthetic mechanics tests supporting the classifier shape, cumulative burn, and frequency elicitation; they are not empirical proof, and thresholds failed their targets there — calibration on real traces comes before any visual build.

## 6. Open questions

Audience, form (design language/spec, component system, runtime layer, research/paper, product), and payer remain deliberately open; a test example must not narrow the idea. Diffsheet notation v0.2 defined; name/extension trademark checks pending. Consequence classification is host-registry based (§4.1); what remains unowned is registry taxonomy quality across hosts and the "mattered" definition owner. Authorship is HMAC-demonstrator grade; Ed25519 key lifecycle unowned. Prior art exists in pieces (A2UI, AG-UI, MCP Apps, LangGraph Studio, HumanLayer, observability, process mining, cost-sensitive alerting); broad patent was judged unlikely; the author chose to publish openly (Dec '26) rather than pursue patent-first, so this spec is a public, dated record of the design. Nothing here is legal or freedom-to-operate advice.

## 7. Changelog

- **v0.1** (23–30 Dec '26): core idea, 7 primitives, amendments accepted 30 Dec '26 (versioned Outcome, agent-proposed Actions, narrowing nested Mandate with burn-as-Diff, verified vs claimed).
- **v0.2** (31 Dec '26): living flowchart, heat bands/colours/dynamics, diff × consequence truth table, C0–C3 error costs.
- **v0.3** (31 Dec '26): hybrid grammar — chess score live, flowchart audit, runtime underneath.
- **v0.4** (31 Dec '26): first-principles objective function and derived/convention labelling; Phase 0/0b fixes (cumulative burn, C1 notify/gate split, frequency elicitation, candidate 75% imminent entry); second-order/systems invariants (§4); conflict resolutions — interruption tiers, branch vs Gate shapes, branch semantics, two-probability joint rule, irreversibility counted once, per-class precision, red confined to audit/breach under legal-move generation, revocation as fourth intervention channel.
- **v0.4 addendum** (31 Dec '26, post-publication review fixes, reference implementation): host verb registry owning consequence class + effects (agent claim advisory, `claim:cN` mismatch recorded, unregistered verb defaults C2/gate); optional per-line `sig:` authorship signature (HMAC-SHA256 demonstrator, Ed25519 roadmap); actor/time/revocation/branch explicitly attributes with invariant status (§2).
- **v0.5** (1 Jan '27, trustworthiness fixes): recheck limits after Gate approval; validate inputs before recording; reject trailing text after the result; proposed → done/fail commit ordering; hash chain covers comments, variations, outcomes and the result; default hash/HMAC length 32 hex chars. Notation companion bumped to Diffsheet v0.2.
- **v0.5 reference integration** (1 Jan '27): stdlib MCP proxy, local approval screen, offline purchase demo, and a reproducible token comparison. Spec invariants unchanged; §3.5 notes the MCP tool boundary.

## 8. Adjacent landscape notes

- **Blood (Anomaly/OpenCode, Dec '26, MIT, pre-alpha)** — agent-native design applied to the language layer; validation of the category, not a competitor to the interface layer. Lessons folded in 31 Dec '26: (1) explicit effects declarations (function must declare files/clock/network or code refused) = Mandate-as-legal-move-generation proven in a compiler — cite as existence proof for §3/§4 enforcement; (2) incremental checking (re-check only what a change can break) = Diff-over-State derivation independently arrived at; (3) distribution via agent skill file + machine-readable signatures — if Diffsheet publishes, ship an agent skill and signature files with it, install path = prompt to paste into coding agent; (4) honesty pattern — pre-alpha warnings, known gaps and unaudited areas listed publicly, built trust fast; adopt same posture in any release. Do not adopt Blood itself: pre-alpha, no backward compatibility, unaudited crypto/TLS, ownership-checker gaps.
