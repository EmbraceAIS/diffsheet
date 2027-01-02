#!/usr/bin/env python3
"""Diffsheet notation parser/validator (v0.2 draft).

Stdlib only. Parses a PGN-like score of numbered
moves (each move a Diff), validates grammar, hash chain, cumulative
mandate burn, and legibility rules from spec v0.5 (choice-as-signal
decoded/logged and disabled for consequential actions; unknown fields
are errors, so nothing semantic can hide in unparsed text).

v0.2: default hashes are 32 hex chars (128-bit) and HMAC signatures
32 hex chars; comments, variations, outcome lines and the result token
are covered by the chain. A compact 6-char display form is available
via compact_hash(); the record itself stores the full default length.
Legacy 6-char hashes and 16-char signatures still parse.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import sys
from dataclasses import dataclass, field

RESULTS = {"1-0", "0-1", "1/2-1/2", "*"}
HEADER_RE = re.compile(r'^\[([A-Za-z][A-Za-z0-9_]*)\s+"((?:[^"\\]|\\.)*)"\]\s*$')
MOVE_NUM_RE = re.compile(r"^(\d+)\.$")
HEAD_RE = re.compile(
    r"^([a-z][a-z0-9_-]*)(?:\[(\d+|\?)\])?([a-z][a-z0-9_-]*)(\?\?|\?|!|\+|#)?$"
)
CLASS_RE = re.compile(r"^c([0-3])$")
BURN_RE = re.compile(r"^b([+-]\d+(?:\.\d+)?)%$")
CUMBURN_RE = re.compile(r"^B(\d+(?:\.\d+)?)%$")
EVIDENCE_RE = re.compile(r"^(ev|cl)(?::([a-z][a-z0-9_-]*))?$")
PROB_RE = re.compile(r"^p(\d+(?:\.\d+)?)%(?:-(\d+(?:\.\d+)?)%)?$")
GATE_RE = re.compile(
    r"^G(?:(\d+)s)?(?:=(ok|no|esc):([a-z][a-z0-9_-]*))?$"
)
# v0.2 default is 32 hex chars; 6..64 accepted so legacy scores still parse.
HASH_RE = re.compile(r"^\^([0-9a-f]{6,64})$")
# Host-registry fields (fix 1): agent's claimed class when it disagreed
# with the host registry, declared effects, unregistered-verb flag.
CLAIM_RE = re.compile(r"^claim:c([0-3])$")
EFFECTS_RE = re.compile(r"^fx:([a-z][a-z0-9_-]*(?:,[a-z][a-z0-9_-]*)*)$")
UNREGISTERED = "unregistered"
BLOCKED_RE = re.compile(r"^blocked:([a-z][a-z0-9_-]*)$")
PAUSE_RE = re.compile(r"^pause:([a-z][a-z0-9_-]*)$")
# Authorship signature: HMAC-SHA256. v0.2 default 32 hex; 16..64 accepted.
SIG_RE = re.compile(r"^sig:([0-9a-f]{16,64})$")
SIGNAL_RE = re.compile(r"^s(\d+)$")
TIER_RE = re.compile(r"^t:([dnga])$")  # digest, notify, gate, alarm
TIME_RE = re.compile(r"^@(\S+)$")
KEYFRAME_RE = re.compile(r"^K(\d+)(?::([0-9a-f]{6,}))?$")
COLLAPSE_RE = re.compile(r"^x(\d+(?:\.\d+)?)%$")
DIFF_RE = re.compile(
    r"^[a-z][a-z0-9_.-]*(?:[+-]\d+(?:\.\d+)?|=[^=\s]+|:[^>\s]+>[^>\s]+)$"
)
# Host-reported outcome of a previously recorded move: 1=ok / 1=fail / 1=fail:timeout
OUTCOME_RE = re.compile(
    r"^(\d+)=(ok|fail)(?::([a-z][a-z0-9_-]*))?$"
)
SPECIAL_VERBS = {"resign", "draw", "keyframe", "wait", "heartbeat", "resync"}
IDENT_RE = re.compile(r"^[a-z][a-z0-9_-]*$")

# Default lengths (v0.2). Compact display uses COMPACT_HASH_LEN.
HASH_HEX_LEN = 32
SIG_HEX_LEN = 32
COMPACT_HASH_LEN = 6


class NotationError(ValueError):
    pass


@dataclass
class Move:
    number: int
    actor: str
    action_id: str | None
    verb: str
    marker: str | None = None          # ?? ? ! + #
    diffs: list[str] = field(default_factory=list)
    cls: int | None = None
    burn: float | None = None
    cum_burn: float | None = None
    evidence: tuple[str, str | None] | None = None
    gate: dict | None = None
    prob: tuple[float, float | None] | None = None
    signal: int | None = None
    tier: str | None = None
    time: str | None = None
    keyframe: tuple[int, str | None] | None = None
    hash: str | None = None
    claimed_cls: int | None = None   # agent claim, when != registry class
    effects: tuple[str, ...] = ()    # host-declared effects for the verb
    unregistered: bool = False       # verb absent from host registry
    blocked: str | None = None       # refusal reason ident, if the move never ran
    pause: str | None = None         # why a payment or tool change paused
    sig: str | None = None           # HMAC authorship signature (fix 2)
    comments: list[str] = field(default_factory=list)
    variations: list["Variation"] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)  # ordered raw fields
    # Host-reported outcome (v0.2). None = not reported (legacy scores
    # treat this as done; runtime v0.2 treats it as proposed/pending).
    outcome: str | None = None          # "ok" | "fail"
    outcome_reason: str | None = None
    outcome_hash: str | None = None
    outcome_sig: str | None = None

    def canonical(self) -> str:
        """Head + fields, excluding hash/sig (those seal the line)."""
        head = f"{self.number}. {self.actor}"
        if self.action_id is not None:
            head += f"[{self.action_id}]"
        head += self.verb + (self.marker or "")
        parts = [head]
        for tok in self.extra:
            if HASH_RE.match(tok) or SIG_RE.match(tok):
                continue
            parts.append(_normalise(tok))
        return " ".join(parts)

    def hash_payload(self) -> str:
        """Canonical move plus comments and variations (v0.2 chain coverage)."""
        parts = [self.canonical()]
        for c in self.comments:
            parts.append("{" + c.replace("}", "\\}") + "}")
        for var in self.variations:
            parts.append(_serialise_variation(var, seals=False))
        return " ".join(parts)

    def outcome_payload(self) -> str | None:
        if self.outcome not in ("ok", "fail"):
            return None
        tok = f"{self.number}={self.outcome}"
        if self.outcome_reason:
            tok += f":{self.outcome_reason}"
        return tok


@dataclass
class Variation:
    prob: tuple[float, float | None] | None
    moves: list[Move]
    collapse_prob: float | None = None  # probability at collapse, if discarded


@dataclass
class Score:
    headers: list[tuple[str, str]]
    moves: list[Move]
    result: str | None = None
    result_hash: str | None = None

    def header(self, key: str) -> str | None:
        for k, v in self.headers:
            if k == key:
                return v
        return None


def _normalise(tok: str) -> str:
    m = BURN_RE.match(tok)
    if m:
        return f"b{float(m.group(1)):+g}%"
    m = CUMBURN_RE.match(tok)
    if m:
        return f"B{float(m.group(1)):g}%"
    m = PROB_RE.match(tok)
    if m:
        hi = f"-{float(m.group(2)):g}%" if m.group(2) else ""
        return f"p{float(m.group(1)):g}%{hi}"
    return tok


def compact_hash(h: str, n: int = COMPACT_HASH_LEN) -> str:
    """Short display form of a hash. The record stores the full default."""
    return h[:n]


def escape_header(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def unescape_header(value: str) -> str:
    out, i, n = [], 0, len(value)
    while i < n:
        if value[i] == "\\" and i + 1 < n:
            out.append(value[i + 1])
            i += 2
        else:
            out.append(value[i])
            i += 1
    return "".join(out)


def _tokenise(text: str) -> list[tuple[str, str]]:
    """Tokens: WORD, COMMENT, LPAREN, RPAREN. Comments {..} with \\} escape."""
    toks, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch == "{":
            j, buf = i + 1, []
            while j < n and text[j] != "}":
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            if j >= n:
                raise NotationError("unterminated comment")
            toks.append(("COMMENT", "".join(buf)))
            i = j + 1
        elif ch == "(":
            toks.append(("LPAREN", ch)); i += 1
        elif ch == ")":
            toks.append(("RPAREN", ch)); i += 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "(){ }":
                j += 1
            toks.append(("WORD", text[i:j]))
            i = j
    return toks


class _Parser:
    def __init__(self, toks):
        self.toks, self.i = toks, 0
        self.result_hash = None

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def next(self):
        tok = self.peek(); self.i += 1; return tok

    def parse_line(self, top: bool) -> tuple[list[Move], str | None]:
        moves, result = [], None
        while True:
            kind, val = self.peek()
            if kind is None:
                if not top:
                    raise NotationError("unterminated variation")
                break
            if kind == "RPAREN":
                if top:
                    raise NotationError("unmatched )")
                break
            if kind == "WORD" and val in RESULTS:
                if not top:
                    raise NotationError("result token inside variation")
                result = val
                self.next()
                kind, val = self.peek()
                if kind == "WORD" and HASH_RE.match(val or ""):
                    if not top:
                        raise NotationError("result hash inside variation")
                    self.result_hash = HASH_RE.match(val).group(1)
                    self.next()
                kind, val = self.peek()
                if kind is not None:
                    raise NotationError(
                        f"unexpected text after result {result!r}: {val!r}")
                break
            if kind == "WORD" and OUTCOME_RE.match(val or ""):
                if not moves:
                    raise NotationError(f"outcome {val!r} has no preceding move")
                self._attach_outcome(moves[-1], val)
                continue
            moves.append(self.parse_move())
        return moves, result

    def _attach_outcome(self, mv: Move, tok: str) -> None:
        self.next()
        m = OUTCOME_RE.match(tok)
        number, status, reason = int(m.group(1)), m.group(2), m.group(3)
        if number != mv.number:
            raise NotationError(
                f"outcome {tok!r} does not match preceding move {mv.number}")
        if mv.outcome is not None:
            raise NotationError(f"move {mv.number}: duplicate outcome")
        mv.outcome, mv.outcome_reason = status, reason
        # Optional sig/hash seals on the outcome token.
        while True:
            kind, val = self.peek()
            if kind != "WORD" or not val:
                break
            if SIG_RE.match(val):
                if mv.outcome_sig is not None:
                    raise NotationError(
                        f"move {mv.number}: duplicate outcome sig")
                mv.outcome_sig = SIG_RE.match(val).group(1)
                self.next()
                continue
            if HASH_RE.match(val):
                if mv.outcome_hash is not None:
                    raise NotationError(
                        f"move {mv.number}: duplicate outcome hash")
                mv.outcome_hash = HASH_RE.match(val).group(1)
                self.next()
                continue
            break

    def parse_move(self) -> Move:
        kind, val = self.next()
        m = MOVE_NUM_RE.match(val or "")
        if kind != "WORD" or not m:
            raise NotationError(f"expected move number, got {val!r}")
        number = int(m.group(1))
        kind, head = self.next()
        hm = HEAD_RE.match(head or "")
        if kind != "WORD" or not hm:
            raise NotationError(f"move {number}: bad head {head!r}")
        mv = Move(number, hm.group(1), hm.group(2), hm.group(3), hm.group(4))
        while True:
            kind, val = self.peek()
            if kind is None or kind == "RPAREN":
                break
            if kind == "COMMENT":
                mv.comments.append(self.next()[1]); continue
            if kind == "LPAREN":
                self.next(); mv.variations.append(self.parse_variation()); continue
            if MOVE_NUM_RE.match(val) or val in RESULTS or OUTCOME_RE.match(val or ""):
                break
            self.next()
            self._field(mv, val)
        return mv

    def parse_variation(self) -> Variation:
        prob = None
        kind, val = self.peek()
        if kind == "WORD" and (pm := PROB_RE.match(val)):
            self.next()
            prob = (float(pm.group(1)),
                    float(pm.group(2)) if pm.group(2) else None)
        moves, _ = self.parse_line(top=False)
        kind, _ = self.next()
        if kind != "RPAREN":
            raise NotationError("variation missing )")
        collapse = None
        kind, val = self.peek()
        if kind == "WORD" and (cm := COLLAPSE_RE.match(val)):
            self.next(); collapse = float(cm.group(1))
        return Variation(prob, moves, collapse)

    def _field(self, mv: Move, tok: str) -> None:
        mv.extra.append(tok)
        if m := CLASS_RE.match(tok):
            mv.cls = int(m.group(1))
        elif m := BURN_RE.match(tok):
            mv.burn = float(m.group(1))
        elif m := CUMBURN_RE.match(tok):
            mv.cum_burn = float(m.group(1))
        elif m := EVIDENCE_RE.match(tok):
            mv.evidence = (m.group(1), m.group(2))
        elif m := GATE_RE.match(tok):
            mv.gate = {"timed_s": int(m.group(1)) if m.group(1) else None,
                       "decision": m.group(2), "decider": m.group(3)}
        elif m := PROB_RE.match(tok):
            mv.prob = (float(m.group(1)),
                       float(m.group(2)) if m.group(2) else None)
        elif m := HASH_RE.match(tok):
            mv.hash = m.group(1)
        elif m := CLAIM_RE.match(tok):
            if mv.claimed_cls is not None:
                raise NotationError(f"move {mv.number}: duplicate claim field")
            mv.claimed_cls = int(m.group(1))
        elif m := EFFECTS_RE.match(tok):
            mv.effects = tuple(m.group(1).split(","))
        elif tok == UNREGISTERED:
            mv.unregistered = True
        elif m := BLOCKED_RE.match(tok):
            if mv.blocked is not None:
                raise NotationError(f"move {mv.number}: duplicate blocked field")
            mv.blocked = m.group(1)
        elif m := PAUSE_RE.match(tok):
            if mv.pause is not None:
                raise NotationError(f"move {mv.number}: duplicate pause field")
            mv.pause = m.group(1)
        elif m := SIG_RE.match(tok):
            if mv.sig is not None:
                raise NotationError(f"move {mv.number}: duplicate sig field")
            mv.sig = m.group(1)
        elif m := SIGNAL_RE.match(tok):
            mv.signal = int(m.group(1))
        elif m := TIER_RE.match(tok):
            mv.tier = m.group(1)
        elif m := TIME_RE.match(tok):
            mv.time = m.group(1)
        elif m := KEYFRAME_RE.match(tok):
            mv.keyframe = (int(m.group(1)), m.group(2))
        elif DIFF_RE.match(tok):
            mv.diffs.append(tok)
        else:
            raise NotationError(
                f"move {mv.number}: unknown field {tok!r} "
                "(legibility: undeclared fields are forbidden)")


def parse(text: str) -> Score:
    lines = text.splitlines()
    headers, idx = [], 0
    while idx < len(lines):
        line = lines[idx].strip()
        if not line:
            idx += 1
            if headers:
                break
            continue
        m = HEADER_RE.match(line)
        if not m:
            break
        headers.append((m.group(1), unescape_header(m.group(2))))
        idx += 1
    if not headers:
        raise NotationError("missing header block")
    parser = _Parser(_tokenise("\n".join(lines[idx:])))
    moves, result = parser.parse_line(True)
    leftover = parser.peek()
    if leftover[0] is not None:
        raise NotationError(f"unexpected trailing text: {leftover[1]!r}")
    score = Score(headers, moves, result)
    score.result_hash = parser.result_hash
    version = score.header("Diffsheet") or score.header("Notation") or ""
    if version.startswith("0.2"):
        for mv in score.moves:
            declined = bool(mv.gate and mv.gate.get("decision") == "no")
            if (mv.outcome is None and not declined
                    and mv.verb not in SPECIAL_VERBS):
                mv.outcome = "proposed"
    return score


def _header_canon(score: Score) -> str:
    return "\n".join(f'[{k} "{escape_header(v)}"]' for k, v in score.headers)


def genesis_hash(score: Score, n: int = HASH_HEX_LEN) -> str:
    return hashlib.sha256(_header_canon(score).encode()).hexdigest()[:n]


def chain_hash(prev: str, mv: Move | str, n: int | None = None) -> str:
    """Hash prev + payload. `mv` may be a Move (uses hash_payload) or a string.

    Width defaults to the v0.2 length, or to `len(prev)` when prev is a
    legacy truncated hash so old scores still verify.
    """
    payload = mv.hash_payload() if isinstance(mv, Move) else mv
    if n is None:
        if isinstance(mv, Move) and mv.hash:
            n = len(mv.hash)
        elif 6 <= len(prev) <= 64:
            n = len(prev)
        else:
            n = HASH_HEX_LEN
    return hashlib.sha256(f"{prev}|{payload}".encode()).hexdigest()[:n]


def _width_of(score: Score) -> int:
    for mv in score.moves:
        if mv.hash:
            return len(mv.hash)
        if mv.outcome_hash:
            return len(mv.outcome_hash)
    if score.result_hash:
        return len(score.result_hash)
    return HASH_HEX_LEN


# -- authorship signatures (fix 2) -------------------------------------
# The hash chain proves sequence, not authorship: anyone can recompute
# it. An optional per-line signature binds a line to an actor key.
# HMAC-SHA256 (stdlib only): shared-secret authorship -- whoever holds
# the key can sign *and* verify, so it is not non-repudiation.
# Asymmetric Ed25519 actor keys are the roadmap.


def _key_bytes(key) -> bytes:
    return key.encode() if isinstance(key, str) else bytes(key)


def sign_move(key, prev_hash: str, mv: Move, n: int | None = None) -> str:
    """Signature over hash payload (fields + comments + variations) + previous hash."""
    msg = f"{prev_hash}|{mv.hash_payload()}".encode()
    length = n if n is not None else (len(mv.sig) if mv.sig else SIG_HEX_LEN)
    return hmac.new(_key_bytes(key), msg, hashlib.sha256).hexdigest()[:length]


def sign_payload(key, prev_hash: str, payload: str, n: int = SIG_HEX_LEN) -> str:
    msg = f"{prev_hash}|{payload}".encode()
    return hmac.new(_key_bytes(key), msg, hashlib.sha256).hexdigest()[:n]


def _set_sig(mv: Move, sig: str | None) -> None:
    mv.sig = sig
    mv.extra = [t for t in mv.extra if not SIG_RE.match(t)]
    if sig:
        mv.extra.append(f"sig:{sig}")


def sign_score(score: Score, keys) -> Score:
    """Sign every main-line move (and reported outcomes). `keys`: one key, or {actor: key}.

    Moves whose actor has no key are left unsigned.
    """
    width = _width_of(score)
    prev = genesis_hash(score, n=width)
    for mv in score.moves:
        key = keys.get(mv.actor) if isinstance(keys, dict) else keys
        sig_n = len(mv.sig) if mv.sig else SIG_HEX_LEN
        _set_sig(mv, sign_move(key, prev, mv, n=sig_n) if key is not None else None)
        prev = chain_hash(prev, mv, n=width)
        if mv.outcome in ("ok", "fail"):
            payload = mv.outcome_payload()
            if key is not None:
                mv.outcome_sig = sign_payload(key, prev, payload, n=sig_n)
            prev = chain_hash(prev, payload, n=width)
    if score.result:
        score.result_hash = chain_hash(prev, score.result, n=width)
    return score


def verify_signatures(score: Score, keys) -> dict:
    """Verify signed lines; unsigned lines are reported, not errors.

    Raises NotationError on a signature mismatch (tampered line, wrong
    key, or a signed line whose actor has no key supplied).
    """
    width = _width_of(score)
    prev, signed, unsigned = genesis_hash(score, n=width), 0, 0
    for mv in score.moves:
        if mv.sig is None:
            unsigned += 1
        else:
            key = keys.get(mv.actor) if isinstance(keys, dict) else keys
            if key is None:
                raise NotationError(
                    f"move {mv.number}: signed by {mv.actor!r} but no key supplied")
            expect = sign_move(key, prev, mv, n=len(mv.sig))
            if not hmac.compare_digest(mv.sig, expect):
                raise NotationError(
                    f"move {mv.number}: signature mismatch "
                    "(tampered line or wrong key)")
            signed += 1
        prev = mv.hash or chain_hash(prev, mv, n=width)
        if mv.outcome in ("ok", "fail"):
            payload = mv.outcome_payload()
            if mv.outcome_sig is not None:
                key = keys.get(mv.actor) if isinstance(keys, dict) else keys
                if key is None:
                    raise NotationError(
                        f"move {mv.number}: outcome signed by {mv.actor!r} "
                        "but no key supplied")
                expect = sign_payload(key, prev, payload, n=len(mv.outcome_sig))
                if not hmac.compare_digest(mv.outcome_sig, expect):
                    raise NotationError(
                        f"move {mv.number}: outcome signature mismatch")
            prev = mv.outcome_hash or chain_hash(prev, payload, n=width)
    return {"signed": signed, "unsigned": unsigned}


def validate(score: Score) -> dict:
    """Return report dict; raises NotationError on hard violations."""
    warnings, events = [], []
    for key in ("Outcome", "Mandate", "Actors"):
        if score.header(key) is None:
            warnings.append(f"missing recommended header {key}")
    if score.header("Diffsheet") is None and score.header("Notation") is None:
        warnings.append("missing recommended header Diffsheet")
    version = score.header("Diffsheet") or score.header("Notation") or ""
    width = _width_of(score)
    prev_hash, cum_burn, crossed = genesis_hash(score, n=width), 0.0, set()
    pending = []
    for expect, mv in enumerate(score.moves, start=1):
        if mv.number != expect:
            raise NotationError(f"move numbering: expected {expect}, got {mv.number}")
        if mv.cls is None and mv.verb not in SPECIAL_VERBS:
            raise NotationError(f"move {mv.number}: missing consequence class c0-c3")
        if mv.signal is not None and (mv.cls or 0) >= 2:
            raise NotationError(
                f"move {mv.number}: choice-as-signal forbidden for C2/C3 (v0.4 §4.6)")
        if mv.gate and mv.gate["decision"] and not mv.gate["decider"]:
            raise NotationError(f"move {mv.number}: gate decision without decider")
        if mv.claimed_cls is not None and mv.claimed_cls == mv.cls:
            warnings.append(
                f"move {mv.number}: claim:c{mv.claimed_cls} matches recorded "
                "class (claim field is for registry mismatches)")
        declined = bool(mv.gate and mv.gate.get("decision") == "no")
        failed = mv.outcome == "fail"
        if mv.outcome is None and version.startswith("0.2") and not declined \
                and mv.verb not in SPECIAL_VERBS:
            pending.append(mv.number)
            warnings.append(
                f"move {mv.number}: no outcome reported (proposed, not done)")
        if mv.burn is not None and not failed and not declined:
            before = cum_burn
            cum_burn += mv.burn
            for th in (50.0, 80.0, 100.0):
                if before < th <= cum_burn and th not in crossed:
                    crossed.add(th)
                    events.append(f"cumulative burn crossed {th:g}% at move {mv.number}")
            if mv.cum_burn is not None and abs(mv.cum_burn - cum_burn) > 0.05:
                raise NotationError(
                    f"move {mv.number}: stated B{mv.cum_burn:g}% != computed {cum_burn:g}%")
        want = chain_hash(prev_hash, mv, n=len(mv.hash) if mv.hash else width)
        if mv.hash is not None and mv.hash != want:
            raise NotationError(
                f"move {mv.number}: hash chain break (stated ^{mv.hash}, computed ^{want})")
        if mv.hash is None:
            warnings.append(f"move {mv.number}: no hash (chain unverifiable from here)")
        prev_hash = mv.hash if mv.hash is not None else want
        if mv.outcome in ("ok", "fail"):
            payload = mv.outcome_payload()
            want_out = chain_hash(prev_hash, payload,
                                  n=len(mv.outcome_hash) if mv.outcome_hash else width)
            if mv.outcome_hash is not None and mv.outcome_hash != want_out:
                raise NotationError(
                    f"move {mv.number}: outcome hash chain break "
                    f"(stated ^{mv.outcome_hash}, computed ^{want_out})")
            if mv.outcome_hash is None and version.startswith("0.2"):
                warnings.append(
                    f"move {mv.number}: outcome has no hash (chain unverifiable from here)")
            prev_hash = mv.outcome_hash if mv.outcome_hash is not None else want_out
        for var in mv.variations:
            nums = [v.number for v in var.moves]
            if nums != list(range(nums[0], nums[0] + len(nums))) if nums else False:
                raise NotationError(f"move {mv.number}: variation numbering not sequential")
    if score.result:
        if score.result_hash:
            want = chain_hash(prev_hash, score.result, n=len(score.result_hash))
            if score.result_hash != want:
                raise NotationError(
                    f"result hash chain break (stated ^{score.result_hash}, computed ^{want})")
        elif version.startswith("0.2"):
            warnings.append("result has no hash (chain does not cover the result)")
    if pending and score.result and score.result != "*":
        warnings.append(
            "terminal result with moves still awaiting outcome: "
            + ", ".join(str(n) for n in pending))
    if cum_burn > 100.0:
        events.append(f"mandate burn over 100% (total {cum_burn:g}%) — breach unless re-authored")
    return {"moves": len(score.moves), "cum_burn_pct": round(cum_burn, 2),
            "result": score.result, "events": events, "warnings": warnings,
            "signed": sum(1 for m in score.moves if m.sig),
            "unsigned": sum(1 for m in score.moves if not m.sig)}


def serialise(score: Score) -> str:
    out = [f'[{k} "{escape_header(v)}"]' for k, v in score.headers] + [""]
    parts = [_serialise_move(mv) for mv in score.moves]
    if score.result:
        parts.append(score.result)
        if score.result_hash:
            parts.append(f"^{score.result_hash}")
    out.append(" ".join(parts))
    return "\n".join(out) + "\n"


def _serialise_variation(var: Variation, seals: bool = True) -> str:
    inner = []
    if var.prob:
        hi = f"-{var.prob[1]:g}%" if var.prob[1] else ""
        inner.append(f"p{var.prob[0]:g}%{hi}")
    inner += [_serialise_move(v) if seals else v.hash_payload() for v in var.moves]
    s = "(" + " ".join(inner) + ")"
    if var.collapse_prob is not None:
        s += f"x{var.collapse_prob:g}%"
    return s


def _serialise_move(mv: Move) -> str:
    s = mv.canonical()  # canonical excludes sig/hash (they seal it)
    if mv.sig:
        s += f" sig:{mv.sig}"
    if mv.hash:
        s += f" ^{mv.hash}"
    for c in mv.comments:
        s += " {" + c.replace("}", "\\}") + "}"
    for var in mv.variations:
        s += " " + _serialise_variation(var, seals=True)
    if mv.outcome in ("ok", "fail"):
        s += " " + mv.outcome_payload()
        if mv.outcome_sig:
            s += f" sig:{mv.outcome_sig}"
        if mv.outcome_hash:
            s += f" ^{mv.outcome_hash}"
    return s


def rehash(score: Score) -> Score:
    prev = genesis_hash(score)
    for mv in score.moves:
        mv.hash = chain_hash(prev, mv, n=HASH_HEX_LEN)
        prev = mv.hash
        mv.extra = [t for t in mv.extra if not HASH_RE.match(t)]
        if mv.outcome in ("ok", "fail"):
            mv.outcome_hash = chain_hash(prev, mv.outcome_payload(), n=HASH_HEX_LEN)
            prev = mv.outcome_hash
    if score.result:
        score.result_hash = chain_hash(prev, score.result, n=HASH_HEX_LEN)
    return score


def stats(text: str) -> dict:
    chars = len(text)
    return {"chars": chars,
            "approx_tokens_chars_div_4": round(chars / 4),
            "tokenish_regex": len(re.findall(r"[A-Za-z0-9]+|[^\w\s]", text))}


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] not in ("validate", "rehash", "stats"):
        print(__doc__); return 2
    cmd, path = argv[1], argv[2]
    text = open(path, encoding="utf-8").read()
    if cmd == "stats":
        print(json.dumps({path: stats(text)}, indent=2)); return 0
    score = parse(text)
    if cmd == "rehash":
        sys.stdout.write(serialise(rehash(score))); return 0
    print(json.dumps(validate(score), indent=2)); return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
