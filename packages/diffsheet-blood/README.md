# diffsheet-blood

Experimental preflight checker for Blood programs, aimed at Diffsheet Sandbox later.

Blood is Anomaly's pre-alpha language ([anomalyco/blood](https://github.com/anomalyco/blood)). Functions declare the services they use after `needs { ... }` and the errors they can raise after `fails { ... }`. The compiler checks those declarations. Diffsheet decides how much an agent may do, by when, with whose approval, and records what happened. The two meet here: before agent-written Blood runs, read what it declares and test that against a Diffsheet mandate.

This package is **not affiliated with Blood or Anomaly**. Diffsheet has no partnership with either. The checker is an independent experiment.

## Status

- Blood targeted: **0.0.30** (release build `b47e811c`; release notes commit `c28f09053cb2fdabfd3bd6ee6aa8222ad3614309`). Grammar and stdlib were also read from `dev` at `d3ab6615566cbac1af1eea2f47593001c4650ca5` (1 Jan 2027).
- Blood is early pre-alpha, with no backward compatibility before 1.0.
- This package is pre-alpha too. It is not published to npm.
- `examples/blood_validator.py` in the Diffsheet repo is still the older Python *style* prototype. This folder is the first checker that reads real Blood syntax.

## What it checks, statically

For each function, layer, and the entry point, the checker collects:

- declared `needs` and `fails`
- `provide` lists
- local calls, so a helper's `needs` still count when `main` only `provide`s the service
- host uses such as `std.sys.Fs.read_text`
- `package.blood` `caps`, when present
- expansion of `std.sys.Host` to the Blood 0.0.30 bundle (`Fs`, `Clock`, `Process`, `Net`, `Unix`, `Dns`, `Poll`, `Signals`, `Env`, `Stdio`, `Tty`, `Random`, `TlsRoots`)

If `blood` is on `PATH` and the files sit in a package, the checker also runs `blood check` and `blood map --sig --format=json`. `map --sig` prints public signatures, including `needs` and `fails`. It does **not** list `priv` functions, so the parser remains the source of truth.

The mandate file is the same JSON Classic already uses (`examples/purchase.json`, or a bare `mandate` object). Optional `blood.services` maps Blood names onto Diffsheet verbs. Unknown services need approval, matching Classic's rule that unlisted tools ask a human.

Default map (override in the mandate file):

| Blood name | Diffsheet verb |
|---|---|
| `std.sys.Fs` | `file-system` |
| `std.sys.Net`, `Dns`, `Unix`, `Poll`, `TlsRoots` | `network` |
| `std.sys.Clock` | `clock` |
| `std.sys.Stdio` | `stdio` |
| `std.sys.Env` | `env` |
| `std.sys.Process` | `process` |
| `Payments` | `pay` |
| `Email` | `send-email` |
| `Quotes` | `request-quote` |
| `Slot` | `hold-slot` |

A verb in `forbidden_verbs` is rejected. A verb in `gate_verbs`, or registered at class c2/c3, needs approval. A registered c0/c1 verb is allowed. Anything else needs approval.

## What still needs runtime enforcement

This is an early filter, not a security boundary.

- Budget and deadline are mandate fields. Declarations do not carry payment amounts or elapsed time. A `Payments` need still has to be checked against ₹50,000 when `pay` actually runs.
- Blood's compiler refuses undeclared host access. This checker does not replace `blood check`, ownership, or a sandbox.
- `@derive` output, dependency packages, and FFI (`allow_ffi`) are outside the parser.
- Argument values, recipients, and cumulative burn are runtime facts.

## CLI and API

```bash
cd packages/diffsheet-blood
npm install
npm test
node dist/src/cli.js check examples/purchase-pay --mandate examples/purchase.mandate.json
```

```text
diffsheet-blood check <files-or-dirs...> --mandate <file> [--json] [--no-compiler]
diffsheet-blood extract <files-or-dirs...> [--json]
```

Exit codes: `0` allow, `2` needs-approval, `1` reject, `3` usage error.

Sandbox can import `checkBlood` from this package later. No Sandbox files are in this tree.

## Examples

The purchase programs follow Classic's demo: quotes, a slot hold, payment within ₹50,000, and a forbidden email.

```bash
node dist/src/cli.js check examples/purchase-allowed --mandate examples/purchase.mandate.json
node dist/src/cli.js check examples/purchase-pay --mandate examples/purchase.mandate.json
node dist/src/cli.js check examples/purchase-email --mandate examples/purchase.mandate.json
```

If Blood 0.0.30 is installed: `npm run compile:examples`.

## Preflight record

The checker emits a JSON `record` (`kind: "blood-preflight"`). It is not a Diffsheet move: nothing has been proposed or executed, so it does not enter the hash-chained score. A notation header for preflight is not required for this experiment.

## Limits of the parser

- Not a full Blood parser. It reads signatures, rows, `provide`, and local calls.
- Private items are parsed from source; compiler `map --sig` skips them.
- Calls into files you did not pass are not followed. Blood has no imports; unread packages stay unread.
- `@derive` is not executed.
