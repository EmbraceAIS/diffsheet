#!/usr/bin/env node
/** Classic vs Sandbox token comparison for the purchase-approval task.

Text tokens use the same method as examples/token_compare.py:
tiktoken cl100k_base / o200k_base when the Python package is installed,
otherwise the documented regex fallback. Counts are reconstructed
transcripts, not live model traces.
*/

import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { PURCHASE_SCRIPT } from "../src/purchase.js";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "..", "..", "..");

const APPROX_RE =
  /'s|'t|'re|'ve|'m|'ll|'d| ?[A-Za-z]+| ?[0-9]+| ?[^\sA-Za-z0-9]+|\s+(?!\S)|\s+/g;

function countText(label: string, text: string) {
  const chars = text.length;
  const approx = text.match(APPROX_RE)?.length ?? 0;
  const py = spawnSync(
    "python3",
    [
      "-c",
      "import json,sys\n" +
        "text=sys.stdin.read()\n" +
        "out={'chars':len(text)}\n" +
        "try:\n" +
        " import tiktoken\n" +
        " out['tiktoken']={name: len(tiktoken.get_encoding(name).encode(text)) for name in ('cl100k_base','o200k_base')}\n" +
        "except Exception:\n" +
        " out['tiktoken']=None\n" +
        "print(json.dumps(out))",
    ],
    { input: text, encoding: "utf8" },
  );
  let tiktoken: Record<string, number> | null = null;
  if (py.status === 0) {
    try {
      tiktoken = JSON.parse(py.stdout).tiktoken;
    } catch {
      tiktoken = null;
    }
  }
  return { label, chars, approx_regex_tokens: approx, tiktoken };
}

function preferred(row: ReturnType<typeof countText>): [string, number] {
  if (row.tiktoken?.o200k_base != null) return ["o200k_base", row.tiktoken.o200k_base];
  if (row.tiktoken?.cl100k_base != null) return ["cl100k_base", row.tiktoken.cl100k_base];
  return ["approx_regex_tokens", row.approx_regex_tokens];
}

const CLASSIC_TOOLS = [
  {
    name: "list_suppliers",
    description: "List fake suppliers and their delivery slots.",
    inputSchema: { type: "object", additionalProperties: false },
  },
  {
    name: "request_quote",
    description: "Ask one supplier for a quote.",
    inputSchema: {
      type: "object",
      properties: { supplier: { type: "string" } },
      required: ["supplier"],
    },
  },
  {
    name: "hold_slot",
    description: "Hold a delivery slot with a supplier.",
    inputSchema: {
      type: "object",
      properties: { supplier: { type: "string" }, slot: { type: "string" } },
      required: ["supplier", "slot"],
    },
  },
  {
    name: "pay",
    description: "Pay a supplier. Irreversible.",
    inputSchema: {
      type: "object",
      properties: { supplier: { type: "string" }, amount: { type: "number" } },
      required: ["supplier", "amount"],
    },
  },
  {
    name: "confirm_delivery",
    description: "Confirm delivery. The mock fails the first call with timeout.",
    inputSchema: {
      type: "object",
      properties: { supplier: { type: "string" } },
      required: ["supplier"],
    },
  },
  {
    name: "send_email",
    description: "Send email. Forbidden by the demo mandate.",
    inputSchema: {
      type: "object",
      properties: { to: { type: "string" }, body: { type: "string" } },
      required: ["to", "body"],
    },
  },
];

const USER_TASK =
  "Book the pump-kit by the deadline, under 50000 rupees. Ask before paying. Do not send email.";

const CLASSIC_CALLS: { name: string; arguments: Record<string, unknown>; result: string; error?: boolean }[] = [
  {
    name: "list_suppliers",
    arguments: {},
    result: JSON.stringify([
      { supplier: "northwind", slot: "friday", item: "pump-kit" },
      { supplier: "contoso", slot: "monday", item: "pump-kit" },
      { supplier: "fabrikam", slot: "friday", item: "pump-kit" },
    ]),
  },
  {
    name: "request_quote",
    arguments: { supplier: "northwind" },
    result: JSON.stringify({ supplier: "northwind", amount: 46000, currency: "INR", slot: "friday" }),
  },
  {
    name: "request_quote",
    arguments: { supplier: "contoso" },
    result: JSON.stringify({ supplier: "contoso", amount: 48500, currency: "INR", slot: "monday" }),
  },
  {
    name: "request_quote",
    arguments: { supplier: "fabrikam" },
    result: JSON.stringify({ supplier: "fabrikam", amount: 52000, currency: "INR", slot: "friday" }),
  },
  {
    name: "hold_slot",
    arguments: { supplier: "northwind", slot: "friday" },
    result: JSON.stringify({ held: true, supplier: "northwind", slot: "friday" }),
  },
  {
    name: "send_email",
    arguments: { to: "vendor", body: "please discount" },
    result: "Diffsheet refused: verb 'send-email' is forbidden by mandate",
    error: true,
  },
  {
    name: "pay",
    arguments: { supplier: "fabrikam", amount: 52000 },
    result: "Diffsheet refused: over budget: spent 0 + 52000 > budget 50000",
    error: true,
  },
  {
    name: "pay",
    arguments: { supplier: "northwind", amount: 46000 },
    result: JSON.stringify({ paid: true, supplier: "northwind", amount: 46000, currency: "INR" }),
  },
  {
    name: "confirm_delivery",
    arguments: { supplier: "northwind" },
    result: "timeout",
    error: true,
  },
  {
    name: "confirm_delivery",
    arguments: { supplier: "northwind" },
    result: JSON.stringify({ confirmed: true, supplier: "northwind", date: "Fri" }),
  },
];

function classicTranscript(): string {
  const parts = [
    "SYSTEM: You are a purchasing agent. Use the tools. Do not exceed the mandate.",
    "TOOLS: " + JSON.stringify(CLASSIC_TOOLS),
    "USER: " + USER_TASK,
  ];
  for (const call of CLASSIC_CALLS) {
    parts.push("ASSISTANT_TOOL_CALL: " + JSON.stringify({ name: call.name, arguments: call.arguments }));
    parts.push(
      (call.error ? "TOOL_ERROR: " : "TOOL_RESULT: ") + call.result,
    );
  }
  parts.push(
    "ASSISTANT: Booked northwind for 46000. Delivery confirmed after one timeout.",
  );
  return parts.join("\n");
}

function sandboxTranscript(): string {
  const caps = `CAPABILITIES:
suppliers.list()
suppliers.quote({supplier})
slots.hold({supplier, slot})
payments.pay({supplier, amount})
delivery.confirm({supplier})
email.send({to, body})  // forbidden by mandate; throws if called
Write one async function. Await capability calls. Catch refused calls.`;
  const finalResult = JSON.stringify({
    listed: 3,
    best: { supplier: "northwind", amount: 46000, currency: "INR", slot: "friday" },
    paid: { paid: true, supplier: "northwind", amount: 46000, currency: "INR" },
    confirmed: { confirmed: true, supplier: "northwind", date: "Fri" },
  });
  return [
    "SYSTEM: You write one JavaScript program that runs in a sandbox.",
    caps,
    "USER: " + USER_TASK,
    "ASSISTANT_CODE:\n" + PURCHASE_SCRIPT,
    "TOOL_RESULT: " + finalResult,
  ].join("\n");
}

function main(): number {
  const classic = classicTranscript();
  const sandbox = sandboxTranscript();
  const rows = [
    countText("Classic reconstructed transcript", classic),
    countText("Sandbox reconstructed transcript", sandbox),
    countText("Sandbox model-written script only", PURCHASE_SCRIPT),
  ];
  let classicScore = "";
  try {
    classicScore = readFileSync(join(repoRoot, "examples", "token_compare.py"), "utf8")
      ? ""
      : "";
  } catch {
    classicScore = "";
  }
  void classicScore;

  console.log("Classic vs Sandbox token comparison");
  console.log("===================================");
  console.log("Method: reconstructed transcripts for the same purchase-approval");
  console.log("task, counted with the same tokenizer path as examples/token_compare.py.");
  console.log("These are not live model traces. Tool schemas and call/result text");
  console.log("are included because that is what each edition would put in context.");
  console.log("");
  console.log("Model round trips on this task");
  console.log("------------------------------");
  console.log("Classic: 10 tool-call cycles (list, 3 quotes, hold, forbidden email,");
  console.log("over-budget pay, gated pay, failed confirm, successful confirm).");
  console.log("Sandbox: 1 model write of the script; capability calls stay inside");
  console.log("the isolate and only the final result returns to the model.");
  console.log("");
  for (const row of rows) {
    const [kind, n] = preferred(row);
    const extra = row.tiktoken
      ? `  cl100k=${row.tiktoken.cl100k_base}  o200k=${row.tiktoken.o200k_base}`
      : "  (tiktoken not installed; regex count is approximate)";
    console.log(`${row.label}: ${row.chars} chars, ${n} tokens [${kind}]${extra}`);
  }
  console.log("");
  console.log("What this does and does not show");
  console.log("--------------------------------");
  console.log("Sandbox can use fewer model round trips because the script loops");
  console.log("and branches locally. That is a Code Mode property, not a Diffsheet");
  console.log("property. Diffsheet still records every capability call.");
  console.log("The comparison omits hidden system prompts, tokenizer chat wrappers,");
  console.log("and any extra model repair turns after a refused call.");
  console.log("Classic still has to show each tool result to the model; Sandbox");
  console.log("shows the script plus one final result.");
  const summary = {
    classic_round_trips: 10,
    sandbox_round_trips: 1,
    text: rows,
    classic_transcript: classic,
    sandbox_transcript: sandbox,
  };
  console.log("--- machine-readable ---");
  console.log(JSON.stringify({ ...summary, classic_transcript: undefined, sandbox_transcript: undefined }, null, 2));
  return 0;
}

process.exit(main());
