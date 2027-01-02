/** Diffsheet notation parser/validator (v0.2). Port of diffsheet/notation.py. */

import { createHash, createHmac, timingSafeEqual } from "node:crypto";
import { formatG } from "./format.js";

export const RESULTS = new Set(["1-0", "0-1", "1/2-1/2", "*"]);
const HEADER_RE = /^\[([A-Za-z][A-Za-z0-9_]*)\s+"((?:[^"\\]|\\.)*)"\]\s*$/;
const MOVE_NUM_RE = /^(\d+)\.$/;
const HEAD_RE =
  /^([a-z][a-z0-9_-]*)(?:\[(\d+|\?)\])?([a-z][a-z0-9_-]*)(\?\?|\?|!|\+|#)?$/;
const CLASS_RE = /^c([0-3])$/;
const BURN_RE = /^b([+-]\d+(?:\.\d+)?)%$/;
const CUMBURN_RE = /^B(\d+(?:\.\d+)?)%$/;
const EVIDENCE_RE = /^(ev|cl)(?::([a-z][a-z0-9_-]*))?$/;
const PROB_RE = /^p(\d+(?:\.\d+)?)%(?:-(\d+(?:\.\d+)?)%)?$/;
const GATE_RE = /^G(?:(\d+)s)?(?:=(ok|no|esc):([a-z][a-z0-9_-]*))?$/;
const HASH_RE = /^\^([0-9a-f]{6,64})$/;
const CLAIM_RE = /^claim:c([0-3])$/;
export const EFFECTS_RE = /^fx:([a-z][a-z0-9_-]*(?:,[a-z][a-z0-9_-]*)*)$/;
const UNREGISTERED = "unregistered";
const BLOCKED_RE = /^blocked:([a-z][a-z0-9_-]*)$/;
const PAUSE_RE = /^pause:([a-z][a-z0-9_-]*)$/;
const SIG_RE = /^sig:([0-9a-f]{16,64})$/;
const SIGNAL_RE = /^s(\d+)$/;
const TIER_RE = /^t:([dnga])$/;
const TIME_RE = /^@(\S+)$/;
const KEYFRAME_RE = /^K(\d+)(?::([0-9a-f]{6,}))?$/;
const COLLAPSE_RE = /^x(\d+(?:\.\d+)?)%$/;
export const DIFF_RE =
  /^[a-z][a-z0-9_.-]*(?:[+-]\d+(?:\.\d+)?|=[^=\s]+|:[^>\s]+>[^>\s]+)$/;
const OUTCOME_RE = /^(\d+)=(ok|fail)(?::([a-z][a-z0-9_-]*))?$/;
export const SPECIAL_VERBS = new Set([
  "resign", "draw", "keyframe", "wait", "heartbeat", "resync",
]);
export const IDENT_RE = /^[a-z][a-z0-9_-]*$/;

export const HASH_HEX_LEN = 32;
export const SIG_HEX_LEN = 32;
export const COMPACT_HASH_LEN = 6;

export class NotationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "NotationError";
  }
}

export type GateField = {
  timed_s: number | null;
  decision: string | null;
  decider: string | null;
};

export class Move {
  number: number;
  actor: string;
  action_id: string | null;
  verb: string;
  marker: string | null = null;
  diffs: string[] = [];
  cls: number | null = null;
  burn: number | null = null;
  cum_burn: number | null = null;
  evidence: [string, string | null] | null = null;
  gate: GateField | null = null;
  prob: [number, number | null] | null = null;
  signal: number | null = null;
  tier: string | null = null;
  time: string | null = null;
  keyframe: [number, string | null] | null = null;
  hash: string | null = null;
  claimed_cls: number | null = null;
  effects: string[] = [];
  unregistered = false;
  blocked: string | null = null;
  pause: string | null = null;
  sig: string | null = null;
  comments: string[] = [];
  variations: Variation[] = [];
  extra: string[] = [];
  outcome: string | null = null;
  outcome_reason: string | null = null;
  outcome_hash: string | null = null;
  outcome_sig: string | null = null;

  constructor(
    number: number,
    actor: string,
    action_id: string | null,
    verb: string,
    marker: string | null = null,
  ) {
    this.number = number;
    this.actor = actor;
    this.action_id = action_id;
    this.verb = verb;
    this.marker = marker;
  }

  canonical(): string {
    let head = `${this.number}. ${this.actor}`;
    if (this.action_id !== null) head += `[${this.action_id}]`;
    head += this.verb + (this.marker || "");
    const parts = [head];
    for (const tok of this.extra) {
      if (HASH_RE.test(tok) || SIG_RE.test(tok)) continue;
      parts.push(normalise(tok));
    }
    return parts.join(" ");
  }

  hashPayload(): string {
    const parts = [this.canonical()];
    for (const c of this.comments) {
      parts.push("{" + c.replaceAll("}", "\\}") + "}");
    }
    for (const v of this.variations) {
      parts.push(serialiseVariation(v, false));
    }
    return parts.join(" ");
  }

  outcomePayload(): string | null {
    if (this.outcome !== "ok" && this.outcome !== "fail") return null;
    let tok = `${this.number}=${this.outcome}`;
    if (this.outcome_reason) tok += `:${this.outcome_reason}`;
    return tok;
  }
}

export class Variation {
  constructor(
    public prob: [number, number | null] | null,
    public moves: Move[],
    public collapse_prob: number | null = null,
  ) {}
}

export class Score {
  result_hash: string | null = null;
  constructor(
    public headers: [string, string][],
    public moves: Move[],
    public result: string | null = null,
  ) {}

  header(key: string): string | null {
    for (const [k, v] of this.headers) {
      if (k === key) return v;
    }
    return null;
  }
}

function normalise(tok: string): string {
  let m = BURN_RE.exec(tok);
  if (m) return `b${formatG(Number(m[1]), true)}%`;
  m = CUMBURN_RE.exec(tok);
  if (m) return `B${formatG(Number(m[1]))}%`;
  m = PROB_RE.exec(tok);
  if (m) {
    const hi = m[2] ? `-${formatG(Number(m[2]))}%` : "";
    return `p${formatG(Number(m[1]))}%${hi}`;
  }
  return tok;
}

export function compactHash(h: string, n = COMPACT_HASH_LEN): string {
  return h.slice(0, n);
}

export function escapeHeader(value: string): string {
  return value.replaceAll("\\", "\\\\").replaceAll('"', '\\"');
}

export function unescapeHeader(value: string): string {
  const out: string[] = [];
  for (let i = 0; i < value.length; ) {
    if (value[i] === "\\" && i + 1 < value.length) {
      out.push(value[i + 1]);
      i += 2;
    } else {
      out.push(value[i]);
      i += 1;
    }
  }
  return out.join("");
}

type Tok = ["WORD" | "COMMENT" | "LPAREN" | "RPAREN", string];

function tokenise(text: string): Tok[] {
  const toks: Tok[] = [];
  let i = 0;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (/\s/.test(ch)) {
      i += 1;
    } else if (ch === "{") {
      let j = i + 1;
      const buf: string[] = [];
      while (j < n && text[j] !== "}") {
        if (text[j] === "\\" && j + 1 < n) {
          buf.push(text[j + 1]);
          j += 2;
        } else {
          buf.push(text[j]);
          j += 1;
        }
      }
      if (j >= n) throw new NotationError("unterminated comment");
      toks.push(["COMMENT", buf.join("")]);
      i = j + 1;
    } else if (ch === "(") {
      toks.push(["LPAREN", ch]);
      i += 1;
    } else if (ch === ")") {
      toks.push(["RPAREN", ch]);
      i += 1;
    } else {
      let j = i;
      while (j < n && !/\s/.test(text[j]) && !"(){}".includes(text[j])) j += 1;
      toks.push(["WORD", text.slice(i, j)]);
      i = j;
    }
  }
  return toks;
}

class Parser {
  i = 0;
  result_hash: string | null = null;
  constructor(private toks: Tok[]) {}

  peek(): Tok | [null, null] {
    return this.i < this.toks.length ? this.toks[this.i] : [null, null];
  }

  next(): Tok | [null, null] {
    const tok = this.peek();
    this.i += 1;
    return tok;
  }

  parseLine(top: boolean): [Move[], string | null] {
    const moves: Move[] = [];
    let result: string | null = null;
    while (true) {
      const [kind, val] = this.peek();
      if (kind === null) {
        if (!top) throw new NotationError("unterminated variation");
        break;
      }
      if (kind === "RPAREN") {
        if (top) throw new NotationError("unmatched )");
        break;
      }
      if (kind === "WORD" && val && RESULTS.has(val)) {
        if (!top) throw new NotationError("result token inside variation");
        result = val;
        this.next();
        const [k2, v2] = this.peek();
        if (k2 === "WORD" && v2 && HASH_RE.test(v2)) {
          if (!top) throw new NotationError("result hash inside variation");
          this.result_hash = HASH_RE.exec(v2)![1];
          this.next();
        }
        const [k3, v3] = this.peek();
        if (k3 !== null) {
          throw new NotationError(
            `unexpected text after result ${JSON.stringify(result)}: ${JSON.stringify(v3)}`,
          );
        }
        break;
      }
      if (kind === "WORD" && val && OUTCOME_RE.test(val)) {
        if (!moves.length) {
          throw new NotationError(`outcome ${JSON.stringify(val)} has no preceding move`);
        }
        this.attachOutcome(moves[moves.length - 1], val);
        continue;
      }
      moves.push(this.parseMove());
    }
    return [moves, result];
  }

  attachOutcome(mv: Move, tok: string): void {
    this.next();
    const m = OUTCOME_RE.exec(tok)!;
    const number = Number(m[1]);
    if (number !== mv.number) {
      throw new NotationError(
        `outcome ${JSON.stringify(tok)} does not match preceding move ${mv.number}`,
      );
    }
    if (mv.outcome !== null) {
      throw new NotationError(`move ${mv.number}: duplicate outcome`);
    }
    mv.outcome = m[2];
    mv.outcome_reason = m[3] ?? null;
    while (true) {
      const [kind, val] = this.peek();
      if (kind !== "WORD" || !val) break;
      if (SIG_RE.test(val)) {
        if (mv.outcome_sig !== null) {
          throw new NotationError(`move ${mv.number}: duplicate outcome sig`);
        }
        mv.outcome_sig = SIG_RE.exec(val)![1];
        this.next();
        continue;
      }
      if (HASH_RE.test(val)) {
        if (mv.outcome_hash !== null) {
          throw new NotationError(`move ${mv.number}: duplicate outcome hash`);
        }
        mv.outcome_hash = HASH_RE.exec(val)![1];
        this.next();
        continue;
      }
      break;
    }
  }

  parseMove(): Move {
    const [kind, val] = this.next();
    const m = MOVE_NUM_RE.exec(val || "");
    if (kind !== "WORD" || !m) {
      throw new NotationError(`expected move number, got ${JSON.stringify(val)}`);
    }
    const number = Number(m[1]);
    const [hkind, head] = this.next();
    const hm = HEAD_RE.exec(head || "");
    if (hkind !== "WORD" || !hm) {
      throw new NotationError(`move ${number}: bad head ${JSON.stringify(head)}`);
    }
    const mv = new Move(number, hm[1], hm[2] ?? null, hm[3], hm[4] ?? null);
    while (true) {
      const [fk, fv] = this.peek();
      if (fk === null || fk === "RPAREN") break;
      if (fk === "COMMENT") {
        mv.comments.push(this.next()[1] as string);
        continue;
      }
      if (fk === "LPAREN") {
        this.next();
        mv.variations.push(this.parseVariation());
        continue;
      }
      if (
        (fv && MOVE_NUM_RE.test(fv)) ||
        (fv && RESULTS.has(fv)) ||
        (fv && OUTCOME_RE.test(fv))
      ) {
        break;
      }
      this.next();
      this.field(mv, fv as string);
    }
    return mv;
  }

  parseVariation(): Variation {
    let prob: [number, number | null] | null = null;
    const [kind, val] = this.peek();
    const pm = kind === "WORD" && val ? PROB_RE.exec(val) : null;
    if (pm) {
      this.next();
      prob = [Number(pm[1]), pm[2] ? Number(pm[2]) : null];
    }
    const [moves] = this.parseLine(false);
    const [rk] = this.next();
    if (rk !== "RPAREN") throw new NotationError("variation missing )");
    let collapse: number | null = null;
    const [ck, cv] = this.peek();
    const cm = ck === "WORD" && cv ? COLLAPSE_RE.exec(cv) : null;
    if (cm) {
      this.next();
      collapse = Number(cm[1]);
    }
    return new Variation(prob, moves, collapse);
  }

  field(mv: Move, tok: string): void {
    mv.extra.push(tok);
    let m: RegExpExecArray | null;
    if ((m = CLASS_RE.exec(tok))) mv.cls = Number(m[1]);
    else if ((m = BURN_RE.exec(tok))) mv.burn = Number(m[1]);
    else if ((m = CUMBURN_RE.exec(tok))) mv.cum_burn = Number(m[1]);
    else if ((m = EVIDENCE_RE.exec(tok))) mv.evidence = [m[1], m[2] ?? null];
    else if ((m = GATE_RE.exec(tok))) {
      mv.gate = {
        timed_s: m[1] ? Number(m[1]) : null,
        decision: m[2] ?? null,
        decider: m[3] ?? null,
      };
    } else if ((m = PROB_RE.exec(tok))) {
      mv.prob = [Number(m[1]), m[2] ? Number(m[2]) : null];
    } else if ((m = HASH_RE.exec(tok))) mv.hash = m[1];
    else if ((m = CLAIM_RE.exec(tok))) {
      if (mv.claimed_cls !== null) {
        throw new NotationError(`move ${mv.number}: duplicate claim field`);
      }
      mv.claimed_cls = Number(m[1]);
    } else if ((m = EFFECTS_RE.exec(tok))) mv.effects = m[1].split(",");
    else if (tok === UNREGISTERED) mv.unregistered = true;
    else if (BLOCKED_RE.test(tok)) {
      if (mv.blocked !== null) throw new NotationError(`move ${mv.number}: duplicate blocked field`);
      mv.blocked = BLOCKED_RE.exec(tok)![1];
    } else if (PAUSE_RE.test(tok)) {
      if (mv.pause !== null) throw new NotationError(`move ${mv.number}: duplicate pause field`);
      mv.pause = PAUSE_RE.exec(tok)![1];
    }
    else if ((m = SIG_RE.exec(tok))) {
      if (mv.sig !== null) {
        throw new NotationError(`move ${mv.number}: duplicate sig field`);
      }
      mv.sig = m[1];
    } else if ((m = SIGNAL_RE.exec(tok))) mv.signal = Number(m[1]);
    else if ((m = TIER_RE.exec(tok))) mv.tier = m[1];
    else if ((m = TIME_RE.exec(tok))) mv.time = m[1];
    else if ((m = KEYFRAME_RE.exec(tok))) {
      mv.keyframe = [Number(m[1]), m[2] ?? null];
    } else if (DIFF_RE.test(tok)) mv.diffs.push(tok);
    else {
      throw new NotationError(
        `move ${mv.number}: unknown field ${JSON.stringify(tok)} ` +
          "(legibility: undeclared fields are forbidden)",
      );
    }
  }
}

export function parse(text: string): Score {
  const lines = text.split(/\r?\n/);
  const headers: [string, string][] = [];
  let idx = 0;
  while (idx < lines.length) {
    const line = lines[idx].trim();
    if (!line) {
      idx += 1;
      if (headers.length) break;
      continue;
    }
    const m = HEADER_RE.exec(line);
    if (!m) break;
    headers.push([m[1], unescapeHeader(m[2])]);
    idx += 1;
  }
  if (!headers.length) throw new NotationError("missing header block");
  const parser = new Parser(tokenise(lines.slice(idx).join("\n")));
  const [moves, result] = parser.parseLine(true);
  const leftover = parser.peek();
  if (leftover[0] !== null) {
    throw new NotationError(`unexpected trailing text: ${JSON.stringify(leftover[1])}`);
  }
  const score = new Score(headers, moves, result);
  score.result_hash = parser.result_hash;
  const version = score.header("Diffsheet") || score.header("Notation") || "";
  if (version.startsWith("0.2")) {
    for (const mv of score.moves) {
      const declined = Boolean(mv.gate && mv.gate.decision === "no");
      if (mv.outcome === null && !declined && !SPECIAL_VERBS.has(mv.verb)) {
        mv.outcome = "proposed";
      }
    }
  }
  return score;
}

function headerCanon(score: Score): string {
  return score.headers
    .map(([k, v]) => `[${k} "${escapeHeader(v)}"]`)
    .join("\n");
}

export function genesisHash(score: Score, n = HASH_HEX_LEN): string {
  return createHash("sha256").update(headerCanon(score), "utf8").digest("hex").slice(0, n);
}

export function chainHash(
  prev: string,
  mv: Move | string,
  n?: number,
): string {
  const payload = mv instanceof Move ? mv.hashPayload() : mv;
  let width = n;
  if (width === undefined) {
    if (mv instanceof Move && mv.hash) width = mv.hash.length;
    else if (prev.length >= 6 && prev.length <= 64) width = prev.length;
    else width = HASH_HEX_LEN;
  }
  return createHash("sha256")
    .update(`${prev}|${payload}`, "utf8")
    .digest("hex")
    .slice(0, width);
}

function widthOf(score: Score): number {
  for (const mv of score.moves) {
    if (mv.hash) return mv.hash.length;
    if (mv.outcome_hash) return mv.outcome_hash.length;
  }
  if (score.result_hash) return score.result_hash.length;
  return HASH_HEX_LEN;
}

function keyBytes(key: string | Uint8Array): Buffer {
  return typeof key === "string" ? Buffer.from(key, "utf8") : Buffer.from(key);
}

export function signMove(
  key: string | Uint8Array,
  prevHash: string,
  mv: Move,
  n?: number,
): string {
  const msg = `${prevHash}|${mv.hashPayload()}`;
  const length = n ?? (mv.sig ? mv.sig.length : SIG_HEX_LEN);
  return createHmac("sha256", keyBytes(key)).update(msg, "utf8").digest("hex").slice(0, length);
}

export function signPayload(
  key: string | Uint8Array,
  prevHash: string,
  payload: string,
  n = SIG_HEX_LEN,
): string {
  const msg = `${prevHash}|${payload}`;
  return createHmac("sha256", keyBytes(key)).update(msg, "utf8").digest("hex").slice(0, n);
}

function setSig(mv: Move, sig: string | null): void {
  mv.sig = sig;
  mv.extra = mv.extra.filter((t) => !SIG_RE.test(t));
  if (sig) mv.extra.push(`sig:${sig}`);
}

type Keys = string | Uint8Array | Record<string, string | Uint8Array>;

function keyFor(keys: Keys, actor: string): string | Uint8Array | undefined {
  if (typeof keys === "string" || keys instanceof Uint8Array) return keys;
  return keys[actor];
}

export function signScore(score: Score, keys: Keys): Score {
  const width = widthOf(score);
  let prev = genesisHash(score, width);
  for (const mv of score.moves) {
    const key = keyFor(keys, mv.actor);
    const sigN = mv.sig ? mv.sig.length : SIG_HEX_LEN;
    setSig(mv, key !== undefined ? signMove(key, prev, mv, sigN) : null);
    prev = chainHash(prev, mv, width);
    if (mv.outcome === "ok" || mv.outcome === "fail") {
      const payload = mv.outcomePayload()!;
      if (key !== undefined) mv.outcome_sig = signPayload(key, prev, payload, sigN);
      prev = chainHash(prev, payload, width);
    }
  }
  if (score.result) score.result_hash = chainHash(prev, score.result, width);
  return score;
}

function digestEqual(a: string, b: string): boolean {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  if (left.length !== right.length) return false;
  return timingSafeEqual(left, right);
}

export function verifySignatures(score: Score, keys: Keys): { signed: number; unsigned: number } {
  const width = widthOf(score);
  let prev = genesisHash(score, width);
  let signed = 0;
  let unsigned = 0;
  for (const mv of score.moves) {
    if (mv.sig === null) unsigned += 1;
    else {
      const key = keyFor(keys, mv.actor);
      if (key === undefined) {
        throw new NotationError(
          `move ${mv.number}: signed by ${JSON.stringify(mv.actor)} but no key supplied`,
        );
      }
      const expect = signMove(key, prev, mv, mv.sig.length);
      if (!digestEqual(mv.sig, expect)) {
        throw new NotationError(
          `move ${mv.number}: signature mismatch (tampered line or wrong key)`,
        );
      }
      signed += 1;
    }
    prev = mv.hash || chainHash(prev, mv, width);
    if (mv.outcome === "ok" || mv.outcome === "fail") {
      const payload = mv.outcomePayload()!;
      if (mv.outcome_sig !== null) {
        const key = keyFor(keys, mv.actor);
        if (key === undefined) {
          throw new NotationError(
            `move ${mv.number}: outcome signed by ${JSON.stringify(mv.actor)} but no key supplied`,
          );
        }
        const expect = signPayload(key, prev, payload, mv.outcome_sig.length);
        if (!digestEqual(mv.outcome_sig, expect)) {
          throw new NotationError(`move ${mv.number}: outcome signature mismatch`);
        }
      }
      prev = mv.outcome_hash || chainHash(prev, payload, width);
    }
  }
  return { signed, unsigned };
}

export function validate(score: Score): Record<string, unknown> {
  const warnings: string[] = [];
  const events: string[] = [];
  for (const key of ["Outcome", "Mandate", "Actors"]) {
    if (score.header(key) === null) warnings.push(`missing recommended header ${key}`);
  }
  if (score.header("Diffsheet") === null && score.header("Notation") === null) {
    warnings.push("missing recommended header Diffsheet");
  }
  const version = score.header("Diffsheet") || score.header("Notation") || "";
  const width = widthOf(score);
  let prevHash = genesisHash(score, width);
  let cumBurn = 0;
  const crossed = new Set<number>();
  const pending: number[] = [];
  score.moves.forEach((mv, i) => {
    const expect = i + 1;
    if (mv.number !== expect) {
      throw new NotationError(`move numbering: expected ${expect}, got ${mv.number}`);
    }
    if (mv.cls === null && !SPECIAL_VERBS.has(mv.verb)) {
      throw new NotationError(`move ${mv.number}: missing consequence class c0-c3`);
    }
    if (mv.signal !== null && (mv.cls || 0) >= 2) {
      throw new NotationError(
        `move ${mv.number}: choice-as-signal forbidden for C2/C3 (v0.4 §4.6)`,
      );
    }
    if (mv.gate && mv.gate.decision && !mv.gate.decider) {
      throw new NotationError(`move ${mv.number}: gate decision without decider`);
    }
    if (mv.claimed_cls !== null && mv.claimed_cls === mv.cls) {
      warnings.push(
        `move ${mv.number}: claim:c${mv.claimed_cls} matches recorded class (claim field is for registry mismatches)`,
      );
    }
    const declined = Boolean(mv.gate && mv.gate.decision === "no");
    const failed = mv.outcome === "fail";
    if (
      mv.outcome === null &&
      version.startsWith("0.2") &&
      !declined &&
      !SPECIAL_VERBS.has(mv.verb)
    ) {
      pending.push(mv.number);
      warnings.push(`move ${mv.number}: no outcome reported (proposed, not done)`);
    }
    if (mv.burn !== null && !failed && !declined) {
      const before = cumBurn;
      cumBurn += mv.burn;
      for (const th of [50, 80, 100]) {
        if (before < th && th <= cumBurn && !crossed.has(th)) {
          crossed.add(th);
          events.push(`cumulative burn crossed ${formatG(th)}% at move ${mv.number}`);
        }
      }
      if (mv.cum_burn !== null && Math.abs(mv.cum_burn - cumBurn) > 0.05) {
        throw new NotationError(
          `move ${mv.number}: stated B${formatG(mv.cum_burn)}% != computed ${formatG(cumBurn)}%`,
        );
      }
    }
    const want = chainHash(prevHash, mv, mv.hash ? mv.hash.length : width);
    if (mv.hash !== null && mv.hash !== want) {
      throw new NotationError(
        `move ${mv.number}: hash chain break (stated ^${mv.hash}, computed ^${want})`,
      );
    }
    if (mv.hash === null) {
      warnings.push(`move ${mv.number}: no hash (chain unverifiable from here)`);
    }
    prevHash = mv.hash !== null ? mv.hash : want;
    if (mv.outcome === "ok" || mv.outcome === "fail") {
      const payload = mv.outcomePayload()!;
      const wantOut = chainHash(
        prevHash,
        payload,
        mv.outcome_hash ? mv.outcome_hash.length : width,
      );
      if (mv.outcome_hash !== null && mv.outcome_hash !== wantOut) {
        throw new NotationError(
          `move ${mv.number}: outcome hash chain break (stated ^${mv.outcome_hash}, computed ^${wantOut})`,
        );
      }
      if (mv.outcome_hash === null && version.startsWith("0.2")) {
        warnings.push(
          `move ${mv.number}: outcome has no hash (chain unverifiable from here)`,
        );
      }
      prevHash = mv.outcome_hash !== null ? mv.outcome_hash : wantOut;
    }
    for (const variation of mv.variations) {
      const nums = variation.moves.map((v) => v.number);
      if (nums.length && nums.join(",") !== nums.map((_, j) => nums[0] + j).join(",")) {
        throw new NotationError(`move ${mv.number}: variation numbering not sequential`);
      }
    }
  });
  if (score.result) {
    if (score.result_hash) {
      const want = chainHash(prevHash, score.result, score.result_hash.length);
      if (score.result_hash !== want) {
        throw new NotationError(
          `result hash chain break (stated ^${score.result_hash}, computed ^${want})`,
        );
      }
    } else if (version.startsWith("0.2")) {
      warnings.push("result has no hash (chain does not cover the result)");
    }
  }
  if (pending.length && score.result && score.result !== "*") {
    warnings.push(
      "terminal result with moves still awaiting outcome: " + pending.join(", "),
    );
  }
  if (cumBurn > 100) {
    events.push(
      `mandate burn over 100% (total ${formatG(cumBurn)}%) — breach unless re-authored`,
    );
  }
  return {
    moves: score.moves.length,
    cum_burn_pct: Math.round(cumBurn * 100) / 100,
    result: score.result,
    events,
    warnings,
    signed: score.moves.filter((m) => m.sig).length,
    unsigned: score.moves.filter((m) => !m.sig).length,
  };
}

export function serialise(score: Score): string {
  const out = score.headers.map(([k, v]) => `[${k} "${escapeHeader(v)}"]`);
  out.push("");
  const parts = score.moves.map(serialiseMove);
  if (score.result) {
    parts.push(score.result);
    if (score.result_hash) parts.push(`^${score.result_hash}`);
  }
  out.push(parts.join(" "));
  return out.join("\n") + "\n";
}

function serialiseVariation(variation: Variation, seals = true): string {
  const inner: string[] = [];
  if (variation.prob) {
    const hi = variation.prob[1] ? `-${formatG(variation.prob[1])}%` : "";
    inner.push(`p${formatG(variation.prob[0])}%${hi}`);
  }
  inner.push(
    ...variation.moves.map((v) => (seals ? serialiseMove(v) : v.hashPayload())),
  );
  let s = "(" + inner.join(" ") + ")";
  if (variation.collapse_prob !== null) s += `x${formatG(variation.collapse_prob)}%`;
  return s;
}

function serialiseMove(mv: Move): string {
  let s = mv.canonical();
  if (mv.sig) s += ` sig:${mv.sig}`;
  if (mv.hash) s += ` ^${mv.hash}`;
  for (const c of mv.comments) s += " {" + c.replaceAll("}", "\\}") + "}";
  for (const variation of mv.variations) s += " " + serialiseVariation(variation, true);
  if (mv.outcome === "ok" || mv.outcome === "fail") {
    s += " " + mv.outcomePayload();
    if (mv.outcome_sig) s += ` sig:${mv.outcome_sig}`;
    if (mv.outcome_hash) s += ` ^${mv.outcome_hash}`;
  }
  return s;
}

export function rehash(score: Score): Score {
  let prev = genesisHash(score);
  for (const mv of score.moves) {
    mv.hash = chainHash(prev, mv, HASH_HEX_LEN);
    prev = mv.hash;
    mv.extra = mv.extra.filter((t) => !HASH_RE.test(t));
    if (mv.outcome === "ok" || mv.outcome === "fail") {
      mv.outcome_hash = chainHash(prev, mv.outcomePayload()!, HASH_HEX_LEN);
      prev = mv.outcome_hash;
    }
  }
  if (score.result) score.result_hash = chainHash(prev, score.result, HASH_HEX_LEN);
  return score;
}
