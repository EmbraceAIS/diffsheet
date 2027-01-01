/** Deterministic human rendering of Diffsheet moves. Port of diffsheet/render.py. */

import { formatG } from "./format.js";
import { Move, Score } from "./notation.js";

export const CLASS_CHIPS: Record<number, [string, string]> = {
  0: ["routine", "blue"],
  1: ["material", "amber"],
  2: ["irreversible", "red"],
  3: ["prohibited", "red"],
};

const TEMPLATES = {
  en: {
    actor: { hu: "You", ag: "Agent", sy: "System" } as Record<string, string>,
    did: "{actor} {verb}{diffs}.",
    proposed: "{actor} proposed to {verb_base}{diffs}.",
    failed: "{actor} failed to {verb_base}{diffs}.",
    diff_set: " ({key}: {value})",
    diff_change: " ({key}: {old} to {new})",
    diff_delta: " ({key} {delta})",
    gate_ok: " Approved by {decider}.",
    gate_no: " Rejected by {decider}.",
    gate_esc: " Escalated by {decider} for renegotiation.",
    gate_pending: " Waiting for approval.",
    verified: " Verified by {who}.",
    claimed: " Claimed by {who}, not yet verified.",
    blunder: " Flagged: small change, huge consequence.",
    budget: "budget {pct}%",
    likely: "{pct}% likely",
    verified_chip: "verified",
    claimed_chip: "claimed, unverified",
    gate_chip: "your approval needed",
    approved_chip: "approved by {decider}",
    class_corrected: " Agent claimed {claimed}; host registry class applies.",
    class_corrected_chip: "class corrected",
    unregistered: " Verb not in host registry; treated as irreversible.",
    unregistered_chip: "unregistered verb",
    proposed_chip: "proposed, awaiting outcome",
    failed_chip: "failed",
  },
};

export class Chip {
  constructor(public label: string, public colour: string) {}
}

export class RenderedMove {
  constructor(
    public number: number,
    public sentence: string,
    public chips: Chip[] = [],
    public line = "",
  ) {}
}

const VERB_PHRASES: Record<string, string> = {
  "req-quotes": "requested quotes",
  "request-quotes": "requested quotes",
  "recv-quotes": "received quotes",
  "receive-quotes": "received quotes",
  "hold-slot": "held the slot",
  "pay-deposit": "paid the deposit",
  pay: "paid",
  "list-suppliers": "listed suppliers",
  "request-quote": "requested a quote",
  "confirm-delivery": "confirmed delivery",
  verify: "verified the outcome",
  "backup-vendor": "lined up the backup vendor",
  "send-email": "sent the email",
  "send-message": "sent the message",
  book: "booked",
  cancel: "cancelled",
  refund: "refunded",
  approve: "approved",
  reject: "rejected",
  escalate: "escalated",
  renegotiate: "renegotiated",
  revoke: "revoked the mandate",
  resign: "stopped the work (kill switch)",
};

function humanise(verb: string): string {
  if (VERB_PHRASES[verb]) return VERB_PHRASES[verb];
  const words = verb.replaceAll("-", " ").split(/\s+/).filter(Boolean);
  if (words.length && !/(ed|d)$/.test(words[0])) {
    words[0] = words[0] + (words[0].endsWith("e") ? "d" : "ed");
  }
  return words.join(" ");
}

function fill(tpl: string, values: Record<string, string>): string {
  return tpl.replace(/\{(\w+)\}/g, (_, key: string) => values[key] ?? "");
}

function diffPhrase(tpl: (typeof TEMPLATES)["en"], diffs: string[]): string {
  const out: string[] = [];
  for (const d of diffs) {
    if (d.includes(":") && d.includes(">")) {
      const [key, rest] = splitOnce(d, ":");
      const [oldV, newV] = splitOnce(rest, ">");
      out.push(fill(tpl.diff_change, { key, old: oldV, new: newV }));
    } else if (d.includes("=")) {
      const [key, value] = splitOnce(d, "=");
      out.push(fill(tpl.diff_set, { key, value }));
    } else {
      for (let i = 0; i < d.length; i++) {
        if ((d[i] === "+" || d[i] === "-") && i > 0) {
          out.push(fill(tpl.diff_delta, { key: d.slice(0, i), delta: d.slice(i) }));
          break;
        }
      }
    }
  }
  return out.join("");
}

function splitOnce(text: string, sep: string): [string, string] {
  const i = text.indexOf(sep);
  return [text.slice(0, i), text.slice(i + sep.length)];
}

export function renderMove(
  mv: Move,
  locale = "en",
  actorNames?: Record<string, string>,
): RenderedMove {
  const tpl = TEMPLATES[locale as "en"];
  const names = { ...tpl.actor, ...(actorNames || {}) };
  const actor = names[mv.actor] || mv.actor;
  const diffs = diffPhrase(tpl, mv.diffs);
  const verbBase = mv.verb.replaceAll("-", " ");
  let sentence: string;
  if (mv.outcome === "fail") {
    sentence = fill(tpl.failed, { actor, verb_base: verbBase, diffs });
  } else if (mv.outcome === "proposed") {
    sentence = fill(tpl.proposed, { actor, verb_base: verbBase, diffs });
  } else {
    sentence = fill(tpl.did, { actor, verb: humanise(mv.verb), diffs });
  }
  const chips: Chip[] = [];
  if (mv.cls !== null) {
    const [label, colour] = CLASS_CHIPS[mv.cls];
    chips.push(new Chip(label, colour));
  }
  if (mv.outcome === "fail") chips.push(new Chip(tpl.failed_chip, "red"));
  else if (mv.outcome === "proposed") chips.push(new Chip(tpl.proposed_chip, "amber"));
  if (mv.marker === "??") {
    sentence += tpl.blunder;
    chips.push(new Chip("blunder risk", "red"));
  }
  if (mv.claimed_cls !== null) {
    sentence += fill(tpl.class_corrected, { claimed: CLASS_CHIPS[mv.claimed_cls][0] });
    chips.push(new Chip(tpl.class_corrected_chip, "amber"));
  }
  if (mv.unregistered) {
    sentence += tpl.unregistered;
    chips.push(new Chip(tpl.unregistered_chip, "amber"));
  }
  if (mv.prob !== null) {
    chips.push(new Chip(fill(tpl.likely, { pct: formatG(mv.prob[0]) }), "amber"));
  }
  if (mv.cum_burn !== null) {
    chips.push(new Chip(fill(tpl.budget, { pct: formatG(mv.cum_burn) }), "amber"));
  }
  if (mv.gate !== null) {
    const decision = mv.gate.decision;
    const decider = mv.gate.decider;
    const deciderName = decider ? names[decider] || decider : decider || "";
    if (decision === "ok") {
      sentence += fill(tpl.gate_ok, { decider: deciderName });
      chips.push(new Chip(fill(tpl.approved_chip, { decider: deciderName }), "green"));
    } else if (decision === "no") {
      sentence += fill(tpl.gate_no, { decider: deciderName });
      chips.push(new Chip("rejected", "red"));
    } else if (decision === "esc") {
      sentence += fill(tpl.gate_esc, { decider: deciderName });
    } else {
      sentence += tpl.gate_pending;
      chips.push(new Chip(tpl.gate_chip, "red"));
    }
  }
  if (mv.evidence !== null) {
    const [kind, whoRaw] = mv.evidence;
    const who = whoRaw || "unknown";
    if (kind === "ev") {
      sentence += fill(tpl.verified, { who });
      chips.push(new Chip(tpl.verified_chip, "green"));
    } else {
      sentence += fill(tpl.claimed, { who });
      chips.push(new Chip(tpl.claimed_chip, "amber"));
    }
  }
  let line = mv.canonical();
  if (mv.sig) line += ` sig:${mv.sig}`;
  if (mv.hash) line += ` ^${mv.hash}`;
  if (mv.outcome === "ok" || mv.outcome === "fail") {
    line += ` ${mv.number}=${mv.outcome}`;
    if (mv.outcome_reason) line += `:${mv.outcome_reason}`;
  }
  return new RenderedMove(mv.number, sentence, chips, line);
}

export function renderScore(score: Score, locale = "en"): RenderedMove[] {
  return score.moves.map((mv) => renderMove(mv, locale));
}
