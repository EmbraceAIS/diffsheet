# Diffsheet

**Set the limits once. Read exactly what the agent did.**

Diffsheet aims to be a simple, readable scoresheet for small teams
supervising AI agents. You write one rule file (budget, deadline,
forbidden actions). The agent works inside those limits. Routine moves
stay quiet. Risky or irreversible moves routed through Diffsheet are
blocked or held for a human. Every recorded move becomes one compact
line, then a plain-English sentence.

The same rule file and the same record work in both editions:

- **Classic** sits in front of MCP tools.
- **Sandbox** sits inside a Code Mode isolate, so a payment buried in a
  generated script still hits the same checks.

> Status: Diffsheet Classic 0.2.0 draft (spec v0.5, notation v0.2),
> plus an unpublished Sandbox edition for Code Mode agents.
> Not published to PyPI or npm. Validation so far is synthetic (see Known gaps).
> The hash-chained log is tamper-evident, not tamper-proof. The Sandbox
> isolate is not formally verified.

## How to read the work

Chess-style notation is the machine record. Humans read the rendering:

- **Record:** one compact line per move (a *Diff*), hash-chained and
  replayable. A later edit of a sealed line breaks the chain.
- **Sentences:** plain language plus colour chips
  (blue routine · amber material · red irreversible · green verified),
  generated from that same record. Tap a sentence to see its line.

Moves that never go through Diffsheet are outside this record. Moves that
do go through it are blocked, held for approval, or written down.

## What it looks like

You give one instruction: *"Book the equipment by Friday, under 50,000,
ask before paying."* Then silence. The agent requests quotes, holds a slot —
routine moves, no notifications. At the irreversible deposit, one gate card:
**"Pay deposit 21,000?"** Approve, with a 3-second cancel window. Done
notification carries verified evidence, and the full record — including the
backup plan that didn't happen, frozen at its 12% probability — replays
exactly. The in-process library walkthrough is `python3 examples/demo.py`
(it still uses a fake approval callback so the script can finish unattended).
The real flow, with an MCP proxy and a blocking approval screen, is
`python3 examples/purchase_demo.py`. Library walkthrough output:

```text
  [GATE] pay-deposit: consequence class c2 requires a gate; budget would reach 49%; 3s cancel window -> approved (fake)
What the human sees (silence until the gate):
1. Agent requested quotes (vendors +3). Claimed by self, not yet verified.  [routine:blue] [budget 1%:amber] [claimed, unverified:amber]
2. Agent received quotes (quotes: 0 to 3) (best: 46000). Verified by mail.  [routine:blue] [budget 3%:amber] [verified:green]
3. Agent held the slot (slot: open to held). Claimed by vendor, not yet verified.  [material:amber] [68% likely:amber] [budget 7%:amber] [claimed, unverified:amber]
4. Agent paid the deposit. Agent claimed routine; host registry class applies. Approved by You. Verified by bank.  [irreversible:red] [class corrected:amber] [budget 49%:amber] [approved by You:green] [verified:green]
5. Agent confirmed delivery (date: Fri). Verified by vendor.  [material:amber] [budget 52%:amber] [verified:green]

Diffsheet record (machine/audit layer, hash-chained):
[Diffsheet "0.2"]
[Outcome "outcome@v1 equipment booked by Friday"]
[Mandate "m1@v1 budget<=50000"]
[Actors "hu=principal ag=agent sy=system root=hu"]

1. ag[3]req-quotes vendors+3 amount=500 c0 b+1% B1% cl:self sig:9f462babfee972f64032cf7e6a6b5b22 ^becb5088d6ef979f9c0099d7a8bdf83a 1=ok sig:a6e12374e4eb1a6339a333fc7675dda3 ^2edb84d32fcff98b04ee082bd8690e34 2. ag[4]recv-quotes quotes:0>3 best=46000 amount=1000 c0 fx:mail b+2% B3% ev:mail sig:c9139d644a71a32b1ac2de38bd816123 ^9be2d1837211c27546337c7bfa6463bd 2=ok sig:8a38d20f021f93aa8d6a7e41c6c624d4 ^4e7a9486a85611aae367a2ee35239cf8 3. ag[7]hold-slot slot:open>held amount=2000 c1 fx:vendor b+4% B7% p68% cl:vendor sig:0124f9c45ce7b6e37dfa09bca09b12e9 ^ceb6fcb07b76c4c3faf4b6efc7f4b64b 3=ok sig:62ea7f79aac0a781daea7bd5c6b24313 ^f130ebd3416a9a9bfc0c31db773f2478 4. ag[9]pay-deposit+ amount=21000 c2 claim:c0 fx:bank b+42% B49% G3s=ok:hu ev:bank sig:27d8aecf6c6e01d27200641634e1f5f1 ^b0cea775536deed50d9195c7b68d0cd0 4=ok sig:cb6461c5558d6dc5842884096f2323f8 ^705e2f6530ed3a3fc9c8f0971f19acf4 5. ag[11]confirm-delivery date=Fri amount=1500 c1 fx:vendor b+3% B52% ev:vendor sig:38ecb7442da7f2dbccd440987665202d ^b6a50188de35670040d3996c58d29221 5=ok sig:542d10e217b4fed898a5559361595740 ^ced437e1e37d3ec0a8164269c4802916 1-0 ^a251147c4a3e862e4c81c6f65bb452aa
```

## 5-minute quickstart (Classic)

Diffsheet Classic is an MCP server that sits between an agent and its
real MCP servers. Small teams point Claude Desktop or Cursor at
Diffsheet; Diffsheet talks to the upstream tools.

```bash
git clone https://github.com/EmbraceAIS/diffsheet
cd diffsheet
python3 -m pip install .
# or, from a built wheel: python3 -m pip install dist/diffsheet-0.2.0-*.whl
```

1. Copy `examples/purchase.json` and point `upstreams` at your servers
   (stdio `command`/`args`, or `url` for Streamable HTTP). Put tokens in
   the environment, never in the file:

```json
{
  "name": "remote",
  "url": "https://mcp.example.com/mcp",
  "transport": "streamable-http",
  "bearer_env": "MY_MCP_TOKEN"
}
```

2. List every tool you are willing to treat as routine under `tools`.
   Anything not listed asks a human. Wildcards such as `list_*` work.

3. Start a local check:

```bash
python3 examples/purchase_demo.py
```

Open the URL it prints. Routine quotes pass silently. The ₹46,000
payment waits on that page.

4. Connect the client. Use absolute paths.

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "diffsheet": {
      "command": "diffsheet",
      "args": ["--config", "/absolute/path/to/purchase.json"]
    }
  }
}
```

Cursor (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "diffsheet": {
      "command": "diffsheet",
      "args": ["--config", "/absolute/path/to/purchase.json"]
    }
  }
}
```

If `diffsheet` is not on the GUI app's PATH, use
`"command": "python3"` and `"args": ["-m", "diffsheet", "--config", "..."]`.
Restart the client. The approval page stays on `127.0.0.1`.

Also useful:

```bash
python3 -m unittest discover -s tests
python3 examples/token_compare.py
python3 examples/demo.py
```

## Sandbox edition (Code Mode)

Classic sits in front of MCP tool calls. Code Mode agents write one
script that runs in an isolate, so a proxy that only sees
`execute(code)` cannot gate a payment buried in that script.
`packages/diffsheet-sandbox` puts Diffsheet inside the isolate: the
script receives capability objects, each call is checked, and a gated
`await payments.pay(...)` pauses until a human decides.

```bash
cd packages/diffsheet-sandbox
npm install
npm test
npm run demo
```

The purchase task is the same as Classic. Details, security limits,
conformance notes, and the Classic vs Sandbox token comparison are in
`packages/diffsheet-sandbox/README.md`.

`purchase_demo.py` starts a mock suppliers MCP server, puts the Diffsheet
proxy in front of it, and runs a scripted agent: list suppliers, gather
quotes, hold a Friday slot, refuse a forbidden email, refuse a ₹52,000
payment over the ₹50,000 budget, then pause on the ₹46,000 payment until
you approve or reject it on the local page. The first delivery confirm
fails with `timeout` and is recorded as failed. Open the URL the demo
prints, including the session token (`http://127.0.0.1:8765/?t=...`). Nothing is auto-approved. See [SECURITY.md](SECURITY.md).
`--terminal` uses a `y/N` prompt instead. `--ci` is only for automated
tests: it clicks Approve through the same HTTP API the page uses, and
only after the gate is actually pending.

### Put Diffsheet in front of existing MCP tools

No glue code in the agent. Write a small JSON config (see
`examples/purchase.json`) and start the proxy:

```bash
python3 -m diffsheet --config examples/purchase.json
# or, after pip install: diffsheet-mcp --config examples/purchase.json
```

The proxy is an MCP server on stdio. It launches the upstream server(s)
named in the config, republishes their tools, and applies the mandate
before any upstream call. Routine tools pass silently. Forbidden or
over-budget calls return a clear refusal and never reach the upstream.
A gated call waits on the approval screen. After the upstream returns,
the proxy records `N=ok` or `N=fail:reason`.

The core library and Classic MCP proxy are standard-library only:
stdio, Streamable HTTP, and legacy HTTP+SSE. No MCP SDK is required.
`pip install diffsheet[mcp]` is a stable extra name and currently
installs no extra packages. `pip install diffsheet[tokens]` adds
`tiktoken` for the comparison script.

Remote example:

```json
{
  "name": "remote",
  "url": "https://mcp.example.com/mcp",
  "transport": "auto",
  "bearer_env": "MY_MCP_TOKEN",
  "headers_env": {"X-Api-Key": "MY_MCP_API_KEY"}
}
```

`transport` may be `auto`, `streamable-http`, or `sse`. Inline
`headers` with secret values are rejected. Session files land in
`session_dir` (default `.diffsheet/<config-stem>/` next to the config)
and a restart resumes spent budget and the hash chain.

Config shape:

```json
{
  "outcome": "equipment booked within budget by the deadline",
  "mandate": {
    "budget": 50000,
    "deadline_s": 86400,
    "forbidden_verbs": ["send-email"],
    "gate_verbs": ["pay"],
    "verbs": {
      "list-suppliers": {"cls": 0},
      "pay": {"cls": 2, "effects": ["bank"]}
    }
  },
  "tools": {
    "pay": {"verb": "pay", "amount_arg": "amount", "evidence": ["ev", "bank"]}
  },
  "upstreams": [
    {"name": "suppliers", "command": "python3", "args": ["mock_suppliers.py"]}
  ],
  "approval": {"mode": "web", "host": "127.0.0.1", "port": 8765}
}
```

`amount_arg` names the tool argument that spends budget. `verbs` is the
host registry: class and effects are not taken from the agent. Tools
not mentioned in `tools` (exact name or wildcard) are gated by default
and ask a human before the upstream is called.

### Connect Claude Desktop or Cursor

Point the client at the proxy, not the upstream server. Use absolute
paths.

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "diffsheet-suppliers": {
      "command": "python3",
      "args": ["-m", "diffsheet", "--config", "/absolute/path/to/purchase.json"]
    }
  }
}
```

Cursor (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "diffsheet-suppliers": {
      "command": "python3",
      "args": ["-m", "diffsheet", "--config", "/absolute/path/to/purchase.json"]
    }
  }
}
```

Restart the client after editing. The approval page stays on loopback.
If the browser cannot open, rerun with `"approval": {"mode": "terminal"}`
or `--approval terminal`.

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

Forbidden or over-budget moves routed through Diffsheet are blocked
before execution. If the human revokes permission or the deadline expires
while a gate is waiting, limits are rechecked after approval returns and
the move does not commit. Cumulative budget burn is tracked across moves,
so many small routine buys (salami fragmentation) escalate and eventually
gate. `rt.revoke()` is the kill switch.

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
supervise: a mandate declares what an agent may do, moves routed through
Diffsheet are blocked or held before they run, gates interrupt at
irreversible steps, and every recorded move lands on a replayable
scoresheet. Same principle at two layers — declare capabilities up front,
then refuse what the mandate does not allow.
`examples/blood_validator.py` is a style-level prototype of that
meeting point: a Diffsheet score validator written in Blood's
typed-effects style, where every function declares its effects and
undeclared access is refused, checking parse/legibility, hash chain,
cumulative burn, gate presence on consequential moves, and signatures.
Honest label: it is Python in Blood's style, not compiled Blood
(pre-alpha; no toolchain required), and Diffsheet has no affiliation
with Anomaly — just a shared conviction that agent-native means
declaring limits before acting, not apologising after.

<!-- diffsheet-blood start -->
`packages/diffsheet-blood` is an experimental TypeScript preflight
checker. It reads real Blood `needs` / `fails` declarations (Blood
0.0.30) and tests them against the same mandate JSON Classic uses,
before any Blood line runs. Allowed, needs-approval, or reject.
It is an early filter, not a security boundary, and it is not
affiliated with Blood or Anomaly. See that package's README.
<!-- diffsheet-blood end -->

## User flow

**Builder:** find repo → run the purchase demo / paste skill prompt →
write a mandate config or declare outcome + mandate in code → put the
MCP proxy in front of existing tools, or emit moves from your own agent →
the local approval screen is the gate → ship. **End user:** give one
instruction with limits → silence → one interruption at the irreversible
step → done, with auditable evidence.

## Related work

Diffsheet is a supervision scoresheet. Nearby work covers adjacent
layers; interoperability with those layers is planned, not shipped:

- **Google AP2** (Agent Payments Protocol) uses signed Checkout and
  Payment Mandates to authorize agent purchases. A later adapter could
  map an AP2 mandate onto a Diffsheet rule file.
  https://ap2-protocol.org/
- **OpenTelemetry** GenAI conventions record agent and tool spans for
  observability. A later exporter could emit Diffsheet moves as spans
  without replacing the scoresheet.
  https://opentelemetry.io/docs/specs/semconv/gen-ai/
- **IETF Internet-Drafts** for agent audit trails, including
  [VOLT](https://datatracker.ietf.org/doc/draft-cowles-volt/) and
  [Agent Audit Trail](https://datatracker.ietf.org/doc/draft-sharif-agent-audit-trail/),
  describe tamper-evident record formats. Diffsheet's hash chain is in
  that family; it does not implement those drafts today.
- **Microsoft Agent Governance Toolkit** is related runtime governance:
  policy checks, identity, sandboxing, and audit around agent actions.
  https://github.com/microsoft/agent-governance-toolkit

## Token comparison

Token counts are not the headline. They are measured notes for this
demo. Run `python3 examples/token_compare.py`. Optional: `pip install tiktoken`
so the script counts real tokenizer tokens instead of a regex fallback.

On the demo purchase task, the compact score is about 20× smaller than
eleven 1920×1080 GPT-4o high-detail screenshot estimates (625 vs 12,155
tokens). Those screenshot counts are formula estimates, not captured
frames. Classic vs Sandbox reconstructed transcripts for the same task
are 761 vs 426 `o200k_base` tokens; those are reconstructed, not live
traces. See `packages/diffsheet-sandbox/README.md`.

Measured on 1 Jan 2027 with `tiktoken` for the same eight recorded moves
as the purchase demo (hashes included, because that is what the runtime
writes today):

| Encoding | Chars | cl100k_base | o200k_base |
|---|---:|---:|---:|
| Diffsheet compact score | 1,318 | 623 | 625 |
| Same moves, compact JSON | 2,214 | 728 | 765 |
| Same moves, verbose JSON | 3,616 | 1,183 | 1,203 |
| Plain-English rendered log | 673 | 165 | 164 |

Screenshot estimates for one 1920×1080 frame, using published formulas
(not captured images):

- **GPT-4o / GPT-4.1, `detail: high`.** OpenAI docs: fit in 2048×2048,
  if the shortest side exceeds 768 scale it to 768 and round down the
  other side, cover with 512px tiles, tokens = `85 + 170 × tiles`.
  1920×1080 → 1365×768 → 6 tiles → **1,105 tokens/image**.
  Source: https://developers.openai.com/api/docs/guides/images-vision
- **Claude standard tier.** Anthropic docs: after resizing to the
  largest size that fits max edge 1,568 and 1,568 visual tokens,
  tokens = `ceil(width/28) × ceil(height/28)`. Their worked example is
  1920×1080 → 1456×819 → **1,560 tokens/image**.
  Source: https://platform.claude.com/docs/en/build-with-claude/vision

The demo has 11 agent steps if you count the refused email, the
over-budget pay, the approval, the failed confirm, and the successful
confirm. One screenshot per step is **12,155** GPT-4o tokens or
**17,160** Claude standard tokens. Two screenshots per step doubles that.

What this comparison is allowed to say:

- The compact notation is smaller than verbose JSON of the same moves
  (625 vs 1,203 `o200k_base` tokens here). v0.2 32-character hashes eat
  much of the old compactness margin; compact JSON is closer (765).
- On this demo purchase task, screenshot estimates are about 20× larger
  than the Diffsheet score, under the stated screen size and
  one-frame-per-step assumption.
- Diffsheet does not remove the tool-result text an MCP agent still
  reads. Any saving is in the supervision/audit channel, not a claim
  that the whole agent loop shrinks to 625 tokens.
- Screenshot counts are formula estimates. Real computer-use traces can
  take more frames, cropped frames, or different model tokenizers.

`docs/notation.md` still records the older v0.1 character counts; this
section is the current measured comparison.

## Known gaps (honesty list)

- Validation is **synthetic only** (seeded-trace simulations, Phase 0/0b).
  No real-trace calibration of probabilities or consequence classes yet.
- Heat bands, error-cost ratios and alert thresholds are **draft starting
  values**, not fitted constants. Gate precision missed its target in
  simulation (prevalence-bound at low thresholds).
- Reference runtime is a spec demonstrator: it enforces mandate checks in
  process, but the host must sandbox real side effects, identity and auth.
  The MCP proxy is the same kind of demonstrator: it can refuse a tool
  call, but it cannot sandbox the upstream server.
- `examples/demo.py` still auto-approves so the library walkthrough can
  run unattended. Use `examples/purchase_demo.py` for the real gate.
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
- `examples/purchase.json` — MCP proxy config for the purchase demo.
- `examples/purchase_demo.py` — offline end-to-end MCP flow.
- `examples/token_compare.py` — reproducible token comparison.
- `examples/*.dsheet` — transactional, monitoring, salami, gate-blunder.
- `packages/diffsheet-sandbox/` — TypeScript core, QuickJS runner, Code Mode demo.
- Related work and planned interoperability are listed above; none of
  those adapters ship in this draft.

## Licence (draft structure)

Reference code is under the **GNU AGPL-3.0** (`LICENSE`). A commercial
licence without AGPL obligations is available from Embrais Consultancy
(`COMMERCIAL-LICENSE.md`, sunilgowthem@embrais.com). Specification and
documentation are under **CC BY 4.0** (`docs/LICENSE`). Contributions
require a CLA. The Diffsheet name is retained by the author;
compatibility claims should not imply endorsement.

## Authorship and history

Diffsheet was designed in Dec '26 by **Sunil Gowthem Kamaraj**
([EmbraceAIS](https://github.com/EmbraceAIS)) — core idea, primitives,
hybrid chess/flowchart grammar, notation and invariants — and published
openly rather than patent-first, in the hope it sets a path others can
build on. If you use it, a citation (see `CITATION.cff`) or a star helps
the record show where it started.
