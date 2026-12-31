# Diffsheet

**Supervise AI agents like a chess game.**

A chess-like scoresheet and rulebook for supervising AI agents — agents work silently inside limits you set, and only interrupt you when it truly matters.

> Status: v0.1 draft. Not yet on PyPI — install from source for now.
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
4. Agent paid the deposit. Approved by hu. Verified by bank.  [irreversible:red] [budget 49%:amber] [approved by hu:green] [verified:green]
5. Agent confirmed delivery (date: Fri). Verified by vendor.  [material:amber] [budget 52%:amber] [verified:green]

Diffsheet record (machine/audit layer, hash-chained):
[Diffsheet "0.1"]
[Outcome "outcome@v1 equipment booked by Friday"]
[Mandate "m1@v1 budget<=50000"]
[Actors "hu=principal ag=agent sy=system root=hu"]

1. ag[3]req-quotes vendors+3 amount=500 c0 b+1% B1% cl:self ^e20c47 2. ag[4]recv-quotes quotes:0>3 best=46000 amount=1000 c0 b+2% B3% ev:mail ^d89cd3 3. ag[7]hold-slot slot:open>held amount=2000 c1 b+4% B7% p68% cl:vendor ^7718f4 4. ag[9]pay-deposit+ amount=21000 c2 b+42% B49% G3s=ok:hu ev:bank ^d19c12 5. ag[11]confirm-delivery date=Fri amount=1500 c1 b+3% B52% ev:vendor ^cb0b38 1-0
```

## Quickstart (builder)

Not yet on PyPI. Clone and run:

```bash
git clone https://github.com/EmbraceAIS/diffsheet
cd diffsheet
python3 -m unittest discover -s tests   # 23 tests
python3 examples/demo.py                # vendor-deposit scenario
```

Or paste
this into your coding agent: *"Read SKILL.md in the Diffsheet repo and add
Diffsheet supervision to my project."* The skill file teaches the agent the
integration; you review the diff.

Wire-up is three touchpoints:

```python
from diffsheet import Mandate, ProposedMove, Runtime

mandate = Mandate(budget=50000,
                  gate_verbs=frozenset({"pay-deposit"}),
                  forbidden_verbs=frozenset({"send-email"}))
rt = Runtime("equipment booked by Friday", mandate,
             approval=my_gate_card)          # host-supplied callback
rt.execute(ProposedMove("req-quotes", cls=0, amount=500,
                        evidence=("cl", "self")))   # silent
rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000,
                        evidence=("ev", "bank")))   # pauses at your gate
for r in rt.rendered():                       # sentences + chips for UI
    print(r.sentence, [(c.label, c.colour) for c in r.chips])
print(rt.score_text())                        # hash-chained .dsheet record
```

Forbidden or over-budget moves are rejected **before** execution — illegal
moves don't exist, rather than carrying warnings. Cumulative budget burn is
tracked across moves, so many small routine buys (salami fragmentation)
escalate and eventually gate. `rt.revoke()` is the kill switch.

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
- Renderer templates ship in English only (structure allows localisation).
- Notation open choices: hash length, probability-horizon field,
  branch-semantics field, multi-agent interleaving, binary transport.
- Trademark/domain registration not done. Name collision-checked only
  against obvious package/paper clashes.

## Docs

- `docs/spec-v0.4.md` — the rulebook: primitives, hybrid grammar, invariants.
- `docs/notation.md` — Diffsheet syntax, grammar, token accounting.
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
