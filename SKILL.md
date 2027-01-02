---
name: diffsheet
description: Add Diffsheet supervision to an agent project — declare outcome and mandate, emit one compact move per action, gate irreversible steps through a human approval callback, render plain-language sentences with colour chips. Use when a project runs AI agents that spend money, send messages, or take irreversible actions and needs auditable, low-interruption human oversight.
---

# Diffsheet integration skill

Diffsheet is a chess-like scoresheet for agent work. You (the coding agent)
integrate it; the running agent emits moves; the human sees sentences,
never raw notation.

## Rules you must not break

1. **Humans never see raw Diffsheet by default.** Render sentences + chips
   via `render_move` / `rt.rendered()`. The notation line is the audit
   layer, revealed on tap.
2. **Mandate before moves.** Every job declares an Outcome and a Mandate
   (budget, deadline, forbidden verbs, gate verbs/classes) before the
   agent acts. Illegal moves must be rejected before execution, not
   warned about after.
3. **Gate the irreversible.** Consequence class c2/c3, payments, sends and
   deletes pause at a Gate through the host approval callback, with a
   timed-cancel window (default 3s). Never auto-approve.
4. **Evidence is verified or claimed — say which.** `ev:<verifier>` only
   when an independent check happened; otherwise `cl:<source>`.
5. **No covert fields.** Unknown notation fields are parse errors by
   design. Do not smuggle data into comments; comments carry no semantics.
6. **Kill switch always available.** Wire `rt.revoke()` to a user control;
   after revocation no move is legal.
7. **Host owns consequence class.** Declare a verb registry on the
   Mandate (`verbs={"pay-deposit": VerbSpec(2, ("bank",)), ...}`): class
   + effects per verb. The agent's claimed `cls` is advisory; mismatch is
   recorded (`claim:cN`), unregistered verbs default to c2 and gate.
   Never let the running agent edit the registry. No registry = claimed
   class (legacy, weaker) — do not ship that for consequential verbs.
8. **Sign lines when keys exist.** Pass `signing_keys={"ag": key}` to
   `Runtime` (or `sign_score` after the fact); verify persisted scores
   with `verify_signatures`. HMAC is shared-secret authorship, not
   non-repudiation — do not claim otherwise in UI copy. Default hash
   and signature length is 32 hex chars.

## MCP shortcut (no glue code)

To put Diffsheet in front of existing MCP tools, write a small JSON
config (`examples/purchase.json`) and launch
`python3 -m diffsheet --config path/to/config.json`. Point Claude
Desktop or Cursor at that command instead of the upstream server. The
proxy maps tools to verbs, enforces the mandate, and opens a local
approval screen. Do not auto-approve gates.

## Integration steps

1. Install/check out the package; run `python3 examples/purchase_demo.py`
   (real approval screen) or `python3 examples/demo.py` (in-process
   library walkthrough) and the test suite to see the contract.
2. Find where the host agent takes actions. Wrap each action as a
   `ProposedMove(verb, cls, amount, diffs, evidence)` and call
   `rt.execute(...)` **before** performing the side effect. If it raises
   `MandateViolation`, the action does not happen — surface that to the
   agent as a non-existent move, not an error to retry around.
   `GateRejected` means the human said no; stop that branch.
   **v0.2:** a successful `execute` records the move as *proposed*, not
   done. Perform the side effect, then call `rt.done(move)` or
   `rt.fail(move, "reason")`. Do not start the next move until the
   outcome is reported.
3. Implement the approval callback in the host UI: show the rendered
   sentence, chips, amount and cumulative budget; return True/False.
4. Persist `rt.score_text()` per job (`.dsheet`); it is the audit record.
   Validate on read with `parse` + `validate` (hash chain, burn sums).
5. Classify consequence honestly **in the host registry**: c0
   routine/reversible, c1 material, c2 irreversible, c3 prohibited, with
   declared effects per verb. When unsure, classify up — cumulative burn
   escalation is a backstop, not a substitute. Register every verb the
   agent can emit; anything unregistered gates at c2 by design.

## Anti-patterns

- Showing users notation lines, class codes (`c2`), or field sigils.
- Letting the agent set its own consequence class down to dodge a gate
  (use the host verb registry; claimed class is advisory), or splitting
  one spend into many small moves (salami) — the runtime tracks
  cumulative burn and will escalate; do not work around it.
- Writing human summaries with an LLM separately from the record; they
  will drift. Templates only.
