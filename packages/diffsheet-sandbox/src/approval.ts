/** Blocking approval gate with the same HTTP API as Classic. */

import { randomBytes, timingSafeEqual } from "node:crypto";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { formatG } from "./format.js";
import { Move } from "./notation.js";
import { renderMove } from "./render.js";
import { GateRequest, Runtime } from "./runtime.js";
import { PAGE } from "./approval-page.js";

const DISPLAY_NAMES = { hu: "you", ag: "Agent", sy: "System" };

function money(value: number): string {
  if (Number.isInteger(value)) return `₹${value.toLocaleString("en-IN")}`;
  return `₹${value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function plainReason(reason: string, verb: string): string {
  if (verb === "pay" || verb === "pay-deposit" || reason.includes("c2") || reason.includes("c3")) {
    return "This move is irreversible and needs your approval";
  }
  if (reason.includes("salami")) {
    return "This move would push spending across the approval threshold";
  }
  if (reason.includes("not in host registry")) {
    return "This tool is not in the host registry, so it is treated as irreversible";
  }
  return reason;
}

function deadlineLabel(secondsLeft: number): string {
  if (secondsLeft <= 0) return "passed";
  const total = Math.floor(secondsLeft);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours) return `${hours}h ${minutes}m left`;
  if (minutes) return `${minutes}m ${secs}s left`;
  return `${secs}s left`;
}

export class ApprovalGate {
  url: string | null = null;
  token = randomBytes(18).toString("base64url");
  code = String(randomBytes(2).readUInt16BE(0) % 10000).padStart(4, "0");
  private badTokens = 0;
  private badSince = 0;
  warnings: string[] = [];
  private pending: GateRequest | null = null;
  private decision: boolean | null = null;
  private waiters: Array<(value: boolean) => void> = [];
  private server: ReturnType<typeof createServer> | null = null;

  constructor(
    private runtimeHolder: { rt: Runtime | null },
    private mode: "web" | "terminal" | "web+terminal" = "web",
    private host = "127.0.0.1",
    private port = 8765,
    private stdin: NodeJS.ReadableStream = process.stdin,
    private stdout: NodeJS.WritableStream = process.stderr,
  ) {}

  get runtime(): Runtime | null {
    return this.runtimeHolder.rt;
  }

  async start(): Promise<string | null> {
    if (this.mode === "web" || this.mode === "web+terminal") {
      await this.startWeb();
    }
    return this.url;
  }

  async stop(): Promise<void> {
    if (!this.server) return;
    await new Promise<void>((resolve, reject) => {
      this.server!.close((err) => (err ? reject(err) : resolve()));
    });
    this.server = null;
  }

  callback = async (req: GateRequest): Promise<boolean> => {
    if (this.pending !== null) {
      throw new Error("a gate is already waiting for a decision");
    }
    this.pending = req;
    this.decision = null;
    if (this.mode === "terminal" || this.mode === "web+terminal") {
      this.promptTerminal(req);
    }
    const approved = await new Promise<boolean>((resolve) => {
      this.waiters.push(resolve);
    });
    this.pending = null;
    this.decision = null;
    return approved;
  };

  decide(approved: boolean): boolean {
    if (this.pending === null) return false;
    this.decision = Boolean(approved);
    const waiters = this.waiters;
    this.waiters = [];
    for (const resolve of waiters) resolve(this.decision);
    return true;
  }

  snapshot(): Record<string, unknown> {
    const rt = this.runtime;
    const budget = rt ? rt.mandate.budget : 0;
    const spent = rt ? rt.spent : 0;
    const remaining = budget ? Math.max(budget - spent, 0) : 0;
    let deadline = "none";
    if (rt && rt.mandate.deadline_s !== null) {
      deadline = deadlineLabel(rt.mandate.deadline_s - (rt.clock() - rt.started));
    }
    const log = [];
    if (rt) {
      for (const mv of rt.moves) {
        const rendered = renderMove(mv, "en", DISPLAY_NAMES);
        log.push({
          number: rendered.number,
          sentence: rendered.sentence,
          chips: rendered.chips.map((c) => ({ label: c.label, colour: c.colour })),
        });
      }
    }
    const pendingView = this.pending ? this.pendingView(this.pending, spent, budget) : null;
    let outcome = "";
    if (rt) {
      const raw = rt.headers.find(([k]) => k === "Outcome")?.[1] || "";
      outcome = raw.includes(" ") ? raw.split(" ").slice(1).join(" ") : raw;
    }
    return {
      outcome,
      budget,
      spent,
      remaining,
      budget_label: budget ? money(budget) : "no budget cap",
      spent_label: money(spent),
      remaining_label: budget ? money(remaining) : "—",
      deadline_label: deadline,
      revoked: Boolean(rt?.revoked),
      code: this.code,
      pending: pendingView,
      log,
    };
  }

  private pendingView(req: GateRequest, spent: number, budget: number) {
    const pm = req.move;
    let sentence =
      `Agent proposes to ${pm.verb.replaceAll("-", " ")}` +
      (pm.amount ? ` for ${money(pm.amount)}` : "") +
      ". Waiting for approval.";
    const labels: Record<number, [string, string]> = {
      0: ["routine", "blue"],
      1: ["material", "amber"],
      2: ["irreversible", "red"],
      3: ["prohibited", "red"],
    };
    const [label, colour] = labels[req.effective_cls] || ["irreversible", "red"];
    let chips = [
      { label, colour },
      { label: "your approval needed", colour: "red" },
    ];
    if (budget) {
      chips.push({ label: `budget ${formatG(req.cum_burn_pct)}%`, colour: "amber" });
    }
    const meta =
      plainReason(req.reason, pm.verb) +
      `. Spent ${money(spent)}` +
      (budget ? ` of ${money(budget)}` : "") +
      (pm.amount ? `; this move would bring spend to ${money(spent + pm.amount)}` : "") +
      ".";
    try {
      const mv = new Move(0, pm.actor, null, pm.verb);
      mv.diffs = [...pm.diffs];
      mv.cls = req.effective_cls;
      mv.outcome = "proposed";
      mv.gate = { timed_s: req.timed_cancel_s, decision: null, decider: null };
      mv.cum_burn = pm.amount ? req.cum_burn_pct : null;
      const rendered = renderMove(mv, "en", DISPLAY_NAMES);
      sentence = rendered.sentence;
      chips = rendered.chips.map((c) => ({ label: c.label, colour: c.colour }));
    } catch {
      // keep the fallback sentence
    }
    return {
      sentence,
      chips,
      meta,
      verb: pm.verb,
      amount: pm.amount,
      reason: req.reason,
    };
  }

  private promptTerminal(req: GateRequest): void {
    const view = this.pendingView(
      req,
      this.runtime?.spent ?? 0,
      this.runtime?.mandate.budget ?? 0,
    );
    this.stdout.write("\n=== Diffsheet gate ===\n");
    this.stdout.write(view.sentence + "\n");
    this.stdout.write(view.meta + "\n");
    this.stdout.write("Approval screen ready. The URL is not printed.\n");
    this.stdout.write("Approve this move? [y/N] ");
    const onData = (chunk: Buffer | string) => {
      const line = String(chunk).trim().toLowerCase();
      this.stdin.off("data", onData);
      this.decide(line === "y" || line === "yes");
    };
    this.stdin.on("data", onData);
  }

  private startWeb(): Promise<void> {
    const gate = this;
    this.server = createServer((req, res) => {
      void gate.handle(req, res);
    });
    return new Promise((resolve) => {
      this.server!.listen(this.port, this.host, () => {
        const addr = this.server!.address();
        if (addr && typeof addr === "object") {
          this.port = addr.port;
          this.url = `http://${addr.address}:${addr.port}/?t=${this.token}`;
        }
        resolve();
      });
    });
  }

  private async handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    const url = new URL(req.url || "/", "http://127.0.0.1");
    const send = (code: number, body: string | Buffer, type: string) => {
      const buf = Buffer.isBuffer(body) ? body : Buffer.from(body);
      res.writeHead(code, {
        "Content-Type": type,
        "Content-Length": buf.length,
        "Cache-Control": "no-store",
      });
      res.end(buf);
    };
    const host = String(req.headers.host || "").toLowerCase();
    const allowedHosts = new Set([
      `127.0.0.1:${this.port}`,
      `localhost:${this.port}`,
      `[::1]:${this.port}`,
    ]);
    const supplied = String(req.headers["x-diffsheet-token"] || url.searchParams.get("t") || "");
    const tokenOk =
      supplied.length === this.token.length &&
      timingSafeEqual(Buffer.from(supplied), Buffer.from(this.token));
    if (!allowedHosts.has(host) || !tokenOk) {
      const now = Date.now();
      if (now - this.badSince > 60_000) {
        this.badTokens = 0;
        this.badSince = now;
      }
      this.badTokens += 1;
      send(this.badTokens > 5 ? 429 : 403, "forbidden", "text/plain");
      return;
    }
    if (req.method === "POST") {
      const origin = req.headers.origin;
      const allowedOrigins = new Set([
        `http://127.0.0.1:${this.port}`,
        `http://localhost:${this.port}`,
        `http://[::1]:${this.port}`,
      ]);
      if (origin && !allowedOrigins.has(origin)) {
        send(403, "forbidden origin", "text/plain");
        return;
      }
      if (req.headers["x-diffsheet-token"] !== this.token) {
        send(403, "forbidden csrf", "text/plain");
        return;
      }
    }
    if (req.method === "GET" && (url.pathname === "/" || url.pathname === "/index.html")) {
      send(200, PAGE, "text/html; charset=utf-8");
      return;
    }
    if (req.method === "GET" && url.pathname === "/api/state") {
      send(200, JSON.stringify(this.snapshot()), "application/json");
      return;
    }
    if (req.method === "POST" && url.pathname === "/api/decide") {
      const raw = await readBody(req);
      let data: { decision?: string; code?: string } = {};
      try {
        data = JSON.parse(raw || "{}");
      } catch {
        send(400, '{"ok":false}', "application/json");
        return;
      }
      if (data.decision !== "ok" && data.decision !== "no") {
        send(400, '{"ok":false}', "application/json");
        return;
      }
      if (String(data.code || "") !== this.code) {
        send(403, '{"ok":false}', "application/json");
        return;
      }
      const ok = this.decide(data.decision === "ok");
      send(ok ? 200 : 409, JSON.stringify({ ok }), "application/json");
      return;
    }
    if (req.method === "POST" && url.pathname === "/api/revoke") {
      const raw = await readBody(req);
      let data: { code?: string } = {};
      try {
        data = JSON.parse(raw || "{}");
      } catch {
        send(400, '{"ok":false}', "application/json");
        return;
      }
      if (String(data.code || "") !== this.code) {
        send(403, '{"ok":false}', "application/json");
        return;
      }
      const rt = this.runtime;
      if (rt && !rt.revoked) rt.revoke();
      send(200, '{"ok":true}', "application/json");
      return;
    }
    send(404, "not found", "text/plain");
  }
}

function readBody(req: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", (c) => chunks.push(Buffer.isBuffer(c) ? c : Buffer.from(c)));
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}
