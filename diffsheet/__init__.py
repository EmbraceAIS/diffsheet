"""Diffsheet: a chess-like scoresheet and rulebook for supervising AI agents.

Agents work silently inside limits you set, and only interrupt you when
it truly matters. Draft v0.2 -- see docs/ and README known-gaps.
"""
from .notation import (Move, NotationError, Score, compact_hash, parse, rehash,
                       serialise, sign_move, sign_score, validate,
                       verify_signatures)
from .render import Chip, RenderedMove, render_move, render_score
from .runtime import (GateRejected, GateRequest, Mandate, MandateViolation,
                      ProposedMove, Revoked, Runtime, VerbSpec)

__version__ = "0.2.0"
__all__ = ["Move", "NotationError", "Score", "compact_hash", "parse", "rehash",
           "serialise", "sign_move", "sign_score", "validate",
           "verify_signatures",
           "Chip", "RenderedMove", "render_move", "render_score",
           "GateRejected", "GateRequest", "Mandate", "MandateViolation",
           "ProposedMove", "Revoked", "Runtime", "VerbSpec", "__version__"]
