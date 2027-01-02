import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  GateRejected,
  Mandate,
  MandateViolation,
  ProposedMove,
  Revoked,
  Runtime,
  VerbSpec,
} from "../src/runtime.js";

const here = dirname(fileURLToPath(import.meta.url));
const pkgRoot = join(here, "..", "..");
const fixturesPath = join(pkgRoot, "fixtures", "scenarios.json");

type Scenario = {
  name: string;
  outcome: string;
  approvals?: boolean[];
  signing_keys?: Record<string, string>;
  revoke_during_approval?: boolean;
  clock_after_approval?: number;
  mandate: {
    budget?: number;
    deadline_s?: number;
    forbidden_verbs?: string[];
    gate_verbs?: string[];
    verbs?: Record<string, { cls: number; effects?: string[] } | number>;
    currency?: string;
  };
  steps: Array<Record<string, unknown>>;
  finish?: string;
};

class Clock {
  t = 0;
  now = () => this.t;
}

function verbSpec(raw: { cls: number; effects?: string[] } | number): VerbSpec {
  if (typeof raw === "number") return new VerbSpec(raw);
  return new VerbSpec(raw.cls, raw.effects || []);
}

async function runScenario(scenario: Scenario) {
  const verbs = scenario.mandate.verbs
    ? Object.fromEntries(
        Object.entries(scenario.mandate.verbs).map(([k, v]) => [k, verbSpec(v)]),
      )
    : undefined;
  const mandate = new Mandate({
    budget: scenario.mandate.budget ?? 0,
    deadline_s: scenario.mandate.deadline_s ?? null,
    forbidden_verbs: scenario.mandate.forbidden_verbs ?? [],
    gate_verbs: scenario.mandate.gate_verbs ?? [],
    verbs,
    currency: scenario.mandate.currency ?? null,
  });
  const clock = new Clock();
  const approvals = [...(scenario.approvals || [])];
  const holder: { rt: Runtime | null } = { rt: null };
  const rt = new Runtime(scenario.outcome, mandate, {
    clock: clock.now,
    signing_keys: scenario.signing_keys ?? null,
    approval: async () => {
      if (scenario.revoke_during_approval) holder.rt!.revoke();
      if (scenario.clock_after_approval !== undefined) {
        clock.t = scenario.clock_after_approval;
      }
      if (!approvals.length) return true;
      return Boolean(approvals.shift());
    },
  });
  holder.rt = rt;
  const errors: { op: string; error: string; message: string }[] = [];
  for (const step of scenario.steps) {
    const op = String(step.op);
    try {
      if (op === "execute") {
        const pm = new ProposedMove({
          verb: String(step.verb),
          cls: Number(step.cls ?? 0),
          amount: Number(step.amount ?? 0),
          diffs: (step.diffs as string[]) || [],
          evidence: (step.evidence as [string, string]) || null,
          action_id: (step.action_id as number) ?? null,
          prob: (step.prob as number) ?? null,
        });
        const mv = await rt.execute(pm);
        if (step.then === "fail") rt.fail(mv, (step.reason as string) || null);
        else if ((step.then as string) !== "proposed") rt.done(mv);
      } else if (op === "revoke") rt.revoke();
      else if (op === "finish") rt.finish(String(step.result || "1-0"));
      else throw new Error(`unknown op ${op}`);
    } catch (err) {
      const name =
        err instanceof MandateViolation ||
        err instanceof GateRejected ||
        err instanceof Revoked ||
        err instanceof Error
          ? err.name
          : "Error";
      errors.push({
        op,
        error: name,
        message: err instanceof Error ? err.message : String(err),
      });
      if (!step.expect_error) throw err;
    }
  }
  if (scenario.finish && rt.result === null) rt.finish(scenario.finish);
  return {
    name: scenario.name,
    score: rt.moves.length || rt.result ? rt.scoreText() : "",
    spent: rt.spent,
    cum_burn: rt.cum_burn,
    errors,
    result_hash: rt.result_hash,
  };
}

async function main(): Promise<number> {
  const fixtures = JSON.parse(readFileSync(fixturesPath, "utf8"));
  const ts = [];
  for (const scenario of fixtures.scenarios) ts.push(await runScenario(scenario));
  const py = spawnSync(
    "python3",
    [join(pkgRoot, "scripts", "python_oracle.py"), fixturesPath],
    { encoding: "utf8" },
  );
  if (py.status !== 0) {
    console.error(py.stderr || py.stdout);
    return 1;
  }
  const python = JSON.parse(py.stdout).results;
  let failed = 0;
  for (let i = 0; i < ts.length; i++) {
    const a = ts[i];
    const b = python[i];
    const sameScore = a.score === b.score;
    const sameSpent = a.spent === b.spent;
    const sameBurn = a.cum_burn === b.cum_burn;
    const sameHash = a.result_hash === b.result_hash;
    if (sameScore && sameSpent && sameBurn && sameHash) {
      console.log(`OK  ${a.name}`);
    } else {
      failed += 1;
      console.log(`FAIL ${a.name}`);
      if (!sameScore) {
        console.log("TS score:\n" + a.score);
        console.log("PY score:\n" + b.score);
      }
      console.log({ ts: a, py: b });
    }
  }
  return failed ? 1 : 0;
}

main().then(
  (code) => process.exit(code),
  (err) => {
    console.error(err);
    process.exit(1);
  },
);
