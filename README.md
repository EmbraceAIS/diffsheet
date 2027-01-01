# Diffsheet

**Supervise AI agents like a chess game.**

A chess-like scoresheet and rulebook for supervising AI agents — agents work silently inside limits you set, and only interrupt you when it truly matters.

> Status: v0.2 draft (spec v0.5, notation v0.2). Not yet on PyPI — install from source for now.
> Validation so far is synthetic (see Known gaps). Nothing here is a
> hardened security boundary.

## The problem

Software screens were designed for human eyes. AI agents forced through
them take screenshots, click menus, and re-read everything after every
step — slow and expensive in tokens — while humans get pinged for trivia
and dangerous moves slip past quietly.

Diffsheet splits the record from the rendering:

- **Machine layer:** one compact line per agent move (a *Diff*), hash-chained,
  replayable — like a chess scoresheet. A whole job fits in ~170 tokens
  where equivalent JSON takes ~544 and screenshots take thousands
  (measured characters; token counts approximated, screenshot cost assumed).
- **Human layer:** plain-language sentences with colour chips
  (blue routine · amber material · red irreversible · green verified),
  template-generated from the same record so they cannot disagree.
  Humans never read raw notation by default; tap any sentence to see its line.

## What it looks like

You give one instruction: *"Book the equipment by Friday, under 50,000,
ask before paying."* Then silence. The agent requests quotes, holds a slot —
routine moves, no notifications. At the irreversible deposit, one gate card:
**"Pay deposit 21,000?"** Approve, with a 3-second cancel window. Done
notification carries verified evidence, and the full record — including the
backup plan that didn't happen, frozen at its 12% probability — replays
exactly. Run it: `python3 examples/demo.py`. Actual output:

```text
  [GATE] pay-deposit: consequence class c2 requires a gate; budget would reach 49%; 3s cancel window -> approved (fake)
What the human sees (silence until the gate):
1. Agent requested quotes (vendors +3). Claimed by self, not yet verified.  [routine:blue] [budget 1%:amber] [claimed, unverified:amber]
2. Agent received quotes (quotes: 0 to 3) (best: 46000). Verified by mail.  [routine:blue] [budget 3%:amber] [verified:green]
3. Agent held the slot (slot: open to held). Claimed by vendor, not yet verified.  [material:amber] [68% likely:amber] [budget 7%:amber] [claimed, unverified:amber]
4. Agent paid the deposit. Agent claimed routine; host registry class applies. Approved by hu. Verified by bank.  [irreversible:red] [class corrected:amber] [budget 49%:amber] [approved by hu:green] [verified:green]
5. Agent confirmed delivery (date: Fri). Verified by vendor.  [material:amber] [budget 52%:amber] [verified:green]

Diffsheet record (machine/audit layer, hash-chained):
[Diffsheet "0.2"]
[Outcome "outcome@v1 equipment booked by Friday"]
[Mandate "m1@v1 budget<=50000"]
[Actors "hu=principal ag=agent sy=system root=hu"]

1. ag[3]req-quotes vendors+3 amount=500 c0 b+1% B1% cl:self sig:9f462babfee972f64032cf7e6a6b5b22 ^becb5088d6ef979f9c0099d7a8bdf83a 1=ok sig:a6e12374e4eb1a6339a333fc7675dda3 ^2edb84d32fcff98b04ee082bd8690e34 2. ag[4]recv-quotes quotes:0>3 best=46000 amount=1000 c0 fx:mail b+2% B3% ev:mail sig:c9139d644a71a32b1ac2de38bd816123 ^9be2d1837211c27546337c7bfa6463bd 2=ok sig:8a38d20f021f93aa8d6a7e41c6c624d4 ^4e7a9486a85611aae367a2ee35239cf8 3. ag[7]hold-slot slot:open>held amount=2000 c1 fx:vendor b+4% B7% p68% cl:vendor sig:0124f9c45ce7b6e37dfa09bca09b12e9 ^ceb6fcb07b76c4c3faf4b6efc7f4b64b 3=ok sig:62ea7f79aac0a781daea7bd5c6b24313 ^f130ebd3416a9a9bfc0c31db773f2478 4. ag[9]pay-deposit+ amount=21000 c2 claim:c0 fx:bank b+42% B49% G3s=ok:hu ev:bank sig:27d8aecf6c6e01d27200641634e1f5f1 ^b0cea775536deed50d9195c7b68d0cd0 4=ok sig:cb6461c5558d6dc5842884096f2323f8 ^705e2f6530ed3a3fc9c8f0971f19acf4 5. ag[11]confirm-delivery date=Fri amount=1500 c1 fx:vendor b+3% B52% ev:vendor sig:38ecb7442da7f2dbccd440987665202d ^b6a50188de35670040d3996c58d29221 5=ok sig:542d10e217b4fed898a5559361595740 ^ced437e1e37d3ec0a8164269c4802916 1-0 ^a251147c4a3e862e4c81c6f65bb452aa
```

## Quickstart (builder)

Not yet on PyPI. Clone and run:

```bash
git clone https://github.com/EmbraceAIS/diffsheet
cd diffsheet
python3 -m unittest discover -s tests   # 62 tests
python3 examples/demo.py                # vendor-deposit scenario
python3 examples/blood_validator.py examples/transactional.dsheet  # PASS/FAIL
```

Or paste
this into your coding agent: *"Read SKILL.md in the Diffsheet repo and add
Diffsheet supervision to my project."* The skill file teaches the agent the
integration; you review the diff.

Wire-up is three touchpoints:

```python
from diffsheet import Mandate, ProposedMove, Runtime, VerbSpec

# Host verb registry: host owns consequence class + effects, so the
# agent cannot self-classify down to dodge a gate. Unregistered verbs
# default to c2 and gate. (No registry = claimed class, weaker legacy.)
mandate = Mandate(budget=50000,
                  forbidden_verbs=frozenset({"send-email"}),
                  verbs={"req-quotes": VerbSpec(0),
                         "pay-deposit": VerbSpec(2, ("bank",))})
rt = Runtime("equipment booked by Friday", mandate,
             approval=my_gate_card,          # host-supplied callback
             signing_keys={"ag": agent_key}) # optional line signatures
mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500,
                             evidence=("cl", "self")))  # recorded as proposed
# host performs the side effect, then:
rt.done(mv)                                          # or rt.fail(mv, "timeout")
mv = rt.execute(ProposedMove("pay-deposit", cls=0, amount=21000,
                             evidence=("ev", "bank")))  # claimed c0, registry
                                                        # c2: gates anyway,
                                                        # claim:c0 recorded
rt.done(mv)
for r in rt.rendered():                       # sentences + chips for UI
    print(r.sentence, [(c.label, c.colour) for c in r.chips])
print(rt.score_text())                        # hash-chained .dsheet record
```

Forbidden or over-budget moves are rejected **before** execution — illegal
moves don't exist, rather than carrying warnings. If the human revokes
permission or the deadline expires while a gate is waiting, limits are
rechecked after approval returns and the move does not commit. Cumulative
budget burn is tracked across moves, so many small routine buys (salami
fragmentation) escalate and eventually gate. `rt.revoke()` is the kill
switch.

**Breaking change (v0.2):** `execute` authorises a move and records it as
proposed. The host performs the side effect, then calls `done` or `fail`.
A successful `execute` no longer means the move happened.

Consequence class is **host-owned**: with a verb registry the agent's
claimed class is advisory only, a mismatch is recorded on the move
(`claim:c0`) and shown in the rendered sentence, and an unregistered verb
defaults to c2 and gates. A registry is required in spirit for any
consequential verb; without one the runtime falls back to the claimed
class (backward compatible, weaker).

Lines can be **signed** (`signing_keys=` on the runtime, or `sign_score`):
`sig:` is HMAC-SHA256 over the hashed payload + previous hash, verified
with `verify_signatures`. Default hash and signature length is 32 hex
chars (128-bit); `compact_hash` is the 6-char display form. The chain
covers headers, moves, comments, variations, host-reported outcomes and
the result. Honest label: HMAC is shared-secret authorship (key holder
can sign and verify), not non-repudiation — asymmetric Ed25519 actor
keys are the roadmap. Unsigned lines still parse.

## Primitives, and what is deliberately not one

Seven primitives: **Outcome, Mandate, State, Diff, Action, Gate,
Evidence**. Four things reviewers ask about are attributes with
**invariant status**, not separate primitives — enforced, not optional:

- **Actor / authority** — attribute of every Diff/Evidence entry; enforced
  by the identity chain (who acted, under whose mandate, authorised by
  which gate; root-mandate accountability). Load-bearing: if any of the
  four were promoted, this would be first.
- **Time / deadline** — attribute of State, probabilities, mandates and
  approvals; enforced by validity horizons (expired material is
  re-verified or re-gated, never silently used) and mandate deadlines.
- **Revocation** — an operation on Mandate, not a state of the world;
  enforced by the kill switch (always available, effective before the
  next action, recorded as Evidence).
- **Branch / alternative** — a relation between Actions, not a thing
  itself; enforced by ghost variations with declared branch semantics
  and probability-at-collapse retained as Evidence.

## Blood + Diffsheet

[Blood](https://github.com/anomalyco/blood), Anomaly's agent-native
programming language, makes agent *code* safer to write: functions
declare the effects they use (file system, network, clock) and
undeclared access is refused. Diffsheet makes agent *work* safer to
supervise: a mandate declares what an agent may do, illegal moves are
refused before execution, gates interrupt only at irreversible steps,
and every move lands on a replayable scoresheet. Same principle at two
layers — declare capabilities up front, refuse everything else.
`examples/blood_validator.py` is a style-level prototype of that
meeting point: a Diffsheet score validator written in Blood's
typed-effects style, where every function declares its effects and
undeclared access is refused, checking parse/legibility, hash chain,
cumulative burn, gate presence on consequential moves, and signatures.
Honest label: it is Python in Blood's style, not compiled Blood
(pre-alpha; no toolchain required), and Diffsheet has no affiliation
with Anomaly — just a shared conviction that agent-native means
declaring limits before acting, not apologising after.

## User flow

**Builder:** find repo → run demo / paste skill prompt → declare outcome +
mandate per job → agent emits moves → gate callback shows your approval UI →
ship. **End user:** give one instruction with limits → silence → one
interruption at the irreversible step → done, with auditable evidence.

## Known gaps (honesty list)

- Validation is **synthetic only** (seeded-trace simulations, Phase 0/0b).
  No real-trace calibration of probabilities or consequence classes yet.
- Heat bands, error-cost ratios and alert thresholds are **draft starting
  values**, not fitted constants. Gate precision missed its target in
  simulation (prevalence-bound at low thresholds).
- Reference runtime is a spec demonstrator: it enforces mandate checks in
  process, but the host must sandbox real side effects, identity and auth.
- Consequence classification is now **host-registry based** (agent claim
  advisory, mismatch recorded, unknown verb gates at c2) — but registry
  quality is the host's problem: a verb registered too low, or a
  consequential action hidden inside a routine verb, still slips. No
  registry = claimed class, the old weaker behaviour.
- Authorship signing is an **HMAC demonstrator**: shared-secret, so it
  proves "a key holder wrote this", not non-repudiation. Ed25519 actor
  keys, key distribution and revocation are roadmap, not shipped.
- Renderer templates ship in English only (structure allows localisation).
- Notation open choices: probability-horizon field, branch-semantics
  field, multi-agent interleaving, binary transport. Hash length default
  is now 32 hex chars (v0.2); algorithm agility is still open.
- v0.1 example scores (no outcome lines, no hashes) still parse. New
  runtime output is Diffsheet 0.2.
- Trademark/domain registration not done. Name collision-checked only
  against obvious package/paper clashes.

## Docs

- `docs/spec-v0.5.md` — the rulebook: primitives, hybrid grammar, invariants.
- `docs/spec-v0.4.md` — previous draft, kept for history.
- `docs/notation.md` — Diffsheet syntax, grammar, token accounting (v0.2).
- `SKILL.md` — integration instructions for coding agents.
- `examples/*.dsheet` — transactional, monitoring, salami, gate-blunder.

## Licence (draft structure)

Spec/docs under **CC BY 4.0** (cite and build freely). Reference code under
**AGPL-3.0**, with a commercial dual licence available for organisations
that cannot accept AGPL terms. Contributions require a CLA so dual
licensing stays possible. See `LICENSE*` files — draft notices, full texts
to be added at publication. The Diffsheet name is retained by the author;
compatibility claims should not imply endorsement.

## Authorship and history

Diffsheet was designed in Dec '26 by **Sunil Gowthem Kamaraj**
([EmbraceAIS](https://github.com/EmbraceAIS)) — core idea, primitives,
hybrid chess/flowchart grammar, notation and invariants — and published
openly rather than patent-first, in the hope it sets a path others can
build on. If you use it, a citation (see `CITATION.cff`) or a star helps
the record show where it started.
