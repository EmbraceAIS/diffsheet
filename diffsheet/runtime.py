"""Reference runtime: mandate enforcement before execution (spec v0.4).

The mandate is a move generator, not a warning system: forbidden or
over-budget moves are rejected *before* they execute, so they never enter
the record as done. Consequential moves pause at a Gate; the host app
supplies the approval callback (card, push, CLI prompt -- its choice).
Cumulative mandate burn is tracked across moves, so salami fragmentation
(many small routine buys) escalates class and eventually gates.

This is a reference implementation for the draft spec, not a hardened
security boundary: the host must still sandbox real side effects.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .notation import Move, Score, chain_hash, genesis_hash, serialise
from .render import RenderedMove, render_move


class MandateViolation(Exception):
    """Move is outside the mandate; rejected before execution."""


class GateRejected(Exception):
    """Human declined at the gate; the move did not execute."""


class Revoked(Exception):
    """Kill switch pulled; no further moves are legal."""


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


@dataclass
class ProposedMove:
    verb: str
    cls: int = 0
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


# Host approval callback: return True to approve, False to reject.
ApprovalCallback = Callable[[GateRequest], bool]


class Runtime:
    def __init__(self, outcome: str, mandate: Mandate,
                 approval: ApprovalCallback | None = None,
                 outcome_id: str = "outcome@v1", mandate_id: str = "m1@v1",
                 clock: Callable[[], float] = time.monotonic):
        self.mandate = mandate
        self.approval = approval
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

    def check_legal(self, pm: ProposedMove) -> tuple[int, float, str | None]:
        """Return (effective_cls, new_cum_burn, gate_reason|None).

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
        # Salami escalation: cumulative burn raises effective class.
        cls, reason = pm.cls, None
        notify_at, gate_at = self.mandate.salami_thresholds
        if self.cum_burn < gate_at <= new_burn:
            cls = max(cls, 2)
            reason = f"cumulative burn crossed {gate_at:g}% (salami escalation)"
        elif self.cum_burn < notify_at <= new_burn:
            cls = max(cls, 1)
        if cls in self.mandate.gate_classes:
            reason = reason or f"consequence class c{cls} requires a gate"
        if pm.verb in self.mandate.gate_verbs:
            reason = reason or f"verb {pm.verb!r} always gates"
        return cls, new_burn, reason

    # -- execution -----------------------------------------------------
    def execute(self, pm: ProposedMove) -> Move:
        """Check legality, gate if required, then record the move.

        The host performs the real side effect only after this returns
        without raising (or binds it inside its approval flow).
        """
        cls, new_burn, reason = self.check_legal(pm)
        gate_field = None
        if reason is not None:
            if self.approval is None:
                raise MandateViolation(f"gate required ({reason}) but no approval callback")
            req = GateRequest(pm, cls, new_burn, self.mandate.timed_cancel_s, reason)
            approved = bool(self.approval(req))
            gate_field = {"timed_s": self.mandate.timed_cancel_s,
                          "decision": "ok" if approved else "no",
                          "decider": self.mandate.approver}
            if not approved:
                self._record(pm, cls, new_burn, gate_field, executed=False)
                raise GateRejected(f"gate declined: {pm.verb} ({reason})")
        self.spent += pm.amount
        self.cum_burn = new_burn
        return self._record(pm, cls, new_burn, gate_field, executed=True)

    def _record(self, pm, cls, cum_burn, gate_field, executed: bool) -> Move:
        burn = self._burn_of(pm) if executed else 0.0
        fields = list(pm.diffs)
        if pm.amount:
            fields.append(f"amount={pm.amount:g}")
        fields.append(f"c{cls}")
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
                  action_id=str(pm.action_id) if pm.action_id is not None else None,
                  verb=pm.verb, marker="+" if gate_field else None,
                  diffs=list(pm.diffs), cls=cls, burn=burn or None,
                  cum_burn=cum_burn if burn else None,
                  evidence=pm.evidence, gate=gate_field,
                  prob=(pm.prob, None) if pm.prob is not None else None,
                  extra=fields)
        mv.hash = chain_hash(self._prev_hash, mv)
        self._prev_hash = mv.hash
        self.moves.append(mv)
        return mv

    def revoke(self, actor: str = "hu") -> Move:
        """Kill switch: authority withdrawn, effective before next action."""
        mv = Move(number=len(self.moves) + 1, actor=actor, action_id="0",
                  verb="resign", cls=0, evidence=("ev", actor),
                  extra=["c0", f"ev:{actor}"])
        mv.hash = chain_hash(self._prev_hash, mv)
        self._prev_hash = mv.hash
        self.moves.append(mv)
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
