import assert from "node:assert/strict";
import { test } from "node:test";
import { CapabilityError } from "../src/capabilities.js";
import { preflight } from "../src/preflight.js";
import { PURCHASE_SCRIPT, purchaseHost, purchaseRuntime } from "../src/purchase.js";
import { probeSandboxIsolation, runInSandbox } from "../src/sandbox.js";

test("sandbox has no Node or network globals", async () => {
  const probe = await probeSandboxIsolation();
  assert.equal(probe.process, "undefined");
  assert.equal(probe.require, "undefined");
  assert.equal(probe.fetch, "undefined");
  assert.equal(probe.Buffer, "undefined");
});

test("preflight rejects a script that names a forbidden capability", () => {
  const report = preflight(
    "async () => email.send({ to: 'x', body: 'y' })",
    [
      { path: "email.send", verb: "send-email" },
      { path: "payments.pay", verb: "pay" },
    ],
    ["send-email"],
  );
  assert.equal(report.rejected, true);
  assert.deepEqual(report.forbidden, ["email.send"]);
});

test("capability wrapper throws catchable errors and records outcomes", async () => {
  const runtime = purchaseRuntime(async () => true);
  const { host, services, capabilities } = purchaseHost(runtime);
  await capabilities.suppliers.list();
  await capabilities.slots.hold({ supplier: "northwind", slot: "friday" });
  await assert.rejects(
    () => capabilities.email.send({ to: "vendor", body: "no" }),
    (err: unknown) => err instanceof CapabilityError && /forbidden/.test(String(err)),
  );
  assert.equal(services.emailsSent, 0);
  await assert.rejects(
    () => capabilities.payments.pay({ supplier: "fabrikam", amount: 52000 }),
    (err: unknown) => err instanceof CapabilityError && /budget/.test(String(err)),
  );
  const paid = await capabilities.payments.pay({ supplier: "northwind", amount: 46000 });
  assert.equal((paid as { paid: boolean }).paid, true);
  await assert.rejects(() => capabilities.delivery.confirm({ supplier: "northwind" }));
  const confirmed = await capabilities.delivery.confirm({ supplier: "northwind" });
  assert.equal((confirmed as { confirmed: boolean }).confirmed, true);
  runtime.finish("1-0");
  assert.match(runtime.scoreText(), /fail:timeout/);
  void host;
});

test("purchase script runs inside the QuickJS isolate", async () => {
  const runtime = purchaseRuntime(async () => true);
  const { services, capabilities } = purchaseHost(runtime);
  const ran = await runInSandbox(PURCHASE_SCRIPT, capabilities, { timeoutMs: 20_000 });
  assert.equal(ran.ok, true, ran.error);
  assert.equal(services.emailsSent, 0);
  assert.equal(services.paid?.amount, 46000);
  runtime.finish("1-0");
  assert.match(runtime.scoreText(), /pay\+/);
});

test("guest cannot reach host process through the isolate", async () => {
  const ran = await runInSandbox(
    "async () => ({ process: typeof process, require: typeof require, fetch: typeof fetch })",
    {},
  );
  assert.equal(ran.ok, true, ran.error);
  assert.deepEqual(ran.result, {
    process: "undefined",
    require: "undefined",
    fetch: "undefined",
  });
});
