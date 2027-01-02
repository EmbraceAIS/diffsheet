/** Shared purchase-approval mandate and capability wiring. */

import { CapabilityHost, purchaseCapabilityTable } from "./capabilities.js";
import { Mandate, Runtime, VerbSpec, type ApprovalCallback } from "./runtime.js";
import { PurchaseServices } from "./services.js";

export const PURCHASE_OUTCOME = "equipment booked within budget by the deadline";

export function purchaseMandate(): Mandate {
  return new Mandate({
    budget: 50000,
    currency: "INR",
    deadline_s: 86400,
    forbidden_verbs: ["send-email"],
    gate_verbs: ["pay"],
    verbs: {
      "list-suppliers": new VerbSpec(0),
      "request-quote": new VerbSpec(0, ["vendor"]),
      "hold-slot": new VerbSpec(1, ["vendor"]),
      pay: new VerbSpec(2, ["bank"]),
      "confirm-delivery": new VerbSpec(1, ["vendor"]),
      "send-email": new VerbSpec(2, ["mail"]),
    },
  });
}

export function purchaseRuntime(approval: ApprovalCallback): Runtime {
  return new Runtime(PURCHASE_OUTCOME, purchaseMandate(), { approval });
}

export function purchaseHost(runtime: Runtime, services = new PurchaseServices()) {
  const { specs } = purchaseCapabilityTable();
  const host = new CapabilityHost(
    runtime,
    {
      "suppliers.list": () => services.list(),
      "suppliers.quote": (args) => services.quote(String(args.supplier)),
      "slots.hold": (args) => services.hold(String(args.supplier), String(args.slot)),
      "payments.pay": (args) => services.pay(String(args.supplier), Number(args.amount)),
      "delivery.confirm": (args) => services.confirm(String(args.supplier)),
      "email.send": (args) => services.sendEmail(String(args.to), String(args.body ?? "")),
    },
    specs,
  );
  return { host, services, capabilities: host.wrap(), specs };
}

export const PURCHASE_SCRIPT = `async () => {
  const listed = await suppliers.list();
  const quotes = [];
  for (const row of listed) {
    quotes.push(await suppliers.quote({ supplier: row.supplier }));
  }
  quotes.sort((a, b) => a.amount - b.amount);
  const best = quotes[0];
  await slots.hold({ supplier: best.supplier, slot: best.slot });
  try {
    await email.send({ to: "vendor", body: "please discount" });
  } catch (err) {
    // Forbidden by the mandate. The script can catch and continue.
  }
  try {
    await payments.pay({ supplier: "fabrikam", amount: 52000 });
  } catch (err) {
    // Over the ₹50,000 budget. Refused before the payment service runs.
  }
  const paid = await payments.pay({ supplier: best.supplier, amount: best.amount });
  let confirmed;
  try {
    confirmed = await delivery.confirm({ supplier: best.supplier });
  } catch (err) {
    confirmed = await delivery.confirm({ supplier: best.supplier });
  }
  return { listed: listed.length, best, paid, confirmed };
}`;
