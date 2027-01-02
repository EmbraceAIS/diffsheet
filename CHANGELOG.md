# Changelog

## 0.2.0 — honesty and release prep

- Forbidden, over-budget, deadline, and revoked attempts are recorded in the hash-chained score.
- Rejected and failed moves no longer render as if the action happened or was verified.
- Amounts appear immediately, with ₹ and Indian grouping when the mandate currency is INR.
- Licence files now contain the AGPL-3.0 and CC BY 4.0 texts. Commercial licensing is described in `COMMERCIAL-LICENSE.md`.
- Tag-triggered release workflows for PyPI Trusted Publishing and npm provenance. Nothing is published by this change.

## 0.2.0 — Diffsheet Sandbox (unpublished)

- TypeScript port of the Diffsheet core, with cross-language conformance fixtures.
- Capability wrapper, QuickJS/WASM runner, optional preflight scan.
- Same purchase-approval demo as Classic, written as one model-style script.
- Approval screen reuses Classic's HTTP API.
- Sandbox records blocked attempts and renders rejected moves the same way as Python.

## 0.2.0 — Diffsheet Classic

- MCP proxy sits between an agent and its upstream MCP servers.
- Stdio, Streamable HTTP, and legacy HTTP+SSE upstreams.
- Auth headers and bearer tokens are read from environment variables named in the config.
- Tools not mentioned in the policy are gated by default. Policy keys may use `*` and `?` wildcards.
- Session score and log persist to disk; a restart resumes the hash chain and spent budget. A gate waiting at crash time is recorded as rejected.
- Protocol surface: initialize, tools, resources, prompts, ping, cancellation, and `tools/list_changed`.
- Console script `diffsheet`.
- Local approval screen and offline purchase demo.

## 0.2.0 core (PR #1, unreleased together with Classic)

- Approval recheck, input validation, proposed/done/fail outcomes, 32-character hashes.

## 0.1.0

- Spec, notation, reference runtime, renderer, and skill.
