// Coinvoyage web page. Plain JavaScript, no build step, so anyone can edit it.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
let STATE = {};

const api = async (url, opts = {}) => {
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
};
const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const money = (n, cur) => n == null ? "–" : new Intl.NumberFormat("en-GB", { style: "currency", currency: cur || STATE.local_currency || "GBP", maximumFractionDigits: 2 }).format(n);
const formData = (form) => Object.fromEntries(new FormData(form).entries());
const thisMonth = () => new Date().toISOString().slice(0, 7);
const niceDate = (iso) => iso ? new Date(iso + "T00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "";

// ---------- navigation ----------
function show(page) {
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === page));
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  location.hash = page;
  ({ overview: loadOverview, review: loadReview, expenses: loadExpenses, payments: loadPayments,
     friends: loadFriends, transfers: loadTransfers, settings: loadSettings }[page] || (() => {}))();
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-page],[data-goto]");
  if (a) { e.preventDefault(); show(a.dataset.page || a.dataset.goto); }
});

async function refreshState() {
  STATE = await api("/api/state");
  const b = $("#reviewBadge");
  b.hidden = !STATE.review_count; b.textContent = STATE.review_count;
  $("#aiStatus").textContent = STATE.ai_enabled ? "AI agent: on (Gemini)" : "AI agent: off. Add GEMINI_API_KEY to .env";
  const opts = STATE.categories.map((c) => `<option>${esc(c)}</option>`).join("");
  $$("select[name=category]").forEach((s) => {
    const first = s.querySelector("option[value='']");
    s.innerHTML = (first ? first.outerHTML : "") + opts;
  });
}

// ---------- overview ----------
async function loadOverview() {
  const month = $("#ovMonth").value || thisMonth();
  $("#ovMonth").value = month;
  const d = await api(`/api/overview?month=${month}`);
  const cur = d.currency;
  $("#ovSub").textContent = `${new Date(month + "-01").toLocaleDateString("en-GB", { month: "long", year: "numeric" })} · amounts in ${cur}`;
  $("#stEveryday").textContent = money(d.everyday_total, cur);
  $("#stBudget").textContent = d.budget_total ? `of ${money(d.budget_total, cur)} budget` : "No budget set";
  $("#stOneOff").textContent = money(d.one_off_total, cur);
  $("#stReview").textContent = d.review_count;
  const r = d.runway;
  if (r.money_runs_out) {
    $("#stRunway").textContent = niceDate(r.money_runs_out);
    $("#stRunwayNote").textContent = r.lasts ? `Enough until ${niceDate(r.end_date)}, with ${money(r.left_over, cur)} spare` : `Short by ${money(-r.left_over, cur)} before ${niceDate(r.end_date)}`;
  } else { $("#stRunway").textContent = "–"; $("#stRunwayNote").textContent = r.message || ""; }

  const rows = d.budget.filter((b) => b.budget || b.spent);
  $("#budgetBars").innerHTML = rows.length ? rows.map((b) => {
    const pct = b.budget ? Math.min(100, (100 * b.spent) / b.budget) : 100;
    const cls = !b.budget ? "warn" : b.spent > b.budget ? "over" : pct >= 80 ? "warn" : "";
    return `<div class="bar-row"><span>${esc(b.category)}</span><div class="bar"><i class="${cls}" style="width:${pct}%"></i></div>
      <span class="num">${money(b.spent, cur)}${b.budget ? " / " + money(b.budget, cur) : ""}</span></div>`;
  }).join("") : `<p class="empty">No spending yet this month.</p>`;

  drawHistory(d.history, cur);

  $("#ovUpcoming").innerHTML = d.upcoming.length ? d.upcoming.map((u) => `<li><span>${esc(u.title)}<br><small class="muted">${niceDate(u.due_date)}</small></span>
    <span>${money(u.amount, u.currency)} <span class="pill ${u.overdue ? "bad" : u.due_soon ? "warn" : ""}">${u.overdue ? "Overdue" : u.days_left + " days"}</span></span></li>`).join("")
    : `<li class="empty">Nothing due in the next 60 days.</li>`;
  $("#ovFriends").innerHTML = d.balances.length ? d.balances.map((b) => `<li><span>${esc(b.person)}</span><span class="pill ${b.net > 0 ? "good" : "sand"}">${b.net > 0 ? "owes you" : "you owe"} ${money(Math.abs(b.net), b.currency)}</span></li>`).join("")
    : `<li class="empty">Everyone is square.</li>`;
  refreshState();
}

function drawHistory(hist, cur) {
  const W = 460, H = 180, pad = 26, bw = (W - pad * 2) / hist.length - 14;
  const max = Math.max(1, ...hist.map((h) => h.everyday + h.one_off));
  const bars = hist.map((h, i) => {
    const x = pad + i * ((W - pad * 2) / hist.length) + 7;
    const he = ((H - 40) * h.everyday) / max, ho = ((H - 40) * h.one_off) / max;
    return `<g><title>${h.month}: everyday ${money(h.everyday, cur)}, one-off ${money(h.one_off, cur)}</title>
      <rect x="${x}" y="${H - 22 - he}" width="${bw}" height="${he}" rx="3" fill="var(--accent)"/>
      <rect x="${x}" y="${H - 22 - he - ho}" width="${bw}" height="${ho}" rx="3" fill="var(--sand)"/>
      <text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${h.month.split(" ")[0]}</text>
      <text x="${x + bw / 2}" y="${H - 26 - he - ho}" text-anchor="middle">${h.everyday + h.one_off ? Math.round(h.everyday + h.one_off) : ""}</text></g>`;
  }).join("");
  $("#historyChart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Spending by month">${bars}</svg>`;
}
$("#ovMonth").addEventListener("change", loadOverview);

// ---------- add: documents ----------
const drop = $("#drop");
["dragover", "dragenter"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
drop.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) uploadDoc(e.dataTransfer.files[0]); });
$("#docFile").addEventListener("change", (e) => e.target.files[0] && uploadDoc(e.target.files[0]));

function traceHtml(trace) {
  if (!trace || !trace.length) return "";
  return `<details><summary class="note">What the agent did</summary><ol class="trace">${trace.map((s) =>
    `<li><b>${esc(s.step)}</b>${s.tool ? " · " + esc(s.tool) : ""}: ${esc(typeof s.detail === "string" ? s.detail : JSON.stringify(s.detail ?? s.result ?? s.error ?? ""))}</li>`).join("")}</ol></details>`;
}

async function uploadDoc(file) {
  if (file.name.toLowerCase().endsWith(".xlsx")) { show("import"); return scanWorkbook(file); }
  $("#docResult").innerHTML = `<p class="note">Reading ${esc(file.name)}…</p>`;
  const fd = new FormData(); fd.append("file", file);
  try {
    const r = await api("/api/documents", { method: "POST", body: fd });
    $("#docResult").innerHTML = `<div class="result ${r.needs_review ? "review" : ""}">${esc(r.reply)}${traceHtml(r.trace)}</div>`;
  } catch (e) { $("#docResult").innerHTML = `<div class="result review">${esc(e.message)}</div>`; }
  refreshState();
}

// ---------- add: chat ----------
$("#chatForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("#chatInput").value.trim(); if (!msg) return;
  $("#chatInput").value = "";
  const log = $("#chatLog");
  log.insertAdjacentHTML("beforeend", `<div class="msg me">${esc(msg)}</div>`);
  const waiting = document.createElement("div"); waiting.className = "msg bot"; waiting.textContent = "Thinking…"; log.append(waiting);
  log.scrollTop = log.scrollHeight;
  try {
    const r = await post("/api/chat", { message: msg });
    waiting.innerHTML = esc(r.reply) + traceHtml(r.trace);
  } catch (err) { waiting.textContent = err.message; }
  log.scrollTop = log.scrollHeight;
  refreshState();
});

// ---------- add: by hand ----------
$("#manualForm [name=date]").value = new Date().toISOString().slice(0, 10);
$("#manualForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = formData(e.target);
  f.split_with = f.split ? f.split.split(",").map((s) => s.trim()).filter(Boolean) : [];
  const r = await post("/api/transactions", f);
  const t = r.transaction;
  $("#manualMsg").textContent = `Added ${t.merchant} as ${t.category}.` + (t.status === "review" ? ` Sent to review: ${t.review_reason}.` : "") + (r.alerts || []).map((a) => " " + a + ".").join("");
  e.target.reset(); $("#manualForm [name=date]").value = new Date().toISOString().slice(0, 10);
  refreshState();
});

// ---------- review ----------
async function loadReview() {
  const rows = await api("/api/review");
  const opts = (sel) => STATE.categories.map((c) => `<option ${c === sel ? "selected" : ""}>${esc(c)}</option>`).join("");
  $("#reviewList").innerHTML = rows.length ? rows.map((t) => `<div class="review-item" data-id="${t.id}">
      <div><b>${esc(t.merchant)}</b> · ${money(t.amount, t.currency)} · ${niceDate(t.date)}<small>${esc(t.review_reason)}</small></div>
      <select>${opts(t.category)}</select>
      <button class="small" data-act="ok">Looks right</button>
      <button class="small ghost" data-act="del">Delete</button></div>`).join("")
    : `<p class="empty">Nothing to review. The agent is confident about everything.</p>`;
}
$("#reviewList").addEventListener("click", async (e) => {
  const btn = e.target.closest("button"); if (!btn) return;
  const item = btn.closest(".review-item"); const id = item.dataset.id;
  if (btn.dataset.act === "del") await api(`/api/transactions/${id}`, { method: "DELETE" });
  else await api(`/api/transactions/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ category: $("select", item).value }) });
  item.remove(); refreshState();
  if (!$(".review-item")) loadReview();
});

// ---------- expenses ----------
async function loadExpenses() {
  const month = $("#exMonth").value || thisMonth(); $("#exMonth").value = month;
  const rows = await api(`/api/transactions?month=${month}`);
  const opts = (sel) => STATE.categories.map((c) => `<option ${c === sel ? "selected" : ""}>${esc(c)}</option>`).join("");
  $("#exTable").innerHTML = `<tr><th>Date</th><th>Shop</th><th class="num">Amount</th><th class="num">${esc(STATE.local_currency)}</th><th>Category</th><th></th></tr>` +
    (rows.map((t) => `<tr data-id="${t.id}"><td>${niceDate(t.date)}</td><td>${esc(t.merchant)} ${t.kind === "one_off" ? '<span class="pill sand">one-off</span>' : ""} ${t.status === "review" ? '<span class="pill warn">review</span>' : ""}</td>
      <td class="num">${money(t.amount, t.currency)}</td><td class="num">${money(t.amount_local)}</td><td><select>${opts(t.category)}</select></td>
      <td><button class="small ghost" data-del>Delete</button></td></tr>`).join("") || `<tr><td colspan="6" class="empty">No expenses this month.</td></tr>`);
}
$("#exMonth").addEventListener("change", loadExpenses);
$("#exTable").addEventListener("change", async (e) => {
  const tr = e.target.closest("tr");
  await api(`/api/transactions/${tr.dataset.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ category: e.target.value }) });
});
$("#exTable").addEventListener("click", async (e) => {
  if (!e.target.matches("[data-del]")) return;
  const tr = e.target.closest("tr");
  await api(`/api/transactions/${tr.dataset.id}`, { method: "DELETE" }); tr.remove();
});

// ---------- payments ----------
async function loadPayments() {
  const rows = await api("/api/instalments");
  const today = new Date().toISOString().slice(0, 10);
  $("#payTable").innerHTML = `<tr><th>Due</th><th>Payment</th><th class="num">Amount</th><th>Status</th><th></th></tr>` +
    (rows.map((i) => `<tr><td>${niceDate(i.due_date)}</td><td>${esc(i.title)}</td><td class="num">${money(i.amount, i.currency)}</td>
      <td>${i.paid ? '<span class="pill good">Paid</span>' : i.due_date < today ? '<span class="pill bad">Overdue</span>' : '<span class="pill">Upcoming</span>'}</td>
      <td>${i.paid ? "" : `<button class="small" data-paid="${i.id}">Mark paid</button>`}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">No payments yet. Upload a tenancy agreement or fee letter on the Add page.</td></tr>`);
}
$("#payTable").addEventListener("click", async (e) => {
  const id = e.target.dataset.paid; if (!id) return;
  await post(`/api/instalments/${id}/paid`, { paid: true }); loadPayments();
});
$("#payForm").addEventListener("submit", async (e) => { e.preventDefault(); await post("/api/instalments", formData(e.target)); e.target.reset(); loadPayments(); });

// ---------- friends ----------
async function loadFriends() {
  const d = await api("/api/debts");
  $("#friendBalances").innerHTML = d.balances.length ? d.balances.map((b) => `<li><span>${esc(b.summary)}</span><button class="small ghost" data-settle="${esc(b.person)}">Settle up</button></li>`).join("")
    : `<li class="empty">Everyone is square.</li>`;
}
$("#friendBalances").addEventListener("click", async (e) => {
  const p = e.target.dataset.settle; if (!p) return;
  await post("/api/debts/settle", { person: p }); loadFriends();
});
$("#debtForm").addEventListener("submit", async (e) => { e.preventDefault(); await post("/api/debts", formData(e.target)); e.target.reset(); loadFriends(); });

// ---------- transfers ----------
async function loadTransfers() {
  const d = await api("/api/transfers");
  const curr = d.transfers[0]?.received_currency;
  $("#trTotal").textContent = d.transfers.length ? money(d.total_cost, curr) : "–";
  $("#trTable").innerHTML = `<tr><th>Date</th><th class="num">Sent</th><th class="num">Received</th><th class="num">Your rate</th><th class="num">Market rate</th><th class="num">Real cost</th></tr>` +
    (d.transfers.map((t) => `<tr><td>${niceDate(t.date)}</td><td class="num">${money(t.sent, t.sent_currency)}</td><td class="num">${money(t.received, t.received_currency)}</td>
      <td class="num">${t.your_rate}</td><td class="num">${t.market_rate ?? "–"}</td>
      <td class="num">${t.total_cost_received != null ? money(t.total_cost_received, t.received_currency) + ` <span class="pill warn">${t.total_cost_percent}%</span>` : "–"}</td></tr>`).join("")
      || `<tr><td colspan="6" class="empty">No transfers yet.</td></tr>`);
}
$("#trForm").addEventListener("submit", async (e) => { e.preventDefault(); await post("/api/transfers", formData(e.target)); e.target.reset(); loadTransfers(); });

// ---------- import ----------
let importToken = null;
$("#xlsFile").addEventListener("change", (e) => e.target.files[0] && scanWorkbook(e.target.files[0]));
async function scanWorkbook(file) {
  $("#importTables").innerHTML = `<p class="note">Looking for tables in ${esc(file.name)}…</p>`;
  const fd = new FormData(); fd.append("file", file);
  try {
    const d = await api("/api/import/scan", { method: "POST", body: fd });
    importToken = d.token;
    $("#importTables").innerHTML = `<p class="note">Found ${d.tables.length} tables. Tick the ones that are real expenses. Leave out summary tables, or totals will be counted twice.</p>
      <table class="table"><tr><th></th><th>Table</th><th class="num">Rows</th><th>Dates</th><th>Currency</th><th>First rows</th></tr>
      ${d.tables.map((t) => `<tr><td><input type="checkbox" data-id="${esc(t.id)}" style="width:auto"></td><td><b>${esc(t.title)}</b><br><small class="muted">${esc(t.sheet)}</small></td>
        <td class="num">${t.rows_found}</td><td>${t.has_dates ? "Yes" : '<span class="pill warn">No</span>'}</td>
        <td>${t.currency && t.currency.startsWith("mixed") ? esc(t.currency) : `<input data-cur="${esc(t.id)}" value="${esc(t.currency || STATE.local_currency)}" maxlength="3" style="width:70px">`}</td>
        <td><small>${t.sample.map((s) => esc(s.item) + " " + s.amount).join(", ")}</small></td></tr>`).join("")}</table>
      <div class="row" style="margin-top:12px"><label class="note">Date for rows with no date <input type="date" id="fallbackDate"></label><button id="doImport">Import ticked tables</button></div>`;
    $("#doImport").onclick = async () => {
      const tables = {};
      $$("#importTables input[type=checkbox]:checked").forEach((c) => { tables[c.dataset.id] = $(`[data-cur="${CSS.escape(c.dataset.id)}"]`)?.value || null; });
      const r = await post("/api/import/commit", { token: importToken, tables, fallback_date: $("#fallbackDate").value || null });
      $("#importTables").innerHTML = `<div class="result">Imported ${r.added} expenses. ${r.to_review} are in your review list (no date, unsure category or possible duplicates).</div>`;
      refreshState();
    };
  } catch (e) { $("#importTables").innerHTML = `<div class="result review">${esc(e.message)}</div>`; }
}

// ---------- company ----------
$("#claimsFile").addEventListener("change", async (e) => {
  const fd = new FormData(); fd.append("file", e.target.files[0]);
  const d = await api("/api/company/check", { method: "POST", body: fd });
  const cls = { approve: "good", reject: "bad", escalate: "warn" };
  $("#claimsResult").innerHTML = `<p class="note">${esc(d.policy)}: ${d.counts.approve} approved, ${d.counts.reject} rejected, ${d.counts.escalate} sent to a manager.</p>
    <table class="table"><tr><th>Employee</th><th>Date</th><th>Shop</th><th class="num">Amount</th><th>Decision</th><th>Why</th></tr>
    ${d.results.map((r) => `<tr><td>${esc(r.employee)}</td><td>${niceDate(r.date)}</td><td>${esc(r.merchant)}</td><td class="num">${esc(r.amount)}</td>
      <td><span class="pill ${cls[r.decision]}">${r.decision}</span></td><td><small>${r.reasons.map(esc).join("; ")}</small></td></tr>`).join("")}</table>`;
});

// ---------- settings ----------
async function loadSettings() {
  await refreshState();
  $("#budgetInputs").innerHTML = STATE.categories.filter((c) => STATE.all_categories.find((a) => a.name === c)?.kind === "everyday")
    .map((c) => `<label>${esc(c)}<input type="number" step="1" name="${esc(c)}" value="${STATE.budgets[c] ?? ""}" placeholder="No budget"></label>`).join("");
  const f = $("#moneyForm");
  f.local_currency.value = STATE.local_currency; f.home_currency.value = STATE.home_currency; f.end_date.value = STATE.end_date || "";
  $("#accountInputs").innerHTML = (STATE.accounts.length ? STATE.accounts : [{ name: "", currency: STATE.local_currency, balance: "" }]).map(accountRow).join("");
}
const accountRow = (a) => `<div class="row acct"><input placeholder="Account name" value="${esc(a.name)}"><input maxlength="3" style="width:80px" value="${esc(a.currency)}"><input type="number" step="0.01" placeholder="Balance" value="${a.balance}"></div>`;
$("#addAccount").onclick = () => $("#accountInputs").insertAdjacentHTML("beforeend", accountRow({ name: "", currency: STATE.local_currency, balance: "" }));
$("#budgetForm").addEventListener("submit", async (e) => { e.preventDefault(); await post("/api/settings", { budgets: formData(e.target) }); e.submitter.textContent = "Saved"; setTimeout(() => (e.submitter.textContent = "Save budgets"), 1500); });
$("#moneyForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = formData(e.target);
  f.accounts = $$(".acct").map((r) => { const [n, c, b] = $$("input", r).map((i) => i.value); return { name: n, currency: c, balance: b }; });
  await post("/api/settings", f); e.submitter.textContent = "Saved"; setTimeout(() => (e.submitter.textContent = "Save"), 1500);
});

// ---------- first run ----------
async function start() {
  await refreshState();
  if (!STATE.setup_done) {
    $("#templateChoices").innerHTML = STATE.templates.map((t, i) => `<label class="choice"><input type="radio" name="template" value="${t.id}" ${t.id === "international_student" ? "checked" : ""}><b>${esc(t.name)}</b><span>${esc(t.description)}</span></label>`).join("");
    $("#setup").showModal();
    $("#setupForm").addEventListener("submit", async (e) => {
      await post("/api/setup", formData(e.target));
      await refreshState(); loadOverview();
    });
  }
  show(location.hash.slice(1) || "overview");
}
start();
