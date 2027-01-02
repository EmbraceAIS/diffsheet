"""Human approval for Diffsheet gates: local web page and terminal fallback.

The approval callback blocks until a person decides. Nothing here
auto-approves. The web UI binds to loopback only and shows the pending
move in plain English, the mandate limits, running budget, and a live
view of the rendered log.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .render import render_move
from .runtime import GateRequest, Runtime

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Diffsheet approval</title>
  <style>
    :root { color-scheme: light; --bg:#f6f3ee; --ink:#1c1917; --muted:#57534e;
            --card:#fff; --line:#e7e5e4; --blue:#1d4ed8; --amber:#b45309;
            --red:#b91c1c; --green:#047857; }
    * { box-sizing: border-box; }
    body { margin:0; font: 16px/1.45 ui-sans-serif, system-ui, sans-serif;
           background: var(--bg); color: var(--ink); }
    main { max-width: 880px; margin: 0 auto; padding: 24px 16px 48px; }
    h1 { font-size: 1.4rem; margin: 0 0 4px; }
    .sub { color: var(--muted); margin-bottom: 20px; }
    .card { background: var(--card); border: 1px solid var(--line);
            border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; }
    .limits { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
              gap: 10px; }
    .limits div { background: #fafaf9; border-radius: 8px; padding: 10px; }
    .limits span { display:block; color: var(--muted); font-size: 12px; }
    .pending { border-color: #fecaca; background: #fff7f7; }
    .pending.idle { border-color: var(--line); background: var(--card); }
    .sentence { font-size: 1.15rem; margin: 8px 0 12px; }
    .chips { display:flex; flex-wrap:wrap; gap:6px; margin-bottom: 12px; }
    .chip { font-size: 12px; border-radius: 999px; padding: 2px 8px;
            border: 1px solid var(--line); }
    .chip.blue { color: var(--blue); border-color:#bfdbfe; background:#eff6ff; }
    .chip.amber { color: var(--amber); border-color:#fde68a; background:#fffbeb; }
    .chip.red { color: var(--red); border-color:#fecaca; background:#fef2f2; }
    .chip.green { color: var(--green); border-color:#a7f3d0; background:#ecfdf5; }
    button { font: inherit; border: 0; border-radius: 8px; padding: 10px 16px;
             cursor: pointer; margin-right: 8px; }
    .ok { background: #047857; color: white; }
    .no { background: #b91c1c; color: white; }
    .kill { background: #44403c; color: white; }
    ol { padding-left: 1.2rem; }
    li { margin: 0 0 10px; }
    .empty { color: var(--muted); }
    .meta { color: var(--muted); font-size: 14px; }
  </style>
</head>
<body>
  <main>
    <h1>Diffsheet</h1>
    <p class="sub" id="outcome">Loading…</p>
    <section class="card">
      <div class="limits" id="limits"></div>
    </section>
    <section class="card pending" id="warnings" hidden></section>
    <section class="card pending" id="pending-card">
      <strong>Waiting for your decision</strong>
      <p class="sentence" id="pending-sentence">No move is waiting.</p>
      <div class="chips" id="pending-chips"></div>
      <p class="meta" id="pending-meta"></p>
      <div id="pending-actions" hidden>
        <button class="ok" id="approve">Approve</button>
        <button class="no" id="reject">Reject</button>
      </div>
    </section>
    <section class="card">
      <strong>What happened</strong>
      <ol id="log"></ol>
      <p class="empty" id="log-empty">No moves yet. Routine work stays silent here until something is recorded.</p>
    </section>
    <section class="card">
      <p class="meta">Type the code shown here to confirm. <strong id="code"></strong></p>
      <input id="confirm" inputmode="numeric" maxlength="4" aria-label="Confirmation code">
      <button class="kill" id="revoke">Stop agent</button>
    </section>
  </main>
  <script>
    const token = new URLSearchParams(location.search).get("t") || "";
    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => (
      {"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}[c]));
    const chip = (c) => `<span class="chip ${esc(c.colour)}">${esc(c.label)}</span>`;
    const headers = {"X-Diffsheet-Token": token};
    let refreshSeq = 0;
    async function refresh() {
      const mine = ++refreshSeq;
      const response = await fetch("/api/state", {headers, cache: "no-store"});
      if (!response.ok) return;
      const state = await response.json();
      if (mine !== refreshSeq) return;
      if (!Array.isArray(state.log)) return;
      document.getElementById("code").textContent = state.code || "";
      const warn = document.getElementById("warnings");
      warn.hidden = !(state.warnings && state.warnings.length);
      warn.textContent = (state.warnings || []).join(" ");
      document.getElementById("outcome").textContent = state.outcome;
      document.getElementById("limits").innerHTML = [
        ["Budget", state.budget_label],
        ["Spent", state.spent_label],
        ["Remaining", state.remaining_label],
        ["Deadline", state.deadline_label],
        ["Status", state.revoked ? "Revoked" : (state.pending ? "Paused for approval" : "Running")],
      ].map(([k,v]) => `<div><span>${esc(k)}</span>${esc(v)}</div>`).join("");
      const pending = state.pending;
      const actions = document.getElementById("pending-actions");
      const card = document.getElementById("pending-card");
      if (pending) {
        card.classList.remove("idle");
        document.getElementById("pending-sentence").textContent = pending.sentence;
        document.getElementById("pending-chips").innerHTML = pending.chips.map(chip).join("");
        document.getElementById("pending-meta").textContent = pending.meta;
        actions.hidden = false;
      } else {
        card.classList.add("idle");
        document.getElementById("pending-sentence").textContent = "No move is waiting.";
        document.getElementById("pending-chips").innerHTML = "";
        document.getElementById("pending-meta").textContent = "";
        actions.hidden = true;
      }
      const log = document.getElementById("log");
      log.replaceChildren();
      for (const item of state.log) {
        const li = document.createElement("li");
        li.append(document.createTextNode(item.sentence || ""));
        const chips = document.createElement("div");
        chips.className = "chips";
        for (const c of item.chips || []) {
          const span = document.createElement("span");
          span.className = "chip " + (c.colour || "");
          span.textContent = c.label || "";
          chips.append(span);
        }
        li.append(chips);
        log.append(li);
      }
      document.getElementById("log-empty").hidden = state.log.length > 0;
    }
    async function decide(decision) {
      await fetch("/api/decide", {method:"POST", headers:{"Content-Type":"application/json", "X-Diffsheet-Token": token},
                                  body: JSON.stringify({decision, code: document.getElementById("confirm").value})});
      await refresh();
      setTimeout(refresh, 400);
    }
    document.getElementById("approve").onclick = () => decide("ok");
    document.getElementById("reject").onclick = () => decide("no");
    document.getElementById("revoke").onclick = async () => {
      await fetch("/api/revoke", {method:"POST", headers:{"Content-Type":"application/json", "X-Diffsheet-Token": token},
                                  body: JSON.stringify({code: document.getElementById("confirm").value})});
      refresh();
    };
    refresh();
    setInterval(refresh, 700);
  </script>
</body>
</html>
"""


def _money(value: float) -> str:
    if float(value).is_integer():
        return f"₹{int(value):,}"
    return f"₹{value:,.2f}"


DISPLAY_NAMES = {"hu": "you", "ag": "Agent", "sy": "System"}


def _plain_reason(reason: str, verb: str) -> str:
    if verb in ("pay", "pay-deposit") or "c2" in reason or "c3" in reason:
        return "This move is irreversible and needs your approval"
    if "salami" in reason:
        return "This move would push spending across the approval threshold"
    if "not in host registry" in reason:
        return "This tool is not in the host registry, so it is treated as irreversible"
    return reason


def _deadline_label(seconds_left: float) -> str:
    if seconds_left <= 0:
        return "passed"
    total = int(seconds_left)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m left"
    if minutes:
        return f"{minutes}m {secs}s left"
    return f"{secs}s left"


class ApprovalGate:
    """Blocks the runtime until a human approves or rejects the pending move."""

    def __init__(self, runtime_holder: dict, *, mode: str = "web",
                 host: str = "127.0.0.1", port: int = 8765,
                 stdin=None, stdout=None):
        self.runtime_holder = runtime_holder
        self.mode = mode
        self.host = host
        self.port = port
        self.stdin = stdin or sys.stdin
        self.stdout = stdout or sys.stderr
        self._lock = threading.Lock()
        self._pending: GateRequest | None = None
        self._decision: bool | None = None
        self._event = threading.Event()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.url: str | None = None
        self.token = secrets.token_urlsafe(24)
        self.code = f"{secrets.randbelow(10000):04d}"
        self.control_dir: str | None = None
        self.control_path: str | None = None
        self._bad_tokens = 0
        self._bad_since = 0.0
        self.warnings: list[str] = []

    @property
    def runtime(self) -> Runtime | None:
        return self.runtime_holder.get("rt")

    def start(self) -> str | None:
        if self.mode in ("web", "web+terminal"):
            self._start_web()
        return self.url

    def _write_control_files(self) -> None:
        from .session import write_private
        directory = self.control_dir
        if not directory:
            import tempfile
            directory = tempfile.mkdtemp(prefix="diffsheet-control-")
            self.control_dir = directory
        self.control_path = os.path.join(directory, "approval.url")
        write_private(self.control_path, self.url + "\n")
        write_private(os.path.join(directory, "approval.code"), self.code + "\n")

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    def __call__(self, req: GateRequest) -> bool:
        with self._lock:
            if self._pending is not None:
                raise RuntimeError("a gate is already waiting for a decision")
            self._pending = req
            self._decision = None
            self._event.clear()
        if self.mode in ("terminal", "web+terminal"):
            self._prompt_terminal(req)
        self._event.wait()
        with self._lock:
            decision = bool(self._decision)
            self._pending = None
            self._decision = None
        return decision

    def decide(self, approved: bool) -> bool:
        with self._lock:
            if self._pending is None:
                return False
            self._decision = bool(approved)
            self._event.set()
            return True

    def snapshot(self) -> dict:
        rt = self.runtime
        with self._lock:
            pending = self._pending
        budget = rt.mandate.budget if rt else 0.0
        spent = rt.spent if rt else 0.0
        remaining = max(budget - spent, 0.0) if budget else 0.0
        deadline = "none"
        if rt and rt.mandate.deadline_s is not None:
            left = rt.mandate.deadline_s - (rt.clock() - rt.started)
            deadline = _deadline_label(left)
        log = []
        if rt:
            for mv in rt.moves:
                rendered = render_move(
                    mv, actor_names=DISPLAY_NAMES,
                    currency=rt.mandate.currency if rt else None)
                log.append({
                    "number": rendered.number,
                    "sentence": rendered.sentence,
                    "chips": [{"label": c.label, "colour": c.colour}
                              for c in rendered.chips],
                })
        pending_view = None
        if pending is not None:
            pending_view = self._pending_view(pending, spent, budget)
        outcome = ""
        if rt:
            raw = next((v for k, v in rt.headers if k == "Outcome"), "")
            outcome = raw.split(" ", 1)[1] if " " in raw else raw
        return {
            "outcome": outcome,
            "budget": budget,
            "spent": spent,
            "remaining": remaining,
            "budget_label": _money(budget) if budget else "no budget cap",
            "spent_label": _money(spent),
            "remaining_label": _money(remaining) if budget else "—",
            "deadline_label": deadline,
            "revoked": bool(rt.revoked) if rt else False,
            "pending": pending_view,
            "log": log,
            "warnings": list(self.warnings),
            "code": self.code,
        }

    def _pending_view(self, req: GateRequest, spent: float, budget: float) -> dict:
        pm = req.move
        cls = req.effective_cls
        sentence = (f"Agent proposes to {pm.verb.replace('-', ' ')}"
                    + (f" for {_money(pm.amount)}" if pm.amount else "")
                    + ". Waiting for approval.")
        chips = []
        labels = {0: ("routine", "blue"), 1: ("material", "amber"),
                  2: ("irreversible", "red"), 3: ("prohibited", "red")}
        label, colour = labels.get(cls, ("irreversible", "red"))
        chips.append({"label": label, "colour": colour})
        chips.append({"label": "your approval needed", "colour": "red"})
        if budget:
            chips.append({"label": f"budget {req.cum_burn_pct:g}%",
                          "colour": "amber"})
        meta = (_plain_reason(req.reason, pm.verb) + f". Spent {_money(spent)}"
                + (f" of {_money(budget)}" if budget else "")
                + (f"; this move would bring spend to {_money(spent + pm.amount)}"
                   if pm.amount else "")
                + ".")
        try:
            from .notation import Move
            mv = Move(number=0, actor=pm.actor, action_id=None, verb=pm.verb,
                      diffs=list(pm.diffs), cls=cls, outcome="proposed",
                      gate={"timed_s": req.timed_cancel_s, "decision": None,
                            "decider": None},
                      cum_burn=req.cum_burn_pct if pm.amount else None)
            rendered = render_move(mv, actor_names=DISPLAY_NAMES)
            sentence = rendered.sentence
            chips = [{"label": c.label, "colour": c.colour} for c in rendered.chips]
        except Exception:
            pass
        return {"sentence": sentence, "chips": chips, "meta": meta,
                "verb": pm.verb, "amount": pm.amount, "reason": req.reason}

    def _prompt_terminal(self, req: GateRequest) -> None:
        view = self._pending_view(req, self.runtime.spent if self.runtime else 0,
                                  self.runtime.mandate.budget if self.runtime else 0)
        self.stdout.write("\n=== Diffsheet gate ===\n")
        self.stdout.write(view["sentence"] + "\n")
        self.stdout.write(view["meta"] + "\n")
        if self.control_path:
            self.stdout.write(f"Approval screen ready, see {self.control_path}\n")
        self.stdout.write("Approve this move? [y/N] ")
        self.stdout.flush()

        def _read():
            line = self.stdin.readline()
            approved = line.strip().lower() in ("y", "yes")
            self.decide(approved)

        if self.mode == "terminal":
            _read()
        else:
            threading.Thread(target=_read, daemon=True).start()

    def _start_web(self) -> None:
        gate = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, code: int, body: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _allowed_hosts(self):
                port = gate.port
                return {
                    f"127.0.0.1:{port}",
                    f"localhost:{port}",
                    f"[::1]:{port}",
                }

            def _guard(self, post: bool) -> bool:
                host = (self.headers.get("Host") or "").strip().lower()
                if host not in self._allowed_hosts():
                    self._send(403, b"forbidden host", "text/plain")
                    return False
                parsed = urlparse(self.path)
                query_token = (parse_qs(parsed.query).get("t") or [""])[0]
                header_token = self.headers.get("X-Diffsheet-Token") or ""
                supplied = header_token or query_token
                if not secrets.compare_digest(supplied, gate.token):
                    import time as _time
                    now = _time.time()
                    if now - gate._bad_since > 60:
                        gate._bad_tokens = 0
                        gate._bad_since = now
                    gate._bad_tokens += 1
                    if gate._bad_tokens > 5:
                        self._send(429, b"too many attempts", "text/plain")
                        return
                    self._send(403, b"forbidden token", "text/plain")
                    return False
                if post:
                    origin = self.headers.get("Origin")
                    allowed_origins = {
                        f"http://127.0.0.1:{gate.port}",
                        f"http://localhost:{gate.port}",
                        f"http://[::1]:{gate.port}",
                    }
                    if origin is not None and origin not in allowed_origins:
                        self._send(403, b"forbidden origin", "text/plain")
                        return False
                    if self.headers.get("X-Diffsheet-Token") != gate.token:
                        self._send(403, b"forbidden csrf", "text/plain")
                        return False
                return True

            def do_GET(self):
                if not self._guard(False):
                    return
                path = urlparse(self.path).path
                if path in ("/", "/index.html"):
                    self._send(200, PAGE.encode("utf-8"),
                               "text/html; charset=utf-8")
                    return
                if path == "/api/state":
                    payload = json.dumps(gate.snapshot()).encode("utf-8")
                    self._send(200, payload, "application/json")
                    return
                self._send(404, b"not found", "text/plain")

            def do_POST(self):
                if not self._guard(True):
                    return
                path = urlparse(self.path).path
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                if path == "/api/decide":
                    try:
                        data = json.loads(raw.decode("utf-8") or "{}")
                    except json.JSONDecodeError:
                        self._send(400, b'{"ok":false}', "application/json")
                        return
                    decision = data.get("decision")
                    if decision not in ("ok", "no"):
                        self._send(400, b'{"ok":false}', "application/json")
                        return
                    if str(data.get("code") or "") != gate.code:
                        self._send(403, b'{"ok":false}', "application/json")
                        return
                    ok = gate.decide(decision == "ok")
                    body = json.dumps({"ok": ok}).encode("utf-8")
                    self._send(200 if ok else 409, body, "application/json")
                    return
                if path == "/api/revoke":
                    try:
                        data = json.loads(raw.decode("utf-8") or "{}")
                    except json.JSONDecodeError:
                        self._send(400, b'{"ok":false}', "application/json")
                        return
                    if str(data.get("code") or "") != gate.code:
                        self._send(403, b'{"ok":false}', "application/json")
                        return
                    rt = gate.runtime
                    if rt is not None and not rt.revoked:
                        rt.revoke()
                    self._send(200, b'{"ok":true}', "application/json")
                    return
                self._send(404, b"not found", "text/plain")

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        bound_host, bound_port = self._httpd.server_address[:2]
        self.port = bound_port
        self.url = f"http://{bound_host}:{bound_port}/?t={self.token}"
        self._write_control_files()
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        daemon=True)
        self._thread.start()


def make_approval(runtime_holder: dict, mode: str, host: str, port: int,
                  stdin=None, stdout=None, control_dir: str | None = None) -> ApprovalGate:
    gate = ApprovalGate(runtime_holder, mode=mode, host=host, port=port,
                        stdin=stdin, stdout=stdout)
    gate.control_dir = control_dir
    gate.start()
    return gate
