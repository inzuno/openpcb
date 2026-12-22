"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const H = { "x-openpcb-token": window.OPENPCB_TOKEN, "content-type": "application/json" };
let state = { project: null, status: null };

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { ...H, ...(opts.headers || {}) } });
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ------------------------------------------------------------------ vues
function show(view) {
  $$(".view").forEach((v) => v.classList.add("hidden"));
  $("#view-" + view).classList.remove("hidden");
  if (view === "settings") loadSettings();
  if (view === "library") searchLib();
}
function tab(name) {
  $$(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== "tab-" + name));
  if (name === "board") loadBoard();
  if (name === "parts" || name === "fab") loadProject();
}
$$("[data-view]").forEach((b) => b.addEventListener("click", () => { state.project = null; renderProjects(); show(b.dataset.view); }));
$$(".tabs button").forEach((b) => b.addEventListener("click", () => tab(b.dataset.tab)));

// ------------------------------------------------------------------ statut
async function loadStatus() {
  state.status = await api("/api/status");
  const k = state.status.kicad;
  const pill = $("#kicad-status");
  pill.textContent = k.ok ? `KiCad ${k.version}` : "KiCad introuvable";
  pill.className = "status-pill " + (k.ok ? "ok" : "bad");
  pill.title = (k.problems || []).join("\n");
  $("#version").textContent = "v" + state.status.version;
  const ai = state.status.config.ai;
  $("#ai-badge").textContent = ai.provider === "local" ? `IA locale : ${ai.local.model}${ai.fallback_openwebui ? " (secours Open WebUI)" : ""}`
    : ai.provider === "openwebui" ? `Open WebUI : ${ai.openwebui.model}` : `Claude : ${ai.claude.model}`;
  const jm = state.status.config.jlcpcb.mode;
  $("#order-mode").textContent = jm === "api" ? "Mode API JLCPCB (Paramètres)." : "Mode manuel : fichiers prêts + page de devis JLCPCB ouverte.";
}

// ------------------------------------------------------------------ projets
let projectsCache = [];
async function loadProjects() { projectsCache = await api("/api/projects"); renderProjects(); }
function renderProjects() {
  const ul = $("#project-list");
  ul.innerHTML = projectsCache.map((p) =>
    `<li data-name="${esc(p.name)}" class="${p.name === state.project ? "active" : ""}">${esc(p.name)}<small>${esc(p.description || "")} · ${p.components} comp.</small></li>`).join("")
    || `<li class="muted">Aucun projet</li>`;
  $$("li[data-name]", ul).forEach((li) => li.addEventListener("click", () => openProject(li.dataset.name)));
}
async function openProject(name) {
  state.project = name;
  renderProjects();
  show("project");
  $("#p-name").textContent = name;
  $("#chat-log").innerHTML = "";
  await loadProject();
  tab("chat");
}
async function loadProject() {
  if (!state.project) return;
  const p = await api(`/api/projects/${encodeURIComponent(state.project)}`);
  $("#p-desc").textContent = p.description || "";
  const b = p.board;
  $("#board-info").textContent = `Carte ${b.width} × ${b.height} mm, ${b.layers} couche(s), ${p.components.length} composants, ${Object.keys(p.nets).length} nets`;
  $("#parts-body").innerHTML = p.components.map((c) =>
    `<tr><td><b>${esc(c.ref)}</b></td><td>${esc(c.value)}</td><td><code>${esc(c.footprint)}</code></td><td>${esc(c.lcsc) || "<span class='muted'>—</span>"}</td><td>${c.placed ? `${c.x.toFixed(1)}, ${c.y.toFixed(1)} · ${c.rotation}°` : "<span class='muted'>non placé</span>"}</td></tr>`).join("");
  $("#nets-body").innerHTML = Object.entries(p.nets).map(([n, pins]) => `<tr><td><b>${esc(n)}</b></td><td>${pins.map(esc).join(", ")}</td></tr>`).join("");
  $("#fab-files").innerHTML = p.fab_files.map((f) =>
    `<li><a href="#" data-file="${esc(f)}">${esc(f)}</a></li>`).join("") || "<li class='muted'>Aucun fichier exporté</li>";
  $$("#fab-files a").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); download(a.dataset.file); }));
}
async function download(rel) {
  const r = await fetch(`/api/projects/${encodeURIComponent(state.project)}/file?path=${encodeURIComponent(rel)}`, { headers: H });
  const blob = await r.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = rel.split("/").pop(); a.click();
}
async function loadBoard() {
  if (!state.project) return;
  try {
    const svg = await api(`/api/projects/${encodeURIComponent(state.project)}/board.svg`);
    $("#board-svg").innerHTML = svg;
  } catch (e) { $("#board-svg").textContent = e.message; }
}

$("#btn-new").addEventListener("click", () => $("#dlg-new").showModal());
$("#form-new").addEventListener("submit", async (e) => {
  if (e.submitter && e.submitter.value === "cancel") return;
  const f = new FormData(e.target);
  const body = Object.fromEntries(f.entries());
  body.width_mm = +body.width_mm; body.height_mm = +body.height_mm; body.layers = +body.layers;
  const r = await post("/api/projects", body);
  if (r.error) { alert(r.error); return; }
  await loadProjects().then(() => {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("project")) openProject(h.get("project")).then(() => h.get("tab") && tab(h.get("tab")));
});
  openProject(body.name);
});

// ------------------------------------------------------------------ actions
function fmtReport(name, r) {
  if (r.error) return "❌ " + r.error;
  const lines = [];
  if ("ok" in r) lines.push(r.ok ? "✅ OK" : "⚠️ À corriger");
  for (const k of ["issues", "errors", "unrouted_examples", "schematic_parity_issues", "warnings", "notes", "steps"]) {
    if (r[k] && r[k].length) lines.push(`\n${k} :\n  - ` + r[k].join("\n  - "));
  }
  if (r.drc) lines.push(`\nDRC : ${r.drc.error_count} erreur(s), ${r.drc.unrouted} non routée(s)`);
  if ("unrouted" in r && !r.drc) lines.push(`Non routées : ${r.unrouted}`);
  if (r.tracks !== undefined) lines.push(`Pistes : ${r.tracks}, vias : ${r.vias}`);
  if (r.gerber_zip) lines.push(`\nGerber : ${r.gerber_zip}\nBOM : ${r.bom}\nCPL : ${r.cpl}`);
  if (r.note) lines.push("\n" + r.note);
  return lines.join("\n") || JSON.stringify(r, null, 2);
}
async function runAction(btn, name, args = {}) {
  btn.disabled = true; btn.classList.add("spinner");
  const out = btn.closest(".tab").querySelector(".report");
  try {
    const r = await post(`/api/action/${name}`, { project: state.project, ...args });
    out.textContent = `${btn.textContent.trim()} :\n` + fmtReport(name, r);
  } catch (e) { out.textContent = "❌ " + e.message; }
  btn.disabled = false; btn.classList.remove("spinner");
  if (["generate_kicad", "auto_place", "autoroute", "run_drc"].includes(name)) loadBoard();
  loadProject();
}
$$("[data-act]").forEach((b) => b.addEventListener("click", () => runAction(b, b.dataset.act)));
$("#btn-order").addEventListener("click", (e) => {
  if (!confirm("Préparer la commande JLCPCB pour " + state.project + " ?")) return;
  runAction(e.target, "order_jlcpcb", { confirm: true, assembly: $("#order-assembly").checked });
});

// ------------------------------------------------------------------ chat
function addMsg(cls, text) {
  const d = document.createElement("div");
  d.className = "msg " + cls; d.textContent = text;
  $("#chat-log").appendChild(d); d.scrollIntoView({ block: "end" });
  return d;
}
function addTool(ev) {
  const d = document.createElement("div");
  const isErr = ev.data && ev.data.error;
  d.className = "tool" + (isErr ? " err" : "");
  if (ev.kind === "tool_call") d.innerHTML = `🔧 ${esc(ev.name)}(${esc(JSON.stringify(ev.data)).slice(0, 300)})`;
  else d.innerHTML = `<details><summary>${isErr ? "⚠️" : "↳"} résultat ${esc(ev.name)}</summary><pre>${esc(ev.text)}</pre></details>`;
  $("#chat-log").appendChild(d); d.scrollIntoView({ block: "end" });
}
$("#chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("#chat-input").value.trim();
  if (!text || !state.project) return;
  $("#chat-input").value = "";
  addMsg("user", text);
  const btn = $("#chat-send"); btn.disabled = true; btn.classList.add("spinner");
  try {
    const r = await fetch("/api/chat", { method: "POST", headers: H, body: JSON.stringify({ project: state.project, message: text }) });
    const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i); buf = buf.slice(i + 1);
        if (!line.trim()) continue;
        const ev = JSON.parse(line);
        if (ev.kind === "text") addMsg("assistant", ev.text);
        else if (ev.kind === "error") addMsg("error", ev.text);
        else if (ev.kind === "tool_call" || ev.kind === "tool_result") addTool(ev);
      }
    }
  } catch (err) { addMsg("error", err.message); }
  btn.disabled = false; btn.classList.remove("spinner");
  loadProject(); loadProjects().then(() => {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("project")) openProject(h.get("project")).then(() => h.get("tab") && tab(h.get("tab")));
});
});
$("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("#chat-form").requestSubmit(); });
$("#chat-reset").addEventListener("click", async () => { await post("/api/chat", { project: state.project, reset: true }); $("#chat-log").innerHTML = ""; });

// ------------------------------------------------------------------ bibliothèque
async function searchLib() {
  const q = new URLSearchParams({ q: $("#lib-q").value, category: $("#lib-cat").value, basic: $("#lib-basic").checked ? "1" : "" });
  const r = await api("/api/library?" + q);
  const sel = $("#lib-cat");
  if (sel.options.length <= 1) r.categories.forEach((c) => sel.add(new Option(c, c)));
  $("#lib-body").innerHTML = r.parts.map((p) =>
    `<tr><td><code>${esc(p.id)}</code></td><td>${esc(p.value)}</td><td>${esc(p.description)}</td><td><code>${esc(p.footprint)}</code></td><td>${esc(p.lcsc)}</td><td>${p.basic ? "Basic" : ""}</td></tr>`).join("");
}
["input", "change"].forEach((ev) => { $("#lib-q").addEventListener(ev, searchLib); $("#lib-cat").addEventListener(ev, searchLib); $("#lib-basic").addEventListener(ev, searchLib); });
$("#lib-lcsc").addEventListener("click", async () => {
  const r = await api("/api/lcsc?q=" + encodeURIComponent($("#lib-q").value));
  if (r.error) { alert(r.error); return; }
  $("#lib-body").innerHTML = r.map((p) =>
    `<tr><td><code>${esc(p.lcsc)}</code></td><td>${esc(p.mfr)}</td><td>${esc(p.description)}</td><td>${esc(p.package)}</td><td>stock ${esc(p.stock ?? "?")} · ${esc(p.price_usd ?? "?")} $</td><td>${p.basic ? "Basic" : "Extended"}</td></tr>`).join("");
});

// ------------------------------------------------------------------ paramètres
function getPath(o, path) { return path.split(".").reduce((a, k) => (a == null ? a : a[k]), o); }
function setPath(o, path, v) { const ks = path.split("."); let a = o; ks.slice(0, -1).forEach((k) => { a[k] = a[k] || {}; a = a[k]; }); a[ks.at(-1)] = v; }
async function loadSettings() {
  await loadStatus();
  const cfg = state.status.config;
  $$("#settings [name]").forEach((el) => {
    const v = getPath(cfg, el.name);
    if (el.type === "radio") el.checked = el.value === v;
    else if (el.type === "checkbox") el.checked = !!v;
    else el.value = v ?? "";
  });
  const k = state.status.kicad;
  $("#kicad-detail").textContent = k.ok ? `Détecté : ${k.version} — ${k.cli}` : `Problèmes : ${(k.problems || []).join(" ; ")}`;
  $("#config-path").textContent = "Fichier de configuration : " + state.status.config_path;
}
$("#settings").addEventListener("submit", async (e) => {
  e.preventDefault();
  const out = {};
  $$("#settings [name]").forEach((el) => {
    if (el.type === "radio") { if (el.checked) setPath(out, el.name, el.value); return; }
    if (el.type === "checkbox") { setPath(out, el.name, el.checked); return; }
    setPath(out, el.name, el.type === "number" ? +el.value : el.value);
  });
  try { await post("/api/config", out); $("#settings-msg").textContent = "Enregistré ✔"; await loadSettings(); }
  catch (err) { $("#settings-msg").textContent = "Erreur : " + err.message; }
});
$("#btn-test-ai").addEventListener("click", async () => {
  $("#ai-test").textContent = "Test…";
  $("#settings").requestSubmit();
  setTimeout(async () => {
    const r = await post("/api/test-ai");
    $("#ai-test").textContent = r.ok ? `✅ ${r.provider} OK ${r.model || ""} ${r.model_found === false ? "(modèle absent de la liste !)" : ""}` : `❌ ${r.error}`;
  }, 400);
});

// ------------------------------------------------------------------ démarrage
loadStatus().catch((e) => { $("#kicad-status").textContent = e.message; });
loadProjects().then(() => {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("project")) openProject(h.get("project")).then(() => h.get("tab") && tab(h.get("tab")));
});
