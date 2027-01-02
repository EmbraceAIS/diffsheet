/** Same approval page Classic serves, so one screen design covers both editions. */
export const PAGE = `<!DOCTYPE html>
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
    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}[c]));
    const chip = (c) => \`<span class="chip \${esc(c.colour)}">\${esc(c.label)}</span>\`;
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
      document.getElementById("outcome").textContent = state.outcome;
      document.getElementById("limits").innerHTML = [
        ["Budget", state.budget_label],
        ["Spent", state.spent_label],
        ["Remaining", state.remaining_label],
        ["Deadline", state.deadline_label],
        ["Status", state.revoked ? "Revoked" : (state.pending ? "Paused for approval" : "Running")],
      ].map(([k,v]) => \`<div><span>\${esc(k)}</span>\${esc(v)}</div>\`).join("");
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
`;
