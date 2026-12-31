"""Reference runtime: mandate enforcement before execution (spec v0.4).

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

This is a reference implementation for the draft spec, not a hardened
security boundary: the host must still sandbox real side effects.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .notation import (EFFECTS_RE, Move, Score, chain_hash, genesis_hash,
                       serialise, sign_move)
from .render import RenderedMove, render_move


class MandateViolation(Exception):
    """Move is outside the mandate; rejected before execution."""


class GateRejected(Exception):
    """Human declined at the gate; the move did not execute."""


class Revoked(Exception):
    """Kill switch pulled; no further moves are legal."""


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
        if isinstance(spec, VerbSpec):
            out[verb] = spec
        elif isinstance(spec, int):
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
    # Host verb registry (fix 1). None = legacy claimed-class behaviour.
    # Required in spirit for consequential verbs: with a registry the
    # agent cannot self-classify down to dodge a gate.
    verbs: dict | None = None

    def __post_init__(self):
        self.verbs = _normalise_registry(self.verbs)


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


class Runtime:
    def __init__(self, outcome: str, mandate: Mandate,
                 approval: ApprovalCallback | None = None,
                 outcome_id: str = "outcome@v1", mandate_id: str = "m1@v1",
                 clock: Callable[[], float] = time.monotonic,
                 signing_keys=None):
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
        self.headers = [
            ("Diffsheet", "0.1"),
            ("Outcome", f"{outcome_id} {outcome}"),
            ("Mandate", f"{mandate_id} budget<={mandate.budget:g}"),
            ("Actors", "hu=principal ag=agent sy=system root=hu"),
        ]
        self.moves: list[Move] = []
        self._prev_hash = genesis_hash(Score(self.headers, []))

    # -- legality ------------------------------------------------------
    def _burn_of(self, pm: ProposedMove) -> float:
        if pm.burn_pct is not None:
            return pm.burn_pct
        if self.mandate.budget and pm.amount:
            return pm.amount / self.mandate.budget * 100.0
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
        return cls, new_burn, reason, meta

    # -- execution -----------------------------------------------------
    def execute(self, pm: ProposedMove) -> Move:
        """Check legality, gate if required, then record the move.

        The host performs the real side effect only after this returns
        without raising (or binds it inside its approval flow).
        """
        cls, new_burn, reason, meta = self.check_legal(pm)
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
            gate_field = {"timed_s": self.mandate.timed_cancel_s,
                          "decision": "ok" if approved else "no",
                          "decider": self.mandate.approver}
            if not approved:
                self._record(pm, cls, new_burn, gate_field, executed=False,
                             meta=meta)
                raise GateRejected(f"gate declined: {pm.verb} ({reason})")
        self.spent += pm.amount
        self.cum_burn = new_burn
        return self._record(pm, cls, new_burn, gate_field, executed=True,
                            meta=meta)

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
                meta: dict | None = None) -> Move:
        meta = meta or {}
        burn = self._burn_of(pm) if executed else 0.0
        fields = list(pm.diffs)
        if pm.amount:
            fields.append(f"amount={pm.amount:g}")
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
            fields.append(f"p{pm.prob:g}%")
        if gate_field:
            fields.append(f"G{gate_field['timed_s']}s="
                          f"{gate_field['decision']}:{gate_field['decider']}")
        if pm.evidence:
            fields.append(f"{pm.evidence[0]}:{pm.evidence[1]}")
        mv = Move(number=len(self.moves) + 1, actor=pm.actor,
                  # Always emit [action-id]: without it actor+verb run
                  # together and do not round-trip through the parser.
                  action_id=str(pm.action_id if pm.action_id is not None
                                else len(self.moves) + 1),
                  verb=pm.verb, marker="+" if gate_field else None,
                  diffs=list(pm.diffs), cls=cls, burn=burn or None,
                  cum_burn=cum_burn if burn else None,
                  evidence=pm.evidence, gate=gate_field,
                  prob=(pm.prob, None) if pm.prob is not None else None,
                  claimed_cls=meta["claimed"] if meta.get("mismatch") else None,
                  effects=tuple(meta.get("effects", ())),
                  unregistered=bool(meta.get("unregistered")),
                  extra=fields)
        return self._seal(mv)

    def revoke(self, actor: str = "hu") -> Move:
        """Kill switch: authority withdrawn, effective before next action."""
        mv = Move(number=len(self.moves) + 1, actor=actor, action_id="0",
                  verb="resign", cls=0, evidence=("ev", actor),
                  extra=["c0", f"ev:{actor}"])
        self._seal(mv)
        self.revoked = True
        return mv

    def finish(self, result: str = "1-0") -> None:
        self.result = result

    # -- outputs -------------------------------------------------------
    def score(self) -> Score:
        return Score(self.headers, self.moves, self.result)

    def score_text(self) -> str:
        return serialise(self.score())

    def rendered(self) -> list[RenderedMove]:
        return [render_move(mv) for mv in self.moves]
