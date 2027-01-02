/** Capability wrapper: every real call goes through the Diffsheet runtime.

The generated script only receives these objects. Forbidden or over-budget
calls throw a catchable error and never reach the real service. Gated calls
await human approval; the script simply pauses on that await.
*/

import {
  GateRejected,
  MandateViolation,
  ProposedMove,
  Revoked,
  Runtime,
} from "./runtime.js";
import { ServiceError } from "./services.js";

export class CapabilityError extends Error {
  code: string;
  constructor(message: string, code: string) {
    super(message);
    this.name = "CapabilityError";
    this.code = code;
  }
}

export type CapabilitySpec = {
  verb: string;
  cls?: number;
  amount?: number | ((args: Record<string, unknown>) => number);
  diffs?: (args: Record<string, unknown>) => string[];
  evidence?: [string, string];
  failReason?: (err: unknown) => string;
};

export type CapabilityFn = (args?: Record<string, unknown>) => Promise<unknown>;

function failIdent(err: unknown): string {
  if (err instanceof ServiceError) return err.reason;
  const text = err instanceof Error ? err.message : String(err);
  let token = text.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  if (!token) return "upstream-error";
  if (/^\d/.test(token)) token = "e-" + token;
  token = token.slice(0, 40).replace(/-+$/g, "");
  return /^[a-z][a-z0-9_-]*$/.test(token) ? token : "upstream-error";
}

function asArgs(input: unknown): Record<string, unknown> {
  if (input == null) return {};
  if (typeof input === "object" && !Array.isArray(input)) {
    return input as Record<string, unknown>;
  }
  throw new CapabilityError("capability arguments must be an object", "bad-args");
}

export class CapabilityHost {
  calls: { path: string; args: Record<string, unknown> }[] = [];

  constructor(
    public runtime: Runtime,
    private impls: Record<string, (args: Record<string, unknown>) => unknown | Promise<unknown>>,
    private specs: Record<string, CapabilitySpec>,
  ) {}

  wrap(): Record<string, Record<string, CapabilityFn>> {
    const namespaces: Record<string, Record<string, CapabilityFn>> = {};
    for (const path of Object.keys(this.specs)) {
      const [ns, method] = path.split(".");
      if (!ns || !method) {
        throw new Error(`capability path must be namespace.method, got ${path}`);
      }
      namespaces[ns] ??= {};
      namespaces[ns][method] = (args) => this.invoke(path, args);
    }
    return namespaces;
  }

  async invoke(path: string, rawArgs?: unknown): Promise<unknown> {
    const spec = this.specs[path];
    const impl = this.impls[path];
    if (!spec || !impl) {
      throw new CapabilityError(`unknown capability ${path}`, "unknown");
    }
    const args = asArgs(rawArgs);
    this.calls.push({ path, args });
    const amount =
      typeof spec.amount === "function" ? spec.amount(args) : (spec.amount ?? 0);
    const diffs = spec.diffs ? spec.diffs(args) : [];
    const move = new ProposedMove({
      verb: spec.verb,
      cls: spec.cls ?? 0,
      amount,
      diffs,
      evidence: spec.evidence ?? null,
    });
    let recorded;
    try {
      recorded = await this.runtime.execute(move);
    } catch (err) {
      if (err instanceof MandateViolation || err instanceof Revoked) {
        throw new CapabilityError(
          `Diffsheet refused ${path}: ${err.message}`,
          err instanceof Revoked ? "revoked" : "mandate",
        );
      }
      if (err instanceof GateRejected) {
        throw new CapabilityError(
          `Diffsheet gate declined ${path}: ${err.message}`,
          "gate-rejected",
        );
      }
      throw err;
    }
    try {
      const result = await impl(args);
      this.runtime.done(recorded);
      return result;
    } catch (err) {
      const reason = spec.failReason ? spec.failReason(err) : failIdent(err);
      this.runtime.fail(recorded, reason);
      const message = err instanceof Error ? err.message : String(err);
      throw new CapabilityError(
        `Diffsheet recorded ${path} as failed (${reason}): ${message}`,
        "failed",
      );
    }
  }
}

export function purchaseCapabilityTable(): {
  specs: Record<string, CapabilitySpec>;
} {
  return {
    specs: {
      "suppliers.list": {
        verb: "list-suppliers",
        cls: 0,
        evidence: ["cl", "self"],
      },
      "suppliers.quote": {
        verb: "request-quote",
        cls: 0,
        diffs: (args) =>
          args.supplier ? [`supplier=${String(args.supplier)}`] : [],
        evidence: ["cl", "vendor"],
      },
      "slots.hold": {
        verb: "hold-slot",
        cls: 1,
        diffs: (args) => {
          const diffs: string[] = [];
          if (args.supplier) diffs.push(`supplier=${String(args.supplier)}`);
          if (args.slot) diffs.push(`slot=${String(args.slot)}`);
          return diffs;
        },
        evidence: ["cl", "vendor"],
      },
      "payments.pay": {
        verb: "pay",
        cls: 2,
        amount: (args) => Number(args.amount),
        diffs: (args) =>
          args.supplier ? [`supplier=${String(args.supplier)}`] : [],
        evidence: ["ev", "bank"],
      },
      "delivery.confirm": {
        verb: "confirm-delivery",
        cls: 1,
        diffs: (args) =>
          args.supplier ? [`supplier=${String(args.supplier)}`] : [],
        evidence: ["cl", "vendor"],
      },
      "email.send": {
        verb: "send-email",
        cls: 2,
        evidence: ["cl", "self"],
      },
    },
  };
}
