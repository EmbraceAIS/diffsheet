# Security

The agent is assumed to be able to call MCP tools and, if given filesystem or shell tools, to read files in its workspace. Human controls are therefore kept out of the MCP channel. The session and control directory must sit outside every directory the agent can read. A compromised host is out of scope.

Diffsheet sits outside the model. It enforces limits the host writes down.
It does not decide whether an allowed action is wise.

## What Diffsheet enforces

- Forbidden verbs, budget, deadline, and cumulative burn, rechecked after approval.
- Human approval for gated moves. The approval screen binds to `127.0.0.1`, requires a per-session token in the startup URL, checks `Host` and `Origin`, and rejects cross-site POSTs. It does not send CORS headers.
- Agent- and tool-supplied strings are treated as untrusted in the log and approval screen: control characters and newlines are stripped, length is capped, values are quoted, and the page escapes HTML.
- Upstream tool name, description, and schema are fingerprinted on first sight. A later change gates that tool and writes a log line.
- Payment rules, when configured: velocity limits, duplicate payee+amount, first payment to a payee not on the allowlist, per-payee cap, and daily cap. A trigger pauses for approval and is recorded as `pause:<reason>`.

## What Diffsheet does not enforce

- Harmful actions that stay inside the configured limits.
- Tools the agent can call without going through Diffsheet.
- A human approver who is fooled by a plausible request.
- A compromised host, browser, or machine that can read the session token or click Approve.
- Prompt injection that only changes the model's plan and never produces a gated or forbidden tool call.
- The truth of a tool result. Evidence chips record what the host claimed or verified; they are not an independent audit.

## Recommended config

- Route every consequential tool through Diffsheet. Leave unlisted tools gated.
- Set `budget`, `currency`, `deadline_s`, and `forbidden_verbs`.
- Keep `payment_verbs` for every verb that moves money, including small purchases such as `buy-small`.
- Set `velocity_limits`, `duplicate_window_s`, `new_payee_gate`, `allow_unknown_payee`, `payee_allowlist`, `payee_cap`, and `daily_cap`. A payment with no payee pauses unless `allow_unknown_payee` is true.
- Open only the printed approval URL, including `?t=...`. Do not expose the approval port beyond loopback.
- Treat a tool-changed warning as a reason to reject until you have re-read the tool description.

## Reporting

Report a vulnerability to the repository owner. Do not include live secrets or session tokens in a public issue.
