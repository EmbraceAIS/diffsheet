# Diffsheet — notation for agent work (v0.1 draft)

**Date:** 31 Dec '26 · **Status:** draft, unvalidated · Companion to spec v0.4 §3.1, which left notation syntax undefined

The score sheet is the primary record: numbered moves, each move a Diff, the whole outcome replayable from the score alone. This document defines that score's syntax. Structure is **derived** (compact, replayable, complete — first-principles §4); sigils, field order and result tokens are **conventions**, replaceable without breaking the design. A reference parser/validator prototype lives at `~/workspace/agent-native-ui-notation/` (Python, stdlib only, 13 tests passing); it is a local prototype, not a product.

## 1. Design goals

1. **Token-minimal.** Transmit change, not state (A1, A3). Every field must earn its characters; anything derivable (cumulative burn, heat band) is optional in the text and computed by the reader.
2. **Human-legible.** A principal who has never seen the grammar should guess most of a line. Verbs are words, not codes; sigils are few and consistent.
3. **Machine-parseable.** Whitespace-delimited tokens, one grammar, no context-sensitive lexing beyond comments and header strings.
4. **Replayable.** Header + moves reconstruct outcome, mandate burn, gates, evidence status and discarded futures without external state, except keyframed State (§5).
5. **Hash-chainable.** Each move can carry a truncated hash of its canonical form chained to the previous move (§6), making tampering and replay detectable (v0.4 §4.4, §4.6).
6. **Legibility invariant (v0.4 §4.6).** No covert channels: any token that does not parse to a declared field type is a **parse error**, not ignored text. Choice-as-signal is written explicitly as a decoded `sN` field, logged in the score, and **forbidden on C2/C3 moves** — the validator rejects it. Comments are non-semantic by rule; consequence, actor or mandate information MUST NOT live only in a comment.

## 2. Header block

PGN-tag-like lines, `[Key "value"]`, before the movetext. Required: `Diffsheet` (canonical version header, e.g. `[Diffsheet "0.1"]`; legacy `[Notation "0.1"]` accepted for compatibility), `Outcome`, `Mandate`, `Actors`. Recommended: `Start`. Outcome and Mandate values begin `id@version`, followed by a human summary; the summary is display text, the id@version is the binding reference. `Actors` declares every actor code used in the score and the root of the identity chain (`root=hu`); accountability attaches to the root mandate (v0.4 §4.4). A score whose movetext uses an undeclared actor is invalid (validator: warning in prototype, MUST in a conforming implementation — **proposal**).

```
[Diffsheet "0.1"]
[Outcome "milestone-fri@v2 deliverable ready by Fri, partial allowed"]
[Mandate "m7@v3 budget<=50000 time<=5d no-send-without-gate"]
[Actors "hu=principal ag=agent sy=system root=hu"]
[Start "2026-12-31T09:00+05:30"]
```

## 3. Move syntax

```
4. ag[9]pay-deposit+ amount=21000 balance:50000>29000 c2 b+42% B49% G3s=ok:hu ev:bank
```

Reading left to right: move **4**, actor **ag** chose numbered legal move **[9]**, verb **pay-deposit**, `+` = gate pending at the moment of the move (chess check: the human must respond), diffs `amount=21000`, `balance:50000>29000`, consequence class **c2**, mandate burn delta **b+42%**, cumulative **B49%**, gate **G3s=ok:hu** (3-second timed cancel window, approved by hu), evidence **ev:bank** (verified, verifier bank).

**Head:** `N. actor[action-id]verb[marker]`. Actor codes are declared in the header (`hu`, `ag`, `sy`, `ag2`…). Action-id is the numbered legal move from the generated action set; `[?]` marks an agent-proposed action not in the generated set (v0.1 amendment). Verbs are kebab-case words. Markers, borrowed from chess annotation: `+` gate pending, `#` outcome reached by this move, `??` blunder (small diff, high consequence — the false-negative needle), `?` questionable, `!` notably good/verified-clean. Markers are judgement annotations; `??` SHOULD be set by the classifier, not the acting agent (Goodhart, v0.4 §4.1 — **proposal**).

**Diff fields:** `key=value` (set), `key:old>new` (transition), `key+N` / `key-N` (delta). Semantic only: entities changed, value delta, distance-to-outcome — never raw payloads. Untrusted content never appears inline; a diff references it by id, because diffs are data, never instructions (v0.4 §4.6).

**Class:** `c0`–`c3`, mandatory on every non-system move — the host-registry class, not the agent's claim (spec v0.4 §4.1). When the agent claimed differently, **`claim:cN`** records its claim beside the registry class; **`fx:bank,mail`** records the verb's host-declared effects; **`unregistered`** marks a verb absent from the host registry (defaults to c2, gated). **`sig:<16 hex>`** is the optional authorship signature (§6). **Burn:** `b±x%` delta against the mandate; `B x%` cumulative is optional, and if present MUST match the computed sum — the validator checks this, which is what makes salami fragmentation visible in the record itself. **Evidence:** `ev:verifier` verified (verifier independence recorded per v0.4 §4.5), `cl:source` claimed. **Probability:** `p68%`, or a range `p55%-75%` when the estimate crosses a band — never fake precision; heat band is derived from the number, not stored. P(trigger) MUST name event and horizon in the surrounding record (v0.4 §3.3); in notation the verb plus outcome timeline carry this, an explicit horizon field is an open choice (§8). **Tier:** `t:d` digest, `t:n` notify, `t:g` gate, `t:a` breach alarm; absent = silent trace. **Signal:** `sN`, decoded choice-as-signal, C0/C1 only. **Time:** `@<iso-or-offset>` optional; absent means sequence order only. **Keyframe:** `K<seq>[:statehash]` on a system move (§5).

**Gate field:** `G` raised, `G3s` timed cancel window, `G=ok:hu` / `G=no:hu` / `G=esc:hu` decision with decider — a decision without a decider is invalid. Gate release binds to diff sequence and mandate version (v0.4 §3.5); the score records the decision, the runtime enforces the binding.

**Special verbs:** `resign` = revocation/kill switch by the actor named (chess resignation, exact semantics: authority withdrawn, effective before the next action); `draw` = renegotiation gate proposed (outcome/mandate change), decided via its `G=` field; `wait`/`heartbeat` = visible waiting state, silence distinguishable from failure; `keyframe`, `resync` = §5.

**Result token** ends the score: `1-0` outcome reached, `1/2-1/2` partial success (legitimate, v0.1), `0-1` failed, `*` ongoing. Chess's win/draw/loss maps without forcing: partial is a draw, not a failure.

## 4. Variations: ghost lines and collapse

Parenthesised variations after a move are ghost branches — engine lines that did not happen. A variation opens with its P(trigger), contains numbered moves from the branch point, and if the branch was discarded, closes with `x<p>%`: probability at collapse, retained as Evidence (v0.4 §2).

```
3. ag[7]hold-slot slot:open>held p68% c1 b+4% B7% cl:vendor t:n
   (p12% 3. ag[8]backup-vendor slot2:open>held c1 b+3% cl:vendor)x12%
```

Branch semantics (exclusive/inclusive/parallel) and the residual unknown branch (v0.4 §3.2) are declared in the header or a comment in this draft; a dedicated field is an open choice (§8). Variations nest. Variation moves are **not** hash-chained into the main line — they are counterfactual, and chaining them would let ghost history rewrite real history.

**Comments** `{...}` carry human annotation, `\}` escapes a brace. Comments are excluded from hashing and MUST NOT carry semantic load (§1.6).

## 5. Keyframes and resync

Diff-only consumers drift (v0.4 §4.4). A keyframe move `5. sy[0]keyframe K5 c0 ev:sensor` anchors sequence 5 to a state snapshot held outside the score, optionally with a truncated state hash `K5:a1b2c3`. A hash-chain break or sequence gap triggers `resync` before further consequential action; keyframe/resync cost counts in tokens per outcome. The score stays the record; the snapshot is evidence it points to.

## 6. Hash chain, signatures and canonicalisation

Each main-line move MAY carry `^hhhhhh`: first 6 hex chars of `SHA-256(prev_hash | canonical_move)`. Genesis `prev_hash` is the same truncation over the canonical header block. Canonical move form: `N. actor[id]verb[marker]` then fields in written order, single spaces, numbers normalised (`b+2.10%` → `b+2.1%`, `p68.0%` → `p68%`), hash field, sig field, comments and variations excluded. Six hex chars (24 bits) is tamper-evidence for a record, not cryptographic security against a motivated forger — length is an open choice (§9). The prototype's `rehash` command inserts hashes; `validate` recomputes and rejects breaks. Tampering with any earlier move invalidates every later hash.

The hash chain proves **sequence, not authorship** — anyone can recompute it. A move MAY therefore also carry `sig:<16 hex>`: a signature over `prev_hash | canonical_move` binding the line to an actor key. Reference implementation v0.1 uses truncated **HMAC-SHA256** (stdlib only): shared-secret authorship — a key holder can both sign and verify, so it is **not non-repudiation**. Asymmetric Ed25519 actor keys are the roadmap; field shape is designed to survive that swap. `verify_signatures` rejects tampered lines and wrong keys; unsigned lines still parse and are reported as unsigned, never silently treated as verified.

## 7. Grammar (EBNF) and character set

```ebnf
score      = header+ blank movetext ;
header     = "[" ident ws '"' string '"' "]" ;
movetext   = { move } [ result ] ;
result     = "1-0" | "0-1" | "1/2-1/2" | "*" ;
move       = number "." ws head { ws field } { ws comment } { ws variation } ;
head       = actor [ "[" ( number | "?" ) "]" ] verb [ marker ] ;
marker     = "??" | "?" | "!" | "+" | "#" ;
field      = diff | class | claim | effects | unregistered | burn
           | cumburn | evidence | prob | gate | signal | tier | time
           | keyframe | sig | hash ;
diff       = key ( "=" value | ":" value ">" value | ("+"|"-") number ) ;
class      = "c" ("0"|"1"|"2"|"3") ;
claim      = "claim:" class ;
effects    = "fx:" ident { "," ident } ;
unregistered = "unregistered" ;
sig        = "sig:" hex16 ;
burn       = "b" ("+"|"-") number "%" ;
cumburn    = "B" number "%" ;
evidence   = ("ev" | "cl") [ ":" ident ] ;
prob       = "p" number "%" [ "-" number "%" ] ;
gate       = "G" [ number "s" ] [ "=" ("ok"|"no"|"esc") ":" actor ] ;
signal     = "s" number ;
tier       = "t:" ("d"|"n"|"g"|"a") ;
time       = "@" token ;
keyframe   = "K" number [ ":" hex ] ;
hash       = "^" hex6 ;
variation  = "(" [ prob ws ] { move } ")" [ "x" number "%" ] ;
comment    = "{" { char | "\}" | "\\" } "}" ;
actor      = ident ;  verb = ident ;  key = ident { "." ident } ;
ident      = lower { lower | digit | "-" | "_" } ;
```

Core notation is ASCII only — sigils, idents, numbers — because non-ASCII glyphs (Δ, ½, →) cost extra tokens in most tokenizers and break naive parsers; comments and header strings may be UTF-8. Whitespace is insignificant except as token separator; canonical form is one space between tokens, headers one per line, blank line, movetext space-joined.

## 8. Worked examples and token accounting

Four examples ship with the prototype: `transactional` (quotes, 68% slot branch, 12% backup discarded, C2 timed gate), `monitoring` (heartbeat, warming branch collapsing to 8%, cooling comment, keyframe), `salami` (nine individually-routine buys; cumulative burn crosses 50% at move 6, class escalates to C2 with a gate at move 8, then `resign`), `gate-blunder` (`recipients:180>18000` flagged `??`, timed gate cancelled `G3s=no:hu`, `draw` renegotiation, partial result). The salami score is the cumulative-burn invariant made legible: no single move looks wrong; the `B%` column tells the story.

Measured on the transactional example (same content, three encodings):

| Encoding | Chars | Approx tokens (chars÷4) |
|---|---|---|
| Diffsheet, full score with header | 685 | ~171 |
| Diffsheet, movetext only (6 moves) | 445 | ~111 (≈18/move) |
| Notation with hash chain | 733 | ~183 |
| Verbose JSON equivalent | 2,174 | ~544 |

Diffsheet is ~3.2× smaller than equivalent JSON, and the header is a fixed cost amortised over moves. Screenshot comparison is an **assumption, not a measurement**: at one screenshot per move and a model-dependent ~1,000–1,600 image tokens per screenshot, six moves cost roughly 6,000–9,600 tokens against ~171 — one to two orders of magnitude, consistent in direction with Phase 0's synthetic proxy (notation ≈57 vs screenshot tens of thousands per outcome), which bounds one component and proves nothing alone. Token counts here use chars÷4, a rough English-text approximation; real tokenizers will differ, likely favouring Diffsheet slightly since its tokens are short and repetitive. Honest label: **measured characters, approximated tokens, assumed screenshot cost.**

## 9. Open choices (proposals, not locked)

- **Name: Diffsheet** (locked 31 Dec '26). Diffscore was rejected after collision check: existing PyPI package for LLM prompt regression and a NeurIPS '26 DiffScore paper. Diffsheet = diff + chess scoresheet; file extension `.dsheet` proposed. Trademark/domain registration not done.
- File extension (`.score`, `.agn`, `.diffscore`) follows the name.
- Hash length (6 hex draft) and algorithm agility field. Signature algorithm agility likewise: HMAC-SHA256 demonstrator now, Ed25519 actor keys roadmap.
- Explicit horizon field for P(trigger); branch-semantics field vs header declaration.
- Whether `B%` cumulative should be mandatory (salami legibility) despite being derivable.
- Multi-agent interleaving: one score per outcome with actor codes (current draft) vs per-agent scores merged by sequence.
- Binary/compact encoding for machine-only transport, with notation as the canonical human-legible form — only if token accounting on real traces demands it.

## Human rendering (locked 31 Dec '26)

Raw Diffsheet is the machine/audit layer, never the default human view. Each move renders as a template-generated plain-language sentence with colour chips (blue routine, amber material, red irreversible, green verified); tap reveals the underlying line and evidence. Sentence and record share one source of truth and cannot disagree. Templates localise; the record does not change.
