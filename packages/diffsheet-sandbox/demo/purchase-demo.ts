#!/usr/bin/env node
/** Offline purchase-approval demo for Diffsheet Sandbox.

  npm run demo
  npm run demo -- --terminal
  npm run demo:ci
*/

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { ApprovalGate } from "../src/approval.js";
import { preflight } from "../src/preflight.js";
import { PURCHASE_SCRIPT, purchaseHost, purchaseRuntime } from "../src/purchase.js";
import { runInSandbox } from "../src/sandbox.js";

const here = dirname(fileURLToPath(import.meta.url));

function argFlag(name: string): boolean {
  return process.argv.includes(name);
}

function argValue(name: string, fallback: number): number {
  const i = process.argv.indexOf(name);
  if (i >= 0 && process.argv[i + 1]) return Number(process.argv[i + 1]);
  return fallback;
}

async function httpJson(url: string, payload?: unknown): Promise<any> {
  const parsed = new URL(url);
  const token = parsed.searchParams.get("t") || "";
  const res = await fetch(url, {
    method: payload === undefined ? "GET" : "POST",
    headers: {
      ...(payload === undefined ? {} : { "Content-Type": "application/json" }),
      ...(token ? { "X-Diffsheet-Token": token } : {}),
    },
    body: payload === undefined ? undefined : JSON.stringify(
      typeof payload === "object" && payload && !("code" in payload)
        ? { ...payload, code: (globalThis as { diffsheetCode?: string }).diffsheetCode }
        : payload,
    ),
  });
  const text = await res.text();
  if (!res.ok) throw new Error(`approval ${res.status}: ${text}`);
  return JSON.parse(text);
}

async function ciHuman(baseUrl: string, stop: { stopped: boolean }): Promise<void> {
  const parsed = new URL(baseUrl);
  const token = parsed.searchParams.get("t") || "";
  const stateUrl = `${parsed.origin}/api/state?t=${token}`;
  const decideUrl = `${parsed.origin}/api/decide?t=${token}`;
  while (!stop.stopped) {
    try {
      const state = await httpJson(stateUrl);
      (globalThis as { diffsheetCode?: string }).diffsheetCode = state.code;
      const pending = state.pending;
      if (pending) {
        const verb = String(pending.verb || "");
        const sentence = String(pending.sentence || "").toLowerCase();
        if (!verb.includes("pay") && !sentence.includes("pay")) {
          throw new Error(`unexpected gate: ${JSON.stringify(pending)}`);
        }
        console.log(
          "CI: approval screen is blocking on payment; sending Approve through the same HTTP API a browser uses.",
        );
        await httpJson(decideUrl, { decision: "ok" });
        return;
      }
    } catch (err) {
      if (err instanceof Error && err.message.startsWith("unexpected gate")) throw err;
    }
    await new Promise((r) => setTimeout(r, 100));
  }
}

async function main(): Promise<number> {
  const ci = argFlag("--ci");
  const terminal = argFlag("--terminal");
  const port = ci ? 0 : argValue("--port", 8765);
  const mode = terminal ? "terminal" : "web";
  const holder: { rt: ReturnType<typeof purchaseRuntime> | null } = { rt: null };
  const gate = new ApprovalGate(holder, mode, "127.0.0.1", port);
  const url = await gate.start();
  const runtime = purchaseRuntime(gate.callback);
  holder.rt = runtime;
  const { host, services, capabilities, specs } = purchaseHost(runtime);

  const scriptPath = join(here, "..", "..", "demo", "purchase.js");
  let script = PURCHASE_SCRIPT;
  try {
    script = readFileSync(scriptPath, "utf8");
  } catch {
    script = PURCHASE_SCRIPT;
  }

  const decls = Object.entries(specs).map(([path, spec]) => ({ path, verb: spec.verb }));
  const check = preflight(script, decls, runtime.mandate.forbidden_verbs);
  console.log("Preflight referenced:", check.referenced.join(", ") || "(none)");
  if (check.forbidden.length) {
    console.log("Preflight noted forbidden references:", check.forbidden.join(", "));
    console.log("Runtime enforcement remains the guarantee; the demo script");
    console.log("intentionally attempts email.send so the refusal can be compared");
    console.log("with Classic. Pass --strict-preflight to reject instead.");
  }
  if (check.rejected && argFlag("--strict-preflight")) {
    console.error(check.reason);
    await gate.stop();
    return 1;
  }

  if (url) {
    console.log("\nApproval screen ready. The URL is not printed.");
    console.log("Routine calls stay silent. Payment waits for Approve/Reject.\n");
  }

  const stop = { stopped: false };
  let helper: Promise<void> | null = null;
  if (ci) {
    if (!url) throw new Error("CI mode needs the web approval screen");
    helper = ciHuman(url, stop);
  } else if (!terminal) {
    console.log("Waiting for you to decide in the browser when payment is proposed.");
  }

  const ran = await runInSandbox(script, capabilities, { timeoutMs: 120_000 });
  stop.stopped = true;
  if (helper) await helper;

  const notes = {
    script_ok: ran.ok,
    forbidden_blocked: services.emailsSent === 0,
    paid: Boolean(services.paid && services.paid.amount === 46000),
    confirm_retried: services.confirmAttempts >= 2,
    spent_ok: runtime.spent === 46000,
  };

  if (url) {
    const parsed = new URL(url);
    const state = await httpJson(`${parsed.origin}/api/state?t=${parsed.searchParams.get("t") || ""}`);
    console.log("\nWhat the human sees:");
    for (const item of state.log || []) {
      const chips = (item.chips || [])
        .map((c: { label: string; colour: string }) => `[${c.label}:${c.colour}]`)
        .join(" ");
      console.log(`${item.number}. ${item.sentence}  ${chips}`);
    }
    console.log(`\nSpent ${state.spent_label} of ${state.budget_label}.`);
  }

  runtime.finish(ran.ok ? "1-0" : "0-1");
  console.log("\nSandbox result:", ran.ok ? ran.result : ran.error);
  console.log("\nDiffsheet record:");
  console.log(runtime.scoreText());
  console.log("Demo checks:");
  for (const [key, value] of Object.entries(notes)) {
    console.log(`  ${key}: ${value}`);
  }
  const failed = Object.entries(notes).filter(([, v]) => !v).map(([k]) => k);
  if (failed.length) {
    console.log("FAILED:", failed.join(", "));
    await gate.stop();
    return 1;
  }
  console.log("Demo finished. The approval screen blocked until a decision.");
  if (url && !ci) {
    console.log(`Approval screen stays up briefly: ${url}`);
    await new Promise((r) => setTimeout(r, 8000));
  }
  await gate.stop();
  void host;
  return 0;
}

main().then(
  (code) => process.exit(code),
  (err) => {
    console.error(err);
    process.exit(1);
  },
);
