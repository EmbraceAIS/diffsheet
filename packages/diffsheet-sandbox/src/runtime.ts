/** Reference runtime port of diffsheet/runtime.py.

Intentional difference: `execute` is async because approval may wait on a
human. Gate semantics, hashes, and notation match the Python runtime.
*/

import { formatG } from "./format.js";
import {
  DIFF_RE,
  EFFECTS_RE,
  IDENT_RE,
  Move,
  RESULTS,
  Score,
  chainHash,
  genesisHash,
  serialise,
  signMove,
  signPayload,
} from "./notation.js";
import { RenderedMove, renderMove } from "./render.js";

export class MandateViolation extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MandateViolation";
  }
}

export class GateRejected extends Error {
  constructor(message: string) {
    super(message);
    this.name = "GateRejected";
  }
}

export class Revoked extends Error {
  constructor(message: string) {
    super(message);
    this.name = "Revoked";
  }
}

function finiteNumber(
  name: string,
  value: unknown,
  minValue?: number,
): number {
  if (typeof value === "boolean" || typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`${name} must be a finite number, got ${JSON.stringify(value)}`);
  }
  if (minValue !== undefined && value < minValue) {
    throw new Error(`${name} must be >= ${formatG(minValue)}, got ${JSON.stringify(value)}`);
  }
  return value;
}

function ident(name: string, value: unknown): string {
  if (typeof value !== "string" || !IDENT_RE.test(value)) {
    throw new Error(`${name} must be a notation ident, got ${JSON.stringify(value)}`);
  }
  return value;
}

function headerText(name: string, value: unknown): string {
  if (typeof value !== "string" || !value.trim()) {
    throw new Error(`${name} must be a non-empty string, got ${JSON.stringify(value)}`);
  }
  if (value.includes("\n") || value.includes("\r")) {
    throw new Error(`${name} cannot contain newlines`);
  }
  return value;
}

export class VerbSpec {
  cls: number;
  effects: string[];
  constructor(cls: number, effects: Iterable<string> = []) {
    if (![0, 1, 2, 3].includes(cls)) {
      throw new Error(`verb class must be c0-c3, got ${JSON.stringify(cls)}`);
    }
    this.cls = cls;
    this.effects = [...effects];
    if (this.effects.length && !EFFECTS_RE.test("fx:" + this.effects.join(","))) {
      throw new Error(`bad effect names ${JSON.stringify(this.effects)} (kebab idents)`);
    }
  }
}

export type VerbRegistryInput =
  | Record<string, VerbSpec | number | [number, Iterable<string>] | { cls: number; effects?: string[] }>
  | null
  | undefined;

function normaliseRegistry(verbs: VerbRegistryInput): Record<string, VerbSpec> | null {
  if (verbs == null) return null;
  const out: Record<string, VerbSpec> = {};
  for (const [verb, spec] of Object.entries(verbs)) {
    ident("registry verb", verb);
    if (spec instanceof VerbSpec) out[verb] = spec;
    else if (typeof spec === "number") out[verb] = new VerbSpec(spec);
    else if (Array.isArray(spec)) out[verb] = new VerbSpec(spec[0], spec[1]);
    else out[verb] = new VerbSpec(spec.cls, spec.effects || []);
  }
  return out;
}

export type MandateInit = {
  budget?: number;
  deadline_s?: number | null;
  forbidden_verbs?: Iterable<string>;
  gate_classes?: Iterable<number>;
  gate_verbs?: Iterable<string>;
  timed_cancel_s?: number;
  salami_thresholds?: [number, number] | number[];
  approver?: string;
  verbs?: VerbRegistryInput;
  currency?: string | null;
  payment_verbs?: Iterable<string>;
  velocity_limits?: Array<[number, number] | number[]>;
  duplicate_window_s?: number;
  new_payee_gate?: boolean;
  allow_unknown_payee?: boolean;
  payee_allowlist?: Iterable<string>;
  payee_cap?: number;
  daily_cap?: number;
  payee_key?: string;
};

export class Mandate {
  budget: number;
  deadline_s: number | null;
  forbidden_verbs: Set<string>;
  gate_classes: Set<number>;
  gate_verbs: Set<string>;
  timed_cancel_s: number;
  salami_thresholds: [number, number];
  approver: string;
  verbs: Record<string, VerbSpec> | null;
  currency: string | null;
  payment_verbs: Set<string>;
  velocity_limits: Array<[number, number]>;
  duplicate_window_s: number;
  new_payee_gate: boolean;
  allow_unknown_payee: boolean;
  payee_allowlist: Set<string>;
  payee_cap: number;
  daily_cap: number;
  payee_key: string;

  constructor(init: MandateInit = {}) {
    this.budget = finiteNumber("budget", init.budget ?? 0, 0);
    this.deadline_s =
      init.deadline_s === undefined || init.deadline_s === null
        ? null
        : finiteNumber("deadline_s", init.deadline_s, 0);
    this.timed_cancel_s = init.timed_cancel_s ?? 3;
    if (!Number.isInteger(this.timed_cancel_s) || this.timed_cancel_s < 0) {
      throw new Error(
        `timed_cancel_s must be an int >= 0, got ${JSON.stringify(this.timed_cancel_s)}`,
      );
    }
    const thresholds = init.salami_thresholds ?? [50, 80];
    if (!Array.isArray(thresholds) || thresholds.length !== 2) {
      throw new Error("salami_thresholds must be a pair of percentages");
    }
    this.salami_thresholds = [
      finiteNumber("salami notify threshold", thresholds[0], 0),
      finiteNumber("salami gate threshold", thresholds[1], 0),
    ];
    this.approver = ident("approver", init.approver ?? "hu");
    this.currency = init.currency ? String(init.currency).toUpperCase() : null;
    this.forbidden_verbs = new Set(init.forbidden_verbs ?? []);
    this.gate_verbs = new Set(init.gate_verbs ?? []);
    this.gate_classes = new Set(init.gate_classes ?? [2, 3]);
    for (const verb of this.forbidden_verbs) ident("forbidden verb", verb);
    for (const verb of this.gate_verbs) ident("gate verb", verb);
    for (const cls of this.gate_classes) {
      if (![0, 1, 2, 3].includes(cls)) {
        throw new Error(`gate class must be c0-c3, got ${JSON.stringify(cls)}`);
      }
    }
    this.verbs = normaliseRegistry(init.verbs);
    this.payment_verbs = new Set(init.payment_verbs ?? ["pay", "pay-deposit"]);
    this.velocity_limits = (init.velocity_limits ?? [[3, 600], [10, 86400]]).map(
      (item) => [Number(item[0]), Number(item[1])] as [number, number],
    );
    this.duplicate_window_s = init.duplicate_window_s ?? 600;
    this.new_payee_gate = init.new_payee_gate ?? true;
    this.allow_unknown_payee = init.allow_unknown_payee ?? false;
    this.payee_allowlist = new Set(init.payee_allowlist ?? []);
    this.payee_cap = init.payee_cap ?? 0;
    this.daily_cap = init.daily_cap ?? 0;
    this.payee_key = init.payee_key ?? "supplier";
  }
}

export type ProposedMoveInit = {
  verb: string;
  cls?: number;
  amount?: number;
  burn_pct?: number | null;
  diffs?: string[];
  prob?: number | null;
  evidence?: [string, string] | null;
  actor?: string;
  action_id?: number | null;
};

export class ProposedMove {
  verb: string;
  cls: number;
  amount: number;
  burn_pct: number | null;
  diffs: string[];
  prob: number | null;
  evidence: [string, string] | null;
  actor: string;
  action_id: number | null;

  constructor(init: ProposedMoveInit | string, extra: Omit<ProposedMoveInit, "verb"> = {}) {
    const src = typeof init === "string" ? { verb: init, ...extra } : init;
    this.verb = src.verb;
    this.cls = src.cls ?? 0;
    this.amount = src.amount ?? 0;
    this.burn_pct = src.burn_pct ?? null;
    this.diffs = src.diffs ?? [];
    this.prob = src.prob ?? null;
    this.evidence = src.evidence ?? null;
    this.actor = src.actor ?? "ag";
    this.action_id = src.action_id ?? null;
  }
}

export class GateRequest {
  constructor(
    public move: ProposedMove,
    public effective_cls: number,
    public cum_burn_pct: number,
    public timed_cancel_s: number,
    public reason: string,
    public claimed_cls: number | null = null,
    public registry_cls: number | null = null,
    public class_mismatch = false,
    public effects: string[] = [],
  ) {}
}

export type ApprovalCallback = (
  req: GateRequest,
) => boolean | Promise<boolean>;

export type SigningKeys = string | Record<string, string> | null;

type ClassifyMeta = {
  cls: number;
  claimed: number;
  registry: number | null;
  mismatch: boolean;
  effects: string[];
  unregistered: boolean;
  pause?: string;
  pause_detail?: string;
};

function validateProposed(pm: ProposedMove): void {
  ident("verb", pm.verb);
  ident("actor", pm.actor);
  if (![0, 1, 2, 3].includes(pm.cls) || !Number.isInteger(pm.cls)) {
    throw new Error(`cls must be c0-c3, got ${JSON.stringify(pm.cls)}`);
  }
  finiteNumber("amount", pm.amount, 0);
  if (pm.burn_pct !== null) finiteNumber("burn_pct", pm.burn_pct);
  if (pm.prob !== null) {
    const prob = finiteNumber("prob", pm.prob, 0);
    if (prob > 100) {
      throw new Error(`prob must be between 0 and 100, got ${JSON.stringify(pm.prob)}`);
    }
  }
  if (pm.action_id !== null) {
    if (!Number.isInteger(pm.action_id) || pm.action_id < 0) {
      throw new Error(`action_id must be an int >= 0, got ${JSON.stringify(pm.action_id)}`);
    }
  }
  if (!Array.isArray(pm.diffs)) {
    throw new Error(`diffs must be a list of notation tokens, got ${JSON.stringify(pm.diffs)}`);
  }
  for (const tok of pm.diffs) {
    if (typeof tok !== "string" || !DIFF_RE.test(tok)) {
      throw new Error(`diff ${JSON.stringify(tok)} is not a round-trippable notation token`);
    }
  }
  if (pm.evidence !== null) {
    if (
      !Array.isArray(pm.evidence) ||
      pm.evidence.length !== 2 ||
      (pm.evidence[0] !== "ev" && pm.evidence[0] !== "cl")
    ) {
      throw new Error(`evidence must be ('ev'|'cl', ident), got ${JSON.stringify(pm.evidence)}`);
    }
    ident("evidence source", pm.evidence[1]);
  }
}

export type RuntimeOptions = {
  approval?: ApprovalCallback | null;
  outcome_id?: string;
  mandate_id?: string;
  clock?: () => number;
  signing_keys?: SigningKeys;
};

export class Runtime {
  mandate: Mandate;
  approval: ApprovalCallback | null;
  signing_keys: SigningKeys;
  clock: () => number;
  started: number;
  spent = 0;
  cum_burn = 0;
  revoked = false;
  result: string | null = null;
  result_hash: string | null = null;
  payments: Array<[number, string, number]> = [];
  headers: [string, string][];
  moves: Move[] = [];
  private prevHash: string;
  private pending: Move | null = null;
  private pendingAmount = 0;
  private pendingBurn = 0;

  constructor(outcome: string, mandate: Mandate, options: RuntimeOptions = {}) {
    if (!(mandate instanceof Mandate)) throw new Error("mandate must be a Mandate");
    this.mandate = mandate;
    this.approval = options.approval ?? null;
    this.signing_keys = options.signing_keys ?? null;
    this.clock = options.clock ?? (() => performance.now() / 1000);
    this.started = this.clock();
    outcome = headerText("outcome", outcome);
    const outcomeId = headerText("outcome_id", options.outcome_id ?? "outcome@v1");
    const mandateId = headerText("mandate_id", options.mandate_id ?? "m1@v1");
    this.headers = [
      ["Diffsheet", "0.2"],
      ["Outcome", `${outcomeId} ${outcome}`],
      ["Mandate", `${mandateId} budget<=${formatG(mandate.budget)}`],
      ["Actors", "hu=principal ag=agent sy=system root=hu"],
    ];
    this.prevHash = genesisHash(new Score(this.headers, []));
  }

  private burnOf(pm: ProposedMove): number {
    if (pm.burn_pct !== null) return Number(pm.burn_pct);
    if (this.mandate.budget && pm.amount) {
      return (Number(pm.amount) / this.mandate.budget) * 100;
    }
    return 0;
  }

  private classify(pm: ProposedMove): ClassifyMeta {
    const verbs = this.mandate.verbs;
    if (verbs === null) {
      return {
        cls: pm.cls,
        claimed: pm.cls,
        registry: null,
        mismatch: false,
        effects: [],
        unregistered: false,
      };
    }
    const spec = verbs[pm.verb];
    if (!spec) {
      return {
        cls: 2,
        claimed: pm.cls,
        registry: null,
        mismatch: pm.cls !== 2,
        effects: [],
        unregistered: true,
      };
    }
    return {
      cls: spec.cls,
      claimed: pm.cls,
      registry: spec.cls,
      mismatch: pm.cls !== spec.cls,
      effects: spec.effects,
      unregistered: false,
    };
  }

  checkLegal(pm: ProposedMove): [number, number, string | null, ClassifyMeta] {
    validateProposed(pm);
    if (this.revoked) {
      throw new Revoked("mandate revoked (kill switch); no legal moves");
    }
    if (this.mandate.forbidden_verbs.has(pm.verb)) {
      throw new MandateViolation(`verb '${pm.verb}' is forbidden by mandate`);
    }
    if (
      this.mandate.deadline_s !== null &&
      this.clock() - this.started > this.mandate.deadline_s
    ) {
      throw new MandateViolation("mandate deadline passed");
    }
    if (this.mandate.budget && this.spent + pm.amount > this.mandate.budget) {
      throw new MandateViolation(
        `over budget: spent ${formatG(this.spent)} + ${formatG(pm.amount)} > budget ${formatG(this.mandate.budget)}`,
      );
    }
    const newBurn = this.cum_burn + this.burnOf(pm);
    if (newBurn > 100) {
      throw new MandateViolation(`cumulative burn ${formatG(newBurn)}% exceeds mandate`);
    }
    const meta = this.classify(pm);
    let cls = meta.cls;
    let reason: string | null = null;
    if (meta.unregistered) {
      reason = `verb '${pm.verb}' not in host registry (defaults to c2)`;
    }
    const [notifyAt, gateAt] = this.mandate.salami_thresholds;
    if (this.cum_burn < gateAt && gateAt <= newBurn) {
      cls = Math.max(cls, 2);
      reason = reason || `cumulative burn crossed ${formatG(gateAt)}% (salami escalation)`;
    } else if (this.cum_burn < notifyAt && notifyAt <= newBurn) {
      cls = Math.max(cls, 1);
    }
    if (this.mandate.gate_classes.has(cls)) {
      reason = reason || `consequence class c${cls} requires a gate`;
    }
    if (this.mandate.gate_verbs.has(pm.verb)) {
      reason = reason || `verb '${pm.verb}' always gates`;
    }
    const pause = this.paymentPause(pm);
    if (pause) {
      meta.pause = pause[0];
      meta.pause_detail = pause[1];
      cls = Math.max(cls, 2);
      reason = reason || pause[1];
    }
    return [cls, newBurn, reason, meta];
  }

  private payeeOf(pm: ProposedMove): string {
    const prefix = this.mandate.payee_key + "=";
    for (const diff of pm.diffs) {
      if (diff.startsWith(prefix)) return diff.slice(prefix.length);
    }
    return "";
  }

  private paymentPause(pm: ProposedMove): [string, string] | null {
    if (!this.mandate.payment_verbs.has(pm.verb) || !pm.amount) return null;
    const now = this.clock();
    const payee = this.payeeOf(pm);
    const amount = Number(pm.amount);
    for (const [count, window] of this.mandate.velocity_limits) {
      const recent = this.payments.filter((p) => now - p[0] <= window);
      if (recent.length + 1 > count) {
        const label = window === 600 ? "10 minutes" : window === 86400 ? "day" : `${window}s`;
        const ordinal = recent.length + 1;
        const mod100 = ordinal % 100;
        const suffix = mod100 >= 10 && mod100 <= 20 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[ordinal % 10] || "th";
        return ["velocity", `Paused: ${ordinal}${suffix} payment in ${label}.`];
      }
    }
    if (this.mandate.duplicate_window_s) {
      for (const [when, prevPayee, prevAmount] of this.payments) {
        if (now - when <= this.mandate.duplicate_window_s && prevPayee === payee && prevAmount === amount) {
          return ["duplicate", "duplicate payment"];
        }
      }
    }
    if (!payee && !this.mandate.allow_unknown_payee) {
      return ["unknown-payee", "payee unknown"];
    }
    if (
      this.mandate.new_payee_gate &&
      payee &&
      !this.mandate.payee_allowlist.has(payee) &&
      !this.payments.some((p) => p[1] === payee)
    ) {
      return ["new-payee", "new payee"];
    }
    if (this.mandate.payee_cap && payee) {
      const spent = this.payments.filter((p) => p[1] === payee).reduce((n, p) => n + p[2], 0);
      if (spent + amount > this.mandate.payee_cap) return ["payee-cap", "payee cap"];
    }
    if (this.mandate.daily_cap) {
      const spent = this.payments.filter((p) => now - p[0] <= 86400).reduce((n, p) => n + p[2], 0);
      if (spent + amount > this.mandate.daily_cap) return ["daily-cap", "daily cap"];
    }
    return null;
  }

  async execute(pm: ProposedMove): Promise<Move> {
    validateProposed(pm);
    if (this.pending !== null) {
      throw new MandateViolation(
        `move ${this.pending.number} is still awaiting done()/fail()`,
      );
    }
    let cls: number;
    let newBurn: number;
    let reason: string | null;
    let meta: ClassifyMeta;
    try {
      [cls, newBurn, reason, meta] = this.checkLegal(pm);
    } catch (exc) {
      if (exc instanceof MandateViolation || exc instanceof Revoked) {
        this.recordBlocked(pm, exc);
      }
      throw exc;
    }
    let gateField: { timed_s: number; decision: string; decider: string } | null = null;
    if (reason !== null) {
      if (this.approval === null) {
        throw new MandateViolation(`gate required (${reason}) but no approval callback`);
      }
      const req = new GateRequest(
        pm,
        cls,
        newBurn,
        this.mandate.timed_cancel_s,
        reason,
        meta.claimed,
        meta.registry,
        meta.mismatch,
        meta.effects,
      );
      const approved = Boolean(await this.approval(req));
      try {
        [cls, newBurn, reason, meta] = this.checkLegal(pm);
      } catch (exc) {
        if (exc instanceof MandateViolation || exc instanceof Revoked) {
          this.recordBlocked(pm, exc);
        }
        throw exc;
      }
      gateField = {
        timed_s: this.mandate.timed_cancel_s,
        decision: approved ? "ok" : "no",
        decider: this.mandate.approver,
      };
      if (!approved) {
        this.record(pm, cls, newBurn, gateField, false, meta);
        throw new GateRejected(`gate declined: ${pm.verb} (${reason})`);
      }
    } else {
      try {
        [cls, newBurn, reason, meta] = this.checkLegal(pm);
      } catch (exc) {
        if (exc instanceof MandateViolation || exc instanceof Revoked) {
          this.recordBlocked(pm, exc);
        }
        throw exc;
      }
      if (reason !== null) {
        const blocked = new MandateViolation(`gate required (${reason}) at commit time`);
        this.recordBlocked(pm, blocked);
        throw blocked;
      }
    }
    this.spent += Number(pm.amount);
    this.cum_burn = newBurn;
    const mv = this.record(pm, cls, newBurn, gateField, true, meta);
    mv.outcome = "proposed";
    this.pending = mv;
    this.pendingAmount = Number(pm.amount);
    this.pendingBurn = this.burnOf(pm);
    return mv;
  }

  propose = (pm: ProposedMove) => this.execute(pm);

  private resolvePending(mv: Move | number | null = null): Move {
    if (this.pending === null) {
      throw new MandateViolation("no proposed move is awaiting an outcome");
    }
    if (mv === null) return this.pending;
    const number = mv instanceof Move ? mv.number : Number(mv);
    if (number !== this.pending.number) {
      throw new MandateViolation(
        `outcome is for move ${number}, pending is ${this.pending.number}`,
      );
    }
    return this.pending;
  }

  done(mv: Move | number | null = null): Move {
    const pending = this.resolvePending(mv);
    this.appendOutcome(pending, "ok");
    this.rememberPayment(pending);
    this.pending = null;
    this.pendingAmount = 0;
    this.pendingBurn = 0;
    return pending;
  }

  fail(mv: Move | number | null = null, reason: string | null = null): Move {
    const pending = this.resolvePending(mv);
    if (reason !== null) ident("fail reason", reason);
    this.spent -= this.pendingAmount;
    this.cum_burn -= this.pendingBurn;
    if (this.spent < 0) this.spent = 0;
    if (this.cum_burn < 0) this.cum_burn = 0;
    this.appendOutcome(pending, "fail", reason);
    this.pending = null;
    this.pendingAmount = 0;
    this.pendingBurn = 0;
    return pending;
  }

  private signingKey(actor: string): string | null {
    if (this.signing_keys == null) return null;
    if (typeof this.signing_keys === "string") return this.signing_keys;
    return this.signing_keys[actor] ?? null;
  }

  private appendOutcome(mv: Move, status: string, reason: string | null = null): void {
    mv.outcome = status;
    mv.outcome_reason = reason;
    const payload = mv.outcomePayload()!;
    const prev = this.prevHash;
    mv.outcome_hash = chainHash(prev, payload);
    const key = this.signingKey(mv.actor);
    if (key !== null) mv.outcome_sig = signPayload(key, prev, payload);
    this.prevHash = mv.outcome_hash;
  }

  private seal(mv: Move): Move {
    const prev = this.prevHash;
    mv.hash = chainHash(prev, mv);
    const key = this.signingKey(mv.actor);
    if (key !== null) {
      mv.sig = signMove(key, prev, mv);
      mv.extra.push(`sig:${mv.sig}`);
    }
    this.prevHash = mv.hash;
    this.moves.push(mv);
    return mv;
  }

  private record(
    pm: ProposedMove,
    cls: number,
    cumBurn: number,
    gateField: { timed_s: number; decision: string; decider: string } | null,
    executed: boolean,
    meta: ClassifyMeta,
    blocked: string | null = null,
    remain: number | null = null,
  ): Move {
    const burn = executed ? this.burnOf(pm) : 0;
    const fields = [...pm.diffs];
    const diffs = [...pm.diffs];
    if (pm.amount) {
      const amountTok = `amount=${formatG(Number(pm.amount))}`;
      fields.push(amountTok);
      if (!diffs.includes(amountTok)) diffs.push(amountTok);
    }
    fields.push(`c${cls}`);
    if (meta.mismatch) fields.push(`claim:c${meta.claimed}`);
    if (meta.unregistered) fields.push("unregistered");
    if (meta.effects.length) fields.push("fx:" + meta.effects.join(","));
    if (burn) {
      fields.push(`b${formatG(burn, true)}%`);
      fields.push(`B${formatG(cumBurn)}%`);
    }
    if (pm.prob !== null) fields.push(`p${formatG(Number(pm.prob))}%`);
    if (gateField) {
      fields.push(`G${gateField.timed_s}s=${gateField.decision}:${gateField.decider}`);
    }
    if (pm.evidence) fields.push(`${pm.evidence[0]}:${pm.evidence[1]}`);
    if (blocked) fields.push(`blocked:${blocked}`);
    if (meta.pause) {
      fields.push(`pause:${meta.pause}`);
      if (meta.pause === "velocity" && meta.pause_detail) {
        const token = "detail=" + meta.pause_detail.replace("Paused: ", "").replaceAll(" ", "-").replace(/\.$/, "");
        fields.push(token);
        if (!diffs.includes(token)) diffs.push(token);
      }
      if (meta.pause === "duplicate") {
        const window = this.mandate.duplicate_window_s;
        const label = window === 600 ? "10-minutes" : window === 86400 ? "a-day" : `${window}s`;
        const token = `window=${label}`;
        fields.push(token);
        if (!diffs.includes(token)) diffs.push(token);
      }
    }
    if (remain !== null) {
      const tok = `remain=${formatG(remain)}`;
      fields.push(tok);
      if (!diffs.includes(tok)) diffs.push(tok);
    }
    const mv = new Move(
      this.moves.length + 1,
      pm.actor,
      String(pm.action_id !== null ? pm.action_id : this.moves.length + 1),
      pm.verb,
      gateField ? "+" : null,
    );
    mv.diffs = diffs;
    mv.blocked = blocked;
    mv.pause = meta.pause ?? null;
    mv.cls = cls;
    mv.burn = burn || null;
    mv.cum_burn = burn ? cumBurn : null;
    mv.evidence = pm.evidence;
    mv.gate = gateField;
    mv.prob = pm.prob !== null ? [Number(pm.prob), null] : null;
    mv.claimed_cls = meta.mismatch ? meta.claimed : null;
    mv.effects = [...meta.effects];
    mv.unregistered = Boolean(meta.unregistered);
    mv.extra = fields;
    return this.seal(mv);
  }

  private rememberPayment(mv: Move): void {
    if (!this.mandate.payment_verbs.has(mv.verb)) return;
    let amount = 0;
    let payee = "";
    for (const tok of mv.diffs) {
      if (tok.startsWith("amount=")) amount = Number(tok.slice(7));
      else if (tok.startsWith(this.mandate.payee_key + "=")) payee = tok.slice(this.mandate.payee_key.length + 1);
    }
    if (amount) this.payments.push([this.clock(), payee, amount]);
  }

  private blockReason(exc: unknown): string {
    const text = String(exc instanceof Error ? exc.message : exc).toLowerCase();
    if (exc instanceof Revoked || text.includes("revoked")) return "revoked";
    if (text.includes("forbidden")) return "forbidden";
    if (text.includes("deadline")) return "deadline";
    if (text.includes("budget") || text.includes("burn")) return "over-budget";
    return "refused";
  }

  private recordBlocked(pm: ProposedMove, exc: unknown): void {
    const reason = this.blockReason(exc);
    let meta: ClassifyMeta;
    try {
      meta = this.classify(pm);
    } catch {
      meta = {
        cls: pm.cls,
        claimed: pm.cls,
        registry: null,
        mismatch: false,
        effects: [],
        unregistered: false,
      };
    }
    const remain =
      reason === "over-budget" && this.mandate.budget
        ? Math.max(this.mandate.budget - this.spent, 0)
        : null;
    const mv = this.record(pm, meta.cls, this.cum_burn, null, false, meta, reason, remain);
    this.appendOutcome(mv, "fail", reason);
  }

  revoke(actor = "hu"): Move {
    ident("actor", actor);
    const mv = new Move(this.moves.length + 1, actor, "0", "resign");
    mv.cls = 0;
    mv.evidence = ["ev", actor];
    mv.extra = ["c0", `ev:${actor}`];
    this.seal(mv);
    this.revoked = true;
    return mv;
  }

  finish(result = "1-0"): void {
    if (!RESULTS.has(result)) {
      throw new Error(`result must be one of ${[...RESULTS].sort()}, got ${JSON.stringify(result)}`);
    }
    if (this.pending !== null && result !== "*") {
      throw new MandateViolation(
        `move ${this.pending.number} is still awaiting done()/fail()`,
      );
    }
    this.result = result;
    this.result_hash = chainHash(this.prevHash, result);
  }

  score(): Score {
    const score = new Score(this.headers, this.moves, this.result);
    score.result_hash = this.result_hash;
    return score;
  }

  scoreText(): string {
    return serialise(this.score());
  }

  rendered(): RenderedMove[] {
    return this.moves.map((mv) => renderMove(mv));
  }
}
