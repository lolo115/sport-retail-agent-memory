// Interface de la démo « Coach Sport », version self-managed (JavaScript sans framework ni étape de build).
// Tous les appels passent par l'API FastAPI (main.py) ; les textes FR / EN sont dans i18n.js,
// le schéma d'architecture, les tableaux et le contenu sécurité dans arch.js.

// État de l'interface : langue, onglet, client (persona), session en cours (thread LangGraph), messages affichés,
// dernier tour (pour l'inspecteur), filtres de l'inspecteur et de l'explorateur.
const S = {
  lang: localStorage.getItem("coach.lang") || "fr",
  tab: "walk", cfg: null, persona: "client-ines-lyon",
  thread: null, chat: [], last: null, filter: "all", memTools: true,
  busy: false, queries: [], explorer: { mode: "sql", id: "threads", thread: "", text: "" },
};
// Petits utilitaires : sélecteur DOM, traduction (I18N), échappement HTML, format des nombres, client courant.
const $ = (q, el = document) => el.querySelector(q);
const t = (k) => (I18N[S.lang] && I18N[S.lang][k]) || I18N.fr[k] || k;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmt = (n) => (n == null ? "-" : Number(n).toLocaleString(S.lang === "fr" ? "fr-FR" : "en-US"));
const persona = () => S.cfg.personas.find((p) => p.id === S.persona);

// Appel à l'API FastAPI (main.py) ; lève une erreur lisible si la réponse n'est pas 2xx.
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  const txt = await r.text();
  let data; try { data = JSON.parse(txt); } catch { data = txt; }
  if (!r.ok) throw new Error((data && data.detail) || txt || r.statusText);
  return data;
}
// Rendu minimal du markdown des réponses de l'agent (gras, listes, paragraphes).
function md(s) {
  const lines = esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").split("\n");
  let html = "", inList = false;
  for (const l of lines) {
    const m = l.match(/^\s*[-*•]\s+(.*)/);
    if (m) { if (!inList) { html += "<ul>"; inList = true; } html += `<li>${m[1]}</li>`; continue; }
    if (inList) { html += "</ul>"; inList = false; }
    html += l.trim() ? `<p>${l}</p>` : "";
  }
  return html + (inList ? "</ul>" : "");
}
// Bouton « Copier » (SQL, code) : pratique pour rejouer une requête dans psql pendant la démo.
function copyBtn(text) {
  const id = "c" + Math.random().toString(36).slice(2);
  setTimeout(() => { const b = document.getElementById(id); if (b) b.onclick = () => { navigator.clipboard.writeText(text); b.textContent = t("copied"); setTimeout(() => (b.textContent = t("copy")), 1200); }; });
  return `<button class="copy" id="${id}">${t("copy")}</button>`;
}

// ------------------------------------------------------------------ mise en page
// Squelette de la page (en-tête avec le modèle utilisé et l'édition du workspace, onglets) puis onglet actif.
function render() {
  document.documentElement.lang = S.lang;
  const free = S.cfg.edition === "free" ? `<span class="badge">${t("free_badge")}</span>` : "";
  $("#app").innerHTML = `
    <header>
      <div class="brand"><img src="/static/sport-retail-mark-white.svg" alt="Sport retail"><div><h1>${t("title")}</h1><div class="sub">${t("subtitle")}</div></div></div>
      <div class="hdr-right">${free}<span class="badge">${t("demo_badge")}</span><span class="badge alt">${t("model")} : ${esc(S.cfg.llm.label)}</span>
        <div class="lang">${["fr", "en"].map((l) => `<button class="${S.lang === l ? "on" : ""}" data-lang="${l}">${l.toUpperCase()}</button>`).join("")}</div></div>
    </header>
    <nav>${[["walk", "tab_walk"], ["chat", "tab_chat"], ["explorer", "tab_explorer"], ["arch", "tab_arch"], ["sec", "tab_sec"]]
      .map(([k, l]) => `<button class="${S.tab === k ? "on" : ""}" data-tab="${k}">${t(l)}</button>`).join("")}</nav>
    <main id="main"></main>`;
  document.querySelectorAll("[data-lang]").forEach((b) => (b.onclick = () => { S.lang = b.dataset.lang; localStorage.setItem("coach.lang", S.lang); render(); }));
  document.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { S.tab = b.dataset.tab; render(); }));
  ({ walk: renderWalk, chat: renderChat, explorer: renderExplorer, arch: renderArch, sec: renderSec })[S.tab]();
}

// ------------------------------------------------------------------ parcours démo
// Onglet « Parcours démo » : les étapes guidées (texte + talk track), chacune avec un bouton « Lancer ».
function renderWalk() {
  $("#main").innerHTML = `<div class="walk">${WALKTHROUGH.map((s, i) => {
    const c = s[S.lang];
    return `<div class="step"><div class="num">${i + 1}</div><div class="body"><h3>${esc(c.t)}</h3><p>${esc(c.d)}</p>
      <details><summary>${t("talk")}</summary><p class="talk">${esc(c.s)}</p></details></div>
      <button class="primary" data-step="${i}">${t("go")} →</button></div>`;
  }).join("")}</div>`;
  document.querySelectorAll("[data-step]").forEach((b) => (b.onclick = () => runStep(WALKTHROUGH[+b.dataset.step].action)));
}
// Exécute une étape du parcours : change d'onglet ou de client, ouvre une nouvelle session, pré-remplit le message...
function runStep(a) {
  S.tab = a.tab;
  if (a.persona && a.persona !== S.persona) { S.persona = a.persona; newSession(); }
  if (a.newSession) newSession();
  if (a.query) { S.explorer.mode = "sql"; S.explorer.id = a.query; S.explorer.thread = S.thread || ""; }
  render();
  if (a.prompt != null) { const ta = $("#msg"); if (ta) { ta.value = persona().prompts[S.lang][a.prompt] || ""; ta.focus(); } }
  if (a.distill) setTimeout(() => $("#distill") && $("#distill").scrollIntoView({ behavior: "smooth" }), 50);
  if (a.anchor) setTimeout(() => document.getElementById(a.anchor)?.scrollIntoView({ behavior: "smooth" }), 50);
}
// Nouvelle session : on oublie le thread en cours (le prochain message ouvrira un nouveau thread LangGraph vide).
function newSession() { S.thread = null; S.chat = []; S.last = null; }

// ------------------------------------------------------------------ agent (conversation)
// Onglet « Agent » : choix du client, sessions, conversation au centre et inspecteur du dernier tour à droite.
function renderChat() {
  const p = persona();
  $("#main").innerHTML = `<div class="chat-layout">
    <aside class="side">
      <h4>${t("persona")}</h4>
      ${S.cfg.personas.map((x) => `<div class="persona ${x.id === S.persona ? "on" : ""}" data-p="${x.id}">
        <span class="av" style="background:${x.color}">${x.initials}</span><div><b>${esc(x.name)}</b><small>${esc(x.pitch[S.lang])}</small></div></div>`).join("")}
      <label class="chk"><input type="checkbox" id="memtools" ${S.memTools ? "checked" : ""}> ${t("mem_tools")}</label>
      <button class="ghost wide" id="newsess">+ ${t("new_session")}</button>
      <h4>${t("sessions")}</h4><div id="sesslist" class="sesslist">…</div>
    </aside>
    <section class="center">
      <div class="convs"><div class="conv">
        <div class="conv-hdr selfmanaged"><b>${t("session")}</b><small>${S.thread ? esc(S.thread) : t("new_session")}</small></div>
        <div class="msgs" id="msgs">${renderMsgs()}</div></div></div>
      <div class="sugg"><span>${t("suggestions")} :</span>${p.prompts[S.lang].map((m, i) => `<button class="chip" data-s="${i}">${esc(m.length > 70 ? m.slice(0, 68) + "…" : m)}</button>`).join("")}</div>
      <div class="composer"><textarea id="msg" rows="2" placeholder="${t("placeholder")}"></textarea><button class="primary" id="send" ${S.busy ? "disabled" : ""}>${t("send")}</button></div>
    </section>
    <aside class="inspector" id="inspector"></aside>
  </div>`;
  document.querySelectorAll("[data-p]").forEach((el) => (el.onclick = () => { S.persona = el.dataset.p; newSession(); renderChat(); }));
  document.querySelectorAll("[data-s]").forEach((el) => (el.onclick = () => { $("#msg").value = p.prompts[S.lang][+el.dataset.s]; $("#msg").focus(); }));
  $("#memtools").onchange = (e) => (S.memTools = e.target.checked);
  $("#newsess").onclick = () => { newSession(); renderChat(); };
  $("#send").onclick = send;
  $("#msg").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
  renderInspector(); loadSessions();
  const el = $("#msgs"); if (el) el.scrollTop = el.scrollHeight;
}
// Messages de la conversation (client, agent, appels d'outils, erreurs, attente).
function renderMsgs() {
  if (!S.chat.length) return `<div class="empty">${esc(persona().pitch[S.lang])}</div>`;
  return S.chat.map((m) => m.role === "user" ? `<div class="msg user">${esc(m.content)}</div>`
    : m.role === "pending" ? `<div class="msg bot pending"><span class="dots"></span> ${t("thinking")}</div>`
    : m.role === "error" ? `<div class="msg err">${esc(m.content)}</div>`
    : m.role === "tool_call" ? `<div class="msg tool">⚙ ${esc(m.content)}</div>`
    : `<div class="msg bot">${md(m.content)}${m.meta ? `<div class="meta">${m.meta}</div>` : ""}</div>`).join("");
}
// Sessions passées du client (cliquer pour reprendre une session).
async function loadSessions() {
  const el = $("#sesslist"); if (!el) return;
  try {
    const rows = await api(`/api/sessions?actor_id=${S.persona}`);
    el.innerHTML = rows.length ? rows.map((r) => `<div class="sess ${r.thread_id === S.thread ? "on" : ""}" data-t="${esc(r.thread_id)}">
      <small>${new Date(r.last_turn).toLocaleString(S.lang)} · ${r.turns} ${t("turns")}</small><span>${esc(r.first_message)}</span></div>`).join("")
      : `<small class="muted">${t("no_sessions")}</small>`;
    el.querySelectorAll("[data-t]").forEach((s) => (s.onclick = () => openSession(s.dataset.t)));
  } catch (e) { el.innerHTML = `<small class="err">${esc(e.message)}</small>`; }
}
// Reprend une session : relit son historique depuis le checkpointer LangGraph (/api/history).
async function openSession(thread) {
  S.thread = thread; S.last = null;
  S.chat = [{ role: "pending" }]; renderChat();
  try { S.chat = await api(`/api/history?actor_id=${S.persona}&thread_id=${encodeURIComponent(thread)}`); }
  catch (e) { S.chat = [{ role: "error", content: e.message }]; }
  renderChat();
}
// Envoie le message à l'agent, puis met à jour la conversation et l'inspecteur avec la trace renvoyée par /api/chat.
async function send() {
  const ta = $("#msg"); const text = ta.value.trim(); if (!text || S.busy) return;
  S.busy = true; ta.value = "";
  S.chat.push({ role: "user", content: text }, { role: "pending" });
  renderChat();
  try {
    const r = await api("/api/chat", { method: "POST", body: { actor_id: S.persona, thread_id: S.thread, message: text, lang: S.lang, memory_tools: S.memTools } });
    S.thread = r.thread_id; S.last = r;
    S.chat = S.chat.filter((m) => m.role !== "pending");
    S.chat.push({ role: "assistant", content: r.answer, meta: `${fmt(r.latency_ms)} ms · ${r.counts.sql} SQL · ${r.counts.llm} LLM · ${r.counts.tools} ${t("tool_calls")}` });
  } catch (e) {
    S.chat = S.chat.filter((m) => m.role !== "pending"); S.chat.push({ role: "error", content: e.message });
  }
  S.busy = false; if (S.tab === "chat") renderChat();
}

// ------------------------------------------------------------------ inspecteur
// Inspecteur du dernier tour : indicateurs, faits rappelés, écritures SQL (par table), état de la mémoire
// et chronologie détaillée (SQL, LLM, outils, embeddings).
function renderInspector() {
  const el = $("#inspector"); if (!el) return;
  const r = S.last;
  let html = `<h3>${t("inspector")}</h3>`;
  if (!r) html += `<p class="muted">${t("no_turn")}</p>`;
  else {
    const ev = r.events.filter((e) => S.filter === "all" || e.kind === S.filter || (S.filter === "tool" && e.kind.startsWith("tool")));
    html += `<div class="kpis"><div><b>${fmt(r.latency_ms)}</b><small>ms ${t("latency")}</small></div><div><b>${r.counts.llm}</b><small>${t("llm_calls")}</small></div>
      <div><b>${r.counts.tools}</b><small>${t("tool_calls")}</small></div><div><b>${r.counts.sql}</b><small>${t("sql_stmts")}</small></div>
      <div><b>${r.counts.embedding}</b><small>${t("embeddings")}</small></div></div>
      <h4>${t("recalled")}</h4>${r.recalled.length ? `<ul class="facts">${r.recalled.map((m) => `<li><code>${esc(m.path)}</code>${m.score != null ? ` <small>score ${m.score}</small>` : ""}<br>${esc(m.content).replace(/\n/g, "<br>")}</li>`).join("")}</ul>` : `<p class="muted">${t("nothing")}</p>`}
      <h4>${t("writes")}</h4><table class="mini"><tr><th>table</th><th>op</th><th>#</th></tr>${r.writes.map((w) => `<tr><td><code>${esc(w.target)}</code></td><td>${w.op}</td><td>${w.count}</td></tr>`).join("") || `<tr><td colspan=3>-</td></tr>`}</table>
      <h4>${t("state")}</h4><div class="state">${Object.entries(r.state || {}).map(([k, v]) => `<span><code>${k}</code> ${v}</span>`).join("")}</div>
      <h4>${t("timeline")}</h4><div class="seg small filt">${[["all", t("all")], ["sql", "SQL"], ["llm", "LLM"], ["tool", "Tools"], ["embedding", "Embed"]].map(([k, l]) => `<button class="${S.filter === k ? "on" : ""}" data-f="${k}">${l}</button>`).join("")}</div>
      <div class="timeline">${ev.map(evHtml).join("")}</div>`;
  }
  html += memoryPanel();
  el.innerHTML = html;
  el.querySelectorAll("[data-f]").forEach((x) => (x.onclick = () => { S.filter = x.dataset.f; renderInspector(); }));
  bindMemoryPanel();
}
// Une ligne de la chronologie : requête SQL (copiable, avec paramètres), appel d'embeddings, appel LLM, outil, étape.
function evHtml(e) {
  const tm = `<span class="tm">+${fmt(Math.round(e.t_ms))} ms</span>`;
  if (e.kind === "sql") { const s = e.sql; return `<details class="ev sql"><summary>${tm}<span class="k">SQL</span> ${esc(s.slice(0, 90))}${s.length > 90 ? "…" : ""} <small>${e.ms} ms${e.batch ? ` · batch ${e.batch}` : e.rows >= 0 ? ` · ${e.rows} rows` : ""}</small></summary><pre>${esc(s)}</pre>${copyBtn(s)}${e.params ? `<pre class="params">params: ${esc(JSON.stringify(e.params, null, 1))}</pre>` : ""}</details>`; }
  if (e.kind === "rest" || e.kind === "embedding") { const line = `${e.method} ${e.path}`; return `<details class="ev ${e.kind}"><summary>${tm}<span class="k">${e.kind === "rest" ? "REST" : "EMB"}</span> ${esc(line.slice(0, 95))} <small>${e.ms} ms</small></summary><pre>${esc(line)}${e.body ? "\nbody: " + esc(JSON.stringify(e.body, null, 1)) : ""}</pre></details>`; }
  if (e.kind === "llm") return `<div class="ev llm">${tm}<span class="k">LLM</span> ${esc(e.model)} <small>${e.ms} ms · in ${e.input_tokens ?? "?"} / out ${e.output_tokens ?? "?"} tok${e.tool_calls?.length ? " · → " + esc(e.tool_calls.join(", ")) : ""}</small></div>`;
  if (e.kind === "tool_start") return `<details class="ev tool"><summary>${tm}<span class="k">TOOL</span> ${esc(e.tool)}</summary><pre>${esc(JSON.stringify(e.input, null, 1))}</pre></details>`;
  if (e.kind === "tool_end") return `<details class="ev tool"><summary>${tm}<span class="k">TOOL ✓</span> ${esc(e.tool || "")} <small>${e.ms} ms</small></summary><pre>${esc(e.output)}</pre></details>`;
  if (e.kind === "step") return `<div class="ev step">${tm}<span class="k">STEP</span> ${esc(e.name)} <small>${e.ms} ms${e.results != null ? ` · ${e.results} results` : ""}</small></div>`;
  return `<div class="ev">${tm}<span class="k">${esc(e.kind)}</span> ${esc(JSON.stringify(e).slice(0, 120))}</div>`;
}
// Panneau « Mémoire long terme » du client, avec le bouton « Distiller la session ».
function memoryPanel() {
  return `<div class="mempanel"><h3>${t("memory_panel")}</h3>
    <div class="row"><button class="ghost" id="memref">${t("refresh")}</button><button class="primary" id="distill">${t("distill")}</button></div>
    <p class="muted small">${t("distill_help")}</p>
    <div id="memlist">…</div></div>`;
}
// Charge les fiches du client et branche le bouton « Distiller » (distillation synchrone de la session en cours).
async function bindMemoryPanel() {
  const load = async () => {
    const el = $("#memlist"); if (!el) return;
    try {
      const mem = await api(`/api/memories?actor_id=${S.persona}`);
      el.innerHTML = mem.length ? mem.map((m) => `<div class="mem"><code>${esc(m.path)}</code> <small>${t("source")}: ${esc(m.updated_by || "-")} · ${t("updated")} ${m.updated_at ? new Date(m.updated_at).toLocaleTimeString(S.lang) : "-"}</small>
        <ul>${m.content.split("\n").filter((l) => l.trim()).map((l) => `<li>${esc(l.replace(/^-\s*/, ""))}</li>`).join("")}</ul></div>`).join("") : `<p class="muted">${t("empty_memory")}</p>`;
    } catch (e) { el.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  if ($("#memref")) $("#memref").onclick = load;
  if ($("#distill")) $("#distill").onclick = async () => {
    const btn = $("#distill");
    if (!S.thread) { btn.textContent = "⚠ " + t("no_thread"); setTimeout(() => (btn.textContent = t("distill")), 3000); return; }
    btn.disabled = true; btn.textContent = "…";
    try {
      const r = await api("/api/distill", { method: "POST", body: { actor_id: S.persona, thread_id: S.thread, lang: S.lang } });
      btn.textContent = `✓ ${fmt(r.ms)} ms`;
    } catch (e) { btn.textContent = "⚠ " + e.message.slice(0, 60); }
    setTimeout(() => { btn.disabled = false; btn.textContent = t("distill"); }, 4000);
    load();
  };
  load();
}

// ------------------------------------------------------------------ explorateur
// Onglet « Explorateur » : à gauche les requêtes SQL prêtes à l'emploi sur les tables Lakebase (et le SQL libre),
// au centre les paramètres (client, session, texte), le SQL exécuté (copiable) et le résultat.
async function renderExplorer() {
  if (!S.queries.length) S.queries = await api("/api/explorer/queries");
  const X = S.explorer;
  const groups = [["short", "grp_short"], ["long", "grp_long"], ["ops", "grp_ops"], ["business", "grp_business"]];
  $("#main").innerHTML = `<div class="explorer">
    <aside class="side">
      <h4>${t("lb_tables")}</h4>${groups.map(([g, l]) => `<div class="grp">${t(l)}</div>${S.queries.filter((q) => q.group === g).map((q) => `<div class="qitem ${X.mode === "sql" && X.id === q.id ? "on" : ""}" data-q="${q.id}">${esc(q.title[S.lang])}</div>`).join("")}`).join("")}
      <div class="qitem ${X.mode === "free" ? "on" : ""}" data-free="1">✎ ${t("free_sql")}</div>
    </aside>
    <section class="center">
      <div class="params"><b>${t("params")}</b>
        <label>${t("persona")} <select id="xp">${S.cfg.personas.map((p) => `<option value="${p.id}" ${p.id === S.persona ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
        <label>${t("thread")} <select id="xt"><option value="">-</option></select></label>
        <label>${t("text")} <input id="xx" value="${esc(X.text)}" placeholder="pointure / shoe size"></label>
        <button class="primary" id="xrun">${t("run")}</button></div>
      ${X.mode === "free" ? `<textarea id="xsql" rows="6" class="sql">${esc(X.sql || "SELECT key, value->>'text' AS facts, updated_at\nFROM langgraph.store\nWHERE prefix LIKE 'memories.%'\nORDER BY updated_at DESC;")}</textarea>` : ""}
      <div id="xres" class="xres"><p class="muted">…</p></div>
    </section></div>`;
  document.querySelectorAll("[data-q]").forEach((el) => (el.onclick = () => { X.mode = "sql"; X.id = el.dataset.q; renderExplorer(); }));
  $("[data-free]").onclick = () => { X.mode = "free"; renderExplorer(); };
  $("#xp").onchange = (e) => { S.persona = e.target.value; X.thread = ""; newSession(); loadThreads(); };
  $("#xt").onchange = (e) => (X.thread = e.target.value);
  $("#xx").onchange = (e) => (X.text = e.target.value);
  $("#xrun").onclick = runExplorer;
  await loadThreads(); runExplorer();
}
// Liste des sessions du client pour le paramètre « session » de l'explorateur.
async function loadThreads() {
  try {
    const rows = await api(`/api/sessions?actor_id=${S.persona}`);
    if (!S.explorer.thread && rows.length) S.explorer.thread = rows[0].thread_id;
    $("#xt").innerHTML = `<option value="">-</option>` + rows.map((r) => `<option value="${esc(r.thread_id)}" ${r.thread_id === S.explorer.thread ? "selected" : ""}>${esc(r.thread_id)}</option>`).join("");
  } catch { /* ignore */ }
}
// Exécute la requête choisie (ou le SQL libre) et affiche le SQL réellement exécuté puis le résultat.
async function runExplorer() {
  const X = S.explorer; const el = $("#xres"); el.innerHTML = `<p class="muted">…</p>`;
  X.text = $("#xx").value; X.thread = $("#xt").value;
  try {
    const body = X.mode === "free" ? { sql: ($("#xsql").value || "").trim() } : { query_id: X.id, actor_id: S.persona, thread_id: X.thread || null, text: X.text || null };
    if (X.mode === "free") X.sql = body.sql;
    const r = await api("/api/explorer/sql", { method: "POST", body });
    el.innerHTML = `<div class="sqlbox"><pre>${esc(r.sql)}</pre>${copyBtn(r.sql)}</div><p class="muted small">${r.rows.length} ${t("rows")} · ${r.ms} ms</p>${tableHtml(r.rows, r.columns)}`;
  } catch (e) { el.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
// Tableau de résultats générique.
function tableHtml(rows, cols) {
  if (!rows || !rows.length) return `<p class="muted">0 ${t("rows")}</p>`;
  cols = cols || Object.keys(rows[0]);
  const cell = (v) => { if (v == null) return `<span class="muted">null</span>`; if (typeof v === "object") v = JSON.stringify(v, null, 1); v = String(v); return esc(v.length > 400 ? v.slice(0, 400) + "…" : v).replace(/\n/g, "<br>"); };
  return `<div class="tablewrap"><table class="grid"><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>${rows.map((r) => `<tr>${cols.map((c) => `<td>${cell(r[c])}</td>`).join("")}</tr>`).join("")}</table></div>`;
}

// ------------------------------------------------------------------ architecture
// Onglet « Architecture » : le schéma, le tableau des briques de la mémoire avec la latence mesurée dans la démo
// (journal coach.turns), les limites Free Edition (si applicable) et le code essentiel de la mémoire.
async function renderArch() {
  const B = BRICKS[S.lang];
  const free = S.cfg.edition === "free"
    ? `<div class="card" id="free"><h3>${t("free_title")}</h3><ul>${FREE_LIMITS[S.lang].map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "";
  const code = CODE(S.cfg);
  $("#main").innerHTML = `<div class="arch">
    <div class="card"><h3>${t("arch_title")}</h3>${diagram(S.lang, S.cfg)}</div>
    <div class="card" id="bricks"><h3>${t("bricks_title")}</h3><table class="cmp">${B.map((r, i) => i === 0 ? `<tr>${r.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>` : `<tr><td><b>${esc(r[0])}</b></td>${r.slice(1).map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}
      <tr><td><b>${t("measured")}</b></td><td colspan="3" id="lat">…</td></tr></table></div>
    ${free}
    <div class="card"><h3>${t("code_title")}</h3><pre class="code">${esc(code)}</pre>${copyBtn(code)}</div></div>`;
  try {
    // Moyennes calculées en direct sur le journal : latence d'un tour, part du temps passé en SQL, nombre de requêtes.
    const r = await api("/api/explorer/sql", { method: "POST", body: { sql: "SELECT count(*) AS turns, round(avg(latency_ms)) AS avg_ms, round(avg((trace->'counts'->>'sql')::int)) AS sql_per_turn, round(avg((trace->'counts'->>'llm')::int), 1) AS llm_per_turn, round(avg((SELECT sum((e->>'ms')::numeric) FROM jsonb_array_elements(trace->'events') e WHERE e->>'kind' = 'sql'))) AS storage_ms FROM coach.turns" } });
    const row = r.rows[0];
    $("#lat").textContent = row && row.turns > 0
      ? `${fmt(row.avg_ms)} ms / ${S.lang === "fr" ? "tour" : "turn"} (${row.turns} ${t("turns")}) · ${S.lang === "fr" ? "dont stockage SQL" : "SQL storage"} ≈ ${fmt(row.storage_ms)} ms · ${row.sql_per_turn} SQL · ${row.llm_per_turn} LLM`
      : "-";
  } catch { /* ignore */ }
}

// ------------------------------------------------------------------ sécurité & RGPD
// Onglet « Sécurité & RGPD » : modèle de sécurité de la mémoire et effacement complet d'un client.
function renderSec() {
  $("#main").innerHTML = `<div class="sec">
    <div class="card"><h3>${t("sec_title")}</h3><ul>${SECURITY[S.lang].map((x) => `<li>${esc(x)}</li>`).join("")}</ul><pre class="code">${esc(RLS_SQL)}</pre>${copyBtn(RLS_SQL)}</div>
    <div class="card"><h3>${t("forget_title")}</h3>
      <div class="params"><label>${t("persona")} <select id="fp">${S.cfg.personas.map((p) => `<option value="${p.id}" ${p.id === S.persona ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
      <button class="danger" id="forget">${t("forget_btn")}</button></div>
      <div id="fres"></div></div></div>`;
  $("#fp").onchange = (e) => { S.persona = e.target.value; newSession(); };
  $("#forget").onclick = async () => {
    if (!confirm(`${t("forget_confirm")}\n\n${persona().name}`)) return;
    $("#fres").innerHTML = `<p class="muted">…</p>`;
    try {
      const r = await api("/api/forget", { method: "POST", body: { actor_id: S.persona } });
      newSession();
      $("#fres").innerHTML = `<h4>${t("forget_done")} · ${fmt(r.ms)} ms</h4><pre>${esc(JSON.stringify(r.deleted_rows, null, 1))}</pre>
        <div class="timeline">${r.events.filter((e) => e.kind === "sql").map(evHtml).join("")}</div>`;
    } catch (e) { $("#fres").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
}

// ------------------------------------------------------------------ démarrage
// Charge la configuration (personas, modèle, projet Lakebase, édition) puis affiche l'interface.
(async () => {
  try { S.cfg = await api("/api/config"); } catch (e) { document.body.innerHTML = `<pre class="err">${esc(e.message)}</pre>`; return; }
  render();
})();
