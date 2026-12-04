/* Triumvirate web interface (v1.2). Plain JavaScript, no build step, no network beyond 127.0.0.1. */
(() => {
  "use strict";

  // ------------------------------------------------------------------ token, API
  const params = new URLSearchParams(location.search);
  if (params.get("token")) {
    sessionStorage.setItem("tv-token", params.get("token"));
    if (params.get("mock") === "1") sessionStorage.setItem("tv-mock-default", "1");
    history.replaceState(null, "", location.pathname + location.hash);
  }
  const TOKEN = sessionStorage.getItem("tv-token") || "";
  const MOCK_DEFAULT = sessionStorage.getItem("tv-mock-default") === "1";

  async function api(method, path, body) {
    const opts = { method, headers: { "X-Triumvirate-Token": TOKEN } };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    let resp;
    try { resp = await fetch(path, opts); }
    catch (e) { setConnected(false); throw new Error("The Triumvirate window is not reachable. Is it still open?"); }
    setConnected(true);
    let data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok) throw new Error((data && data.error) || `${resp.status} ${resp.statusText}`);
    return data;
  }
  const GET = (p) => api("GET", p);
  const POST = (p, b) => api("POST", p, b || {});

  function setConnected(ok) {
    const el = document.getElementById("conn");
    el.textContent = ok ? "Connected" : "Not reachable";
    el.classList.toggle("off", !ok);
  }

  // ------------------------------------------------------------------ helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    if (attrs) for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "html") el.innerHTML = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }
  const usd = (x) => {
    const n = Number(x || 0);
    if (n > 0 && n < 0.0001) return "<$0.0001";
    if (n > 0 && n < 0.01) return "$" + n.toFixed(4);
    return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };
  const fmtInt = (x) => Number(x || 0).toLocaleString("en-US");
  const when = (iso) => {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d)) return iso;
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function toast(text, bad) {
    const t = h("div", { class: "toast" + (bad ? " bad" : ""), role: "status" }, text);
    $("#toasts").append(t);
    setTimeout(() => t.remove(), bad ? 9000 : 4500);
  }
  function emptyState(title, text) {
    return h("div", { class: "empty" }, h("h3", null, title), h("p", null, text));
  }
  const VENDOR_LABEL = { anthropic: "Claude", gemini: "Gemini", openai: "ChatGPT" };
  const STAGE_NAMES = ["Contract", "Build", "Review", "Remediate", "Verify", "Final review", "Release"];
  const STAGE_KEYS = ["contract", "build", "review", "remediate", "verify", "final_review", "release"];
  const STAGE_WHO = ["ChatGPT + Gemini", "Claude", "Gemini", "Claude + Gemini", "ChatGPT", "Gemini", "Triumvirate"];

  function providerOf(model, roles) {
    for (const r of roles || []) if (r.model === model || r.escalation_model === model) return r.provider;
    if (/claude/.test(model)) return "anthropic";
    if (/gemini/.test(model)) return "gemini";
    if (/gpt/.test(model)) return "openai";
    return "";
  }

  // Minimal Markdown for the run documents (headings, lists, fences, inline code, bold, tables).
  function markdown(src) {
    const lines = String(src || "").replace(/\r\n/g, "\n").split("\n");
    let out = "", inCode = false, inList = null, inTable = false, para = [];
    const flushPara = () => { if (para.length) { out += `<p>${inline(para.join(" "))}</p>`; para = []; } };
    const closeList = () => { if (inList) { out += `</${inList}>`; inList = null; } };
    const closeTable = () => { if (inTable) { out += "</table>"; inTable = false; } };
    const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    for (const raw of lines) {
      const line = raw.replace(/\s+$/, "");
      if (line.startsWith("```")) { flushPara(); closeList(); closeTable(); out += inCode ? "</code></pre>" : "<pre><code>"; inCode = !inCode; continue; }
      if (inCode) { out += esc(raw) + "\n"; continue; }
      const hm = /^(#{1,6})\s+(.*)$/.exec(line);
      if (hm) { flushPara(); closeList(); closeTable(); const lvl = Math.min(hm[1].length, 3); out += `<h${lvl}>${inline(hm[2])}</h${lvl}>`; continue; }
      if (/^\|.*\|\s*$/.test(line)) {
        flushPara(); closeList();
        if (/^\|\s*:?-+/.test(line)) continue;
        const cells = line.slice(1, -1).split("|").map((c) => c.trim());
        if (!inTable) { out += "<table>"; inTable = true; out += "<tr>" + cells.map((c) => `<th>${inline(c)}</th>`).join("") + "</tr>"; }
        else out += "<tr>" + cells.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>";
        continue;
      } else closeTable();
      const lm = /^\s*([-*]|\d+\.)\s+(.*)$/.exec(line);
      if (lm) { flushPara(); const tag = /\d/.test(lm[1]) ? "ol" : "ul"; if (inList !== tag) { closeList(); out += `<${tag}>`; inList = tag; } out += `<li>${inline(lm[2])}</li>`; continue; }
      if (!line.trim()) { flushPara(); closeList(); continue; }
      if (inList && /^\s{2,}/.test(raw)) { out = out.replace(/<\/li>$/, " " + inline(line.trim()) + "</li>"); continue; }
      closeList(); para.push(line.trim());
    }
    flushPara(); closeList(); closeTable();
    if (inCode) out += "</code></pre>";
    return out;
  }

  // ------------------------------------------------------------------ routing
  const main = $("#main");
  let overviewCache = null;
  function route() {
    const hash = location.hash.replace(/^#\/?/, "") || "overview";
    const parts = hash.split("/");
    const name = parts[0];
    document.querySelectorAll(".rail a[data-nav]").forEach((a) => {
      const current = a.dataset.nav === name || (a.dataset.nav === "plan" && name === "session") || (a.dataset.nav === "runs" && name === "run");
      if (current) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    main.innerHTML = "";
    main.scrollTop = 0;
    const views = { overview: viewOverview, plan: viewPlan, session: viewSession, runs: viewRuns, run: viewRun, usage: viewUsage, learn: viewLearn, settings: viewSettings };
    const fn = views[name] || viewOverview;
    Promise.resolve(fn(parts.slice(1))).catch((e) => {
      main.innerHTML = "";
      main.append(h("div", { class: "page" }, h("div", { class: "card alert" }, h("h2", null, "Something went wrong"), h("p", null, e.message))));
    });
  }
  window.addEventListener("hashchange", route);
  const go = (hash) => { location.hash = hash; };

  function pageHead(title, text, ...actions) {
    return h("div", { class: "page-head" }, h("div", null, h("h1", null, title), text ? h("p", null, text) : null),
      actions.length ? h("div", { class: "actions" }, ...actions) : null);
  }

  // ------------------------------------------------------------------ sessions (live)
  const sessions = new Map();   // id -> SessionModel

  class SessionModel {
    constructor(snapshot) {
      this.id = snapshot.id;
      this.snapshot = snapshot;
      this.events = [];
      this.lastSeq = 0;
      this.listeners = new Set();
      this.es = null;
      this.polling = false;
      this.connect();
    }
    connect() {
      if (this.es) return;
      try {
        this.es = new EventSource(`/api/sessions/${this.id}/stream?since=${this.lastSeq}&token=${encodeURIComponent(TOKEN)}`);
        this.es.onmessage = (m) => { try { this.apply(JSON.parse(m.data)); } catch (e) { /* ignore a bad frame */ } };
        this.es.onerror = () => { this.es && this.es.close(); this.es = null; if (!this.finished()) this.poll(); };
      } catch (e) { this.poll(); }
    }
    async poll() {
      if (this.polling) return;
      this.polling = true;
      while (!this.finished()) {
        try {
          const data = await GET(`/api/sessions/${this.id}/events?since=${this.lastSeq}&wait=1`);
          this.snapshot = data.session;
          for (const ev of data.events) this.apply(ev);
        } catch (e) { await new Promise((r) => setTimeout(r, 2000)); }
      }
      this.polling = false;
    }
    finished() { return ["done", "error", "cancelled"].includes(this.snapshot.status) || this.events.some((e) => e.kind === "end"); }
    apply(ev) {
      if (ev.seq <= this.lastSeq) return;
      this.lastSeq = ev.seq;
      this.events.push(ev);
      if (ev.kind === "end") { this.snapshot.status = ev.status; this.snapshot.exit_code = ev.exit_code; this.es && this.es.close(); this.es = null; }
      if (ev.kind === "ask") this.snapshot.pending = { id: ev.id, kind: ev.input, prompt: ev.prompt };
      if (ev.kind === "answered") this.snapshot.pending = null;
      if (ev.kind === "run" && ev.run_id) this.snapshot.run_id = ev.run_id;
      for (const fn of this.listeners) { try { fn(ev); } catch (e) { console.error(e); } }
      updateLiveRail();
    }
    async send(text) { await POST(`/api/sessions/${this.id}/input`, { text }); }
    async cancel() { await POST(`/api/sessions/${this.id}/cancel`); }
    get pending() { return this.snapshot.pending; }
    get status() { return this.snapshot.status; }
  }

  async function startSession(path, body) {
    const snap = await POST(path, body);
    const model = new SessionModel(snap);
    sessions.set(snap.id, model);
    go(`/session/${snap.id}`);
    return model;
  }
  async function loadSession(sid) {
    if (sessions.has(sid)) return sessions.get(sid);
    const snap = await GET(`/api/sessions/${sid}`);
    const model = new SessionModel(snap);
    sessions.set(sid, model);
    return model;
  }
  function seedSessions(list) {
    for (const snap of list || []) {
      if (!sessions.has(snap.id) && !["done", "error", "cancelled"].includes(snap.status)) sessions.set(snap.id, new SessionModel(snap));
    }
    updateLiveRail();
  }
  function updateLiveRail() {
    const box = $("#live-sessions");
    const live = [...sessions.values()].filter((s) => !s.finished());
    box.innerHTML = "";
    box.hidden = live.length === 0;
    for (const s of live) {
      const label = s.snapshot.label || s.snapshot.kind;
      box.append(h("a", { href: `#/session/${s.id}` }, h("strong", null, s.pending ? "Waiting for you" : "Working"), " · ", label.slice(0, 26)));
    }
  }

  // ------------------------------------------------------------------ views: overview
  async function viewOverview() {
    const ov = await GET("/api/overview");
    overviewCache = ov;
    seedSessions(ov.sessions);
    $("#brand-version").textContent = "v" + ov.version;
    const page = h("div", { class: "page" });
    page.append(pageHead("Overview", `${ov.platform} · Python ${ov.python}`,
      h("button", { class: "btn primary", onclick: () => go("/plan") }, "Start a new conversation"),
      h("button", { class: "btn", onclick: () => startSession("/api/sessions/chat", { mock: true, attach: [], note: "" }).catch((e) => toast(e.message, true)) }, "Try the free simulation"),
      h("button", { class: "btn quiet", onclick: () => startSession("/api/sessions/doctor", { ping: false, mock: false }).catch((e) => toast(e.message, true)) }, "Check setup")));
    if (ov.force_mock) page.append(h("div", { class: "notice info" }, "This window was started with --mock: everything here is a simulation. Nothing is sent to the AI vendors and nothing is charged."));
    const live = (ov.sessions || []).filter((x) => !["done", "error", "cancelled"].includes(x.status));
    if (live.length) page.append(h("div", { class: "notice info" }, h("b", null, live.length === 1 ? "One session is in progress. " : `${live.length} sessions are in progress. `),
      ...live.map((x) => h("a", { href: `#/session/${x.id}`, style: { marginRight: "12px" } }, `${x.label || x.kind}${x.pending ? " — waiting for you" : ""}`))));

    // The three pillars: this week's spend per vendor against the weekly caps.
    const groups = { anthropic: [], gemini: [], openai: [] };
    for (const w of ov.weekly) {
      const p = providerOf(w.model, ov.roles);
      if (groups[p]) groups[p].push(w);
    }
    const pillars = h("div", { class: "pillars" });
    for (const [prov, items] of Object.entries(groups)) {
      const cap = items.reduce((a, b) => a + (b.limit || 0), 0);
      const spent = items.reduce((a, b) => a + (b.spent || 0), 0);
      const pct = cap > 0 ? Math.min(100, spent / cap * 100) : 0;
      const fill = h("div", { class: "pillar-fill", style: { height: "0%" } });
      for (const it of items.sort((a, b) => b.spent - a.spent)) {
        if (it.spent > 0) fill.append(h("div", { class: "pillar-seg", style: { height: `${(it.spent / Math.max(spent, 1e-9)) * 100}%` }, title: `${it.model} ${usd(it.spent)}` }));
      }
      requestAnimationFrame(() => { fill.style.height = `${Math.max(pct, spent > 0 ? 1.5 : 0)}%`; });
      const col = h("div", { class: "pillar-col", role: "img", "aria-label": `${VENDOR_LABEL[prov]}: ${usd(spent)} of ${usd(cap)} this week` }, fill,
        h("div", { class: "pillar-cap", style: { top: "0px" } }, h("span", null, "weekly cap " + usd(cap))));
      const models = h("div", { class: "pillar-models" }, ...items.map((it) => h("div", null,
        h("span", { class: "muted" }, it.model), h("span", { class: "num" }, `${usd(it.spent)} / ${it.limit != null ? usd(it.limit) : "no cap"}`))));
      pillars.append(h("div", { class: `pillar ${prov}` },
        h("div", { class: "pillar-head" }, h("span", { class: `vendor ${prov}` }, VENDOR_LABEL[prov]), h("span", { class: "num" }, usd(spent), h("small", null, `${Math.round(pct)}%`))),
        col, models));
    }
    page.append(h("section", { class: "panel" },
      h("div", { class: "week-total" }, h("span", { class: "num" }, usd(ov.weekly_total_spent), h("small", null, `of ${usd(ov.weekly_total_limit)} across all weekly caps`)),
        h("span", { class: "muted" }, `Week starting ${when(ov.week_start).split(",")[0]} · caps ${ov.weekly_enforced ? "enforced" : "not enforced"}`)),
      pillars));

    // Status + recent builds
    const keys = ov.keys_present || {};
    const keyRow = (p) => h("span", { class: `vendor ${p}` }, `${VENDOR_LABEL[p]} key ${keys[p] ? "present" : "missing"}`);
    const status = h("section", { class: "panel" }, h("h2", null, "Readiness"),
      h("dl", { class: "kv" },
        h("dt", null, "API keys"), h("dd", { class: "row" }, keyRow("anthropic"), keyRow("gemini"), keyRow("openai")),
        h("dt", null, "First paid build notice"), h("dd", null, ov.acknowledged ? "Accepted" : "Not yet shown; it appears before your first real build and needs a typed yes"),
        h("dt", null, "Real builds so far"), h("dd", null, String(ov.real_builds)),
        h("dt", null, "Estimate accuracy"), h("dd", null, ov.calibration),
        h("dt", null, "Lessons learned"), h("dd", null, String(ov.lessons)),
        h("dt", null, "Advisors"), h("dd", null, `${(ov.conversation || {}).advisors || "auto"} — ${(ov.conversation || {}).advisors === "always" ? "every turn convenes all three" : (ov.conversation || {}).advisors === "never" ? "never, unless you type /council before a message" : "convened when your message brings new material; answers go straight to the synthesizer"}`),
        h("dt", null, "Caps"), h("dd", null, `run ${usd(ov.budget.max_usd_per_run)} · conversation ${usd(ov.budget.max_usd_per_conversation)} · confirm above ${usd(ov.budget.confirm_if_estimate_over)} · improve session ${usd(ov.budget.max_usd_per_improve)}`)));
    const runs = h("section", { class: "panel" }, h("div", { class: "row", style: { justifyContent: "space-between", marginBottom: "10px" } }, h("h2", null, "Recent builds"), h("a", { href: "#/runs" }, "All builds")),
      ov.runs.length ? runsTable(ov.runs) : emptyState("No builds yet", "Start a conversation, or try the free simulation to see every screen."));
    page.append(h("div", { class: "grid-2" }, status, runs));
    main.append(page);
    updateLiveRail();
  }

  function runsTable(runs) {
    const t = h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Agent"), h("th", null, "Status"), h("th", null, "Stage"), h("th", { class: "num" }, "Cost"), h("th", null, "Started"))));
    const tb = h("tbody");
    for (const r of runs) {
      const stageText = r.status === "done" ? "released" : (r.stage || "").replace("_", " ");
      tb.append(h("tr", { class: "clickable", tabindex: "0", onclick: () => go(`/run/${r.run_id}`), onkeydown: (e) => { if (e.key === "Enter") go(`/run/${r.run_id}`); } },
        h("td", null, h("div", null, r.name || r.run_id, r.version ? h("span", { class: "faint" }, ` v${r.version}`) : null), h("div", { class: "faint small mono" }, r.run_id)),
        h("td", null, h("span", { class: `badge ${r.status}` }, r.status), r.mock ? h("span", { class: "badge mock", style: { marginLeft: "6px" } }, "simulation") : null),
        h("td", null, miniTrack(r.stage_index, r.status)), h("td", { class: "num" }, usd(r.cost), r.mock ? h("span", { class: "faint small" }, " sim.") : null), h("td", { class: "muted small" }, when(r.created))));
    }
    t.append(tb);
    return t;
  }
  function miniTrack(idx, status) {
    const wrap = h("div", { class: "row", style: { gap: "3px" }, title: idx >= 7 ? "released" : `stage ${idx}: ${STAGE_NAMES[idx] || ""}` });
    for (let i = 0; i < 7; i++) {
      const done = idx > i || status === "done";
      const active = idx === i && status !== "done";
      wrap.append(h("i", { style: { display: "inline-block", width: "14px", height: "6px", borderRadius: "3px", background: done ? "var(--ice)" : active ? (status === "escalated" ? "var(--bad)" : "var(--warn)") : "var(--line-strong)" } }));
    }
    return wrap;
  }

  // ------------------------------------------------------------------ views: plan
  async function viewPlan() {
    const [specs, ov] = await Promise.all([GET("/api/specs"), overviewCache ? Promise.resolve(overviewCache) : GET("/api/overview")]);
    overviewCache = ov;
    const page = h("div", { class: "page" });
    page.append(pageHead("Plan an agent", "Describe what you want in an ordinary conversation. Claude, Gemini and ChatGPT advise when your message brings something new; Triumvirate answers directly when you are just confirming or choosing. When the idea is clear you get the full specification, a cost estimate and the question: begin building?"));
    const attach = [];
    const attachList = h("div", { class: "list" });
    const renderAttach = () => {
      attachList.innerHTML = "";
      if (!attach.length) attachList.append(h("div", { class: "hint" }, "Nothing attached. Attach an existing agent folder to build an improved version of it, or documents and data the agent should use."));
      for (const p of attach) attachList.append(h("div", { class: "item" }, h("div", null, h("div", { class: "t mono" }, p)), h("button", { class: "btn sm quiet", onclick: () => { attach.splice(attach.indexOf(p), 1); renderAttach(); } }, "Remove")));
    };
    renderAttach();
    const pathInput = h("input", { class: "input", placeholder: "C:\\AI Agent\\MyAgent  (a folder or a file)" });
    const note = h("textarea", { class: "input", placeholder: "Optional: what the attached files are, in your words" });
    const mock = h("input", { type: "checkbox", checked: (MOCK_DEFAULT || ov.force_mock) || null, disabled: ov.force_mock || null });
    const form = h("section", { class: "panel" }, h("h2", null, "New conversation"),
      h("div", { class: "field" }, h("span", null, "Attachments"), attachList,
        h("div", { class: "row" }, h("div", { class: "grow" }, pathInput),
          h("button", { class: "btn", onclick: () => { const v = pathInput.value.trim(); if (v) { attach.push(v); pathInput.value = ""; renderAttach(); } } }, "Add path"),
          h("button", { class: "btn", onclick: () => browse(ov.output_root, (p) => { attach.push(p); renderAttach(); }) }, "Browse…"))),
      h("div", { class: "field", style: { marginTop: "14px" } }, h("span", null, "Note about the attachments"), note),
      h("div", { class: "row", style: { marginTop: "16px", justifyContent: "space-between" } },
        h("label", { class: "switch" }, mock, h("span", null, ov.force_mock ? "Simulation only — this window was started with --mock" : "Simulation (free, no API calls; always plans the same WordCount demo)")),
        h("button", { class: "btn primary", onclick: () => startSession("/api/sessions/chat", { mock: mock.checked, attach, note: note.value }).catch((e) => toast(e.message, true)) }, "Start the conversation")));
    page.append(form);

    const specRows = (items, isBench) => items.map((s) => {
      const cap = h("input", { class: "input", style: { width: "90px" }, placeholder: isBench && s.pilot ? "4" : "cap $", type: "number", step: "0.5", min: "0.5", "aria-label": "run cap in dollars" });
      return h("div", { class: "item" },
        h("div", null, h("div", { class: "t" }, `${s.name} v${s.version}`, h("span", { class: "badge", style: { marginLeft: "8px" } }, `tier ${s.tier}`), s.pilot ? h("span", { class: "badge", style: { marginLeft: "6px" } }, "pilot") : null),
          h("div", { class: "s" }, s.summary), h("div", { class: "faint small mono" }, s.file, s.attachments && s.attachments.length ? ` · ${s.attachments.length} attachment(s)` : "")),
        h("div", { class: "row" }, cap,
          h("button", { class: "btn sm", onclick: () => showEstimate(s.path) }, "Estimate"),
          h("button", { class: "btn sm primary", onclick: () => startSession("/api/sessions/build", { spec_path: s.path, cap: cap.value ? Number(cap.value) : (isBench && s.pilot ? 4 : null), mock: mock.checked }).catch((e) => toast(e.message, true)) }, "Build")));
    });
    page.append(h("section", { class: "panel" }, h("h2", null, "Build from a saved specification"),
      h("p", { class: "muted small", style: { marginBottom: "10px" } }, "Specifications are saved at the end of every conversation. The estimate and the confirmation prompts appear before anything is spent. A cap applies to that build only; your standing cap is unchanged."),
      specs.specs.length ? h("div", { class: "list" }, ...specRows(specs.specs, false)) : emptyState("No saved specifications", "Finish a conversation with /done and its specification appears here.")));
    if (specs.benchmarks.length) page.append(h("section", { class: "panel" }, h("h2", null, "Rehearsal and benchmark agents"),
      h("p", { class: "muted small", style: { marginBottom: "10px" } }, "The pilot is the advisory council's recommended first paid build (a tiny tier-1 agent, capped at $4 unless you type another cap). The others are the benchmarks the self-improvement run uses."),
      h("div", { class: "list" }, ...specRows(specs.benchmarks, true))));
    main.append(page);
  }

  async function showEstimate(specPath) {
    let est;
    try { est = await GET(`/api/estimate?spec=${encodeURIComponent(specPath)}`); } catch (e) { toast(e.message, true); return; }
    const dlg = h("dialog", null, h("div", { class: "dlg" }, h("h2", null, `Estimate: ${est.spec.name} v${est.spec.version}`), estimateCard(est, true),
      h("div", { class: "row", style: { justifyContent: "flex-end" } }, h("button", { class: "btn", onclick: () => dlg.close() }, "Close"))));
    document.body.append(dlg);
    dlg.addEventListener("close", () => dlg.remove());
    dlg.showModal();
  }

  function estimateCard(est, bare) {
    const rows = h("tbody");
    const byStage = new Map();
    for (const ln of est.lines) { const k = ln.stage + "|" + ln.model; byStage.set(k, (byStage.get(k) || 0) + ln.usd); }
    for (const [k, v] of byStage) { const [stage, model] = k.split("|"); rows.append(h("tr", null, h("td", null, stage), h("td", null, h("span", { class: `vendor ${providerOf(model, overviewCache && overviewCache.roles)}` }, model)), h("td", { class: "num" }, usd(v)))); }
    const capOk = est.run_budget >= est.total_expected;
    const el = h("div", { class: "card" + (bare ? "" : "") },
      h("div", { class: "cost-strip" },
        h("div", null, h("div", { class: "num big" }, usd(est.expected)), h("div", { class: "sub" }, `expected build cost · range ${usd(est.low)} to ${usd(est.high)}`)),
        h("div", null, h("div", { class: "num big" }, usd(est.total_expected)), h("div", { class: "sub" }, `expected total incl. ${usd(est.conversation)} conversation`)),
        h("div", null, h("div", { class: "num big", style: { color: capOk ? "var(--text)" : "var(--bad)" } }, usd(est.run_budget)), h("div", { class: "sub" }, "hard stop for this build (run cap); the weekly caps below are enforced too"))),
      h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Stage"), h("th", null, "Model"), h("th", { class: "num" }, "Expected"))), rows),
      h("div", null, h("h3", null, "Weekly limits if this build costs the expected amount"),
        ...est.weekly.map((w) => {
          const total = w.spent + w.planned, pct = w.limit ? Math.min(100, total / w.limit * 100) : 0;
          return h("div", { class: "meter-row" }, h("span", { class: `vendor ${providerOf(w.model, overviewCache && overviewCache.roles)}` }, w.model),
            h("span", { class: "num small" }, `${usd(w.spent)} spent + ${usd(w.planned)} = ${usd(total)} of ${w.limit != null ? usd(w.limit) : "no cap"}`),
            h("div", { class: "meter" }, h("i", { class: pct >= 100 ? "bad" : pct >= 80 ? "warn" : "", style: { width: pct + "%" } })));
        })),
      est.blocking && est.blocking.length ? h("div", { class: "notice" }, ...est.blocking.map((b) => h("div", null, b))) : null,
      h("p", { class: "hint" }, `Basis: about ${est.files} files of code; low = everything passes first time, high = every retry loop used; includes each model's reasoning tokens.`));
    return el;
  }

  // ------------------------------------------------------------------ browse dialog
  async function browse(start, pick) {
    const list = h("div", { class: "dlg-list" });
    const crumb = h("div", { class: "mono small muted" });
    const dlg = h("dialog", null, h("div", { class: "dlg" }, h("h2", null, "Choose a folder or file"), crumb, list,
      h("div", { class: "row", style: { justifyContent: "space-between" } }, h("span", { class: "hint" }, "Pick a folder to attach it whole, or a single file."),
        h("div", { class: "row" }, h("button", { class: "btn", onclick: () => dlg.close() }, "Cancel"), h("button", { class: "btn primary", onclick: () => { pick(current); dlg.close(); } }, "Attach this folder")))));
    let current = start;
    async function load(p) {
      let data;
      try { data = await POST("/api/browse", { path: p }); } catch (e) { toast(e.message, true); return; }
      current = data.path; crumb.textContent = data.path; list.innerHTML = "";
      if (data.parent) list.append(h("button", { onclick: () => load(data.parent) }, "↑ ..", h("span", { class: "faint" }, "up one level")));
      for (const d of data.dirs) list.append(h("button", { onclick: () => load(d.path) }, "▸ " + d.name, h("span", { class: "faint" }, "folder")));
      for (const f of data.files) list.append(h("button", { onclick: () => { pick(f.path); dlg.close(); } }, f.name, h("span", { class: "faint" }, fmtInt(f.size) + " bytes")));
    }
    document.body.append(dlg);
    dlg.addEventListener("close", () => dlg.remove());
    dlg.showModal();
    await load(start);
  }

  // ------------------------------------------------------------------ views: session (conversation + build)
  async function viewSession(args) {
    const sid = args[0];
    const s = await loadSession(sid);
    const page = h("div", { class: "page session" });
    const title = s.snapshot.label || "Session";
    const cancelBtn = h("button", { class: "btn danger sm", onclick: async () => { if (confirm("Stop this session? A build keeps its saved progress and can be resumed.")) { await s.cancel().catch((e) => toast(e.message, true)); } } }, "Stop");
    const head = pageHead(title, null, h("span", { class: `badge ${s.status}`, id: "s-status" }, s.status), s.snapshot.mock ? h("span", { class: "badge mock" }, "simulation") : null, cancelBtn);
    page.append(head);

    // conversation column
    const room = h("div", { class: "room" }, h("span", { class: "muted" }, "In the room:"),
      ...["claude", "gemini", "chatgpt"].map((k) => h("span", { class: `seat ${k}`, "data-seat": k }, h("b"), k === "chatgpt" ? "ChatGPT" : k[0].toUpperCase() + k.slice(1))),
      h("span", { class: "seat lit", "data-seat": "triumvirate" }, h("b", { style: { background: "var(--ice)" } }), "Triumvirate"), h("span", { class: "why" }));
    const statusLine = h("div", { class: "status-line" }, "");
    const transcript = h("div", { class: "transcript", role: "log", "aria-live": "polite" });
    const askArea = h("div");
    const convo = h("section", { class: "panel" }, room, h("div", { style: { height: "10px" } }), transcript, h("div", { style: { height: "10px" } }), statusLine, h("div", { style: { height: "10px" } }), askArea);

    // build column (appears when a run starts)
    const track = h("div", { class: "track" }, ...STAGE_NAMES.map((n, i) => h("div", { class: "node", "data-i": i }, h("i", null, String(i)), h("span", null, n), h("span", { class: "who faint" }, STAGE_WHO[i]))));
    const ring = h("div", { class: "ring", style: { "--p": 0 } }, h("div", null, h("span", { class: "num" }, "$0.00"), h("small", null, "of cap")));
    const runMeta = h("dl", { class: "kv" });
    const log = h("div", { class: "log", role: "log" });
    const buildPanel = h("section", { class: "panel", hidden: true }, h("div", { class: "row", style: { justifyContent: "space-between", marginBottom: "8px" } }, h("h2", null, "Build"), h("a", { id: "run-link", href: "#/runs" }, "Open the run folder view")), track,
      h("div", { class: "grid-2", style: { marginTop: "14px", gridTemplateColumns: "1fr 230px" } }, h("div", null, h("h3", null, "Log"), log), h("div", { style: { display: "grid", gap: "16px", justifyItems: "center", alignContent: "start" } }, ring, runMeta)));
    const cards = h("div", { style: { display: "grid", gap: "14px" } });

    // side column
    const draftBox = h("div", { class: "draft" }, h("p", { class: "hint" }, "The draft specification appears here and updates as you talk."));
    const costBox = h("div", { class: "cost-strip" }, h("div", null, h("div", { class: "num big", id: "conv-cost" }, "$0.00"), h("div", { class: "sub" }, "conversation so far")), h("div", null, h("div", { class: "num big", id: "conv-turns" }, "0 / 0"), h("div", { class: "sub" }, "turns with council / direct")));
    const attachBox = h("div", { class: "small muted" });
    const isChat = s.snapshot.kind === "chat";
    const side = h("div", { style: { display: "grid", gap: "18px" } }, h("section", { class: "panel" }, h("h3", null, "Cost"), costBox), h("section", { class: "panel" }, h("h3", null, "Draft specification"), draftBox), h("section", { class: "panel", id: "attach-panel", hidden: true }, h("h3", null, "Attachments"), attachBox));
    page.append(cards, isChat ? h("div", { class: "split" }, h("div", { style: { display: "grid", gap: "18px" } }, convo, buildPanel), side)
                              : h("div", { style: { display: "grid", gap: "18px" } }, convo, buildPanel));
    main.append(page);

    // ---- rendering state
    let lastDraft = {};
    let runCap = 0;
    let inBuild = false;
    let lastAskWasChat = false;
    let composerDraft = "";
    const scrollDown = () => { transcript.scrollTop = transcript.scrollHeight; log.scrollTop = log.scrollHeight; };
    const addMsg = (cls, text, from) => { const m = h("div", { class: "msg " + cls }, from ? h("span", { class: "from" }, from) : null, text); transcript.append(m); scrollDown(); return m; };
    const addSys = (text) => addMsg("sys", text);
    const addLog = (text, cls) => { log.append(h("div", { class: cls || "" }, text)); scrollDown(); };
    const setStatus = (text, live) => { statusLine.textContent = text; statusLine.classList.toggle("live", !!live); };
    const setRoom = (convened, reason) => {
      room.querySelectorAll(".seat[data-seat]").forEach((el) => { if (el.dataset.seat !== "triumvirate") el.classList.toggle("lit", !!convened); });
      $(".why", room).textContent = reason ? (convened ? `council convened — ${reason}` : `direct reply — ${reason}`) : "";
    };
    const setRunMeta = (ev) => {
      runMeta.innerHTML = "";
      const add = (k, v) => runMeta.append(h("dt", null, k), h("dd", null, v));
      add("Run", h("span", { class: "mono small" }, ev.run_id || s.snapshot.run_id || ""));
      if (ev.name) add("Agent", `${ev.name} v${ev.version || ""}`);
      if (ev.run_cap) add("Run cap", usd(ev.run_cap));
      if (ev.estimate && ev.estimate.expected) add("Estimated", usd(ev.estimate.expected));
      $("#run-link", buildPanel).href = `#/run/${ev.run_id || s.snapshot.run_id}`;
    };
    const setRing = (spent, cap) => {
      const pct = cap > 0 ? Math.min(100, spent / cap * 100) : 0;
      ring.style.setProperty("--p", pct);
      ring.classList.toggle("warn", pct >= 75 && pct < 95); ring.classList.toggle("bad", pct >= 95);
      $(".num", ring).textContent = usd(spent); $("small", ring).textContent = cap > 0 ? `of ${usd(cap)} cap` : "spent";
    };
    const setTrack = (idx, status) => {
      track.querySelectorAll(".node").forEach((n) => {
        const i = Number(n.dataset.i);
        n.classList.toggle("done", i < idx || (i === idx && status === "done"));
        n.classList.toggle("active", i === idx && status === "running");
        n.classList.toggle("failed", i === idx && status === "failed");
      });
    };
    function renderDraft(draft, changedKeys) {
      draftBox.innerHTML = "";
      const keys = Object.keys(draft || {});
      if (!keys.length) { draftBox.append(h("p", { class: "hint" }, "The draft specification appears here and updates as you talk.")); return; }
      const order = ["name", "version", "summary", "purpose", "users", "functions", "capabilities", "requirements", "interface", "side_effect_tier", "credentials", "dependencies", "targets", "permissions", "prohibited_actions", "approvals", "data_handling", "failure_handling", "backtest", "conditions_of_use", "exclusions"];
      keys.sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
      for (const k of keys) {
        const v = draft[k];
        let val;
        if (Array.isArray(v)) val = h("ul", null, ...v.map((x) => h("li", null, typeof x === "object" && x ? (x.id ? `${x.id}: ${x.text || ""}` : x.name ? `${x.name}${x.purpose ? " — " + x.purpose : ""}` : x.signature ? `${x.signature}${x.behavior ? " — " + x.behavior : ""}` : x.command ? `${x.command}${x.behavior ? " — " + x.behavior : ""}` : JSON.stringify(x)) : String(x))));
        else if (v && typeof v === "object") val = h("div", { class: "v mono small" }, JSON.stringify(v, null, 1).replace(/[{}"]/g, "").replace(/\n\s*\n/g, "\n").trim());
        else val = h("div", { class: "v" }, k === "side_effect_tier" ? `${v} — ${["read-only / advisory", "reversible actions", "money or irreversible actions"][v] || ""}` : String(v));
        draftBox.append(h("div", { class: "f" + (changedKeys.has(k) ? " changed" : "") }, h("div", { class: "k" }, k.replace(/_/g, " ")), val));
      }
    }
    function renderAsk(ev) {
      askArea.innerHTML = "";
      const rawPrompt = ev.prompt || "";
      const isChat = /You>\s*$/.test(rawPrompt);
      const prompt = rawPrompt.replace(/\n?>\s*$/, "").replace(/\s*\[y\/n\]:\s*$/, "");
      lastAskWasChat = isChat;
      if (isChat) {
        const ta = h("textarea", { class: "input", placeholder: "Describe the agent, answer a question, or type a command… (Enter sends, Shift+Enter for a new line)", "aria-label": "Your message" });
        ta.value = composerDraft;
        const send = async (text) => {
          const t = (text !== undefined ? text : ta.value).trim();
          if (!t) return;
          composerDraft = "";
          askArea.innerHTML = ""; setStatus("Sending…", true);
          try { await s.send(t); } catch (e) { toast(e.message, true); renderAsk(ev); }
        };
        ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
        ta.addEventListener("input", () => { composerDraft = ta.value; });
        const cmd = (label, text, title) => h("button", { class: "btn sm quiet", title, onclick: () => send(text) }, label);
        askArea.append(h("div", { class: "ask-card" }, h("div", { class: "composer" }, ta, h("button", { class: "btn primary", onclick: () => send() }, "Send"),
          h("div", { class: "cmds" },
            h("button", { class: "btn sm quiet", onclick: () => browse((overviewCache && overviewCache.output_root) || "", (p) => send(`/attach ${p}`)) }, "Attach a file or folder…"),
            cmd("Convene the council next", "/council", "All three advisors answer your next message"),
            cmd("Quick reply next", "/quick", "Triumvirate answers your next message alone"),
            cmd("Show the draft", "/spec"), cmd("Cost so far", "/cost"), cmd("Attachments", "/files"),
            h("span", { class: "grow" }),
            h("button", { class: "btn sm", onclick: () => { if (confirm("Finish the conversation and write the full specification now?")) send("/done"); } }, "Finish and write the specification"),
            h("button", { class: "btn sm quiet", onclick: () => { if (confirm("Leave without building? The conversation so far is saved in the run folder.")) send("/quit"); } }, "Leave")))));
        setStatus("Your turn", false);
        setTimeout(() => ta.focus(), 30);
        return;
      }
      const long = prompt.length > 400;
      const card = h("div", { class: "ask-card" }, h("div", { class: "prompt" + (long ? " long" : "") }, prompt.trim()));
      if (ev.input === "confirm") {
        card.append(h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => { askArea.innerHTML = ""; s.send("yes").catch((e) => toast(e.message, true)); } }, "Yes"), h("button", { class: "btn", onclick: () => { askArea.innerHTML = ""; s.send("no").catch((e) => toast(e.message, true)); } }, "No")));
      } else {
        const inp = h("textarea", { class: "input", rows: prompt.includes("answers") ? 4 : 1, "aria-label": "Your answer" });
        const sendIt = async () => { const t = inp.value.trim(); if (!t && !/skip/i.test(prompt)) return; askArea.innerHTML = ""; try { await s.send(t || "skip"); } catch (e) { toast(e.message, true); renderAsk(ev); } };
        inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && inp.rows === 1) { e.preventDefault(); sendIt(); } });
        const quick = [];
        if (/money, messages, both, or none/.test(prompt)) for (const w of ["none", "messages", "money", "both"]) quick.push(h("button", { class: "btn sm", onclick: () => { inp.value = w; sendIt(); } }, w));
        if (/Type yes to continue/.test(prompt)) quick.push(h("button", { class: "btn sm primary", onclick: () => { inp.value = "yes"; sendIt(); } }, "yes — I have read this"));
        if (/skip/i.test(prompt)) quick.push(h("button", { class: "btn sm quiet", onclick: () => { inp.value = "skip"; sendIt(); } }, "skip (sensible defaults)"));
        card.append(h("div", { class: "composer" }, inp, h("button", { class: "btn primary", onclick: sendIt }, "Send")), quick.length ? h("div", { class: "row" }, ...quick) : null);
        setTimeout(() => inp.focus(), 30);
      }
      askArea.append(card);
      setStatus("Waiting for your answer", false);
    }
    function escalationCard(ev) {
      const note = h("textarea", { class: "input", placeholder: "Optional guidance for the models, e.g. 'accept F3: the limit is fine' or a clarification" });
      const cap = h("input", { class: "input", type: "number", step: "1", min: "1", placeholder: "cap $", style: { width: "110px" } });
      return h("div", { class: "card alert" }, h("h2", null, `Stopped and asking you — stage ${ev.stage.replace("_", " ")}`), h("p", null, ev.reason),
        ev.evidence ? h("details", null, h("summary", { class: "muted" }, "Evidence"), h("pre", null, ev.evidence)) : null,
        ev.attempts && ev.attempts.length ? h("div", null, h("h3", null, "What was tried"), h("ul", null, ...ev.attempts.map((a) => h("li", null, a)))) : null,
        h("div", null, h("h3", null, "Recommended next step"), h("p", null, ev.recommendation)),
        h("p", { class: "hint" }, `Spent so far on this run: ${usd(ev.spent)}. Full details: ${ev.doc}`),
        h("div", { class: "row" }, h("div", { class: "grow" }, note), cap,
          h("button", { class: "btn primary", onclick: () => startSession("/api/sessions/resume", { run_id: ev.run_id, note: note.value, cap: cap.value ? Number(cap.value) : null, mock: !!s.snapshot.mock }).catch((e) => toast(e.message, true)) }, "Resume this run")));
    }
    function releaseCard(ev) {
      const est = ev.estimate || {};
      return h("div", { class: "card good" }, h("h2", null, `Agent ready: ${ev.name} v${ev.version}` + (ev.mock ? " (simulation)" : "")),
        h("dl", { class: "kv" }, h("dt", null, "Location"), h("dd", { class: "mono" }, ev.location), h("dt", null, "User guide"), h("dd", { class: "mono" }, ev.guide),
          h("dt", null, "Checks"), h("dd", null, (ev.checks || {}).counts || (ev.checks || {}).summary || ""), h("dt", null, "Network guard"), h("dd", null, ev.audit || ""),
          h("dt", null, "Cost"), h("dd", null, `${usd(ev.total_cost)}${est.expected ? ` (estimated ${usd(est.expected)}, range ${usd(est.low)} to ${usd(est.high)})` : ""}${ev.mock ? " — simulated figures, nothing was charged" : ""}`)),
        h("details", null, h("summary", { class: "muted" }, "First-time startup and the keys it needs"), h("pre", null, (ev.startup || "") + "\n\n" + (ev.keys || ""))),
        h("div", { class: "row" }, h("a", { class: "btn", href: `#/run/${ev.run_id}` }, "Open the run documents"), h("button", { class: "btn quiet", onclick: () => go("/plan") }, "Plan another agent")));
    }
    function specCard(ev) {
      const sp = ev.spec || {};
      const reqs = (sp.requirements || []);
      return h("div", { class: "card" }, h("h2", null, `Proposed agent: ${sp.name} v${sp.version}`), h("p", null, sp.summary),
        h("dl", { class: "kv" }, h("dt", null, "Package"), h("dd", { class: "mono" }, sp.package), h("dt", null, "Safety tier"), h("dd", null, `${sp.side_effect_tier} — ${["read-only / advisory", "reversible actions", "spends money or irreversible actions"][sp.side_effect_tier] || ""}`),
          h("dt", null, "Requirements"), h("dd", null, `${reqs.length} (each verified before release)`), sp.credentials && sp.credentials.length ? h("dt", null, "Keys needed") : null, sp.credentials && sp.credentials.length ? h("dd", null, sp.credentials.map((c) => c.name).join(", ")) : null,
          ev.upgrade_of ? h("dt", null, "Improves") : null, ev.upgrade_of ? h("dd", { class: "mono" }, ev.upgrade_of) : null, ev.path ? h("dt", null, "Saved as") : null, ev.path ? h("dd", { class: "mono small" }, ev.path) : null),
        h("details", null, h("summary", { class: "muted" }, "Every requirement"), h("ul", null, ...reqs.map((r) => h("li", null, h("b", null, r.id + " "), r.text, h("span", { class: "faint" }, ` [${r.verification}]`))))));
    }

    // ---- apply every event (replay history, then live)
    function apply(ev) {
      switch (ev.kind) {
        case "start": addSys(`${ev.label || "Session"} started${ev.mock ? " in simulation mode (no API calls, no charges)" : ""}.`); break;
        case "say": {
          const text = String(ev.text || "");
          if (!text.trim()) break;
          if (/^TRIUMVIRATE - planning conversation/.test(text) || /^Describe the agent you want/.test(text) || /^MOCK MODE:/.test(text)) { if (/^MOCK MODE/.test(text)) addSys(text.trim()); break; }
          if (/^Triumvirate> /.test(text.trimStart())) { addMsg("tri", text.trimStart().replace(/^Triumvirate> /, ""), "Triumvirate"); break; }
          if (/^\s*--- Stage \d:/.test(text)) { addLog(text.trim(), "stage"); break; }
          if (inBuild) {
            if (/ESCALATED TO YOU|AGENT READY/.test(text)) addLog(text.trim(), /ESCALATED/.test(text) ? "err" : "");
            else addLog(text.replace(/^\n+/, ""));
            break;
          }
          if (/ESTIMATED COST OF THIS BUILD|PROPOSED AGENT:|TOTAL COST OF PRODUCING|COST OF THIS RUN|WEEKLY USAGE BY MODEL/.test(text)) {
            transcript.append(h("details", { class: "msg mono", style: { padding: "8px 12px" } }, h("summary", { class: "muted", style: { fontFamily: "var(--font-body)", cursor: "pointer" } }, "Full text, as the command line shows it"), h("pre", { style: { margin: "8px 0 0", whiteSpace: "pre-wrap" } }, text.trim()))); scrollDown(); break;
          }
          addSys(text.trim()); break;
        }
        case "status": setStatus(ev.text, true); if (inBuild) addLog("… " + ev.text, "st"); break;
        case "advisors": setRoom(ev.convened, ev.reason);
          transcript.append(h("div", { class: "chip" + (ev.convened ? " council" : "") }, ev.convened ? h("span", { class: "dots" }, h("i", { class: "claude" }), h("i", { class: "gemini" }), h("i", { class: "chatgpt" })) : null, ev.convened ? `Council convened (${ev.reason})` : `Answered directly (${ev.reason})`)); scrollDown(); break;
        case "draft": { const changed = new Set(Object.keys(ev.draft || {}).filter((k) => JSON.stringify(ev.draft[k]) !== JSON.stringify(lastDraft[k]))); lastDraft = ev.draft || {}; renderDraft(lastDraft, changed); if (ev.ready) setStatus("The council has enough to write the specification. Finish when you are ready.", false); break; }
        case "cost": $("#conv-cost").textContent = usd(ev.conversation_usd); $("#conv-turns").textContent = `${ev.turns_with_council} / ${ev.turns_without_council}`; break;
        case "briefing": addMsg("tri", ev.text, "What I found in your files"); break;
        case "attachments": { const p = $("#attach-panel"); p.hidden = false; attachBox.textContent = ev.listing || ""; break; }
        case "questions": transcript.append(h("div", { class: "card" }, h("h2", null, "Before this becomes a binding contract"), h("ol", null, ...ev.items.map((q) => h("li", null, q.question, q.why ? h("span", { class: "faint" }, ` (${q.why})`) : null))))); scrollDown(); break;
        case "spec": transcript.append(specCard(ev)); scrollDown(); break;
        case "estimate": transcript.append(h("div", { class: "card" }, h("h2", null, "Estimated cost of this build"), estimateCard(ev, true))); scrollDown(); break;
        case "ask": renderAsk(ev); break;
        case "answered": askArea.innerHTML = ""; if (lastAskWasChat && ev.text && !/^\/(spec|cost|files|council|quick|help)/.test(ev.text)) addMsg("you", ev.text); else if (ev.text) transcript.append(h("div", { class: "chip", style: { alignSelf: "end" } }, `You: ${ev.text}`)); setStatus("Working…", true); break;
        case "run": inBuild = true; runCap = ev.run_cap || 0; buildPanel.hidden = false; buildPanel.parentNode.prepend(buildPanel); $("h1", head).textContent = `Building ${ev.name} v${ev.version || ""}`; setRunMeta(ev); setRing(ev.spent || 0, runCap); setTrack(ev.resumed_at ? STAGE_KEYS.indexOf(ev.resumed_at) : 0, "running"); addSys(`Build started: ${ev.name} v${ev.version} (run ${ev.run_id}). Progress is saved after every stage.`); break;
        case "stage": inBuild = true; buildPanel.hidden = false; runCap = ev.run_cap || runCap; setTrack(ev.status === "done" ? ev.index + 1 : ev.index, "running"); if (ev.status === "done" && ev.index === 6) setTrack(7, "done"); setRing(ev.cost_so_far || 0, runCap); if (ev.status === "running") setStatus(`Stage ${ev.index}: ${STAGE_NAMES[ev.index]} — ${STAGE_WHO[ev.index]}`, true); break;
        case "escalation": setTrack(STAGE_KEYS.indexOf(ev.stage), "failed"); setRing(ev.spent || 0, runCap); cards.prepend(escalationCard(ev)); setStatus("Stopped — your decision is needed", false); break;
        case "release": cards.prepend(releaseCard(ev)); setTrack(7, "done"); setRing(ev.total_cost || 0, runCap); setStatus("Released", false); break;
        case "backtest": addSys(ev.ok ? "Backtest passed." : "Backtest failed; see the lines above."); break;
        case "error": cards.prepend(h("div", { class: "card alert" }, h("h2", null, "The session failed"), h("p", null, ev.text), ev.trace ? h("details", null, h("summary", { class: "muted" }, "Technical details"), h("pre", null, ev.trace)) : null)); break;
        case "cancel": addSys(ev.text); break;
        case "end": {
          askArea.innerHTML = "";
          $("#s-status").textContent = ev.status; $("#s-status").className = `badge ${ev.status}`;
          cancelBtn.disabled = true;
          setStatus(ev.status === "done" ? "Finished" : ev.status === "cancelled" ? "Stopped" : "Ended with an error", false);
          if (!transcript.querySelector(".end-note")) transcript.append(h("div", { class: "chip end-note" }, `Session ${ev.status}. `, h("a", { href: "#/plan" }, "Plan another agent"), " · ", h("a", { href: "#/runs" }, "See all builds")));
          break;
        }
        default: break;
      }
    }
    for (const ev of s.events) apply(ev);
    const listener = (ev) => apply(ev);
    s.listeners.add(listener);
    const stop = () => { s.listeners.delete(listener); window.removeEventListener("hashchange", stop); };
    window.addEventListener("hashchange", stop);
    if (s.events.length === 0 && s.finished()) addSys("This session has no recorded events (the window that ran it may have been restarted).");
  }

  // ------------------------------------------------------------------ views: runs
  async function viewRuns() {
    const data = await GET("/api/runs");
    const page = h("div", { class: "page" });
    const filter = h("select", { class: "input", style: { width: "auto" } }, ...["all", "done", "escalated", "interrupted", "running"].map((v) => h("option", { value: v }, v === "all" ? "All statuses" : v)));
    const hideMock = h("input", { type: "checkbox" });
    const box = h("section", { class: "panel" });
    const render = () => {
      box.innerHTML = "";
      let runs = data.runs;
      if (filter.value !== "all") runs = runs.filter((r) => r.status === filter.value);
      if (hideMock.checked) runs = runs.filter((r) => !r.mock);
      box.append(runs.length ? runsTable(runs) : emptyState("Nothing here", "No builds match this filter."));
    };
    filter.addEventListener("change", render); hideMock.addEventListener("change", render);
    page.append(pageHead("Builds", `${data.runs.length} run folder(s). Click one to read its contract, review, verification and cost records, or to resume it.`, filter, h("label", { class: "switch" }, hideMock, h("span", null, "Hide simulations"))), box);
    render();
    main.append(page);
  }

  async function viewRun(args) {
    const id = args[0];
    const run = await GET(`/api/runs/${encodeURIComponent(id)}`);
    const st = run.state;
    const spec = st.spec || {};
    const page = h("div", { class: "page" });
    const canResume = ["escalated", "interrupted", "running"].includes(st.status);
    page.append(pageHead(`${spec.name || id} v${spec.version || ""}`, `Run ${run.run_id} · started ${when(st.created)}${st.upgrade ? " · an improved version of " + st.base_source : ""}`,
      h("span", { class: `badge ${st.status}` }, st.status), st.mock ? h("span", { class: "badge mock" }, "simulation") : null,
      h("button", { class: "btn quiet", onclick: () => go("/runs") }, "All builds")));
    const track = h("div", { class: "track" }, ...STAGE_NAMES.map((n, i) => h("div", { class: "node" + (run.stage_index > i || st.status === "done" ? " done" : run.stage_index === i ? (st.status === "escalated" ? " failed" : " active") : ""), "data-i": i }, h("i", null, String(i)), h("span", null, n), h("span", { class: "who faint" }, STAGE_WHO[i]))));
    const pct = st.run_cap ? Math.min(100, run.cost / st.run_cap * 100) : 0;
    const ring = h("div", { class: "ring" + (pct >= 95 ? " bad" : pct >= 75 ? " warn" : ""), style: { "--p": pct } }, h("div", null, h("span", { class: "num" }, usd(run.cost)), h("small", null, st.run_cap ? `of ${usd(st.run_cap)} cap` : "spent")));
    const meta = h("dl", { class: "kv" });
    const add = (k, v) => meta.append(h("dt", null, k), h("dd", null, v));
    if (st.estimate && st.estimate.expected) add("Estimated", `${usd(st.estimate.expected)} (range ${usd(st.estimate.low)} to ${usd(st.estimate.high)})`);
    add("Model calls", `${run.calls}${run.truncated_calls ? ` · ${run.truncated_calls} cut off at the output limit` : ""}`);
    if (st.release_dir) add("Released to", h("span", { class: "mono" }, st.release_dir));
    if (st.guide_path) add("User guide", h("span", { class: "mono" }, st.guide_path));
    const econ = run.economy || {};
    if (econ.advisor_turns || econ.advisor_turns_skipped || econ.json_repairs || econ.fix_contexts_trimmed) add("Economy", `${econ.advisor_turns} council turn(s), ${econ.advisor_turns_skipped} direct · ${econ.json_repairs} cheap repair(s) · ${econ.fix_contexts_trimmed} trimmed fix prompt(s)`);
    page.append(h("section", { class: "panel" }, track, h("div", { class: "grid-2", style: { marginTop: "16px", gridTemplateColumns: "180px 1fr" } }, ring, meta)));

    if (st.status === "escalated" && st.escalation) {
      const e = st.escalation;
      const note = h("textarea", { class: "input", placeholder: "Optional guidance for the models, e.g. 'accept F3: the limit is fine'" });
      const cap = h("input", { class: "input", type: "number", step: "1", min: "1", placeholder: "cap $", style: { width: "110px" } });
      page.append(h("div", { class: "card alert" }, h("h2", null, `Stopped and asking you — stage ${(e.stage || "").replace("_", " ")}`), h("p", null, e.reason),
        e.evidence ? h("details", null, h("summary", { class: "muted" }, "Evidence"), h("pre", null, e.evidence)) : null,
        h("div", null, h("h3", null, "Recommended next step"), h("p", null, e.recommendation)),
        h("div", { class: "row" }, h("div", { class: "grow" }, note), cap, h("button", { class: "btn primary", onclick: () => startSession("/api/sessions/resume", { run_id: run.run_id, note: note.value, cap: cap.value ? Number(cap.value) : null, mock: !!st.mock }).catch((er) => toast(er.message, true)) }, "Resume this run"))));
    } else if (canResume) {
      page.append(h("div", { class: "card" }, h("h2", null, "This run can be continued"), h("p", { class: "muted" }, `It stopped at stage "${(st.stage || "").replace("_", " ")}". Resuming asks the models again only for work that was not finished; nothing already paid for is paid for again.`),
        h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => startSession("/api/sessions/resume", { run_id: run.run_id, note: "", cap: null, mock: !!st.mock }).catch((er) => toast(er.message, true)) }, "Resume this run"))));
    }

    const byStage = Object.entries(run.by_stage).map(([k, v]) => h("tr", null, h("td", null, k.replace("_", " ")), h("td", { class: "num" }, usd(v))));
    const byModel = Object.entries(run.by_model).sort((a, b) => b[1] - a[1]).map(([k, v]) => h("tr", null, h("td", null, h("span", { class: `vendor ${providerOf(k, overviewCache && overviewCache.roles)}` }, k)), h("td", { class: "num" }, usd(v))));
    page.append(h("div", { class: "grid-2" }, h("section", { class: "panel" }, h("h2", null, "Cost by stage"), h("table", { class: "table" }, h("tbody", null, ...byStage))), h("section", { class: "panel" }, h("h2", null, "Cost by model"), h("table", { class: "table" }, h("tbody", null, ...byModel)))));

    // documents
    const tabs = h("div", { class: "tabs", role: "tablist" });
    const viewer = h("div", { class: "doc" });
    const order = ["ESCALATION.md", "CONTRACT.md", "EVAL_PLAN.md", "DESIGN.md", "REVIEW.md", "VERIFICATION.md", "COST_REPORT.txt", "RELEASE_MANIFEST.json", "conversation.json", "state.json"];
    const docs = [...run.docs].sort((a, b) => (order.indexOf(a) + 1 || 50) - (order.indexOf(b) + 1 || 50));
    async function open(name) {
      tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", b.textContent === name ? "true" : "false"));
      viewer.innerHTML = "Loading…";
      try {
        const d = await GET(`/api/runs/${encodeURIComponent(id)}/doc?name=${encodeURIComponent(name)}`);
        viewer.innerHTML = "";
        if (name.endsWith(".md")) viewer.innerHTML = markdown(d.text);
        else viewer.append(h("pre", null, d.text));
        if (d.truncated) viewer.append(h("p", { class: "hint" }, "Shortened for display; the full file is in the run folder."));
      } catch (e) { viewer.textContent = e.message; }
    }
    for (const d of docs) tabs.append(h("button", { role: "tab", "aria-selected": "false", onclick: () => open(d) }, d));
    page.append(h("section", { class: "panel" }, h("h2", null, "Records"), docs.length ? tabs : h("p", { class: "muted" }, "No documents yet."), h("div", { style: { height: "10px" } }), viewer));
    if (docs.length) open(docs[0]);
    main.append(page);
  }

  // ------------------------------------------------------------------ views: usage
  async function viewUsage() {
    const u = await GET("/api/usage");
    const roles = overviewCache ? overviewCache.roles : (await GET("/api/overview")).roles;
    const page = h("div", { class: "page" });
    page.append(pageHead("Spending", `All-time through Triumvirate: ${usd(u.all_time)} across ${u.sessions_total != null ? u.sessions_total : u.by_run.length} session(s) · prompt caching saved about ${usd(u.cache_savings)}.`));
    const weekly = h("section", { class: "panel" }, h("h2", null, `This week (from ${when(u.week_start).split(",")[0]}) · caps ${u.weekly_enforced ? "enforced" : "not enforced"}`),
      ...u.weekly.map((w) => { const pct = w.limit ? Math.min(100, w.spent / w.limit * 100) : 0; return h("div", { class: "meter-row", style: { marginBottom: "8px" } }, h("span", { class: `vendor ${providerOf(w.model, roles)}` }, w.model), h("span", { class: "num small" }, `${usd(w.spent)} of ${w.limit != null ? usd(w.limit) : "no cap"}`), h("div", { class: "meter" }, h("i", { class: pct >= 100 ? "bad" : pct >= 80 ? "warn" : "", style: { width: pct + "%" } }))); }));
    const e = u.economy || {};
    const econ = h("section", { class: "panel" }, h("h2", null, "What the economy measures did"),
      h("dl", { class: "kv" }, h("dt", null, "Council turns"), h("dd", null, `${e.advisor_turns} convened all three advisors; ${e.advisor_turns_skipped} answered directly (three top-tier calls saved each)`),
        h("dt", null, "Cheap repairs"), h("dd", null, `${e.json_repairs} malformed answer(s) repaired instead of re-running the expensive call`),
        h("dt", null, "Trimmed fix prompts"), h("dd", null, `${e.fix_contexts_trimmed} time(s) files outside the budget were sent as signatures only`),
        h("dt", null, "Cache savings"), h("dd", null, usd(u.cache_savings))));
    page.append(h("div", { class: "grid-2" }, weekly, econ));
    const t = h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Model"), h("th", { class: "num" }, "Calls"), h("th", { class: "num" }, "Input tokens"), h("th", { class: "num" }, "of which cached"), h("th", { class: "num" }, "Output tokens"), h("th", { class: "num" }, "Cost"))),
      h("tbody", null, ...u.by_model.map((m) => h("tr", null, h("td", null, h("span", { class: `vendor ${providerOf(m.model, roles)}` }, m.model)), h("td", { class: "num" }, fmtInt(m.calls)), h("td", { class: "num" }, fmtInt(m.input)), h("td", { class: "num" }, fmtInt(m.cached)), h("td", { class: "num" }, fmtInt(m.output)), h("td", { class: "num" }, usd(m.cost))))));
    page.append(h("section", { class: "panel" }, h("h2", null, "All time, by model"), u.by_model.length ? t : emptyState("No spending recorded", "Real model calls appear here; simulations are kept separately.")));
    const r = h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Session"), h("th", { class: "num" }, "Calls"), h("th", null, "Last call"), h("th", { class: "num" }, "Cost"))),
      h("tbody", null, ...u.by_run.map((x) => h("tr", { class: "clickable", onclick: () => go(`/run/${x.run_id}`) }, h("td", { class: "mono small" }, x.run_id), h("td", { class: "num" }, fmtInt(x.calls)), h("td", { class: "muted small" }, when(x.last)), h("td", { class: "num" }, usd(x.cost))))));
    page.append(h("section", { class: "panel" }, h("h2", null, "Recent sessions"), u.by_run.length ? r : h("p", { class: "muted" }, "Nothing yet.")));
    page.append(h("p", { class: "hint" }, "These are Triumvirate's own records. Actual billing is on each vendor's dashboard: console.anthropic.com/usage, platform.openai.com/usage, aistudio.google.com."));
    main.append(page);
  }

  // ------------------------------------------------------------------ views: learn
  async function viewLearn() {
    const l = await GET("/api/learn");
    const page = h("div", { class: "page" });
    page.append(pageHead("Lessons and self-improvement", "After each real build a low-cost model turns the review findings and debugging causes into short lessons that future builds receive. Statistics record which model did which job and how it went."));
    const lessons = h("section", { class: "panel" }, h("h2", null, `Lessons (${l.lessons.length})`),
      l.lessons.length ? h("div", null, ...l.lessons.map((x) => h("div", { class: "lesson" }, h("span", { class: "num" }, `${x.count || 1}×`), h("span", null, x.text)))) : emptyState("No lessons yet", "They appear after the first real build that had review findings or debugging." + (l.lessons_mock ? ` (${l.lessons_mock} from simulations are kept apart.)` : "")));
    const rows = [];
    for (const [role, models] of Object.entries(l.routing || {})) for (const [model, s] of Object.entries(models)) rows.push(h("tr", null, h("td", null, role), h("td", null, h("span", { class: `vendor ${providerOf(model, overviewCache && overviewCache.roles)}` }, model)), h("td", { class: "num" }, `${s.successes}/${s.runs}`), h("td", { class: "num" }, role === "builder" ? `${s.first_pass}/${s.runs}` : "—"), h("td", { class: "num" }, String(s.rounds)), h("td", { class: "num" }, usd(s.cost))));
    const stats = h("section", { class: "panel" }, h("h2", null, `Routing statistics (${l.runs_recorded} build(s) recorded)`),
      rows.length ? h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Job"), h("th", null, "Model"), h("th", { class: "num" }, "Released"), h("th", { class: "num" }, "First pass"), h("th", { class: "num" }, "Rounds"), h("th", { class: "num" }, "Cost"))), h("tbody", null, ...rows)) : h("p", { class: "muted" }, "No real builds recorded yet."),
      h("div", { style: { marginTop: "12px" } }, h("h3", null, "Suggestions"), h("ul", null, ...l.suggestions.map((x) => h("li", null, x)))));
    const ov = l.overrides || { active: [], history: [] };
    const overrides = h("section", { class: "panel" }, h("h2", null, "Measured changes"),
      h("p", { class: "muted small" }, `"improve auto" builds the benchmark agents with the current setup and with each candidate below, and adopts a candidate only when it scores at least ${l.adopt_margin} better. It is a paid session capped at ${usd(l.improve_cap)}, so it runs from the command line: open a command window in the Triumvirate folder and type  python -m triumvirate improve auto`),
      h("dl", { class: "kv", style: { marginTop: "10px" } }, h("dt", null, "Candidates"), h("dd", null, (l.candidates || []).join(" · ") || "none"), h("dt", null, "Adopted"), h("dd", null, ov.active.length ? ov.active.join(", ") : "none")),
      ov.active.length ? h("div", { class: "row", style: { marginTop: "10px" } }, h("button", { class: "btn", onclick: () => { if (confirm(`Undo the last adopted change (${ov.active[ov.active.length - 1]})?`)) startSession("/api/sessions/rollback", {}).catch((e) => toast(e.message, true)); } }, "Undo the last adopted change")) : null,
      ov.history.length ? h("details", { style: { marginTop: "10px" } }, h("summary", { class: "muted" }, "History"), h("ul", null, ...ov.history.slice(-20).map((x) => h("li", null, `${x.time} ${x.action} ${x.override}`)))) : null);
    const cal = h("section", { class: "panel" }, h("h2", null, "Estimate accuracy"), h("p", null, l.calibration_summary),
      l.calibration.length ? h("table", { class: "table", style: { marginTop: "10px" } }, h("thead", null, h("tr", null, h("th", null, "Run"), h("th", { class: "num" }, "Estimated"), h("th", { class: "num" }, "Actual"), h("th", { class: "num" }, "Ratio"))), h("tbody", null, ...l.calibration.map((c) => h("tr", null, h("td", { class: "mono small" }, c.run_id), h("td", { class: "num" }, usd(c.expected)), h("td", { class: "num" }, usd(c.actual)), h("td", { class: "num" }, `${c.ratio}×`))))) : null);
    page.append(h("div", { class: "grid-2" }, lessons, stats), h("div", { class: "grid-2" }, overrides, cal));
    main.append(page);
  }

  // ------------------------------------------------------------------ views: settings
  async function viewSettings() {
    const s = await GET("/api/settings");
    const page = h("div", { class: "page" });
    page.append(pageHead("Settings", "Read-only here so a typo can never break the settings file. Edit the file itself to change a model, a cap or a limit; every new conversation or build picks the change up without restarting this window.",
      h("span", { class: "mono small muted" }, s.path), h("button", { class: "btn", onclick: () => POST("/api/settings/open").then((r) => toast(r.opened ? "Opened in your editor." : r.note || r.path)).catch((e) => toast(e.message, true)) }, "Open the settings file")));
    if (s.warnings && s.warnings.length) page.append(h("div", { class: "notice" }, ...s.warnings.map((w) => h("div", null, w))));
    const roles = h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Job"), h("th", null, "Model"), h("th", null, "Escalates to"), h("th", null, "Effort"), h("th", { class: "num" }, "Output cap"))),
      h("tbody", null, ...s.roles.map((r) => h("tr", null, h("td", null, r.role.replace(/_/g, " ")), h("td", null, h("span", { class: `vendor ${r.provider}` }, r.model)), h("td", { class: "muted" }, r.escalation_model || "—"), h("td", null, r.effort || "vendor default"), h("td", { class: "num" }, fmtInt(r.max_output_tokens))))));
    page.append(h("section", { class: "panel" }, h("h2", null, "Who does what"), h("p", { class: "muted small", style: { marginBottom: "10px" } }, "Rule enforced in code: no model family reviews its own work. The three council seats, the synthesizer and the specification writer use each vendor's most capable model; the triage and repair jobs use the cheapest."), roles));
    const kv = (obj) => h("dl", { class: "kv" }, ...Object.entries(obj || {}).flatMap(([k, v]) => [h("dt", null, k.replace(/_/g, " ")), h("dd", null, typeof v === "number" && /usd|cap|limit|over/.test(k) ? usd(v) : Array.isArray(v) ? v.join(", ") : String(v))]));
    const weekly = h("table", { class: "table" }, h("tbody", null, ...Object.entries(s.weekly_limits).map(([m, v]) => h("tr", null, h("td", null, h("span", { class: `vendor ${providerOf(m, s.roles)}` }, m)), h("td", { class: "num" }, usd(v))))));
    page.append(h("div", { class: "grid-3" },
      h("section", { class: "panel" }, h("h2", null, "Budget caps"), kv(s.budget), h("h3", { style: { marginTop: "14px" } }, "Weekly caps per model"), h("p", { class: "muted small" }, `reset ${s.weekly.reset_day || "monday"} · ${s.weekly.enforce === false ? "not enforced" : "enforced"}`), weekly),
      h("section", { class: "panel" }, h("h2", null, "Conversation"), kv(s.conversation), h("h3", { style: { marginTop: "14px" } }, "Loops"), kv(s.loops)),
      h("section", { class: "panel" }, h("h2", null, "Sandbox"), kv(s.sandbox), h("h3", { style: { marginTop: "14px" } }, "Build"), kv(s.build), h("h3", { style: { marginTop: "14px" } }, "Attachments"), kv(s.attachments))));
    const pricing = h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Model"), h("th", { class: "num" }, "Input / 1M"), h("th", { class: "num" }, "Output / 1M"), h("th", { class: "num" }, "Cached input"), h("th", { class: "num" }, "Cache write"))),
      h("tbody", null, ...Object.entries(s.pricing).map(([m, p]) => h("tr", null, h("td", null, h("span", { class: `vendor ${providerOf(m, s.roles)}` }, m)), h("td", { class: "num" }, usd(p.input)), h("td", { class: "num" }, usd(p.output)), h("td", { class: "num" }, usd(p.cached_input)), h("td", { class: "num" }, usd(p.cache_write))))));
    page.append(h("div", { class: "grid-2" }, h("section", { class: "panel" }, h("h2", null, "Prices (USD per 1M tokens, base rate)"), pricing), h("section", { class: "panel" }, h("h2", null, "Folders"), kv(s.paths))));
    main.append(page);
  }

  // ------------------------------------------------------------------ boot
  if (!TOKEN) {
    main.append(h("div", { class: "page" }, h("div", { class: "card alert" }, h("h2", null, "Open the interface from the Triumvirate window"), h("p", null, "This page needs the address that the Triumvirate window printed (it contains a one-time key). Double-click start_triumvirate_ui.bat and use the address it shows."))));
  } else {
    GET("/api/overview").then((ov) => { overviewCache = ov; $("#brand-version").textContent = "v" + ov.version; seedSessions(ov.sessions); }).catch(() => {});
    route();
  }
})();
