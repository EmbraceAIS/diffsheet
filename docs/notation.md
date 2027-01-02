# Diffsheet — notation for agent work (v0.2 draft)

**Date:** 1 Jan '27 · **Status:** draft, unvalidated · Companion to spec v0.5 §3.1

The score sheet is the primary record: numbered moves, each move a Diff, the whole outcome replayable from the score alone. This document defines that score's syntax. Structure is **derived** (compact, replayable, complete — first-principles §4); sigils, field order and result tokens are **conventions**, replaceable without breaking the design. The reference parser lives in `diffsheet/notation.py` (Python, stdlib only).

v0.1 scores still parse. New runtime output uses `[Diffsheet "0.2"]`.

## 1. Design goals

1. **Token-minimal.** Transmit change, not state (A1, A3). Every field must earn its characters; anything derivable (cumulative burn, heat band) is optional in the text and computed by the reader.
2. **Human-legible.** A principal who has never seen the grammar should guess most of a line. Verbs are words, not codes; sigils are few and consistent.
3. **Machine-parseable.** Whitespace-delimited tokens, one grammar, no context-sensitive lexing beyond comments and header strings.
4. **Replayable.** Header + moves reconstruct outcome, mandate burn, gates, evidence status and discarded futures without external state, except keyframed State (§5).
5. **Hash-chainable.** Each sealed line carries a hash of its payload chained to the previous link (§6), making tampering and replay detectable (v0.5 §4.4, §4.6).
6. **Legibility invariant (v0.5 §4.6).** No covert channels: any token that does not parse to a declared field type is a **parse error**, not ignored text. Text after the final result is a parse error. Choice-as-signal is written explicitly as a decoded `sN` field, logged in the score, and **forbidden on C2/C3 moves** — the validator rejects it. Comments carry no semantics, but they **are** covered by the hash chain so a comment cannot be rewritten after the fact.

## 2. Header block

PGN-tag-like lines, `[Key "value"]`, before the movetext. Required: `Diffsheet` (canonical version header, e.g. `[Diffsheet "0.2"]`; legacy `[Diffsheet "0.1"]` and `[Notation "0.1"]` accepted), `Outcome`, `Mandate`, `Actors`. Recommended: `Start`. Outcome and Mandate values begin `id@version`, followed by a human summary; the summary is display text, the id@version is the binding reference. Header values escape `"` as `\"` and `\` as `\\`. `Actors` declares every actor code used in the score and the root of the identity chain (`root=hu`); accountability attaches to the root mandate (v0.5 §4.4). A score whose movetext uses an undeclared actor is invalid (validator: warning in prototype, MUST in a conforming implementation — **proposal**).

```
[Diffsheet "0.2"]
[Outcome "milestone-fri@v2 deliverable ready by Fri, partial allowed"]
[Mandate "m7@v3 budget<=50000 time<=5d no-send-without-gate"]
[Actors "hu=principal ag=agent sy=system root=hu"]
[Start "2026-12-31T09:00+05:30"]
```

## 3. Move syntax

```
4. ag[9]pay-deposit+ amount=21000 balance:50000>29000 c2 b+42% B49% G3s=ok:hu ev:bank
4=ok
```

Reading left to right: move **4**, actor **ag** chose numbered legal move **[9]**, verb **pay-deposit**, `+` = gate pending at the moment of the move (chess check: the human must respond), diffs `amount=21000`, `balance:50000>29000`, consequence class **c2**, mandate burn delta **b+42%**, cumulative **B49%**, gate **G3s=ok:hu** (3-second timed cancel window, approved by hu), evidence **ev:bank** (verified, verifier bank). The following `4=ok` is the host reporting that the side effect succeeded (§3.1).

**Head:** `N. actor[action-id]verb[marker]`. Actor codes are declared in the header (`hu`, `ag`, `sy`, `ag2`…). Action-id is the numbered legal move from the generated action set; `[?]` marks an agent-proposed action not in the generated set (v0.1 amendment). Verbs are kebab-case words. Markers, borrowed from chess annotation: `+` gate pending, `#` outcome reached by this move, `??` blunder (small diff, high consequence — the false-negative needle), `?` questionable, `!` notably good/verified-clean. Markers are judgement annotations; `??` SHOULD be set by the classifier, not the acting agent (Goodhart, v0.5 §4.1 — **proposal**).

**Diff fields:** `key=value` (set), `key:old>new` (transition), `key+N` / `key-N` (delta). Semantic only: entities changed, value delta, distance-to-outcome — never raw payloads. Untrusted content never appears inline; a diff references it by id, because diffs are data, never instructions (v0.5 §4.6).

**Class:** `c0`–`c3`, mandatory on every non-system move — the host-registry class, not the agent's claim (spec v0.5 §4.1). When the agent claimed differently, **`claim:cN`** records its claim beside the registry class; **`fx:bank,mail`** records the verb's host-declared effects; **`unregistered`** marks a verb absent from the host registry (defaults to c2, gated). **`sig:<32 hex>`** is the optional authorship signature (§6). **Burn:** `b±x%` delta against the mandate; `B x%` cumulative is optional, and if present MUST match the computed sum — the validator checks this, which is what makes salami fragmentation visible in the record itself. Failed moves (`N=fail`) do not add to cumulative burn. **Evidence:** `ev:verifier` verified (verifier independence recorded per v0.5 §4.5), `cl:source` claimed. **Probability:** `p68%`, or a range `p55%-75%` when the estimate crosses a band — never fake precision; heat band is derived from the number, not stored. P(trigger) MUST name event and horizon in the surrounding record (v0.5 §3.3); in notation the verb plus outcome timeline carry this, an explicit horizon field is an open choice (§8). **Tier:** `t:d` digest, `t:n` notify, `t:g` gate, `t:a` breach alarm; absent = silent trace. **Signal:** `sN`, decoded choice-as-signal, C0/C1 only. **Time:** `@<iso-or-offset>` optional; absent means sequence order only. **Keyframe:** `K<seq>[:statehash]` on a system move (§5).

**Gate field:** `G` raised, `G3s` timed cancel window, `G=ok:hu` / `G=no:hu` / `G=esc:hu` decision with decider — a decision without a decider is invalid. Gate release binds to diff sequence and mandate version (v0.5 §3.5); the score records the decision, the runtime enforces the binding. Limits and permission are rechecked after approval returns, immediately before commit.

**Special verbs:** `resign` = revocation/kill switch by the actor named (chess resignation, exact semantics: authority withdrawn, effective before the next action); `draw` = renegotiation gate proposed (outcome/mandate change), decided via its `G=` field; `wait`/`heartbeat` = visible waiting state, silence distinguishable from failure; `keyframe`, `resync` = §5.

**Result token** ends the score: `1-0` outcome reached, `1/2-1/2` partial success (legitimate, v0.1), `0-1` failed, `*` ongoing. Chess's win/draw/loss maps without forcing: partial is a draw, not a failure. Nothing may follow the result except an optional result hash. Trailing text is a parse error.

### 3.1 Host-reported outcomes (v0.2)

Authorising a move is not the same as the host having performed it. After a move is recorded, the host reports:

```
N=ok
N=fail
N=fail:reason
```

`reason` is a notation ident (`timeout`, `bank-declined`). Outcome lines are hash-chained (and signed when keys exist) like moves. A v0.2 move with no outcome line is **proposed**, not done. Gate rejection (`G=no`) needs no outcome line: the decision is the outcome. Legacy v0.1 scores without outcome lines are treated as completed records.

This keeps the notation compact: one short token per outcome, no second copy of the move.

## 4. Variations: ghost lines and collapse

Parenthesised variations after a move are ghost branches — engine lines that did not happen. A variation opens with its P(trigger), contains numbered moves from the branch point, and if the branch was discarded, closes with `x<p>%`: probability at collapse, retained as Evidence (v0.5 §2).

```
3. ag[7]hold-slot slot:open>held p68% c1 b+4% B7% cl:vendor t:n
   (p12% 3. ag[8]backup-vendor slot2:open>held c1 b+3% cl:vendor)x12%
```

Branch semantics (exclusive/inclusive/parallel) and the residual unknown branch (v0.5 §3.2) are declared in the header or a comment in this draft; a dedicated field is an open choice (§8). Variations nest.

**v0.2:** variation text is included in the parent move's hash payload. Ghost moves are still not chained as main-line history — they cannot rewrite the main line — but rewriting a variation after sealing breaks the parent hash.

**Comments** `{...}` carry human annotation, `\}` escapes a brace. Comments carry no semantics (§1.6) and **are** included in the hash payload (v0.2).

## 5. Keyframes and resync

Diff-only consumers drift (v0.5 §4.4). A keyframe move `5. sy[0]keyframe K5 c0 ev:sensor` anchors sequence 5 to a state snapshot held outside the score, optionally with a truncated state hash `K5:a1b2c3`. A hash-chain break or sequence gap triggers `resync` before further consequential action; keyframe/resync cost counts in tokens per outcome. The score stays the record; the snapshot is evidence it points to.

## 6. Hash chain, signatures and canonicalisation

Each sealed line MAY carry `^hhhh…`: hex chars of `SHA-256(prev_hash | payload)`. Genesis `prev_hash` is the same truncation over the canonical header block.

**v0.2 default length is 32 hex chars (128-bit).** Legacy 6-char hashes still parse. A compact display form (`compact_hash`, first 6 hex chars) MAY be shown in UI; the record stores the default length.

**Move payload:** canonical move (`N. actor[id]verb[marker]` then fields in written order, single spaces, numbers normalised) plus comments and variations. Hash and sig fields are excluded from the payload (they seal it).

**Outcome payload:** the outcome token (`N=ok` / `N=fail` / `N=fail:reason`).

**Result payload:** the result token. v0.2 scores SHOULD carry a result hash after the result (`1-0 ^hhhh…`).

The hash chain proves **sequence, not authorship** — anyone can recompute it. A move MAY therefore also carry `sig:<32 hex>`: HMAC-SHA256 over `prev_hash | payload`, truncated to 32 hex chars by default (legacy 16-char signatures still parse). Shared-secret authorship — a key holder can both sign and verify, so it is **not non-repudiation**. Asymmetric Ed25519 actor keys are the roadmap. `verify_signatures` rejects tampered lines and wrong keys; unsigned lines still parse and are reported as unsigned, never silently treated as verified.

## 7. Grammar (EBNF) and character set

```ebnf
score      = header+ blank movetext ;
header     = "[" ident ws '"' string '"' "]" ;
movetext   = { move [ outcome ] } [ result [ hash ] ] ;
result     = "1-0" | "0-1" | "1/2-1/2" | "*" ;
move       = number "." ws head { ws field } { ws comment } { ws variation } ;
outcome    = number "=" ("ok" | "fail") [ ":" ident ] [ ws sig ] [ ws hash ] ;
head       = actor [ "[" ( number | "?" ) "]" ] verb [ marker ] ;
marker     = "??" | "?" | "!" | "+" | "#" ;
field      = diff | class | claim | effects | unregistered | burn
           | cumburn | evidence | prob | gate | signal | tier | time
           | keyframe | blocked | pause | sig | hash ;
diff       = key ( "=" value | ":" value ">" value | ("+"|"-") number ) ;
class      = "c" ("0"|"1"|"2"|"3") ;
claim      = "claim:" class ;
effects    = "fx:" ident { "," ident } ;
unregistered = "unregistered" ;
blocked    = "blocked:" ident ;   (* forbidden | over-budget | deadline | revoked | refused *)
pause      = "pause:" ident ;     (* velocity | duplicate | new-payee | unknown-payee | payee-cap | daily-cap | tool-changed *)
sig        = "sig:" hex16_to_64 ;   (* v0.2 default: 32 *)
burn       = "b" ("+"|"-") number "%" ;
cumburn    = "B" number "%" ;
evidence   = ("ev" | "cl") [ ":" ident ] ;
prob       = "p" number "%" [ "-" number "%" ] ;
gate       = "G" [ number "s" ] [ "=" ("ok"|"no"|"esc") ":" actor ] ;
signal     = "s" number ;
tier       = "t:" ("d"|"n"|"g"|"a") ;
time       = "@" token ;
keyframe   = "K" number [ ":" hex ] ;
hash       = "^" hex6_to_64 ;      (* v0.2 default: 32 *)
variation  = "(" [ prob ws ] { move } ")" [ "x" number "%" ] ;
comment    = "{" { char | "\}" | "\\" } "}" ;
actor      = ident ;  verb = ident ;  key = ident { "." ident } ;
ident      = lower { lower | digit | "-" | "_" } ;
```

Core notation is ASCII only — sigils, idents, numbers — because non-ASCII glyphs (Δ, ½, →) cost extra tokens in most tokenizers and break naive parsers; comments and header strings may be UTF-8. Whitespace is insignificant except as token separator; canonical form is one space between tokens, headers one per line, blank line, movetext space-joined.

## 8. Worked examples and token accounting

Four examples ship with the prototype: `transactional` (quotes, 68% slot branch, 12% backup discarded, C2 timed gate), `monitoring` (heartbeat, warming branch collapsing to 8%, cooling comment, keyframe), `salami` (nine individually-routine buys; cumulative burn crosses 50% at move 6, class escalates to C2 with a gate at move 8, then `resign`), `gate-blunder` (`recipients:180>18000` flagged `??`, timed gate cancelled `G3s=no:hu`, `draw` renegotiation, partial result). These files remain v0.1 notation (no outcome lines, no hashes) and still parse.

Measured on the transactional example (same content, three encodings) — figures below are from the v0.1 measurement and will grow with 32-char hashes and outcome tokens:

| Encoding | Chars | Approx tokens (chars÷4) |
|---|---|---|
| Diffsheet, full score with header | 685 | ~171 |
| Diffsheet, movetext only (6 moves) | 445 | ~111 (≈18/move) |
| Notation with hash chain (v0.1, 6-char hashes) | 733 | ~183 |
| Verbose JSON equivalent | 2,174 | ~544 |

v0.2 hashes and outcome tokens cost more characters than v0.1; the compactness claim is now secondary to audit strength. Current measured comparison for the purchase-approval task, including GPT-4o and Claude screenshot formulas, is in the README section **Token comparison** and is reproduced by `python3 examples/token_compare.py`. Honest label for the table above: **v0.1 measured characters, approximated tokens.**

## 9. Open choices (proposals, not locked)

- **Name: Diffsheet** (locked 31 Dec '26). File extension `.dsheet` proposed. Trademark/domain registration not done.
- Hash length is 32 hex chars by default in v0.2; algorithm agility field still open. Signature algorithm agility likewise: HMAC-SHA256 demonstrator now, Ed25519 actor keys roadmap.
- Explicit horizon field for P(trigger); branch-semantics field vs header declaration.
- Whether `B%` cumulative should be mandatory (salami legibility) despite being derivable.
- Multi-agent interleaving: one score per outcome with actor codes (current draft) vs per-agent scores merged by sequence.
- Binary/compact encoding for machine-only transport, with notation as the canonical human-legible form — only if token accounting on real traces demands it.

## Human rendering (locked 31 Dec '26)

Raw Diffsheet is the machine/audit layer, never the default human view. Each move renders as a template-generated plain-language sentence with colour chips (blue routine, amber material, red irreversible, green verified); tap reveals the underlying line and evidence. Sentence and record share one source of truth and cannot disagree. Templates localise; the record does not change. A proposed move renders as "proposed to …" until the host reports `N=ok` or `N=fail`.
