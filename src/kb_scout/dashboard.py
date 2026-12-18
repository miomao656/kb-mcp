"""Browser dashboard for a running kb-scout server — one self-contained HTML page.

No build step, no CDN, no framework: the page talks to the same REST endpoints the
CLI uses (``/stats``, ``/list``, ``/search``, ``/show``, ``/gaps``, ``/doctor``,
``/pruned``, ``/delete``). Write actions need a token, entered once per browser
session and kept in ``sessionStorage``; without one the dashboard is read-only.
"""
from __future__ import annotations

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>kb-scout</title>
<style>
  :root {
    --bg: #131417; --surface: #1a1c20; --raised: #202329;
    --line: rgba(255,255,255,.08); --line-strong: rgba(255,255,255,.14);
    --text: #e6e8ea; --text-2: #9aa0a6; --text-3: #62676d;
    --accent: #8fbf9f; --accent-ink: #101412;
    --danger: #d98c8c; --warn: #d9b36c;
    --mono: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; }
  body {
    background: var(--bg); color: var(--text);
    font: 14px/1.5 -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
  }
  .wrap { max-width: 1440px; margin: 0 auto; padding: 0 24px 48px; }

  header {
    display: flex; align-items: center; gap: 16px; flex-wrap: wrap;
    padding: 16px 0; border-bottom: 1px solid var(--line); margin-bottom: 20px;
  }
  .brand { font-size: 16px; font-weight: 600; letter-spacing: .2px; }
  .brand .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%;
    background: var(--warn); margin-right: 8px; vertical-align: 1px; }
  .brand .dot.ok { background: var(--accent); }
  .meta { color: var(--text-3); font-family: var(--mono); font-size: 12px; }
  .meta b { color: var(--text-2); font-weight: 500; }
  header .grow { flex: 1; }

  .token-box { display: flex; align-items: center; gap: 8px; }
  input, select, button, textarea {
    font: inherit; color: var(--text); background: var(--raised);
    border: 1px solid var(--line-strong); border-radius: 8px; padding: 6px 10px;
  }
  input:focus, select:focus, textarea:focus, button:focus-visible {
    outline: 1px solid var(--accent); outline-offset: 1px;
  }
  input::placeholder { color: var(--text-3); }
  input[type="password"] { font-family: var(--mono); font-size: 12px; width: 160px; }
  button { cursor: pointer; transition: background-color .12s, border-color .12s; }
  button:hover { background: #262a31; }
  button.primary { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 500; }
  button.primary:hover { background: #a2cdb1; }
  button.ghost { background: transparent; }
  button.danger { color: var(--danger); }
  button:disabled { opacity: .45; cursor: default; }

  .controls { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 20px; }
  .controls .search { flex: 1 1 280px; }
  .controls input[type="search"] { width: 100%; }
  .controls label { color: var(--text-3); font-size: 12px; }

  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 12px; margin-bottom: 20px; }
  .card { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 16px; }
  .card .n { font-family: var(--mono); font-size: 22px; font-variant-numeric: tabular-nums; }
  .card .l { color: var(--text-3); font-size: 12px; margin-top: 2px; }

  .grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(280px, 1fr); gap: 16px; }
  @media (max-width: 960px) { .grid { grid-template-columns: 1fr; } }
  .panel { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 16px; }
  .panel + .panel { margin-top: 16px; }
  .panel h2 { font-size: 13px; font-weight: 600; margin: 0 0 12px; color: var(--text-2); }
  .panel h2 .sub { color: var(--text-3); font-weight: 400; }

  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; color: var(--text-3); font-weight: 500; font-size: 12px;
    padding: 4px 8px; border-bottom: 1px solid var(--line-strong); }
  td { padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
  tr:last-child td { border-bottom: none; }
  tbody tr:hover { background: rgba(255,255,255,.025); }
  td.id, td.mono, .mono { font-family: var(--mono); font-size: 12px; }
  td.id { color: var(--accent); cursor: pointer; white-space: nowrap; }
  td.id:hover { text-decoration: underline; }
  td.num { font-family: var(--mono); font-variant-numeric: tabular-nums; text-align: right; white-space: nowrap; }
  .tags { color: var(--text-3); font-size: 12px; }
  .empty { color: var(--text-3); padding: 12px 4px; }
  .err { color: var(--danger); }
  .ok-line { color: var(--accent); }

  .hits .hit { padding: 8px 4px; border-bottom: 1px solid var(--line); }
  .hits .hit:last-child { border-bottom: none; }
  .hits .t { cursor: pointer; color: var(--text); }
  .hits .t:hover { color: var(--accent); }
  .hits .s { color: var(--text-2); font-size: 12px; margin-top: 2px; }
  .hits .s mark { background: none; color: var(--accent); }

  ul.plain { list-style: none; margin: 0; padding: 0; }
  ul.plain li { padding: 4px 0; border-bottom: 1px solid var(--line); font-size: 13px;
    display: flex; gap: 8px; align-items: baseline; }
  ul.plain li:last-child { border-bottom: none; }
  ul.plain .c { font-family: var(--mono); font-size: 11px; color: var(--text-3);
    min-width: 28px; text-align: right; font-variant-numeric: tabular-nums; }
  ul.plain .q { font-family: var(--mono); font-size: 12px; }

  .overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: none;
    align-items: flex-start; justify-content: center; padding: 48px 16px; z-index: 10; }
  .overlay.show { display: flex; }
  .dialog { background: var(--surface); border: 1px solid var(--line-strong); border-radius: 14px;
    width: 100%; max-width: 760px; max-height: calc(100vh - 96px); display: flex; flex-direction: column; }
  .dialog .head { display: flex; align-items: center; gap: 12px; padding: 14px 16px;
    border-bottom: 1px solid var(--line); }
  .dialog .head .t { font-weight: 600; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .dialog .body { padding: 16px; overflow: auto; }
  .dialog .body pre { margin: 0; white-space: pre-wrap; word-break: break-word;
    font-family: var(--mono); font-size: 12.5px; color: var(--text-2); }
  .dialog .meta-line { color: var(--text-3); font-size: 12px; font-family: var(--mono);
    padding: 8px 16px 0; }
  .dialog .foot { padding: 12px 16px; border-top: 1px solid var(--line);
    display: flex; gap: 8px; align-items: center; }
  .dialog textarea { width: 100%; min-height: 56px; resize: vertical; }
  .dialog .foot .grow { flex: 1; }
  .msg { font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand"><span class="dot" id="idx-dot"></span>kb-scout</div>
    <div class="meta" id="root-meta">—</div>
    <div class="grow"></div>
    <div class="token-box">
      <input type="password" id="token" placeholder="write token" autocomplete="off"
             title="Sent as X-KB-Token with delete. Kept in sessionStorage only.">
      <button class="ghost" id="refresh" title="Reload all panels">Refresh</button>
    </div>
  </header>

  <div class="controls">
    <div class="search"><input type="search" id="q" placeholder="Search documents"></div>
    <label>Domain <select id="f-domain"><option value="">all</option></select></label>
    <label>Tag <select id="f-tag"><option value="">all</option></select></label>
    <label>Limit <select id="limit">
      <option>10</option><option selected>25</option><option>50</option><option>100</option>
    </select></label>
    <label>Gaps <select id="gaps-days">
      <option value="7">7d</option><option value="30" selected>30d</option><option value="90">90d</option>
    </select></label>
    <button class="primary" id="do-search">Search</button>
  </div>

  <div class="cards" id="cards"></div>

  <div class="grid">
    <div>
      <div class="panel" id="search-panel" style="display:none">
        <h2>Search results <span class="sub" id="search-sub"></span></h2>
        <div class="hits" id="search-hits"></div>
      </div>
      <div class="panel">
        <h2>Documents <span class="sub" id="docs-sub"></span></h2>
        <div style="overflow-x:auto"><table>
          <thead><tr><th>id</th><th>title</th><th>updated</th><th>domain</th><th>tags</th><th></th></tr></thead>
          <tbody id="docs-body"></tbody>
        </table></div>
      </div>
      <div class="panel">
        <h2>Domains</h2>
        <table><tbody id="domains-body"></tbody></table>
      </div>
    </div>
    <div>
      <div class="panel">
        <h2>Gaps <span class="sub" id="gaps-sub"></span></h2>
        <div id="gaps-body"></div>
      </div>
      <div class="panel">
        <h2>Doctor</h2>
        <div id="doctor-body"></div>
      </div>
      <div class="panel">
        <h2>Recent deletions</h2>
        <div id="pruned-body"></div>
      </div>
    </div>
  </div>
</div>

<div class="overlay" id="view-overlay">
  <div class="dialog">
    <div class="head"><div class="t" id="view-title"></div>
      <button class="ghost" id="view-close">Close</button></div>
    <div class="meta-line" id="view-meta"></div>
    <div class="body"><pre id="view-body"></pre></div>
  </div>
</div>

<div class="overlay" id="del-overlay">
  <div class="dialog" style="max-width:520px">
    <div class="head"><div class="t">Delete document</div></div>
    <div class="meta-line" id="del-id"></div>
    <div class="body">
      <textarea id="del-reason" placeholder="Reason (written to the audit log)"></textarea>
      <div class="msg err" id="del-msg"></div>
    </div>
    <div class="foot">
      <div class="grow"></div>
      <button class="ghost" id="del-cancel">Cancel</button>
      <button class="primary" id="del-confirm" style="background:var(--danger);border-color:var(--danger);color:#1a1010">Delete</button>
    </div>
  </div>
</div>

<script>
"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g,
  c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const token = () => $("token").value.trim();

async function api(path, opts) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok && body && body.error === undefined) throw new Error("HTTP " + r.status);
  return { status: r.status, body };
}

function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KiB", "MiB", "GiB"]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i === 0 ? n : n.toFixed(1)) + " " + u[i];
}

let DOCS = [], STATS = {};

function renderCards() {
  const s = STATS;
  const cards = [
    [s.docs, "documents"], [fmtBytes(s.bytes), "on disk"],
    [(s.domains || []).length, "domains"], [(s.tags || []).length, "tags"],
    [s.queries, "queries logged"], [s.pruned, "pruned"],
    [s.built ? s.built.slice(0, 16).replace("T", " ") : "never", "index built"],
  ];
  $("cards").innerHTML = cards.map(([n, l]) =>
    `<div class="card"><div class="n">${esc(n)}</div><div class="l">${esc(l)}</div></div>`).join("");
  $("idx-dot").className = "dot" + (s.built ? " ok" : "");
  $("root-meta").innerHTML = `<b>${esc(s.root || "")}</b> · v${esc(s.version || "")}` +
    (s.index_exists ? "" : " · <span class='err'>no index</span>");
}

function fillFilters() {
  const d = $("f-domain"), t = $("f-tag");
  const dd = d.value, tt = t.value;
  d.innerHTML = '<option value="">all</option>' +
    (STATS.domains || []).map(x => `<option>${esc(x)}</option>`).join("");
  t.innerHTML = '<option value="">all</option>' +
    (STATS.tags || []).map(x => `<option>${esc(x)}</option>`).join("");
  d.value = dd; t.value = tt;
}

function renderDocs() {
  const dom = $("f-domain").value, tag = $("f-tag").value;
  const rows = DOCS.filter(d => (!dom || d.domain === dom) && (!tag || (d.tags || []).includes(tag)));
  $("docs-sub").textContent = `${rows.length} of ${DOCS.length}`;
  const canDel = !!token();
  $("docs-body").innerHTML = rows.map(d => `<tr>
    <td class="id" data-view="${esc(d.id)}" title="Open">${esc(d.id)}</td>
    <td>${esc(d.title)}</td>
    <td class="mono">${esc(d.updated || "?")}</td>
    <td class="tags">${esc(d.domain)}</td>
    <td class="tags">${esc((d.tags || []).join(", "))}</td>
    <td style="text-align:right;white-space:nowrap">
      <button class="ghost" data-view="${esc(d.id)}">View</button>
      <button class="ghost danger" data-del="${esc(d.id)}" ${canDel ? "" : "disabled"}
        title="${canDel ? "Delete" : "Enter the write token first"}">Delete</button>
    </td></tr>`).join("") || '<tr><td colspan="6" class="empty">No documents match.</td></tr>';
}

function renderDomains() {
  const counts = {};
  for (const d of DOCS) counts[d.domain || "(root)"] = (counts[d.domain || "(root)"] || 0) + 1;
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  $("domains-body").innerHTML = rows.map(([k, n]) =>
    `<tr><td>${esc(k)}</td><td class="num">${n}</td></tr>`).join("");
}

async function doSearch() {
  const q = $("q").value.trim();
  if (!q) { $("search-panel").style.display = "none"; return; }
  const { body } = await api(`/search?q=${encodeURIComponent(q)}&limit=${$("limit").value}`);
  $("search-panel").style.display = "";
  $("search-sub").textContent = `${body.n} hit(s)`;
  $("search-hits").innerHTML = (body.hits || []).map(h => `<div class="hit">
    <div class="t" data-view="${esc(h.id)}">${esc(h.title)}</div>
    <div class="s">${esc(h.snippet)}</div></div>`).join("") ||
    '<div class="empty">Nothing matched — this is a documentation gap.</div>';
}

async function loadGaps() {
  const days = $("gaps-days").value;
  const { body } = await api(`/gaps?days=${days}`);
  renderGaps(body);
  $("gaps-sub").textContent = `last ${days} days`;
}

function renderGaps(body) {
  if (body && body.days !== undefined) $("gaps-sub").textContent = `last ${body.days} days`;
  const list = (items, empty) => items && items.length
    ? "<ul class='plain'>" + items.map(([c, q]) =>
        `<li><span class="c">${c}</span><span class="q">${esc(q)}</span></li>`).join("") + "</ul>"
    : `<div class="empty">${empty}</div>`;
  $("gaps-body").innerHTML =
    `<h2 style="margin:4px 0 8px">Not documented</h2>` + list(body.misses, "no zero-result queries") +
    `<h2 style="margin:16px 0 8px">Frequent</h2>` + list(body.frequent, "no queries yet");
}

async function loadDoctor() {
  const { body } = await api("/doctor");
  renderDoctor(body.problems || []);
}

function renderDoctor(p) {
  $("doctor-body").innerHTML = p.length
    ? "<ul class='plain'>" + p.map(x => `<li><span class="q err">${esc(x)}</span></li>`).join("") + "</ul>"
    : "<div class='ok-line'>ok — no problems found</div>";
}

async function loadPruned() {
  const { body } = await api("/pruned?limit=15");
  renderPruned(body || []);
}

function renderPruned(rows) {
  $("pruned-body").innerHTML = (rows || []).length
    ? "<ul class='plain'>" + rows.map(r =>
        `<li><span class="c" title="${esc(r.ts)}">${esc((r.ts || "").slice(5, 10))}</span>` +
        `<span><span class="q">${esc(r.id)}</span><br>` +
        `<span class="tags">${esc(r.reason || "")}</span></span></li>`).join("") + "</ul>"
    : "<div class='empty'>Nothing deleted yet.</div>";
}

async function loadStats() {
  const [st, he] = await Promise.all([api("/stats"), api("/health")]);
  STATS = { ...st.body, version: (he.body || {}).version };
  renderCards(); fillFilters();
}

async function loadDocs() {
  const { body } = await api("/list");
  DOCS = body || [];
  renderDocs(); renderDomains();
}

async function loadAll() {
  try {
    const { body } = await api("/overview");
    STATS = { ...(body.stats || {}), version: (body.health || {}).version };
    DOCS = body.docs || [];
    renderCards(); fillFilters(); renderDocs(); renderDomains();
    renderGaps(body.gaps || {});
    renderDoctor((body.doctor || {}).problems || []);
    renderPruned(body.pruned || []);
  } catch (e) { console.error(e); }
}

async function viewDoc(id) {
  const { status, body } = await api(`/show?id=${encodeURIComponent(id)}`);
  if (status !== 200) return;
  $("view-title").textContent = body.title || id;
  $("view-meta").textContent = `${body.path} · updated ${body.updated || "?"} · ` +
    `tags: ${(body.tags || []).join(", ") || "—"}`;
  $("view-body").textContent = body.body || "";
  $("view-overlay").classList.add("show");
}

let delTarget = null;
function askDelete(id) {
  if (!token()) return;
  delTarget = id;
  $("del-id").textContent = id;
  $("del-reason").value = "";
  $("del-msg").textContent = "";
  $("del-overlay").classList.add("show");
  $("del-reason").focus();
}
async function confirmDelete() {
  if (!delTarget) return;
  $("del-msg").textContent = "";
  try {
    const { status, body } = await api("/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-KB-Token": token() },
      body: JSON.stringify({ id: delTarget, reason: $("del-reason").value.trim() }),
    });
    if (status === 200 && body.ok) {
      $("del-overlay").classList.remove("show");
      await loadAll();
      return;
    }
    $("del-msg").textContent = body.error || ("HTTP " + status);
    if (status === 403) $("del-msg").textContent += " — check the token";
  } catch (e) {
    $("del-msg").textContent = String(e);
  }
}

document.addEventListener("click", e => {
  const v = e.target.closest("[data-view]");
  if (v) return viewDoc(v.dataset.view);
  const d = e.target.closest("[data-del]");
  if (d && !d.disabled) return askDelete(d.dataset.del);
});
$("refresh").onclick = loadAll;
$("do-search").onclick = doSearch;
$("q").addEventListener("keydown", e => { if (e.key === "Enter") doSearch(); });
$("f-domain").onchange = renderDocs;
$("f-tag").onchange = renderDocs;
$("gaps-days").onchange = loadGaps;
$("view-close").onclick = () => $("view-overlay").classList.remove("show");
$("view-overlay").onclick = e => { if (e.target === $("view-overlay")) $("view-overlay").classList.remove("show"); };
$("del-cancel").onclick = () => $("del-overlay").classList.remove("show");
$("del-overlay").onclick = e => { if (e.target === $("del-overlay")) $("del-overlay").classList.remove("show"); };
$("del-confirm").onclick = confirmDelete;
document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    $("view-overlay").classList.remove("show");
    $("del-overlay").classList.remove("show");
  }
});
$("token").value = sessionStorage.getItem("kb-token") || "";
$("token").addEventListener("input", () => {
  sessionStorage.setItem("kb-token", token());
  renderDocs();
});

loadAll();
</script>
</body>
</html>
"""
