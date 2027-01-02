"""Persist and resume a Diffsheet proxy session.

The score is written after every recorded move. A restart reloads the
hash chain, spent budget, and move numbers. A gate that was waiting when
the process died is recorded as rejected.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

from .notation import parse, serialise
from .runtime import Mandate, ProposedMove, Runtime


def session_paths(session_dir: str) -> dict[str, str]:
    return {
        "dir": session_dir,
        "score": os.path.join(session_dir, "score.dsheet"),
        "meta": os.path.join(session_dir, "session.json"),
        "pending": os.path.join(session_dir, "pending.json"),
        "log": os.path.join(session_dir, "log.txt"),
        "tools": os.path.join(session_dir, "tools.json"),
        "approval_url": os.path.join(session_dir, "approval.url"),
        "approval_code": os.path.join(session_dir, "approval.code"),
        "revoke": os.path.join(session_dir, "REVOKE"),
    }


def write_private(path: str, text: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
        os.chmod(directory, 0o700)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def lock_session_files(session_dir: str) -> None:
    if not session_dir or not os.path.isdir(session_dir):
        return
    os.chmod(session_dir, 0o700)
    for name in os.listdir(session_dir):
        path = os.path.join(session_dir, name)
        if os.path.isfile(path):
            os.chmod(path, 0o600)


def _payments_from_moves(runtime: Runtime) -> list[tuple[float, str, float]]:
    payments = []
    key = runtime.mandate.payee_key + "="
    for mv in runtime.moves:
        if mv.verb not in runtime.mandate.payment_verbs:
            continue
        if mv.outcome != "ok":
            continue
        amount = _amount_of(mv)
        payee = ""
        for tok in mv.diffs:
            if tok.startswith(key):
                payee = tok.split("=", 1)[1]
        if amount:
            payments.append((0.0, payee, amount))
    return payments


def _amount_of(move) -> float:
    for tok in move.extra:
        if tok.startswith("amount="):
            try:
                return float(tok.split("=", 1)[1])
            except ValueError:
                return 0.0
    return 0.0


def save_runtime(runtime: Runtime, session_dir: str, *,
                 started_unix: float, pending: dict | None = None) -> None:
    os.makedirs(session_dir, exist_ok=True)
    os.chmod(session_dir, 0o700)
    paths = session_paths(session_dir)
    score = runtime.score_text()
    tmp = paths["score"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(score)
        fh.write("\n")
    os.replace(tmp, paths["score"])
    meta = {
        "spent": runtime.spent,
        "cum_burn": runtime.cum_burn,
        "revoked": runtime.revoked,
        "started_unix": started_unix,
        "result": runtime.result,
        "payments": [
            {"t": when, "payee": payee, "amount": amount}
            for when, payee, amount in runtime.payments
        ],
    }
    tmp = paths["meta"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, paths["meta"])
    lines = []
    for rendered in runtime.rendered():
        lines.append(f"{rendered.number}. {rendered.sentence}")
    with open(paths["log"], "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + ("\n" if lines else ""))
    if pending is None:
        if os.path.exists(paths["pending"]):
            os.remove(paths["pending"])
    else:
        tmp = paths["pending"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(pending, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, paths["pending"])
    lock_session_files(session_dir)


def load_pending(session_dir: str) -> dict | None:
    path = session_paths(session_dir)["pending"]
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def restore_runtime(outcome: str, mandate: Mandate, session_dir: str,
                    approval=None, signing_keys=None) -> tuple[Runtime, float]:
    """Rebuild a Runtime from disk. Returns (runtime, started_unix)."""
    paths = session_paths(session_dir)
    started_unix = time.time()
    runtime = Runtime(outcome, mandate, approval=approval,
                      signing_keys=signing_keys)
    if not os.path.exists(paths["score"]):
        return runtime, started_unix
    with open(paths["score"], encoding="utf-8") as fh:
        text = fh.read()
    if not text.strip():
        return runtime, started_unix
    score = parse(text)
    runtime.headers = list(score.headers)
    runtime.moves = list(score.moves)
    runtime.result = score.result
    runtime.result_hash = score.result_hash
    spent = 0.0
    burn = 0.0
    for mv in runtime.moves:
        if mv.verb == "resign":
            runtime.revoked = True
        if mv.gate and mv.gate.get("decision") == "no":
            continue
        if mv.outcome == "fail" or mv.blocked:
            continue
        if mv.outcome in (None, "ok", "proposed"):
            amount = _amount_of(mv)
            spent += amount
            if mandate.budget and amount:
                burn += amount / mandate.budget * 100.0
            elif mv.burn:
                burn += float(mv.burn)
    runtime.spent = spent
    runtime.cum_burn = burn
    if runtime.moves:
        last = runtime.moves[-1]
        runtime._prev_hash = last.outcome_hash or last.hash or runtime._prev_hash
        if last.outcome == "proposed":
            runtime._pending = last
            runtime._pending_amount = _amount_of(last)
            runtime._pending_burn = (
                runtime._pending_amount / mandate.budget * 100.0
                if mandate.budget and runtime._pending_amount else 0.0)
    if os.path.exists(paths["meta"]):
        with open(paths["meta"], encoding="utf-8") as fh:
            meta = json.load(fh)
        started_unix = float(meta.get("started_unix") or started_unix)
        runtime.revoked = bool(meta.get("revoked") or runtime.revoked)
        restored = []
        for row in meta.get("payments") or []:
            restored.append((float(row["t"]), str(row.get("payee") or ""),
                             float(row["amount"])))
        if restored:
            runtime.payments = restored
        else:
            runtime.payments = _payments_from_moves(runtime)
    elapsed = max(0.0, time.time() - started_unix)
    runtime.started = runtime.clock() - elapsed
    return runtime, started_unix


def pending_to_move(pending: dict) -> ProposedMove:
    evidence = pending.get("evidence")
    ev = tuple(evidence) if evidence else None
    return ProposedMove(
        pending.get("verb") or "unknown",
        cls=int(pending.get("cls") or 2),
        amount=float(pending.get("amount") or 0),
        diffs=list(pending.get("diffs") or []),
        evidence=ev,
    )


def reject_interrupted_gate(runtime: Runtime, pending: dict) -> None:
    """Record a crash-time pending approval as rejected."""
    move = pending_to_move(pending)
    original = runtime.approval
    runtime.approval = lambda req: False
    try:
        runtime.execute(move)
    except Exception:
        # GateRejected is the expected path; the rejection is recorded.
        pass
    finally:
        runtime.approval = original
