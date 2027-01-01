# Diffsheet Sandbox

Code Mode edition of Diffsheet. Set the same limits as Classic, then
read the same scoresheet: chess-style lines rendered as plain-English
sentences.

The model writes one JavaScript program. That program runs in a QuickJS
isolate and can call the capability objects the host injects. Diffsheet
sits inside that boundary: each capability call is checked against the
mandate, gated when needed, and written to the same hash-chained record
as Classic. One rule file, one record, across MCP and Code Mode.

This package is npm-ready and unpublished. Do not publish it from this
draft tree. The isolate is not formally verified. The log is
tamper-evident, not tamper-proof.

## Why a proxy is not enough

Classic puts Diffsheet in front of MCP tools. In Code Mode the model
emits one `execute(code)` call. A per-tool proxy only sees that outer
call, so a payment buried in the script would never hit the gate.
Sandbox wraps the APIs the script is allowed to use.

## Quickstart

```bash
cd packages/diffsheet-sandbox
npm install
npm test
npm run demo          # open the printed URL and approve the payment
npm run demo:ci       # CI helper: Approve through the real HTTP API
npm run conformance   # Python and TypeScript scores must match
npm run token-compare
```

`--terminal` uses a `y/N` prompt. `--strict-preflight` rejects a script
that names a forbidden capability. The purchase demo does **not** use
strict preflight: the script intentionally calls `email.send` so the
runtime refusal can be compared with Classic.

## What the host injects

```js
await suppliers.list()
await suppliers.quote({ supplier: "northwind" })
await slots.hold({ supplier: "northwind", slot: "friday" })
await payments.pay({ supplier: "northwind", amount: 46000 })
await delivery.confirm({ supplier: "northwind" })
await email.send({ to: "vendor", body: "please discount" })
```

Routine calls pass and are recorded. Forbidden or over-budget calls
throw a `CapabilityError` the script can catch. A gated call awaits
human approval; the script simply pauses on that `await`. Outcomes are
recorded when the real call resolves or rejects (`N=ok` / `N=fail`).

The script has no other path to the mock services. `process`, `require`,
`fetch`, and `Buffer` are absent inside the isolate.

## Security properties and limits

The runner uses **QuickJS compiled to WebAssembly** (`quickjs-emscripten`).
Each run gets a fresh WASM module. Relative to Node, the guest does not
receive Node APIs, the filesystem, or the network unless the host injects
them. That isolate is **not formally verified**.

This is **not**:

- Node's `vm` module. `vm` is not a security boundary and is not used.
- A formally verified sandbox, an OS jail, or a defence against WASM
  engine bugs.
- Protection against a host that injects a dangerous capability.
- A guarantee that preflight sees every call. `email["send"]` can evade
  the cheap scan; the capability wrapper still enforces the mandate.
- A bound on wall-clock human approval time. The interrupt deadline is
  reset after each host call so a person can take time to decide.
  Runaway guest loops still stop.

Treat this as a demonstrator isolate for the offline demo, not a
production hardening claim.

## Runtime dependency

`quickjs-emscripten` is the only runtime dependency. It is what makes
the isolate real. Hashing, HMAC, HTTP approval, and tests use the Node
standard library. TypeScript is a dev dependency.

## Conformance with Classic

Shared fixtures live in `fixtures/scenarios.json`. `scripts/python_oracle.py`
runs them through the Python runtime. TypeScript must emit the same
score text, hashes, spent budget, and cumulative burn.

Intentional difference: TypeScript `Runtime.execute` is async because
approval waits on a human. Python `execute` is synchronous. Gate
recheck, proposed/done/fail, and notation are otherwise the same.

## Approval

The approval screen speaks Classic's HTTP API:

- `GET /` approval page
- `GET /api/state`
- `POST /api/decide` `{ "decision": "ok" | "no" }`
- `POST /api/revoke`

The page is the same design as Classic, so one screen can serve both
editions. The gate blocks until a person decides. Nothing auto-approves
except `--ci`, which clicks Approve through that same API after the
gate is actually pending.

## Cloudflare Code Mode

`@cloudflare/codemode` needs Durable Objects and a Dynamic Worker
Loader. That runtime is not available in this offline repo, so the
Cloudflare path was **not** executed here.

What was verified offline: capability wrapping, QuickJS isolation,
blocking approval, and the purchase demo.

Integration sketch (not run):

```ts
import { CodemodeConnector } from "@cloudflare/codemode";
import { CapabilityHost, wrapCodemodeTools } from "diffsheet-sandbox";

class PurchaseConnector extends CodemodeConnector {
  name() { return "payments"; }
  protected tools() {
    return wrapCodemodeTools(diffsheetHost, "payments", {
      pay: {
        description: "Pay a supplier.",
        execute: ({ supplier, amount }) => bank.pay(supplier, amount),
      },
    });
  }
}
```

Keep Diffsheet gates **inside** the connector `execute`. Do not also set
Code Mode `requiresApproval` for those tools: Code Mode approvals abort
the pass and replay the script, while Diffsheet keeps the script paused
on `await`.

Docs consulted: https://developers.cloudflare.com/agents/tools/codemode/

## Classic vs Sandbox on the purchase task

Token counts are a measured note, not a headline. Measured with
`npm run token-compare`, same tokenizer path as
`examples/token_compare.py` (`tiktoken` `o200k_base` when installed).
These are reconstructed transcripts, not live model traces.

| Edition | Model round trips | Reconstructed transcript, o200k_base |
|---|---:|---:|
| Classic | 10 tool-call cycles | 761 |
| Sandbox | 1 script write | 426 |

Classic counts: list, 3 quotes, hold, forbidden email, over-budget pay,
gated pay, failed confirm, successful confirm. Sandbox counts one model
write of `demo/purchase.js` plus the final result.

On this demo purchase task, the shared Diffsheet score is about 20×
smaller than eleven 1920×1080 GPT-4o high-detail screenshot estimates
(625 vs 12,155 tokens). Those screenshot counts are formula estimates.

What this does not show: hidden system prompts, chat wrappers, or
repair turns after a refusal. Fewer round trips are a Code Mode
property. Diffsheet still records every capability call. The Diffsheet
score for this task is the same 625 `o200k_base` tokens as Classic
because the recorded moves match.

## Related work

Same note as the root README: interoperability with Google AP2
mandates, OpenTelemetry, and IETF agent audit-trail drafts (VOLT,
Agent Audit Trail) is planned, not shipped. Microsoft Agent Governance
Toolkit is related runtime governance. See the root README for links.
