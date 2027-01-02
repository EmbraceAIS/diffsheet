#!/usr/bin/env python3
"""Blood-style Diffsheet validator (style-level prototype, Jan '27).

Inspired by Blood (github.com/anomalyco/blood), Anomaly's agent-native
language where functions declare the effects they use -- file system,
network, clock -- and undeclared access is refused. That is the same
move Diffsheet makes for agents: mandate as legal-move generation,
illegal moves don't exist rather than carrying warnings.

Honest label: this is Python written in Blood's typed-effects *style*,
not compiled Blood. Blood is pre-alpha; no toolchain is required or
used here. A separate experimental checker that reads real Blood
`needs` / `fails` declarations lives in `packages/diffsheet-blood`
(TypeScript, pre-alpha, no affiliation with Blood or Anomaly).
Every function below declares its effects with @effects(...);
effectful primitives check the declaration at runtime and refuse
undeclared access. Pure functions declare @effects() -- the empty set.

Usage:
    python3 examples/blood_validator.py examples/transactional.dsheet
    python3 examples/blood_validator.py score.dsheet --key ag=secret

Exit code 0 = PASS, 1 = FAIL, 2 = usage/IO error.
"""
from __future__ import annotations

import argparse
import sys
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diffsheet.notation import NotationError, parse, validate, verify_signatures

# -- typed effects, Blood-style -----------------------------------------
# Effects are capabilities. A function may only exercise effects it
# declared; anything else is refused before it happens -- exactly how a
# Diffsheet mandate refuses an illegal move before execution.
FS = "fs"
NET = "net"
CLOCK = "clock"
KNOWN_EFFECTS = frozenset({FS, NET, CLOCK})


class UndeclaredEffect(RuntimeError):
    """Raised when code exercises an effect it did not declare."""


_current: ContextVar[frozenset | None] = ContextVar("declared_effects", default=None)


def effects(*declared: str):
    """Declare a function's effects. @effects() means pure."""
    unknown = set(declared) - KNOWN_EFFECTS
    if unknown:
        raise ValueError(f"unknown effects {sorted(unknown)}; known: {sorted(KNOWN_EFFECTS)}")
    declared_set = frozenset(declared)

    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            caller = _current.get()
            if caller is not None and not declared_set <= caller:
                raise UndeclaredEffect(
                    f"{fn.__qualname__} declares {sorted(declared_set)} but caller "
                    f"declared only {sorted(caller)} -- refused")
            token = _current.set(declared_set)
            try:
                return fn(*args, **kwargs)
            finally:
                _current.reset(token)

        wrapper.declared_effects = declared_set
        return wrapper

    return deco


def _require(effect: str, what: str) -> None:
    declared = _current.get()
    if declared is None or effect not in declared:
        raise UndeclaredEffect(
            f"{what} needs effect {effect!r}, declared: "
            f"{sorted(declared) if declared is not None else 'none'} -- refused")


@effects(FS)
def read_score_file(path: str) -> str:
    _require(FS, "reading a score file")
    return Path(path).read_text(encoding="utf-8")


# -- validation checks (all pure: text in, verdict out) ------------------

@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.ok for c in self.checks)

    def add(self, name: str, ok: bool, detail: str) -> None:
        self.checks.append(Check(name, ok, detail))


@effects()
def check_parse(text: str, report: Report):
    """Parse; unknown fields are rejected by the parser (legibility)."""
    try:
        score = parse(text)
    except NotationError as exc:
        report.add("parse + legibility (unknown fields rejected)", False, str(exc))
        return None
    report.add("parse + legibility (unknown fields rejected)", True,
               f"{len(score.moves)} moves, result {score.result or 'ongoing'}")
    return score


@effects()
def check_chain_and_burn(score, report: Report) -> None:
    """Hash chain, stated-vs-computed cumulative burn, numbering."""
    try:
        info = validate(score)
    except NotationError as exc:
        report.add("hash chain + cumulative burn", False, str(exc))
        return
    over = info["cum_burn_pct"] > 100.0
    report.add("hash chain + cumulative burn", not over,
               f"cumulative burn {info['cum_burn_pct']:g}%"
               + (" -- over 100%, mandate breach" if over else "")
               + (f"; events: {'; '.join(info['events'])}" if info["events"] else ""))
    for warning in info["warnings"]:
        report.add("warning", True, warning)


@effects()
def check_gates(score, report: Report) -> None:
    """Every c2/c3 move must carry an approved gate with a decider."""
    bad = []
    for mv in score.moves:
        if (mv.cls or 0) >= 2:
            gate = mv.gate or {}
            if gate.get("decision") != "ok" or not gate.get("decider"):
                bad.append(f"move {mv.number} {mv.verb} c{mv.cls} has no approved gate")
    gated = sum(1 for mv in score.moves if (mv.cls or 0) >= 2)
    report.add("gate present on every c2/c3 move", not bad,
               "; ".join(bad) if bad else f"{gated} consequential move(s), all gated")


@effects()
def check_signatures(score, keys: dict | None, report: Report) -> None:
    """Verify sig: lines when present (needs --key actor=secret)."""
    signed = sum(1 for mv in score.moves if mv.sig)
    if not signed:
        report.add("signatures", True, "none present (unsigned score)")
        return
    if not keys:
        report.add("signatures", False,
                   f"{signed} signed line(s) but no --key supplied; authorship unverifiable")
        return
    try:
        info = verify_signatures(score, keys)
    except NotationError as exc:
        report.add("signatures", False, str(exc))
        return
    report.add("signatures", True,
               f"{info['signed']} verified, {info['unsigned']} unsigned")


@effects()
def validate_text(text: str, keys: dict | None = None) -> Report:
    report = Report()
    score = check_parse(text, report)
    if score is not None:
        check_chain_and_burn(score, report)
        check_gates(score, report)
        check_signatures(score, keys, report)
    return report


@effects(FS)
def validate_file(path: str, keys: dict | None = None) -> Report:
    return validate_text(read_score_file(path), keys)


@effects(FS)
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("score", help="path to a .dsheet file")
    parser.add_argument("--key", action="append", default=[],
                        metavar="ACTOR=SECRET",
                        help="signing key for sig: verification (repeatable)")
    args = parser.parse_args(argv)
    keys = {}
    for item in args.key:
        if "=" not in item:
            print(f"bad --key {item!r}, expected ACTOR=SECRET", file=sys.stderr)
            return 2
        actor, secret = item.split("=", 1)
        keys[actor] = secret
    try:
        report = validate_file(args.score, keys or None)
    except OSError as exc:
        print(f"cannot read {args.score}: {exc}", file=sys.stderr)
        return 2
    print(f"Diffsheet validator (Blood-style effects) -- {args.score}")
    for check in report.checks:
        print(f"  [{'ok' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    print("PASS" if report.passed else "FAIL")
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
