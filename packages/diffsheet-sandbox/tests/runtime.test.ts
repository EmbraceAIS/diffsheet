import assert from "node:assert/strict";
import { test } from "node:test";
import {
  GateRejected,
  Mandate,
  MandateViolation,
  ProposedMove,
  Revoked,
  Runtime,
} from "../src/runtime.js";

function makeRuntime(approval: (req: unknown) => boolean | Promise<boolean> = () => true) {
  return new Runtime(
    "equipment booked by Friday",
    new Mandate({
      budget: 50000,
      gate_verbs: ["pay-deposit"],
      forbidden_verbs: ["send-email"],
    }),
    { approval: approval as never },
  );
}

test("forbidden move is rejected before execution", async () => {
  const rt = makeRuntime();
  await assert.rejects(() => rt.execute(new ProposedMove("send-email")), MandateViolation);
  assert.equal(rt.moves.length, 1);
  assert.equal(rt.moves[0].blocked, "forbidden");
  assert.equal(rt.spent, 0);
});

test("gate rejection records and raises", async () => {
  const rt = makeRuntime(() => false);
  await assert.rejects(
    () => rt.execute(new ProposedMove({ verb: "pay-deposit", cls: 2, amount: 21000 })),
    GateRejected,
  );
  assert.equal(rt.spent, 0);
  assert.equal(rt.moves.at(-1)?.gate?.decision, "no");
});

test("limits are rechecked after approval", async () => {
  const holder: { rt: Runtime | null } = { rt: null };
  const rt = makeRuntime(async () => {
    holder.rt!.revoke();
    return true;
  });
  holder.rt = rt;
  await assert.rejects(
    () => rt.execute(new ProposedMove({ verb: "pay-deposit", cls: 2, amount: 21000 })),
    Revoked,
  );
  assert.equal(rt.spent, 0);
  assert.deepEqual(rt.moves.map((m) => m.verb), ["resign", "pay-deposit"]);
  assert.equal(rt.moves.at(-1)?.blocked, "revoked");
});

test("fail releases reserved budget", async () => {
  const rt = makeRuntime();
  const mv = await rt.execute(new ProposedMove({ verb: "buy", cls: 0, amount: 1000 }));
  assert.equal(rt.spent, 1000);
  rt.fail(mv, "timeout");
  assert.equal(rt.spent, 0);
  assert.equal(rt.cum_burn, 0);
});
