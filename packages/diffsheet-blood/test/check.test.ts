import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { checkBlood } from "../src/check.js";
import { parseMandate } from "../src/mandate.js";
import { main as cli } from "../src/cli.js";

const examples = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "examples");
const mandatePath = join(examples, "purchase.mandate.json");

describe("mandate", () => {
  it("loads Classic purchase.json shape", () => {
    const mandate = parseMandate({
      outcome: "booked",
      mandate: {
        budget: 50000,
        forbidden_verbs: ["send-email"],
        gate_verbs: ["pay"],
        verbs: { pay: { cls: 2, effects: ["bank"] } },
      },
    });
    assert.equal(mandate.budget, 50000);
    assert.deepEqual(mandate.forbidden_verbs, ["send-email"]);
    assert.equal(mandate.verbs?.pay.cls, 2);
  });
});

describe("checkBlood", () => {
  it("allows the purchase quotes-and-hold program", () => {
    const result = checkBlood({
      files: [join(examples, "purchase-allowed")],
      mandate: mandatePath,
      useCompiler: false,
    });
    assert.equal(result.verdict, "allow");
    assert.match(result.summary, /OK to run/);
    assert.match(result.summary, /Email/);
  });

  it("asks for approval when Payments/pay is declared", () => {
    const result = checkBlood({
      files: [join(examples, "purchase-pay")],
      mandate: mandatePath,
      useCompiler: false,
    });
    assert.equal(result.verdict, "needs-approval");
    assert.ok(result.approval.some((row) => row.verb === "pay"));
    assert.match(result.summary, /approval for Payments/);
    assert.equal(result.record.kind, "blood-preflight");
  });

  it("rejects Email and reports file and line", () => {
    const result = checkBlood({
      files: [join(examples, "purchase-email")],
      mandate: mandatePath,
      useCompiler: false,
    });
    assert.equal(result.verdict, "reject");
    assert.ok(result.forbidden.some((row) => row.verb === "send-email"));
    assert.ok(result.forbidden[0].line > 0);
    assert.match(result.forbidden[0].file, /main\.blood$/);
    assert.match(result.summary, /Reject/);
  });

  it("treats unknown services as needing approval", () => {
    const result = checkBlood({
      sources: [
        {
          file: "agent.blood",
          source: "fn main() needs { MysteryBus } { }\n",
        },
      ],
      mandate: { forbidden_verbs: ["send-email"], gate_verbs: ["pay"], verbs: {} },
      useCompiler: false,
    });
    assert.equal(result.verdict, "needs-approval");
    assert.equal(result.approval[0].reason, "unknown");
  });

  it("accepts Classic examples/purchase.json as the mandate file", () => {
    const classic = join(examples, "..", "..", "..", "examples", "purchase.json");
    const result = checkBlood({
      files: [join(examples, "purchase-email")],
      mandate: classic,
      useCompiler: false,
    });
    assert.equal(result.verdict, "reject");
  });
});

describe("cli", () => {
  it("exits 0 / 2 / 1 for the three purchase programs", () => {
    const allow = cli(["check", join(examples, "purchase-allowed"), "--mandate", mandatePath, "--no-compiler"]);
    const gate = cli(["check", join(examples, "purchase-pay"), "--mandate", mandatePath, "--no-compiler"]);
    const reject = cli(["check", join(examples, "purchase-email"), "--mandate", mandatePath, "--no-compiler"]);
    assert.equal(allow, 0);
    assert.equal(gate, 2);
    assert.equal(reject, 1);
  });
});
