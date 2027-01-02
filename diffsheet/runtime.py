"""Reference runtime: mandate enforcement before execution (spec v0.5).

The mandate is a move generator, not a warning system: forbidden or
over-budget moves are rejected *before* they execute, so they never enter
the record as done. Consequential moves pause at a Gate; the host app
supplies the approval callback (card, push, CLI prompt -- its choice).
Cumulative mandate burn is tracked across moves, so salami fragmentation
(many small routine buys) escalates class and eventually gates.

Consequence class is host-owned, not agent-claimed (fix 1): supply a
verb registry on the Mandate (verb -> class + declared effects) and the
runtime uses the registry class; the agent's claimed class is advisory,
a mismatch is recorded on the move (`claim:cN`), and an unregistered
verb defaults to c2 and gates. Without a registry the claimed class is
used (backward compatible, weaker -- see README known gaps).

Optional authorship signing (fix 2): pass `signing_keys` ({actor: key}
or one key) and each emitted line carries `sig:` -- HMAC-SHA256 over
canonical line + previous hash. Shared-secret demonstrator, not
non-repudiation; Ed25519 actor keys are the roadmap.

Commit ordering (v0.2): `execute` authorises a move and records it as
proposed. The host performs the side effect, then calls `done` or
`fail`. Budget is reserved at propose time and released on failure.

This is a reference implementation for the draft spec, not a hardened
security boundary: the host must still sandbox real side effects.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable

from .notation import (DIFF_RE, EFFECTS_RE, IDENT_RE, RESULTS, Move, Score,
                       chain_hash, genesis_hash, serialise, sign_move,
                       sign_payload)
from .render import RenderedMove, render_move


class MandateViolation(Exception):
    """Move is outside the mandate; rejected before execution."""


class GateRejected(Exception):
    """Human declined at the gate; the move did not execute."""


class Revoked(Exception):
    """Kill switch pulled; no further moves are legal."""


def _finite_number(name: str, value, *, min_value: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value:g}, got {value!r}")
    return value


def _ident(name: str, value: str) -> str:
    if not isinstance(value, str) or not IDENT_RE.match(value):
        raise ValueError(f"{name} must be a notation ident, got {value!r}")
    return value


def _header_text(name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}")
    if "\n" in value or "\r" in value:
        raise ValueError(f"{name} cannot contain newlines")
    return value


@dataclass(frozen=True)
class VerbSpec:
    """Host declaration for one verb: consequence class + effects.

    Like an effects declaration: the host, not the agent, says what a
    verb can touch (`effects`, e.g. ("bank",) or ("mail", "fs")) and
    how consequential it is. The agent only proposes the verb.
    """
    cls: int
    effects: tuple = ()

    def __post_init__(self):
        if self.cls not in (0, 1, 2, 3):
            raise ValueError(f"verb class must be c0-c3, got {self.cls!r}")
        object.__setattr__(self, "effects", tuple(self.effects))
        if self.effects and not EFFECTS_RE.match("fx:" + ",".join(self.effects)):
            raise ValueError(f"bad effect names {self.effects!r} (kebab idents)")


def _normalise_registry(verbs) -> dict | None:
    """Accept {verb: VerbSpec | int | (cls, effects) | {'cls':, 'effects':}}."""
    if verbs is None:
        return None
    out = {}
    for verb, spec in verbs.items():
        _ident("registry verb", verb)
        if isinstance(spec, VerbSpec):
            out[verb] = spec
        elif isinstance(spec, int) and not isinstance(spec, bool):
            out[verb] = VerbSpec(spec)
        elif isinstance(spec, dict):
            out[verb] = VerbSpec(spec["cls"], tuple(spec.get("effects", ())))
        else:  # (cls, effects) pair
            cls, effects = spec
            out[verb] = VerbSpec(cls, tuple(effects))
    return out


@dataclass
class Mandate:
    budget: float = 0.0                 # 0 = no budget dimension
    deadline_s: float | None = None     # seconds from runtime start
    forbidden_verbs: frozenset = frozenset()
    gate_classes: frozenset = frozenset({2, 3})   # classes that always gate
    gate_verbs: frozenset = frozenset()           # verbs that always gate
    timed_cancel_s: int = 3             # cancel window after approval
    salami_thresholds: tuple = (50.0, 80.0)  # cum-burn %: notify, then gate
    approver: str = "hu"
    currency: str | None = None         # e.g. "INR" for ₹ rendering
    payment_verbs: frozenset = frozenset({"pay", "pay-deposit"})
    velocity_limits: tuple = ((3, 600.0), (10, 86400.0))  # (count, window_s)
    duplicate_window_s: float = 600.0
    new_payee_gate: bool = True
    allow_unknown_payee: bool = False
    payee_allowlist: frozenset = frozenset()
    payee_cap: float = 0.0              # 0 = no per-payee cap
    daily_cap: float = 0.0              # 0 = no daily cap
    payee_key: str = "supplier"
    # Host verb registry (fix 1). None = legacy claimed-class behaviour.
    # Required in spirit for consequential verbs: with a registry the
    # agent cannot self-classify down to dodge a gate.
    verbs: dict | None = None

    def __post_init__(self):
        self.budget = _finite_number("budget", self.budget, min_value=0.0)
        if self.deadline_s is not None:
            self.deadline_s = _finite_number("deadline_s", self.deadline_s,
                                             min_value=0.0)
        if isinstance(self.timed_cancel_s, bool) or not isinstance(self.timed_cancel_s, int):
            raise ValueError(
                f"timed_cancel_s must be an int >= 0, got {self.timed_cancel_s!r}")
        if self.timed_cancel_s < 0:
            raise ValueError(
                f"timed_cancel_s must be an int >= 0, got {self.timed_cancel_s!r}")
        if (not isinstance(self.salami_thresholds, (tuple, list))
                or len(self.salami_thresholds) != 2):
            raise ValueError("salami_thresholds must be a pair of percentages")
        notify_at = _finite_number("salami notify threshold",
                                   self.salami_thresholds[0], min_value=0.0)
        gate_at = _finite_number("salami gate threshold",
                                 self.salami_thresholds[1], min_value=0.0)
        self.salami_thresholds = (notify_at, gate_at)
        _ident("approver", self.approver)
        if self.currency is not None:
            if not isinstance(self.currency, str) or not self.currency.isalpha():
                raise ValueError(f"currency must be a letter code, got {self.currency!r}")
            self.currency = self.currency.upper()
        for verb in self.forbidden_verbs:
            _ident("forbidden verb", verb)
        for verb in self.gate_verbs:
            _ident("gate verb", verb)
        for cls in self.gate_classes:
            if cls not in (0, 1, 2, 3):
                raise ValueError(f"gate class must be c0-c3, got {cls!r}")
        self.forbidden_verbs = frozenset(self.forbidden_verbs)
        self.gate_verbs = frozenset(self.gate_verbs)
        self.gate_classes = frozenset(self.gate_classes)
        self.verbs = _normalise_registry(self.verbs)
        self.payment_verbs = frozenset(self.payment_verbs)
        for verb in self.payment_verbs:
            _ident("payment verb", verb)
        limits = []
        for item in self.velocity_limits or ():
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                raise ValueError("velocity_limits entries must be (count, window_s)")
            count = int(item[0])
            window = _finite_number("velocity window", item[1], min_value=0.0)
            if count < 1:
                raise ValueError("velocity count must be >= 1")
            limits.append((count, window))
        self.velocity_limits = tuple(limits)
        self.duplicate_window_s = _finite_number(
            "duplicate_window_s", self.duplicate_window_s, min_value=0.0)
        self.payee_allowlist = frozenset(str(x) for x in self.payee_allowlist)
        self.payee_cap = _finite_number("payee_cap", self.payee_cap, min_value=0.0)
        self.daily_cap = _finite_number("daily_cap", self.daily_cap, min_value=0.0)
        _ident("payee_key", self.payee_key)


@dataclass
class ProposedMove:
    verb: str
    cls: int = 0   # agent-claimed class: advisory when a registry is set
    amount: float = 0.0        # spend against budget, if any
    burn_pct: float | None = None  # explicit burn if not amount-derived
    diffs: list[str] = field(default_factory=list)
    prob: float | None = None
    evidence: tuple[str, str] | None = None  # ("ev"|"cl", who)
    actor: str = "ag"
    action_id: int | None = None


@dataclass
class GateRequest:
    move: ProposedMove
    effective_cls: int
    cum_burn_pct: float       # cumulative burn if approved
    timed_cancel_s: int
    reason: str
    claimed_cls: int | None = None    # what the agent claimed
    registry_cls: int | None = None   # host registry class, if registered
    class_mismatch: bool = False      # claim disagreed with registry
    effects: tuple = ()               # host-declared effects for the verb


# Host approval callback: return True to approve, False to reject.
ApprovalCallback = Callable[[GateRequest], bool]


def _validate_proposed(pm: ProposedMove) -> None:
    """Reject anything that cannot be recorded and round-tripped."""
    _ident("verb", pm.verb)
    _ident("actor", pm.actor)
    if isinstance(pm.cls, bool) or pm.cls not in (0, 1, 2, 3):
        raise ValueError(f"cls must be c0-c3, got {pm.cls!r}")
    _finite_number("amount", pm.amount, min_value=0.0)
    if pm.burn_pct is not None:
        _finite_number("burn_pct", pm.burn_pct)
    if pm.prob is not None:
        prob = _finite_number("prob", pm.prob, min_value=0.0)
        if prob > 100.0:
            raise ValueError(f"prob must be between 0 and 100, got {pm.prob!r}")
    if pm.action_id is not None:
        if isinstance(pm.action_id, bool) or not isinstance(pm.action_id, int) \
                or pm.action_id < 0:
            raise ValueError(f"action_id must be an int >= 0, got {pm.action_id!r}")
    if not isinstance(pm.diffs, (list, tuple)):
        raise ValueError(f"diffs must be a list of notation tokens, got {pm.diffs!r}")
    for tok in pm.diffs:
        if not isinstance(tok, str) or not DIFF_RE.match(tok):
            raise ValueError(
                f"diff {tok!r} is not a round-trippable notation token")
    if pm.evidence is not None:
        if (not isinstance(pm.evidence, (tuple, list)) or len(pm.evidence) != 2
                or pm.evidence[0] not in ("ev", "cl")):
            raise ValueError(
                f"evidence must be ('ev'|'cl', ident), got {pm.evidence!r}")
        _ident("evidence source", pm.evidence[1])


class Runtime:
    def __init__(self, outcome: str, mandate: Mandate,
                 approval: ApprovalCallback | None = None,
                 outcome_id: str = "outcome@v1", mandate_id: str = "m1@v1",
                 clock: Callable[[], float] = time.monotonic,
                 signing_keys=None):
        if not isinstance(mandate, Mandate):
            raise ValueError("mandate must be a Mandate")
        self.mandate = mandate
        self.approval = approval
        # One key, or {actor: key}; None = unsigned lines (still parse).
        self.signing_keys = signing_keys
        self.clock = clock
        self.started = clock()
        self.spent = 0.0
        self.cum_burn = 0.0
        self.revoked = False
        self.result: str | None = None
        self.result_hash: str | None = None
        outcome = _header_text("outcome", outcome)
        outcome_id = _header_text("outcome_id", outcome_id)
        mandate_id = _header_text("mandate_id", mandate_id)
        self.headers = [
            ("Diffsheet", "0.2"),
            ("Outcome", f"{outcome_id} {outcome}"),
            ("Mandate", f"{mandate_id} budget<={mandate.budget:g}"),
            ("Actors", "hu=principal ag=agent sy=system root=hu"),
        ]
        self.moves: list[Move] = []
        self._prev_hash = genesis_hash(Score(self.headers, []))
        self._pending: Move | None = None
        self._pending_amount = 0.0
        self._pending_burn = 0.0
        self.payments: list[tuple[float, str, float]] = []  # time, payee, amount

    # -- legality ------------------------------------------------------
    def _burn_of(self, pm: ProposedMove) -> float:
        if pm.burn_pct is not None:
            return float(pm.burn_pct)
        if self.mandate.budget and pm.amount:
            return float(pm.amount) / self.mandate.budget * 100.0
        return 0.0

    def _classify(self, pm: ProposedMove) -> dict:
        """Resolve consequence class. Registry wins over agent claim."""
        verbs = self.mandate.verbs
        if verbs is None:
            return {"cls": pm.cls, "claimed": pm.cls, "registry": None,
                    "mismatch": False, "effects": (), "unregistered": False}
        spec = verbs.get(pm.verb)
        if spec is None:
            # Unknown verb: default c2 and gate -- never silently routine.
            return {"cls": 2, "claimed": pm.cls, "registry": None,
                    "mismatch": pm.cls != 2, "effects": (),
                    "unregistered": True}
        return {"cls": spec.cls, "claimed": pm.cls, "registry": spec.cls,
                "mismatch": pm.cls != spec.cls, "effects": spec.effects,
                "unregistered": False}

    def check_legal(self, pm: ProposedMove) -> tuple[int, float, str | None, dict]:
        """Return (effective_cls, new_cum_burn, gate_reason|None, meta).

        Raises MandateViolation/Revoked before anything executes.
        """
        _validate_proposed(pm)
        if self.revoked:
            raise Revoked("mandate revoked (kill switch); no legal moves")
        if pm.verb in self.mandate.forbidden_verbs:
            raise MandateViolation(f"verb {pm.verb!r} is forbidden by mandate")
        if self.mandate.deadline_s is not None and \
                self.clock() - self.started > self.mandate.deadline_s:
            raise MandateViolation("mandate deadline passed")
        if self.mandate.budget and self.spent + pm.amount > self.mandate.budget:
            raise MandateViolation(
                f"over budget: spent {self.spent:g} + {pm.amount:g} "
                f"> budget {self.mandate.budget:g}")
        new_burn = self.cum_burn + self._burn_of(pm)
        if new_burn > 100.0:
            raise MandateViolation(f"cumulative burn {new_burn:g}% exceeds mandate")
        # Host registry class (or claimed class, legacy) is the base;
        # salami escalation can only raise it, never lower it.
        meta = self._classify(pm)
        cls, reason = meta["cls"], None
        if meta["unregistered"]:
            reason = f"verb {pm.verb!r} not in host registry (defaults to c2)"
        notify_at, gate_at = self.mandate.salami_thresholds
        if self.cum_burn < gate_at <= new_burn:
            cls = max(cls, 2)
            reason = reason or f"cumulative burn crossed {gate_at:g}% (salami escalation)"
        elif self.cum_burn < notify_at <= new_burn:
            cls = max(cls, 1)
        if cls in self.mandate.gate_classes:
            reason = reason or f"consequence class c{cls} requires a gate"
        if pm.verb in self.mandate.gate_verbs:
            reason = reason or f"verb {pm.verb!r} always gates"
        pause = self._payment_pause(pm)
        if pause is not None:
            meta = dict(meta)
            meta["pause"] = pause[0]
            meta["pause_detail"] = pause[1]
            cls = max(cls, 2)
            reason = reason or pause[1]
        return cls, new_burn, reason, meta

    def _payee_of(self, pm: ProposedMove) -> str:
        prefix = self.mandate.payee_key + "="
        for diff in pm.diffs:
            if diff.startswith(prefix):
                return diff.split("=", 1)[1]
        return ""

    def _payment_pause(self, pm: ProposedMove) -> tuple[str, str] | None:
        if pm.verb not in self.mandate.payment_verbs or not pm.amount:
            return None
        now = self.clock()
        payee = self._payee_of(pm)
        amount = float(pm.amount)
        for count, window in self.mandate.velocity_limits:
            recent = [p for p in self.payments if now - p[0] <= window]
            if len(recent) + 1 > count:
                label = "10 minutes" if window == 600 else (
                    "day" if window == 86400 else f"{window:g}s")
                ordinal = len(recent) + 1
                suffix = {1: "st", 2: "nd", 3: "rd"}.get(
                    ordinal if ordinal < 20 else ordinal % 10, "th")
                if 10 <= ordinal % 100 <= 20:
                    suffix = "th"
                detail = f"{ordinal}{suffix}-payment-in-{label.replace(' ', '-')}"
                return "velocity", f"Paused: {ordinal}{suffix} payment in {label}."
        if self.mandate.duplicate_window_s:
            for when, prev_payee, prev_amount in self.payments:
                if (now - when <= self.mandate.duplicate_window_s
                        and prev_payee == payee and prev_amount == amount):
                    return "duplicate", "duplicate payment"
        if not payee and not self.mandate.allow_unknown_payee:
            return "unknown-payee", "payee unknown"
        if (self.mandate.new_payee_gate and payee
                and payee not in self.mandate.payee_allowlist
                and payee not in {p[1] for p in self.payments}):
            return "new-payee", "new payee"
        if self.mandate.payee_cap and payee:
            spent = sum(p[2] for p in self.payments if p[1] == payee)
            if spent + amount > self.mandate.payee_cap:
                return "payee-cap", "payee cap"
        if self.mandate.daily_cap:
            spent = sum(p[2] for p in self.payments if now - p[0] <= 86400)
            if spent + amount > self.mandate.daily_cap:
                return "daily-cap", "daily cap"
        return None

    # -- execution -----------------------------------------------------
    def execute(self, pm: ProposedMove) -> Move:
        """Check legality, gate if required, then record the move as proposed.

        Limits and permission are rechecked after the approval callback
        returns, immediately before the move is committed. The host
        performs the real side effect after this returns, then calls
        `done` or `fail` so the record matches what actually happened.
        `propose` is an alias of this method.

        Breaking change (v0.2): a successful `execute` no longer means
        the move is done. Call `done(move)` after the host succeeds.
        """
        _validate_proposed(pm)
        if self._pending is not None:
            raise MandateViolation(
                f"move {self._pending.number} is still awaiting done()/fail()")
        try:
            cls, new_burn, reason, meta = self.check_legal(pm)
        except (MandateViolation, Revoked) as exc:
            self._record_blocked(pm, exc)
            raise
        gate_field = None
        if reason is not None:
            if self.approval is None:
                raise MandateViolation(f"gate required ({reason}) but no approval callback")
            req = GateRequest(pm, cls, new_burn, self.mandate.timed_cancel_s,
                              reason, claimed_cls=meta["claimed"],
                              registry_cls=meta["registry"],
                              class_mismatch=meta["mismatch"],
                              effects=meta["effects"])
            approved = bool(self.approval(req))
            # Recheck after the wait: revoke, deadline, budget, forbidden.
            try:
                cls, new_burn, reason, meta = self.check_legal(pm)
            except (MandateViolation, Revoked) as exc:
                self._record_blocked(pm, exc)
                raise
            gate_field = {"timed_s": self.mandate.timed_cancel_s,
                          "decision": "ok" if approved else "no",
                          "decider": self.mandate.approver}
            if not approved:
                self._record(pm, cls, new_burn, gate_field, executed=False,
                             meta=meta)
                raise GateRejected(f"gate declined: {pm.verb} ({reason})")
        else:
            # No gate wait, but still re-read live limits before commit.
            try:
                cls, new_burn, reason, meta = self.check_legal(pm)
            except (MandateViolation, Revoked) as exc:
                self._record_blocked(pm, exc)
                raise
            if reason is not None:
                blocked = MandateViolation(
                    f"gate required ({reason}) at commit time")
                self._record_blocked(pm, blocked)
                raise blocked
        self.spent += float(pm.amount)
        self.cum_burn = new_burn
        mv = self._record(pm, cls, new_burn, gate_field, executed=True,
                          meta=meta)
        mv.outcome = "proposed"
        self._pending = mv
        self._pending_amount = float(pm.amount)
        self._pending_burn = self._burn_of(pm)
        return mv

    propose = execute

    def _resolve_pending(self, mv: Move | int | None) -> Move:
        if self._pending is None:
            raise MandateViolation("no proposed move is awaiting an outcome")
        if mv is None:
            return self._pending
        number = mv.number if isinstance(mv, Move) else int(mv)
        if number != self._pending.number:
            raise MandateViolation(
                f"outcome is for move {number}, pending is {self._pending.number}")
        return self._pending

    def done(self, mv: Move | int | None = None) -> Move:
        """Host reports the proposed move succeeded."""
        pending = self._resolve_pending(mv)
        self._append_outcome(pending, "ok")
        self._pending = None
        self._pending_amount = 0.0
        self._pending_burn = 0.0
        self._remember_payment(pending)
        return pending

    def fail(self, mv: Move | int | None = None, reason: str | None = None) -> Move:
        """Host reports the proposed move failed; reserved budget is released."""
        pending = self._resolve_pending(mv)
        if reason is not None:
            _ident("fail reason", reason)
        self.spent -= self._pending_amount
        self.cum_burn -= self._pending_burn
        if self.spent < 0:
            self.spent = 0.0
        if self.cum_burn < 0:
            self.cum_burn = 0.0
        self._append_outcome(pending, "fail", reason)
        self._pending = None
        self._pending_amount = 0.0
        self._pending_burn = 0.0
        return pending

    def _append_outcome(self, mv: Move, status: str,
                        reason: str | None = None) -> None:
        mv.outcome = status
        mv.outcome_reason = reason
        payload = mv.outcome_payload()
        prev = self._prev_hash
        mv.outcome_hash = chain_hash(prev, payload)
        key = (self.signing_keys.get(mv.actor)
               if isinstance(self.signing_keys, dict) else self.signing_keys)
        if key is not None:
            mv.outcome_sig = sign_payload(key, prev, payload)
        self._prev_hash = mv.outcome_hash

    def _seal(self, mv: Move) -> Move:
        """Hash-chain the move and sign it if a key exists for its actor."""
        prev = self._prev_hash
        mv.hash = chain_hash(prev, mv)
        key = (self.signing_keys.get(mv.actor)
               if isinstance(self.signing_keys, dict) else self.signing_keys)
        if key is not None:
            mv.sig = sign_move(key, prev, mv)
            mv.extra.append(f"sig:{mv.sig}")
        self._prev_hash = mv.hash
        self.moves.append(mv)
        return mv

    def _record(self, pm, cls, cum_burn, gate_field, executed: bool,
                meta: dict | None = None, blocked: str | None = None,
                remain: float | None = None) -> Move:
        meta = meta or {}
        burn = self._burn_of(pm) if executed else 0.0
        fields = list(pm.diffs)
        diffs = list(pm.diffs)
        if pm.amount:
            amount_tok = f"amount={float(pm.amount):g}"
            fields.append(amount_tok)
            if amount_tok not in diffs:
                diffs.append(amount_tok)
        fields.append(f"c{cls}")
        if meta.get("mismatch"):
            fields.append(f"claim:c{meta['claimed']}")
        if meta.get("unregistered"):
            fields.append("unregistered")
        if meta.get("effects"):
            fields.append("fx:" + ",".join(meta["effects"]))
        if burn:
            fields.append(f"b{burn:+g}%")
            fields.append(f"B{cum_burn:g}%")
        if pm.prob is not None:
            fields.append(f"p{float(pm.prob):g}%")
        if gate_field:
            fields.append(f"G{gate_field['timed_s']}s="
                          f"{gate_field['decision']}:{gate_field['decider']}")
        if pm.evidence:
            fields.append(f"{pm.evidence[0]}:{pm.evidence[1]}")
        if blocked:
            fields.append(f"blocked:{blocked}")
        pause = meta.get("pause")
        if pause:
            fields.append(f"pause:{pause}")
            detail = meta.get("pause_detail")
            if pause == "velocity" and detail:
                # Keep the human ordinal in the record without spaces.
                token = "detail=" + str(detail).replace("Paused: ", "").replace(" ", "-").rstrip(".")
                fields.append(token)
                if token not in diffs:
                    diffs.append(token)
            if pause == "duplicate":
                window = self.mandate.duplicate_window_s
                label = "10-minutes" if window == 600 else (
                    "a-day" if window == 86400 else f"{window:g}s")
                token = f"window={label}"
                fields.append(token)
                if token not in diffs:
                    diffs.append(token)
        if remain is not None:
            tok = f"remain={float(remain):g}"
            fields.append(tok)
            if tok not in diffs:
                diffs.append(tok)
        mv = Move(number=len(self.moves) + 1, actor=pm.actor,
                  # Always emit [action-id]: without it actor+verb run
                  # together and do not round-trip through the parser.
                  action_id=str(pm.action_id if pm.action_id is not None
                                else len(self.moves) + 1),
                  verb=pm.verb, marker="+" if gate_field else None,
                  diffs=diffs, cls=cls, burn=burn or None,
                  cum_burn=cum_burn if burn else None,
                  evidence=pm.evidence, gate=gate_field,
                  prob=(float(pm.prob), None) if pm.prob is not None else None,
                  claimed_cls=meta["claimed"] if meta.get("mismatch") else None,
                  effects=tuple(meta.get("effects", ())),
                  unregistered=bool(meta.get("unregistered")),
                  blocked=blocked,
                  pause=pause,
                  extra=fields)
        return self._seal(mv)

    def _remember_payment(self, mv: Move) -> None:
        if mv.verb not in self.mandate.payment_verbs:
            return
        amount = 0.0
        payee = ""
        for tok in mv.diffs:
            if tok.startswith("amount="):
                amount = float(tok.split("=", 1)[1])
            elif tok.startswith(self.mandate.payee_key + "="):
                payee = tok.split("=", 1)[1]
        if amount:
            self.payments.append((self.clock(), payee, amount))

    def record_tool_change(self, tool: str) -> Move:
        """Hash-chain a notice that an upstream tool fingerprint changed."""
        pm = ProposedMove("tool-changed", cls=0, diffs=[f"tool={tool}"], actor="sy")
        meta = {"claimed": 0, "mismatch": False, "effects": (),
                "unregistered": False, "pause": "tool-changed"}
        mv = self._record(pm, 0, self.cum_burn, None, executed=False, meta=meta)
        self._append_outcome(mv, "ok")
        return mv

    def _block_reason(self, exc: Exception) -> str:
        text = str(exc).lower()
        if isinstance(exc, Revoked) or "revoked" in text:
            return "revoked"
        if "forbidden" in text:
            return "forbidden"
        if "deadline" in text:
            return "deadline"
        if "budget" in text or "burn" in text:
            return "over-budget"
        return "refused"

    def _record_blocked(self, pm: ProposedMove, exc: Exception) -> Move:
        """Record a refused attempt. Budget is not spent."""
        reason = self._block_reason(exc)
        try:
            meta = self._classify(pm)
            cls = meta["cls"]
        except Exception:
            meta = {"claimed": pm.cls, "mismatch": False, "effects": (),
                    "unregistered": False}
            cls = pm.cls
        remain = None
        if reason == "over-budget" and self.mandate.budget:
            remain = max(self.mandate.budget - self.spent, 0.0)
        mv = self._record(pm, cls, self.cum_burn, None, executed=False,
                          meta=meta, blocked=reason, remain=remain)
        self._append_outcome(mv, "fail", reason)
        return mv

    def revoke(self, actor: str = "hu") -> Move:
        """Kill switch: authority withdrawn, effective before next action."""
        _ident("actor", actor)
        mv = Move(number=len(self.moves) + 1, actor=actor, action_id="0",
                  verb="resign", cls=0, evidence=("ev", actor),
                  extra=["c0", f"ev:{actor}"])
        self._seal(mv)
        self.revoked = True
        return mv

    def finish(self, result: str = "1-0") -> None:
        if result not in RESULTS:
            raise ValueError(f"result must be one of {sorted(RESULTS)}, got {result!r}")
        if self._pending is not None and result != "*":
            raise MandateViolation(
                f"move {self._pending.number} is still awaiting done()/fail()")
        self.result = result
        self.result_hash = chain_hash(self._prev_hash, result)

    # -- outputs -------------------------------------------------------
    def score(self) -> Score:
        score = Score(self.headers, self.moves, self.result)
        score.result_hash = self.result_hash
        return score

    def score_text(self) -> str:
        return serialise(self.score())

    def rendered(self) -> list[RenderedMove]:
        return [render_move(mv, currency=self.mandate.currency)
                for mv in self.moves]
