/** Deterministic human rendering of Diffsheet moves. Port of diffsheet/render.py. */

import { formatG } from "./format.js";
import { Move, Score } from "./notation.js";
import { quoteUntrusted } from "./untrusted.js";

export const CLASS_CHIPS: Record<number, [string, string]> = {
  0: ["routine", "blue"],
  1: ["material", "amber"],
  2: ["irreversible", "red"],
  3: ["prohibited", "red"],
};

const TEMPLATES = {
  en: {
    actor: { hu: "You", ag: "Agent", sy: "System" } as Record<string, string>,
    did: "{actor} {verb}{amount}{diffs}.",
    asked: "{actor} asked to {verb_base}{amount}{diffs}.",
    tried: "{actor} tried to {verb_base}{amount}{diffs}.",
    proposed: "{actor} proposed to {verb_base}{amount}{diffs}.",
    failed: "{actor} failed to {verb_base}{amount}{diffs}.",
    diff_set: " ({key}: {value})",
    diff_change: " ({key}: {old} to {new})",
    diff_delta: " ({key} {delta})",
    gate_ok: " Approved by {decider}.",
    gate_no: " Rejected by {decider}.",
    gate_esc: " Escalated by {decider} for renegotiation.",
    gate_pending: " Waiting for approval.",
    nothing: " Nothing was paid.",
    blocked_forbidden: " Blocked: not allowed by the rules.",
    blocked_budget: " Blocked: over the remaining budget of {remain}.",
    blocked_deadline: " Blocked: the deadline has passed.",
    blocked_revoked: " Blocked: the mandate was revoked.",
    blocked_other: " Blocked: {reason}.",
    pause_velocity: " Paused: {detail}.",
    pause_duplicate: " Paused: same payee and amount within {window}.",
    pause_unknown_payee: " Paused: payee unknown.",
    nothing_bought: " Nothing was bought.",
    nothing_done: " Nothing was done.",
    pause_new_payee: " Paused: first payment to a payee that is not on the allowlist.",
    pause_payee_cap: " Paused: this payment would pass the per-payee cap.",
    pause_daily_cap: " Paused: this payment would pass the daily cap.",
    pause_tool_changed: " Paused: this tool's name, description, or schema changed.",
    pause_other: " Paused: {reason}.",
    verified: " Verified by {who}.",
    claimed: " Claimed by {who}, not yet verified.",
    blunder: " Flagged: small change, huge consequence.",
    budget: "budget {pct}%",
    likely: "{pct}% likely",
    verified_chip: "verified",
    claimed_chip: "claimed, unverified",
    gate_chip: "your approval needed",
    approved_chip: "approved by {decider}",
    blocked_chip: "blocked",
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
    if (d.startsWith("amount=") || d.startsWith("remain=") || d.startsWith("window=") || d.startsWith("detail=")) continue;
    if (d.includes(":") && d.includes(">")) {
      const [key, rest] = splitOnce(d, ":");
      const [oldV, newV] = splitOnce(rest, ">");
      out.push(fill(tpl.diff_change, { key, old: quoteUntrusted(oldV), new: quoteUntrusted(newV) }));
    } else if (d.includes("=")) {
      const [key, value] = splitOnce(d, "=");
      out.push(fill(tpl.diff_set, { key, value: quoteUntrusted(value) }));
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

const ASK_PHRASES: Record<string, string> = {
  pay: "pay",
  "pay-deposit": "pay the deposit",
  "send-email": "send email",
  "send-message": "send the message",
  "hold-slot": "hold the slot",
  "confirm-delivery": "confirm delivery",
  "list-suppliers": "list suppliers",
  "request-quote": "request a quote",
};

function indianGroup(n: number): string {
  const sign = n < 0 ? "-" : "";
  n = Math.abs(n);
  const whole = Math.trunc(n);
  const frac = n - whole;
  const digits = String(whole);
  let grouped = digits;
  if (digits.length > 3) {
    const head = digits.slice(0, -3);
    const tail = digits.slice(-3);
    const parts: string[] = [];
    let rest = head;
    while (rest.length > 2) {
      parts.push(rest.slice(-2));
      rest = rest.slice(0, -2);
    }
    if (rest) parts.push(rest);
    grouped = parts.reverse().join(",") + "," + tail;
  }
  if (frac) grouped += frac.toFixed(2).slice(1);
  return sign + grouped;
}

export function formatAmount(amount: number, currency?: string | null): string {
  if (currency === "INR") {
    return "₹" + indianGroup(amount);
  }
  return Number.isInteger(amount) ? amount.toLocaleString("en-US") : amount.toFixed(2);
}

function tokenValue(mv: Move, prefix: string): number | null {
  for (const tok of [...mv.diffs, ...mv.extra]) {
    if (tok.startsWith(prefix)) {
      const value = Number(tok.slice(prefix.length));
      return Number.isFinite(value) ? value : null;
    }
  }
  return null;
}

function didNotHappen(mv: Move): boolean {
  if (mv.blocked) return true;
  if (mv.outcome === "fail" || mv.outcome === "proposed") return true;
  if (mv.gate && mv.gate.decision === "no") return true;
  return false;
}

export function renderMove(
  mv: Move,
  locale = "en",
  actorNames?: Record<string, string>,
  currency?: string | null,
): RenderedMove {
  const tpl = TEMPLATES[locale as "en"];
  const names = { ...tpl.actor, ...(actorNames || {}) };
  const actor = names[mv.actor] || mv.actor;
  const diffs = diffPhrase(tpl, mv.diffs);
  const amountVal = tokenValue(mv, "amount=");
  const amount = amountVal ? " " + formatAmount(amountVal, currency) : "";
  const verbBase = ASK_PHRASES[mv.verb] || mv.verb.replaceAll("-", " ");
  const rejected = Boolean(mv.gate && mv.gate.decision === "no");
  let sentence: string;
  if (mv.blocked) {
    sentence = fill(tpl.tried, { actor, verb_base: verbBase, amount, diffs });
  } else if (mv.outcome === "fail") {
    sentence = fill(tpl.failed, { actor, verb_base: verbBase, amount, diffs });
  } else if (rejected || mv.outcome === "proposed") {
    sentence = fill(tpl.asked, { actor, verb_base: verbBase, amount, diffs });
  } else {
    sentence = fill(tpl.did, { actor, verb: humanise(mv.verb), amount, diffs });
  }
  const chips: Chip[] = [];
  if (mv.cls !== null) {
    const [label, colour] = CLASS_CHIPS[mv.cls];
    chips.push(new Chip(label, colour));
  }
  if (mv.blocked) chips.push(new Chip(tpl.blocked_chip, "red"));
  else if (mv.outcome === "fail") chips.push(new Chip(tpl.failed_chip, "red"));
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
  if (mv.pause) {
    if (mv.pause === "velocity") {
      let detail = "payment rate limit";
      for (const tok of mv.diffs) {
        if (tok.startsWith("detail=")) detail = tok.slice(7).replaceAll("-", " ");
      }
      sentence += fill(tpl.pause_velocity, { detail });
    } else if (mv.pause === "duplicate") {
      let window = "10 minutes";
      for (const tok of mv.diffs) {
        if (tok.startsWith("window=")) window = tok.slice(7).replaceAll("-", " ");
      }
      sentence += fill(tpl.pause_duplicate, { window });
    } else if (mv.pause === "new-payee") sentence += tpl.pause_new_payee;
    else if (mv.pause === "unknown-payee") sentence += tpl.pause_unknown_payee;
    else if (mv.pause === "payee-cap") sentence += tpl.pause_payee_cap;
    else if (mv.pause === "daily-cap") sentence += tpl.pause_daily_cap;
    else if (mv.pause === "tool-changed") sentence += tpl.pause_tool_changed;
    else sentence += fill(tpl.pause_other, { reason: mv.pause });
  }
  if (mv.gate !== null) {
    const decision = mv.gate.decision;
    const decider = mv.gate.decider;
    const deciderName = decider ? names[decider] || decider : decider || "";
    if (decision === "ok" && !didNotHappen(mv)) {
      sentence += fill(tpl.gate_ok, { decider: deciderName });
      chips.push(new Chip(fill(tpl.approved_chip, { decider: deciderName }), "green"));
    } else if (decision === "no") {
      sentence += fill(tpl.gate_no, { decider: deciderName });
      chips.push(new Chip("rejected", "red"));
    } else if (decision === "esc") {
      sentence += fill(tpl.gate_esc, { decider: deciderName });
    } else if (decision !== "ok") {
      sentence += tpl.gate_pending;
      chips.push(new Chip(tpl.gate_chip, "red"));
    }
  }
  if (mv.blocked) {
    const remain = tokenValue(mv, "remain=");
    if (mv.blocked === "forbidden") sentence += tpl.blocked_forbidden;
    else if (mv.blocked === "over-budget" && remain !== null) {
      sentence += fill(tpl.blocked_budget, { remain: formatAmount(remain, currency) });
    } else if (mv.blocked === "deadline") sentence += tpl.blocked_deadline;
    else if (mv.blocked === "revoked") sentence += tpl.blocked_revoked;
    else sentence += fill(tpl.blocked_other, { reason: mv.blocked });
  }
  const unfinished = Boolean(mv.blocked || mv.outcome === "fail" || rejected);
  if (unfinished) {
    if (mv.verb === "book" || mv.verb === "buy" || mv.verb === "buy-small") sentence += tpl.nothing_bought;
    else if (mv.verb === "pay" || mv.verb === "pay-deposit" || mv.verb === "refund") sentence += tpl.nothing;
    else sentence += tpl.nothing_done;
  }
  if (mv.evidence !== null && !unfinished && mv.outcome !== "proposed") {
    const [kind, whoRaw] = mv.evidence;
    const who = whoRaw || "unknown";
    if (kind === "ev") {
      sentence += fill(tpl.verified, { who });
      chips.push(new Chip(tpl.verified_chip, "green"));
    } else {
      sentence += fill(tpl.claimed, { who });
      chips.push(new Chip(tpl.claimed_chip, "amber"));
    }
  } else if (mv.evidence !== null && mv.evidence[0] === "cl" && mv.outcome === "proposed" && !unfinished) {
    sentence += fill(tpl.claimed, { who: mv.evidence[1] || "unknown" });
    chips.push(new Chip(tpl.claimed_chip, "amber"));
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
