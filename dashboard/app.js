/* WHIPO design audit dashboard – vanilla JS, no dependencies, local only. */
"use strict";

const S = {
  report: null, runs: [], status: null, lastRun: undefined, tab: "overview",
  f: { q: "", side: "", platform: "", category: "", severity: "", show: "open", group: "" },
  c: { view: "client", q: "" },
  h: { dev: "", show: "pending" },
  sel: { pairs: "", findings: "", comments: "", handoff: "" },
  prompts: new Map(),
  p: { side: "", status: "" },
  limit: 80,
};

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SEV = { high: ["High", "▲"], medium: ["Medium", "●"], low: ["Low", "○"], info: ["Info", "i"] };
const PSTATUS = { match: ["Match", "✓"], partial: ["Partial", "◐"], mismatch: ["Mismatch", "✕"],
  "missing-app": ["No app version", "!"], "missing-web": ["No web version", "!"] };
const TSTATUS = { "waiting-on-team": ["Waiting on design team", "sev-medium"], "team-says-done": ["Designer says done – confirm & resolve", "st-partial"],
  "waiting-on-client": ["Waiting on client", "sev-info"], resolved: ["Resolved", "st-match"] };
const PAGE_LABEL = { "provider-web": "Provider web", "provider-app": "Provider app", "seeker-web": "Seeker web", "seeker-app": "Seeker app" };

/* ---------------------------------------------------------------- data */
async function api(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}
async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Whipo-Dashboard": "1" },
    body: JSON.stringify(body || {}) });
  return { ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) };
}
async function loadAll() {
  try {
    [S.report, S.runs] = await Promise.all([api("/api/report"), api("/api/runs")]);
    S.prompts.clear();
  } catch (e) {
    S.report = { empty: true, error: String(e) };
  }
  render();
}
async function poll() {
  try {
    S.status = await api("/api/status");
    renderRunState();
    if (S.status.latest_run !== S.lastRun) {
      const first = S.lastRun === undefined;
      S.lastRun = S.status.latest_run;
      await loadAll();
      if (!first) toast("Dashboard updated with the latest run");
    }
  } catch (e) {
    $("#runstate").textContent = "Server not reachable";
  }
  setTimeout(poll, S.status && S.status.running ? 2500 : 10000);
}

/* ---------------------------------------------------------------- helpers */
const sevChip = (s) => `<span class="chip sev-${s}"><span class="ic" aria-hidden="true">${SEV[s]?.[1] || ""}</span>${SEV[s]?.[0] || s}</span>`;
const pairChip = (s) => `<span class="chip st-${s}"><span class="ic" aria-hidden="true">${PSTATUS[s]?.[1] || ""}</span>${PSTATUS[s]?.[0] || s}</span>`;
const platChip = (p) => `<span class="chip plat ${p}">${p === "web" ? "Web" : p === "app" ? "App" : esc(p)}</span>`;
const catLabel = (c) => (S.report?.categories || {})[c] || c;
const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);
function meter(v, label) {
  if (v == null) return `<span class="meter"><span class="val faint">–</span></span>`;
  return `<span class="meter" title="${esc(label)} ${pct(v)}"><span class="track"><span class="fill" style="width:${Math.round(v * 100)}%"></span></span><span class="val">${pct(v)}</span></span>`;
}
function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  const d = Math.round(s / 86400);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}
function refLink(r) {
  if (!r) return "";
  return `<a class="ref" href="${esc(r.link)}" target="_blank" rel="noopener" title="${esc(r.section)} › ${esc(r.name)}">${platChip(r.platform)}<span class="n">${esc(r.name)}</span></a>`;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), 2600);
}
function nodeLink(id, label) {
  if (!id || !S.report?.file?.key) return esc(label);
  return `<a href="https://www.figma.com/design/${esc(S.report.file.key)}?node-id=${esc(String(id).replace(":", "-"))}" target="_blank" rel="noopener">${esc(label)}</a>`;
}
const HIDDEN_KEYS = new Set(["node", "fid", "moves", "web_color", "app_color", "web_weight", "app_weight", "web_bg", "app_bg"]);
const isHidden = (k) => HIDDEN_KEYS.has(k) || k.endsWith("_node");
function itemsTable(items) {
  if (!items || !items.length) return "";
  const keys = [];
  for (const it of items) for (const k of Object.keys(it)) if (!isHidden(k) && !keys.includes(k)) keys.push(k);
  const head = keys.map((k) => `<th>${esc(k.replace(/_/g, " "))}</th>`).join("");
  const rows = items.map((it) => "<tr>" + keys.map((k) => {
    let v = it[k];
    if (Array.isArray(v)) v = v.join(", ");
    else if (v && typeof v === "object") v = Object.entries(v).map(([a, b]) => `${a}=${b}`).join(", ");
    let cell = esc(v ?? "");
    const nid = it[k + "_node"] || (k === "text" ? it.node : null);
    if (nid && v) cell = nodeLink(nid, v);
    if (k === "kind" || k === "side" || k === "role" || k === "status") cell = `<span class="chip">${esc(v)}</span>`;
    return `<td>${cell}</td>`;
  }).join("") + "</tr>").join("");
  return `<div class="items"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
}
/* ---------------------------------------------------------------- side-by-side differences */
const HEX = /^#[0-9A-Fa-f]{6}$/;
const q = (t, n = 90) => { t = String(t ?? ""); return `“${esc(t.length > n ? t.slice(0, n - 1) + "…" : t)}”`; };
const plat = (p) => (p === "web" ? "web" : "app");

// word-level diff (LCS); returns [htmlA, htmlB] with removed / added words marked
function wordDiff(a, b) {
  const A = String(a ?? "").match(/\S+/g) || [], B = String(b ?? "").match(/\S+/g) || [];
  if (A.length * B.length > 6400) return [esc(a), esc(b)];
  const L = Array.from({ length: A.length + 1 }, () => new Uint16Array(B.length + 1));
  for (let i = A.length - 1; i >= 0; i--) for (let j = B.length - 1; j >= 0; j--)
    L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const ka = new Set(), kb = new Set();
  for (let i = 0, j = 0; i < A.length && j < B.length;) {
    if (A[i] === B[j]) { ka.add(i++); kb.add(j++); } else if (L[i + 1][j] >= L[i][j + 1]) i++; else j++;
  }
  const mark = (W, keep, cls) => W.map((w, i) => keep.has(i) ? esc(w) : `<mark class="${cls}">${esc(w)}</mark>`).join(" ");
  return [mark(A, ka, "del"), mark(B, kb, "ins")];
}
function pane(side, body, opts = {}) {
  const label = opts.label || "";
  return `<div class="pane ${side} ${opts.missing ? "missing" : ""}"><div class="pane-h">${platChip(side)}${label ? `<span>${esc(label)}</span>` : ""}
    ${opts.newer ? `<span class="chip newer" title="This side changed most recently">newer</span>` : ""}</div>
    <div class="pane-b">${body}</div>${opts.foot ? `<div class="pane-f faint">${opts.foot}</div>` : ""}</div>`;
}
function cmpCard(say, left, right, meta) {
  return `<div class="cmp"><p class="say">${say}</p><div class="cmp-grid">${left}${right}</div>${meta ? `<div class="cmp-meta faint">${meta}</div>` : ""}</div>`;
}
const linked = (id, html) => (id ? nodeLinkHtml(id, html) : html);
function nodeLinkHtml(id, html) {
  if (!S.report?.file?.key) return html;
  return `<a href="https://www.figma.com/design/${esc(S.report.file.key)}?node-id=${esc(String(id).replace(":", "-"))}" target="_blank" rel="noopener" title="Open in Figma">${html}</a>`;
}
function seenMeta(it) {
  const bits = [];
  if (it.screens > 1) bits.push(`on ${it.screens} screen pairs`);
  if (it["first seen in"]) bits.push(`first in ${esc(it["first seen in"])}`);
  if (it.latest) bits.push(`${it.latest} looks newer – update ${it.latest === "web" ? "app" : "web"} to match`);
  if (it.meaning) bits.push(`local LLM: ${it.meaning === "same" ? "same meaning" : "different meaning"}${it.note ? ` (${esc(it.note)})` : ""}`);
  return bits.join(" · ");
}
function styleSample(text, color, weight, bg) {
  const st = [HEX.test(color || "") ? `color:${color}` : "", weight ? `font-weight:${Number(weight) || 400}` : "",
    HEX.test(bg || "") ? `background:${bg}` : ""].filter(Boolean).join(";");
  return `<span class="sample" style="${st}">${esc(text)}</span>`;
}
const toSentenceCase = (t) => String(t).split(/(\s+)/).map((w, i) => (i === 0 || /^\s+$/.test(w) || (w.length > 1 && w === w.toUpperCase()) ? w : w.toLowerCase())).join("");

const COMPARE = {
  copy: (f) => f.items.map((it) => {
    const [a, b] = wordDiff(it.web, it.app);
    const what = { case: "Capitalisation differs", punctuation: "Punctuation differs", typo: "Possible typo", plural: "Singular vs plural",
      "required marker": "Required-field marker differs" }[it.kind] || "Wording differs";
    return cmpCard(`${what}: on <b>web</b> it says ${q(it.web)}, but on <b>app</b> it says ${q(it.app)}.`,
      pane("web", linked(it.web_node, a), { newer: it.latest === "web" }), pane("app", linked(it.app_node, b), { newer: it.latest === "app" }), seenMeta(it));
  }),
  content: (f) => f.items.map((it) => {
    const has = it.side === "web only" ? "web" : "app", lacks = has === "web" ? "app" : "web";
    const shown = pane(has, linked(it.node, esc(it.text)), { newer: it.latest === has });
    const gap = pane(lacks, `<span class="faint">Not on any ${lacks} screen in this section</span>`, { missing: true });
    return cmpCard(`On <b>${has}</b> the screen shows ${q(it.text)}, but <b>${lacks}</b> doesn't show it anywhere in this section.`,
      has === "web" ? shown : gap, has === "web" ? gap : shown, seenMeta(it));
  }),
  component: (f) => f.items.map((it) => {
    const say = {
      variant: `${q(it.text, 50)} uses the same component on both, but in a different variant: <b>web</b> ${esc(it.web)}, <b>app</b> ${esc(it.app)}.`,
      version: `${q(it.text, 50)} is built with <b>${esc(it.web)}</b> on web, but <b>${esc(it.app)}</b> on app – a different version of the component.`,
      "control type": `${q(it.text, 50)} is <b>${esc(it.web)}</b> on web, but <b>${esc(it.app)}</b> on app.`,
      detached: `${q(it.text, 50)} is <b>${esc(it.web)}</b> on web, but <b>${esc(it.app)}</b> on app.`,
    }[it.kind] || `${q(it.text, 50)}: web ${esc(it.web)}, app ${esc(it.app)}.`;
    const body = (comp) => `<div class="sample-label">${esc(it.text)}</div><div class="comp">${esc(comp)}</div>`;
    return cmpCard(say, pane("web", linked(it.web_node, body(it.web)), { newer: it.latest === "web" }),
      pane("app", linked(it.app_node, body(it.app)), { newer: it.latest === "app" }), seenMeta(it));
  }),
  style: (f) => f.items.map((it) => {
    const d = it.diff || "", c = d.match(/text (#\w{6}) vs (#\w{6})/), w = d.match(/weight (\d+) vs (\d+)/), g = d.match(/background (#\w{6}) vs (#\w{6})/);
    const wc = it.web_color || c?.[1], ac = it.app_color || c?.[2], ww = it.web_weight || w?.[1], aw = it.app_weight || w?.[2];
    const parts = [];
    if (c) parts.push(`text colour <b>${esc(c[1])}</b> on web but <b>${esc(c[2])}</b> on app`);
    if (w) parts.push(`weight <b>${esc(w[1])}</b> on web but <b>${esc(w[2])}</b> on app`);
    if (g) parts.push(`background <b>${esc(g[1])}</b> on web but <b>${esc(g[2])}</b> on app`);
    const sw = (hex) => (HEX.test(hex || "") ? `<span class="swatch" style="background:${hex}"></span>${esc(hex)}` : "");
    return cmpCard(`${q(it.text, 50)} has ${parts.join(", ") || esc(d)}.`,
      pane("web", linked(it.web_node, styleSample(it.text, wc, ww, g?.[1])), { newer: it.latest === "web", foot: [sw(wc), ww ? `weight ${esc(ww)}` : ""].filter(Boolean).join(" · ") }),
      pane("app", linked(it.app_node, styleSample(it.text, ac, aw, g?.[2])), { newer: it.latest === "app", foot: [sw(ac), aw ? `weight ${esc(aw)}` : ""].filter(Boolean).join(" · ") }),
      seenMeta(it));
  }),
  placement: (f) => f.items.map((it) => {
    if (!it.moves) return null;
    const list = (key) => `<ol class="order">${[...it.moves].sort((x, y) => x[key] - y[key]).map((m) => `<li value="${m[key]}">${esc(m.text)}</li>`).join("")}</ol>`;
    return cmpCard(`In ${q(it.screens, 120)} ${esc(it.moved)} shared elements are in a different order. On <b>web</b> ${q(it.moves[0].text, 40)} is #${it.moves[0].web}, but on <b>app</b> it is #${it.moves[0].app}.`,
      pane("web", list("web"), { label: "Web order" }), pane("app", list("app"), { label: "App order" }));
  }),
  "missing-frame": (f) => {
    const lacks = f.missing_platform, has = lacks === "app" ? "web" : "app";
    return f.items.map((it) => {
      const ck = Object.keys(it).find((k) => k.startsWith("closest") && !k.endsWith("_node"));
      const closest = ck ? it[ck] : "", cnode = ck ? it[ck + "_node"] : null;
      const shown = pane(has, linked(it.screen_node, esc(it.screen)));
      const gap = pane(lacks, `<span class="faint">No matching ${lacks} screen</span>`, { missing: true,
        foot: closest ? `closest: ${linked(cnode, esc(closest))}${it.match ? ` (${esc(it.match)})` : ""}` : "" });
      const say = it.match === "variant of a paired screen"
        ? `<b>${has}</b> has the state ${q(it.screen, 80)}, but <b>${lacks}</b> only has the base screen ${q(closest, 60)}.`
        : `<b>${has}</b> has ${q(it.screen, 80)}, but <b>${lacks}</b> has no matching screen${closest ? ` (closest: ${q(closest, 60)})` : ""}.`;
      return cmpCard(say, has === "web" ? shown : gap, has === "web" ? gap : shown);
    });
  },
  "flow-order": (f) => f.items.map((it) => cmpCard(
    `${q(it.web, 70)} is step <b>${esc(it.web_step)}</b> of the flow on web, but step <b>${esc(it.app_step)}</b> on app.`,
    pane("web", `<b>Step ${esc(it.web_step)}</b> · ${esc(it.web)}`), pane("app", `<b>Step ${esc(it.app_step)}</b> · ${esc(it.app)}`))),
  consistency: (f) => {
    const p = (f.platforms || [])[0] || "web";
    if (f.items[0]?.["old component"] !== undefined) {
      const newer = (f.title.match(/instead of “(.+?)”/) || [])[1] || "the newer component";
      return f.items.map((it) => cmpCard(
        `Most of ${p} uses <b>${esc(newer)}</b>, but ${q(it.section, 70)} still uses <b>${esc(it["old component"])}</b> on ${esc(it.screens)} screen${it.screens === 1 ? "" : "s"}.`,
        pane(p, `<div class="comp">${esc(newer)}</div>`, { label: "Most screens" }),
        pane(p, linked(it.example_node, `<div class="comp">${esc(it["old component"])}</div><div class="faint">${esc(it.example)}</div>`), { label: it.section })));
    }
    const dom = f.items.find((x) => x.role === "most screens");
    if (!dom) return null;
    const label = (f.title.match(/“(.+?)”/) || [])[1] || "";
    return f.items.filter((x) => x !== dom).map((it) => cmpCard(
      `Most ${p} screens build ${q(label, 50)} as <b>${esc(dom.treatment)}</b>, but ${q(it.screens, 70)} uses <b>${esc(it.treatment)}</b> (${esc(it.role)}).`,
      pane(p, `<div class="sample-label">${esc(label)}</div><div class="comp">${esc(dom.treatment)}</div>`, { label: `Most screens (${dom.count})` }),
      pane(p, linked(it.screens_node, `<div class="sample-label">${esc(label)}</div><div class="comp">${esc(it.treatment)}</div>`), { label: it.screens, foot: esc(it.section || "") })));
  },
  rule: (f) => {
    const p = (f.platforms || [])[0] || "web";
    if (f.rule === "sentence-case") return f.items.map((it) => cmpCard(
      `${q(it.text, 60)} should be sentence case: ${q(toSentenceCase(it.text), 60)}.`,
      pane(p, linked(it.example_node, esc(it.text)), { label: "Found", foot: `${esc(it.screens)} screen${it.screens === 1 ? "" : "s"} · e.g. ${esc(it.example)}` }),
      pane(p, esc(toSentenceCase(it.text)), { label: "Expected" })));
    if (!f.expected) return null;
    return f.items.map((it) => {
      const found = it.found || it.form || "";
      const ip = it.page ? (String(it.page).endsWith("web") ? "web" : "app") : p;
      return cmpCard(`${q(it.frame || it.screen || "A screen", 70)} says ${q(found || it.text, 60)}, but the rule says ${q(f.expected, 60)}.`,
        pane(ip, esc(it.text || found), { label: "Found" }), pane(ip, esc(f.expected), { label: "Rule" }));
    });
  },
};

function compareView(f) {
  const items = f.items || [];
  if (!items.length) return "";
  const fn = COMPARE[f.category];
  let cards = null;
  try { cards = fn ? fn(f) : null; } catch (e) { console.warn("compare view", e); cards = null; }
  if (!cards || !cards.length || cards.some((c) => c == null)) return itemsTable(items);
  const shown = cards.slice(0, 60).join("");
  const more = cards.length > 60 ? `<p class="faint">${cards.length - 60} more – see the table below.</p>` : "";
  return `<div class="cmp-list">${shown}</div>${more}<details class="as-table"><summary class="muted">Show as table</summary>${itemsTable(items)}</details>`;
}

function setQuery(tab, params) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  location.hash = `#/${tab}${q ? "?" + q : ""}`;
}

/* ---------------------------------------------------------------- shell */
function renderRunState() {
  const st = S.status || {};
  const btn = $("#runbtn");
  btn.disabled = !!st.running;
  btn.textContent = st.running ? "Running…" : "Run audit now";
  const run = S.report?.run;
  let txt = "";
  if (st.running) {
    const last = (st.log || []).slice(-1)[0] || "starting";
    txt = `<span class="dot" aria-hidden="true"></span>${esc(last.replace(/^\d\d:\d\d:\d\d\s*/, ""))}`;
  } else if (run?.finished_at) {
    txt = `Last run ${esc(ago(run.finished_at))} · ${esc(run.mode)}${run.fetched ? "" : " (no new design version)"}`;
    if (st.next_run_at) txt += ` · next ${esc(fmtDate(st.next_run_at))}`;
  }
  $("#runstate").innerHTML = txt;
}

function renderBanners() {
  const out = [];
  const r = S.report || {};
  for (const w of r.run?.warnings || []) out.push(`<div class="banner warn"><b>Note</b><span>${esc(w)}</span></div>`);
  if (S.status?.last_error) out.push(`<div class="banner err"><b>Last run failed</b><span>${esc(S.status.last_error)}</span></div>`);
  $("#banners").innerHTML = out.join("");
  const f = r.file || {};
  $("#fileline").textContent = f.name
    ? `${f.name} · design version ${f.version || "?"} · last edited ${fmtDate(f.last_modified)} · read-only`
    : "Web ↔ app consistency · read-only";
}

function renderTabs() {
  const s = S.report?.summary || {};
  const counts = { findings: s.findings_open, comments: s.client_comments_unresolved, handoff: s.changes_pending_ack,
    pairs: (s.pairs_total || 0) - ((s.pairs_by_status || {}).match || 0) };
  document.querySelectorAll(".tabs a").forEach((a) => {
    const t = a.dataset.tab;
    a.setAttribute("aria-selected", String(t === S.tab));
    const base = a.textContent.replace(/\s*\d+$/, "");
    a.innerHTML = esc(base) + (counts[t] ? `<span class="count">${counts[t]}</span>` : "");
  });
}

function render() {
  renderBanners();
  renderTabs();
  renderRunState();
  const v = $("#view");
  const r = S.report;
  if (r === null) { v.innerHTML = `<p class="muted pad">Loading…</p>`; return; }
  if (!r || r.empty || (!r.pages?.length && !r.findings?.length)) {
    v.innerHTML = setupView();
    return;
  }
  const views = { overview: overviewView, pairs: pairsView, findings: findingsView, comments: commentsView, handoff: handoffView, runs: runsView };
  const keep = render._tab === S.tab ? [...v.querySelectorAll(".split-list, .split-pane")].map((x) => x.scrollTop) : [];
  v.innerHTML = (views[S.tab] || overviewView)();
  bindView();
  v.querySelectorAll(".split-list, .split-pane").forEach((x, i) => { if (keep[i]) x.scrollTop = keep[i]; });
  render._tab = S.tab;
  if (S.scrollSel) {
    S.scrollSel = false;
    const list = v.querySelector(".split-list"), on = list?.querySelector(".srow.on");
    if (on) list.scrollTop = Math.max(0, on.offsetTop - list.clientHeight / 3);
  }
}

function setupView() {
  const has = S.status?.has_token;
  return `<div class="card setup"><h2>Set up the audit</h2>
  <p class="muted">The dashboard fills in after the first run. Everything stays on this computer; the tool only reads from Figma.</p>
  <ol>
    <li>In Figma open <b>Settings → Security → Personal access tokens</b> and create a token with read access to
      <i>File content</i>, <i>Comments</i> and <i>Version history</i>${has ? " <span class='chip st-match'>✓ token found</span>" : ""}.</li>
    <li>Create a <code>.env</code> file in the project folder with the line <code>FIGMA_TOKEN=</code> followed by the token.</li>
    <li>Click <b>Run audit now</b> (or run <code>python -m whipo_audit run</code>).</li>
  </ol>
  ${S.report?.error ? `<p class="faint">${esc(S.report.error)}</p>` : ""}</div>`;
}

/* ---------------------------------------------------------------- overview */
function sparkline(values, labels) {
  if (values.length < 2) return `<p class="note">Trend appears after two runs.</p>`;
  const w = 300, h = 46, pad = 3, max = Math.max(...values, 1), min = Math.min(...values, 0);
  const x = (i) => pad + (i * (w - 2 * pad)) / (values.length - 1);
  const y = (v) => h - pad - ((v - min) / (max - min || 1)) * (h - 2 * pad);
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const last = values.length - 1;
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Open findings per run" data-spark='${esc(JSON.stringify({ values, labels }))}'>
    <line x1="0" x2="${w}" y1="${h - pad}" y2="${h - pad}" stroke="var(--grid)" stroke-width="1" vector-effect="non-scaling-stroke"/>
    <path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
    <circle cx="${x(last)}" cy="${y(values[last])}" r="3.5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2" vector-effect="non-scaling-stroke"/>
    <line class="cross" x1="0" x2="0" y1="0" y2="${h}" stroke="var(--ink-3)" stroke-width="1" vector-effect="non-scaling-stroke" visibility="hidden"/>
  </svg>`;
}

function tile(label, value, note, href) {
  return `<button class="tile" type="button" data-href="${esc(href)}"><span class="label">${esc(label)}</span><span class="value">${esc(value ?? 0)}</span><span class="note">${note}</span></button>`;
}

function overviewView() {
  const r = S.report, s = r.summary;
  const pbs = s.pairs_by_status || {};
  const needWork = (s.pairs_total || 0) - (pbs.match || 0);
  const runs = (S.runs || []).filter((x) => x.summary && x.summary.findings_open != null);
  const vals = runs.map((x) => x.summary.findings_open);
  const prev = vals.length > 1 ? vals[vals.length - 2] : null;
  const delta = prev == null ? "" : vals[vals.length - 1] - prev;
  const deltaTxt = delta === "" ? "" : delta === 0 ? "no change since last run"
    : `<span class="${delta > 0 ? "delta-up" : "delta-down"}">${delta > 0 ? "▲" : "▼"} ${Math.abs(delta)}</span> since last run`;
  const tiles = [
    tile("Unresolved client comments", s.client_comments_unresolved,
      `${s.comments_waiting_on_team || 0} waiting on design · ${s.comments_team_says_done || 0} marked done${s.comments_stale ? ` · ${s.comments_stale} stale` : ""}`, "#/comments"),
    tile("Section pairs needing work", `${needWork}/${s.pairs_total || 0}`,
      `${pbs.mismatch || 0} mismatch · ${pbs.partial || 0} partial · ${(pbs["missing-app"] || 0) + (pbs["missing-web"] || 0)} one platform only`, "#/pairs"),
    tile("Missing screens & sections", s.missing_counterparts, "exist on web or app only", "#/findings?category=missing-section,missing-frame"),
    tile("Copy & content differences", s.copy_issues, "wording, typos, texts on one side only", "#/findings?category=copy,content"),
    tile("Inconsistent design choices", s.design_inconsistencies, "components, variants, styling, old components", "#/findings?category=consistency,component,style,deprecated"),
    tile("Design rule violations", s.rule_violations, "terminology & documented choices", "#/findings?category=rule"),
    tile("Design changes for developers", s.changes_pending_ack, "not yet acknowledged", "#/handoff"),
  ].join("");
  const trend = `<div class="tile trend"><span class="label">Open findings per run</span><span class="value">${s.findings_open}</span>
    <span class="note">${s.new_findings ? `${s.new_findings} new · ` : ""}${s.resolved_since_last ? `${s.resolved_since_last} resolved · ` : ""}${deltaTxt}</span>
    ${sparkline(vals, runs.map((x) => fmtDate(x.finished_at)))}</div>`;

  const sides = ["provider", "seeker"].map((side) => {
    const gs = r.pairs.filter((g) => g.side === side);
    const rows = gs.map((g) => `<li><a class="frow" style="grid-template-columns:118px 1fr 140px" href="#/pairs?side=${side}&open=${g.id}">
        <span>${pairChip(g.status)}</span><span><span class="title">${esc(g.title)}</span></span>${meter(g.coverage, "screen coverage")}</a></li>`).join("");
    return `<div class="card"><header><h3>${side === "provider" ? "Provider" : "Seeker"} · web ↔ app</h3><span class="muted">screen coverage</span></header>
      <ul class="rows">${rows || `<li class="empty">No pairs</li>`}</ul></div>`;
  }).join("");

  const top = r.findings.filter((f) => f.open && (f.severity === "high" || f.severity === "medium"))
    .sort((a, b) => (b.is_new - a.is_new)).slice(0, 8);
  const threads = r.comments.filter((t) => t.status === "waiting-on-team" && t.client_involved).slice(0, 5);
  const cats = Object.entries(s.by_category || {}).sort((a, b) => b[1] - a[1]);
  const maxc = Math.max(1, ...cats.map((c) => c[1]));
  return `<div class="tiles">${tiles}${trend}</div>
  <div class="grid2">${sides}</div>
  <div class="grid2">
    <div class="card"><header><h3>Needs attention</h3><a href="#/findings?severity=medium">All findings →</a></header>
      <ul class="rows">${top.map(findingSummaryLink).join("") || `<li class="empty">Nothing high or medium is open.</li>`}</ul></div>
    <div class="card"><header><h3>Client comments waiting on the team</h3><a href="#/comments">All comments →</a></header>
      <ul class="rows">${threads.map((t) => `<li><a class="frow" style="grid-template-columns:1fr auto" href="${esc(t.link)}" target="_blank" rel="noopener">
        <span><span class="title">${esc((t.summary?.rephrased || t.summary?.ask) || t.messages[0].message.slice(0, 120))}</span>
        <div class="where">${esc(t.started_by)} · ${esc(t.location.page || "unknown page")}${t.location.frame ? " › " + esc(t.location.frame) : ""}</div></span>
        <span class="meta"><span class="chip ${t.stale ? "sev-medium" : ""}">${esc(t.idle_days ?? "?")} d idle</span></span></a></li>`).join("")
        || `<li class="empty">No client comment is waiting on the team.</li>`}</ul></div>
  </div>
  <div class="card" style="margin-top:16px"><header><h3>Open findings by type</h3></header><div class="body">
    ${cats.map(([c, n]) => `<a class="bar-row" href="#/findings?category=${esc(c)}" title="${esc(catLabel(c))}: ${n}"><span>${esc(catLabel(c))}</span><span class="track"><span class="fill" style="width:${(n / maxc) * 100}%"></span></span><span class="num">${n}</span></a>`).join("")}
  </div></div>`;
}

function findingSummaryLink(f) {
  const where = f.refs?.[0] ? `${f.refs[0].section}` : "";
  return `<li><a class="frow" href="#/findings?q=${esc(f.id)}&show=all">${sevChip(f.severity)}
    <span><span class="title">${esc(f.title)}</span><div class="where">${esc(catLabel(f.category))} · ${esc(where)}</div></span>
    <span class="meta">${f.is_new ? `<span class="chip new">New</span>` : ""}${(f.platforms || []).map(platChip).join("")}</span></a></li>`;
}

/* ---------------------------------------------------------------- pairs */
/* ---------------------------------------------------------------- findings */
function filteredFindings() {
  const f = S.f, cats = f.category ? f.category.split(",") : null, q = f.q.trim().toLowerCase();
  return S.report.findings.filter((x) => (!cats || cats.includes(x.category)) && (!f.severity || x.severity === f.severity)
    && (!f.side || x.side === f.side) && (!f.platform || (x.platforms || []).includes(f.platform)) && (!f.group || x.group === f.group)
    && (f.show === "all" || (f.show === "open" && x.open) || (f.show === "new" && x.open && x.is_new) || (f.show === "triaged" && !x.open))
    && (!q || x.id === q || searchText(x).includes(q)));
}
function searchText(x) {
  if (!x._search) {
    const items = (x.items || []).map((i) => Object.entries(i).filter(([k]) => !isHidden(k)).map(([, v]) => v).join(" ")).join(" ");
    x._search = `${x.title} ${x.detail} ${(x.refs || []).map((r) => r.name + " " + r.section).join(" ")} ${x.rule || ""} ${items}`.toLowerCase();
  }
  return x._search;
}

/* ---------------------------------------------------------------- explorer-style split view */
// The list stays on the left; the selected item opens in a preview pane on the right
// (like the preview pane of a file explorer). ↑ ↓ Home End move through the list.
const SPLIT_LABEL = { pairs: "Section pairs", findings: "Findings", comments: "Comment threads", handoff: "Changed sections" };
const emptyPane = (hint) => `<div class="pane-empty"><div><div class="pane-empty-icon" aria-hidden="true">▤</div>
  <p>${hint}</p><p class="faint">Tip: click an item, then use ↑ ↓ to move through the list.</p></div></div>`;
function splitView(kind, rows, pane, hint, extra = "") {
  return `<div class="split" data-split="${kind}">
    <div class="split-list card"><ul class="rows sel-list" role="listbox" aria-label="${esc(SPLIT_LABEL[kind])}">${rows}</ul>${extra}</div>
    <aside class="split-pane card" aria-label="Details">${pane || emptyPane(hint)}</aside></div>`;
}
function selRow(kind, id, inner, cls = "") {
  const on = S.sel[kind] === id;
  return `<li role="option" class="srow ${cls}${on ? " on" : ""}" aria-selected="${on}" data-sel="${esc(id)}" tabindex="${on ? 0 : -1}">${inner}</li>`;
}
const PANES = {
  pairs: (id) => { const g = S.report.pairs.find((x) => x.id === id); return g ? pairDetail(g) : ""; },
  findings: (id) => { const f = S.report.findings.find((x) => x.id === id); return f ? findingDetail(f) : ""; },
  comments: (id) => { const t = S.report.comments.find((x) => x.id === id); return t ? threadDetail(t) : ""; },
  handoff: (id) => handoffDetail(id),
};
function bindSplit(sp) {
  const kind = sp.dataset.split, list = sp.querySelector(".sel-list"), pane = sp.querySelector(".split-pane");
  if (!list.querySelector('.srow[tabindex="0"]')) list.querySelector(".srow")?.setAttribute("tabindex", "0");
  const choose = (li, focus) => {
    S.sel[kind] = li.dataset.sel;
    list.querySelectorAll(".srow").forEach((x) => {
      const on = x === li;
      x.classList.toggle("on", on); x.setAttribute("aria-selected", String(on)); x.tabIndex = on ? 0 : -1;
    });
    if (focus) { li.focus({ preventScroll: true }); li.scrollIntoView({ block: "nearest" }); }
    pane.innerHTML = PANES[kind](li.dataset.sel) || emptyPane("This item is not in the latest report any more.");
    pane.scrollTop = 0;
    bindView(pane);
    keepSelInHash();
    if (!focus && matchMedia("(max-width: 1000px)").matches) pane.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  list.addEventListener("click", (e) => {
    const li = e.target.closest(".srow");
    if (li && !e.target.closest("a, button, input, select")) choose(li);
  });
  list.addEventListener("keydown", (e) => {
    const li = e.target.closest(".srow");
    if (!li) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(li); return; }
    const all = [...list.querySelectorAll(".srow")], i = all.indexOf(li);
    const n = { ArrowDown: all[i + 1], ArrowUp: all[i - 1], Home: all[0], End: all[all.length - 1] }[e.key];
    if (n) { e.preventDefault(); choose(n, true); }
  });
}
function keepSelInHash() {
  const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
  const p = new URLSearchParams(qs || "");
  if (S.sel[S.tab]) p.set("sel", S.sel[S.tab]); else p.delete("sel");
  p.delete("open");
  const q = p.toString();
  history.replaceState(null, "", `#/${path || S.tab}${q ? "?" + q : ""}`);
}

/* fix prompts: built by the local server from the audit data, cached per report */
async function getPrompt(id) {
  if (S.prompts.has(id)) return S.prompts.get(id);
  let r;
  try { r = await fetch(`/api/prompt?id=${encodeURIComponent(id)}`); } catch { throw new Error("The dashboard server is not reachable."); }
  const j = await r.json().catch(() => null);
  if (!r.ok || !j?.prompt) {
    throw new Error(j?.error && j.error !== "not found" ? `No prompt: ${j.error}`
      : "Fix prompts need the updated dashboard: close the old dashboard window and start start_dashboard.bat again.");
  }
  S.prompts.set(id, j.prompt);
  return j.prompt;
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
}
const promptButton = (id) => `<button class="btn small primary" type="button" data-copy-prompt="${esc(id)}" title="Copies a ready-to-paste prompt for Claude (with the Figma tools) to start this fix">Copy fix prompt for Claude</button>`;
const promptPreview = (id) => `<details class="fixprompt" data-prompt-box="${esc(id)}"><summary>Fix prompt for Claude
  <span class="faint">· built from the audit data (exact screens, links and text); read it before you paste</span></summary>
  <pre class="prompt">Loading…</pre></details>`;

/* ---------------------------------------------------------------- pairs */
function pairsView() {
  const r = S.report;
  const gs = r.pairs.filter((g) => (!S.p.side || g.side === S.p.side) && (!S.p.status || g.status === S.p.status));
  const findingsById = Object.fromEntries(r.findings.map((f) => [f.id, f]));
  const statuses = [...new Set(r.pairs.map((g) => g.status))];
  const filters = `<div class="filters">
    <span class="seg" data-bind="p.side">${[["", "All"], ["provider", "Provider"], ["seeker", "Seeker"]].map(([v, l]) => `<button type="button" data-v="${v}" aria-pressed="${S.p.side === v}">${l}</button>`).join("")}</span>
    <select data-bind="p.status" aria-label="Pair status"><option value="">Any status</option>${statuses.map((s) => `<option value="${s}" ${S.p.status === s ? "selected" : ""}>${esc(PSTATUS[s]?.[0] || s)}</option>`).join("")}</select>
    <span class="spacer"></span><span class="muted">${gs.length} section pairs · coverage = screens that have a counterpart · copy = shared text that matches</span></div>`;
  const rows = gs.map((g) => {
    const issues = g.findings.map((id) => findingsById[id]).filter((f) => f && f.open);
    return selRow("pairs", g.id, `<div class="srow-main">${pairChip(g.status)}<span class="title">${esc(g.title)}</span></div>
      <div class="srow-sub">${esc(g.side)} · ${g.coverage != null ? `${pct(g.coverage)} screens paired` : "one platform only"} · ${issues.length} open issue${issues.length === 1 ? "" : "s"}${g.latest ? ` · latest: ${esc(g.latest)}` : ""}</div>`);
  }).join("");
  const sel = gs.find((g) => g.id === S.sel.pairs);
  return filters + splitView("pairs", rows || `<li class="empty">No pairs match the filter.</li>`, sel ? pairDetail(sel) : "",
    "Select a section pair to see its screens side by side, the coverage, and its open issues.");
}
function pairDetail(g) {
  const findingsById = Object.fromEntries(S.report.findings.map((f) => [f.id, f]));
  const issues = g.findings.map((id) => findingsById[id]).filter((f) => f && f.open);
  const secs = (list) => list.map((s) => `<a href="${esc(s.link)}" target="_blank" rel="noopener">${esc(s.name)}</a>`).join(" + ") || "<span class='faint'>none</span>";
  const fp = g.frame_pairs.map((p) => `<tr class="fp"><td>${refLink(p.web)}${p.secondary_web.length ? `<div class="faint">+${p.secondary_web.length} web states</div>` : ""}</td>
      <td>${refLink(p.app)}${p.secondary_app.length ? `<div class="faint" title="${esc(p.secondary_app.map((x) => x.name).join("\n"))}">+${p.secondary_app.length} app states</div>` : ""}</td>
      <td class="n">${pct(p.score)}</td><td>${meter(p.copy, "copy match")}</td>
      <td>${p.latest ? `<span title="${esc(p.latest_reason)}">${p.latest}</span>` : "<span class='faint'>–</span>"}</td></tr>`).join("");
  const um = (g.unmatched_web.length || g.unmatched_app.length) ? `<div class="unmatched">
      <div><h4>Web screens with no app version (${g.unmatched_web.length})</h4><ul>${g.unmatched_web.map((u) => `<li>${refLink(u)}${u.closest ? ` <span class="faint">closest: ${esc(u.closest.name)}</span>` : ""}</li>`).join("") || "<li class='faint'>none</li>"}</ul></div>
      <div><h4>App screens with no web version (${g.unmatched_app.length})</h4><ul>${g.unmatched_app.map((u) => `<li>${refLink(u)}${u.closest ? ` <span class="faint">closest: ${esc(u.closest.name)}</span>` : ""}</li>`).join("") || "<li class='faint'>none</li>"}</ul></div></div>` : "";
  return `<div class="pd-head">${pairChip(g.status)}<h2>${esc(g.title)}</h2></div>
    <div class="pd-sub muted"><span class="chip">${esc(g.side)}</span>${g.latest ? `Latest design: <b>${esc(g.latest)}</b>` : "Latest design: unknown"}</div>
    <div class="pd-names"><div>${platChip("web")} ${secs(g.web_sections)}</div><div>${platChip("app")} ${secs(g.app_sections)}</div></div>
    <div class="pd-stats"><span>Screen coverage ${meter(g.coverage, "screen coverage")}</span><span>Copy match ${meter(g.copy, "copy match")}</span></div>
    <h4>Open issues (${issues.length})</h4>
    ${issues.length ? `<ul class="issue-links">${issues.map((f) => `<li>${sevChip(f.severity)} <a href="#/findings?group=${esc(g.id)}&sel=${esc(f.id)}">${esc(f.title)}</a></li>`).join("")}</ul>` : `<p class="muted">No open issues.</p>`}
    ${g.frame_pairs.length ? `<h4>Paired screens (${g.frame_pairs.length})</h4><table class="pd-table"><colgroup><col style="width:36%"><col style="width:36%"><col style="width:9%"><col style="width:12%"><col style="width:7%"></colgroup><thead><tr><th>Web screen</th><th>App screen</th><th class="n" title="How closely the screen names match">Name</th><th title="Shared text that matches">Copy</th><th>Latest</th></tr></thead><tbody>${fp}</tbody></table>` : ""}
    ${um}
    ${!g.frame_pairs.length && !um ? `<p class="muted">${g.status === "missing-app" ? "This section exists on web only." : g.status === "missing-web" ? "This section exists on app only." : "No screens paired."}</p>` : ""}`;
}

/* ---------------------------------------------------------------- findings */
function findingsView() {
  const r = S.report, f = S.f;
  const list = filteredFindings();
  const cats = Object.keys(r.categories).filter((c) => r.findings.some((x) => x.category === c));
  const filters = `<div class="filters">
    <input type="search" placeholder="Search title, screen, section…" value="${esc(f.q)}" data-bind="f.q" aria-label="Search findings">
    <select data-bind="f.category" aria-label="Type"><option value="">All types</option>${cats.map((c) => `<option value="${c}" ${f.category === c ? "selected" : ""}>${esc(catLabel(c))}</option>`).join("")}
      ${f.category && f.category.includes(",") ? `<option value="${esc(f.category)}" selected>${esc(f.category.split(",").map(catLabel).join(" + "))}</option>` : ""}</select>
    <select data-bind="f.severity" aria-label="Severity"><option value="">Any severity</option>${Object.keys(SEV).map((s) => `<option value="${s}" ${f.severity === s ? "selected" : ""}>${SEV[s][0]}</option>`).join("")}</select>
    <select data-bind="f.side" aria-label="Side"><option value="">Seeker + provider</option><option value="seeker" ${f.side === "seeker" ? "selected" : ""}>Seeker</option><option value="provider" ${f.side === "provider" ? "selected" : ""}>Provider</option></select>
    <select data-bind="f.platform" aria-label="Platform"><option value="">Web + app</option><option value="web" ${f.platform === "web" ? "selected" : ""}>Web</option><option value="app" ${f.platform === "app" ? "selected" : ""}>App</option></select>
    <span class="seg" data-bind="f.show">${[["open", "Open"], ["new", "New"], ["triaged", "Triaged"], ["all", "All"]].map(([v, l]) => `<button type="button" data-v="${v}" aria-pressed="${f.show === v}">${l}</button>`).join("")}</span>
    ${f.group ? `<button class="btn small on" type="button" data-clear-group>Pair filter ✕</button>` : ""}
    <span class="spacer"></span><span class="muted num">${list.length} of ${r.findings.length}</span></div>`;
  const rows = list.slice(0, S.limit).map(findingListRow).join("");
  const more = list.length > S.limit ? `<div class="more-row"><button class="btn more" type="button" data-more>Show ${Math.min(80, list.length - S.limit)} more</button></div>` : "";
  const sel = list.find((x) => x.id === S.sel.findings);
  return filters + splitView("findings", rows || `<li class="empty">No findings match. Try “All”.</li>`, sel ? findingDetail(sel) : "",
    "Select a finding to see the web and app versions side by side, copy a fix prompt for Claude, and triage it.", more);
}
function findingWhere(f) {
  const web = (f.refs || []).find((r) => r.platform === "web"), app = (f.refs || []).find((r) => r.platform === "app");
  return web && app && f.group ? `${web.section} ↔ ${app.name}`
    : f.refs?.length ? f.refs[0].section : (f.pages || []).map((p) => PAGE_LABEL[p] || p).join(", ");
}
function findingListRow(f) {
  const tri = f.triage ? `<span class="chip triaged">${esc(f.triage.status)}</span>` : "";
  return selRow("findings", f.id, `<div class="srow-main">${sevChip(f.severity)}<span class="title">${esc(f.title)}</span></div>
    <div class="srow-sub">${esc(catLabel(f.category))} · ${esc(findingWhere(f))}</div>
    <div class="srow-meta">${tri}${f.is_new ? `<span class="chip new">New</span>` : ""}${(f.platforms || []).map(platChip).join("")}</div>`);
}
function findingDetail(f) {
  const first = (f.refs || [])[0];
  return `<div class="pd-head">${sevChip(f.severity)}<h2>${esc(f.title)}</h2></div>
    <div class="pd-sub muted">${esc(catLabel(f.category))} · ${esc(findingWhere(f))} ${(f.platforms || []).map(platChip).join("")}
      ${f.is_new ? `<span class="chip new">New</span>` : ""}${f.triage ? `<span class="chip triaged">${esc(f.triage.status)}</span>` : ""}</div>
    <div class="pd-actions">${promptButton(f.id)}${first?.link ? `<a class="btn small" href="${esc(first.link)}" target="_blank" rel="noopener">Open in Figma</a>` : ""}</div>
    <p>${esc(f.detail)}</p>
    ${f.draft_hint ? `<p class="muted">Draft on ${esc(f.draft_hint.page)}: <a href="https://www.figma.com/design/${esc(S.report.file.key)}?node-id=${esc(f.draft_hint.id.replace(":", "-"))}" target="_blank" rel="noopener">${esc(f.draft_hint.name)}</a></p>` : ""}
    <div class="refs">${(f.refs || []).map(refLink).join("")}</div>
    ${compareView(f)}
    ${promptPreview(f.id)}
    <p class="faint">First seen ${esc(fmtDate(f.first_seen))}${f.rule ? ` · rule <code>${esc(f.rule)}</code>` : ""} · id <code>${esc(f.id)}</code></p>
    <div class="triage" data-id="${esc(f.id)}">
      <input type="text" placeholder="Note (optional)" value="${esc(f.triage?.note || "")}" aria-label="Triage note">
      <button class="btn small" type="button" data-tri="reviewed">Reviewed</button>
      <button class="btn small" type="button" data-tri="intended">Intended – not an issue</button>
      <button class="btn small" type="button" data-tri="fixed">Fixed</button>
      <button class="btn small" type="button" data-tri="ignored">Ignore</button>
      ${f.triage ? `<button class="btn small" type="button" data-tri="open">Reopen</button>` : ""}
    </div>`;
}

/* ---------------------------------------------------------------- comments */
function commentsView() {
  const r = S.report, c = S.c, q = c.q.trim().toLowerCase();
  const views = [["client", "Client · unresolved"], ["open", "All unresolved"], ["waiting-on-team", "Waiting on design"],
    ["team-says-done", "Designer says done"], ["waiting-on-client", "Waiting on client"], ["resolved", "Resolved"]];
  const list = r.comments.filter((t) => {
    const okView = c.view === "client" ? (t.status !== "resolved" && t.client_involved)
      : c.view === "open" ? t.status !== "resolved" : t.status === c.view;
    return okView && (!q || t.messages.some((m) => m.message.toLowerCase().includes(q)) || (t.location.frame || "").toLowerCase().includes(q)
      || (t.summary?.rephrased || "").toLowerCase().includes(q));
  });
  const unknown = Object.keys(r.unknown_authors || {});
  const banner = unknown.length ? `<div class="banner"><b>Unknown authors</b><span>${unknown.map(esc).join(", ")} ${unknown.length === 1 ? "is" : "are"} not in the team roster and ${unknown.length === 1 ? "is" : "are"} treated as client. Add them under <code>[[team]]</code> in <code>config.toml</code>.</span></div>` : "";
  const hidden = r.summary?.comments_resolved_hidden;
  const filters = `<div class="filters"><span class="seg" data-bind="c.view">${views.map(([v, l]) => `<button type="button" data-v="${v}" aria-pressed="${c.view === v}">${l}</button>`).join("")}</span>
    <input type="search" placeholder="Search comments…" value="${esc(c.q)}" data-bind="c.q" aria-label="Search comments"><span class="spacer"></span>
    <span class="muted">${list.length} threads${c.view === "resolved" && hidden ? ` · ${hidden} resolved more than 30 days ago not shown` : ""}</span></div>`;
  const rows = list.map((t) => {
    const first = t.messages[0], st = TSTATUS[t.status] || [t.status, ""];
    return selRow("comments", t.id, `<div class="srow-main"><span class="chip ${st[1]}">${esc(st[0])}</span>${t.stale ? `<span class="chip sev-medium">idle ${t.idle_days} d</span>` : ""}</div>
      <div class="srow-text">${esc(t.summary?.rephrased || first.message.slice(0, 200))}</div>
      <div class="srow-sub">${esc(first.author)} · ${esc(ago(t.last_at || first.at))} · ${esc(t.location.frame || t.location.section || "location unknown")} · ${t.messages.length} message${t.messages.length === 1 ? "" : "s"}</div>`);
  }).join("");
  const sel = list.find((t) => t.id === S.sel.comments);
  return banner + filters + splitView("comments", rows || `<li class="empty">No threads in this view.</li>`, sel ? threadDetail(sel) : "",
    "Select a thread to read it in full, see the plain-English version, and copy a fix prompt for Claude.");
}
function threadDetail(t) {
  const st = TSTATUS[t.status] || [t.status, ""];
  const loc = [t.location.page, t.location.section, t.location.frame].filter(Boolean).join(" › ") || "location unknown";
  return `<div class="pd-head"><span class="chip ${st[1]}">${esc(st[0])}</span>${t.stale ? `<span class="chip sev-medium">idle ${t.idle_days} days</span>` : ""}</div>
    <div class="pd-sub">${t.location.node_id ? nodeLink(t.location.node_id, "📍 " + loc) : esc(loc)}${t.location.approximate ? " <span class='faint'>(approximate)</span>" : ""}</div>
    <div class="pd-actions">${t.status !== "resolved" ? promptButton(t.id) : ""}<a class="btn small" href="${esc(t.link)}" target="_blank" rel="noopener">Open thread in Figma</a></div>
    ${t.summary ? `<div class="summary-line rephrased"><b>In plain English:</b> ${esc(t.summary.rephrased || t.summary.ask)}${t.summary.next ? ` · <b>Next:</b> ${esc(t.summary.next)}` : ""} <span class="faint">· rephrased by the local LLM, check it against the thread</span></div>` : ""}
    <div class="msgs">${t.messages.map((m) => `<div class="reply"><div class="who"><b>${esc(m.author)}</b> (${esc(m.role)}) · ${esc(fmtDate(m.at))} · ${esc(ago(m.at))}</div><div class="msg">${esc(m.message)}</div></div>`).join("")}</div>
    ${t.status !== "resolved" ? promptPreview(t.id) : ""}`;
}

/* ---------------------------------------------------------------- handoff */
function filteredChanges() {
  const h = S.h;
  return (S.report.changes || []).filter((c) => (h.show === "all" || (!c.ack && c.tags?.length))
    && (!h.dev || (c.tags || []).some((t) => t.tag === h.dev)));
}
function handoffNote(list) {
  const byTag = {};
  for (const c of list) for (const t of c.tags || []) (byTag[t.tag] = byTag[t.tag] || []).push(c);
  const file = S.report.file?.name || "Figma";
  const lines = [`Design updates in ${file} (detected by the design audit)`];
  for (const [tag, cs] of Object.entries(byTag)) {
    lines.push("", `${tag}`);
    for (const c of cs) {
      lines.push(`• [${PAGE_LABEL[c.page] || c.page}] ${c.frame.section} › "${c.frame.name}": ${c.summary}${c.by?.length ? ` (by ${c.by.join(", ")})` : ""}${c.frame.link ? `\n  ${c.frame.link}` : ""}`);
    }
  }
  return lines.join("\n");
}
const KIND_CHIP = { added: `<span class="chip st-match">New screen</span>`, modified: `<span class="chip st-partial">Changed</span>`, removed: `<span class="chip st-mismatch">Removed</span>` };
function changeRow(c) {
  const kindChip = KIND_CHIP;
    const d = c.detail || {};
    const bits = [];
    if (d.renamed) bits.push(`<li>Renamed: “${esc(d.renamed[0])}” → “${esc(d.renamed[1])}”</li>`);
    if (d.resized) bits.push(`<li>Resized ${esc(d.resized[0])} → ${esc(d.resized[1])}</li>`);
    for (const t of d.text_added || []) bits.push(`<li class="diff-add">+ ${esc(t)}</li>`);
    if (d.text_added_more) bits.push(`<li class="faint">…and ${d.text_added_more} more added</li>`);
    for (const t of d.text_removed || []) bits.push(`<li class="diff-del">${esc(t)}</li>`);
    if (d.text_removed_more) bits.push(`<li class="faint">…and ${d.text_removed_more} more removed</li>`);
    if (d.components_added) bits.push(`<li>Components added: ${esc(d.components_added.join(", "))}</li>`);
    if (d.components_removed) bits.push(`<li>Components removed: ${esc(d.components_removed.join(", "))}</li>`);
    if (d.variants_changed) bits.push(`<li>Variants changed: ${esc(d.variants_changed.join(", "))}</li>`);
    if (d.other) bits.push(`<li>${esc(d.other)}</li>`);
    const notes = (c.version_notes || []).map((n) => `<li class="faint">Version “${esc(n.label || "")}” ${esc(n.description || "")} – ${esc(n.by || "")}</li>`).join("");
    return `<li class="change"><div>
        <div>${kindChip[c.kind] || ""} ${platChip(c.platform)} <span class="what">${c.frame.link ? `<a href="${esc(c.frame.link)}" target="_blank" rel="noopener">${esc(c.frame.name)}</a>` : esc(c.frame.name)}</span></div>
        <div class="muted" style="font-size:12.5px">${esc(PAGE_LABEL[c.page] || c.page)} › ${esc(c.frame.section)} · ${esc(c.summary)}</div>
        ${bits.length ? `<ul>${bits.join("")}</ul>` : ""}${notes ? `<ul>${notes}</ul>` : ""}
        <div class="faint" style="font-size:12px">Detected ${esc(fmtDate(c.detected_at))}${c.by?.length ? ` · changed by ${esc(c.by.join(", "))}` : ""}${c.designer_change === false ? " · not made by a designer" : ""}${c.retired ? " · moved to an [Old] section, nothing to build" : ""}</div></div>
      <div class="side" style="display:flex;flex-direction:column;gap:6px;align-items:flex-end">
        <div>${(c.tags || []).map((t) => `<span class="chip tag">${esc(t.tag)}</span>`).join(" ") || "<span class='faint'>no developer tagged</span>"}</div>
        ${c.ack ? `<span class="chip triaged">${esc(c.ack.status)} ${esc(fmtDate(c.ack.at))}</span>` : ""}
        <div class="triage" data-id="${esc(c.id)}" style="margin:0">
          ${c.ack ? `<button class="btn small" type="button" data-tri="open">Undo</button>` : `<button class="btn small" type="button" data-tri="acknowledged">Acknowledge</button><button class="btn small" type="button" data-tri="done">Implemented</button>`}
        </div></div></li>`;
}
function changeGroups(list) {
  const groups = new Map();
  for (const c of list) {
    const k = `${c.page}›${c.frame.section}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(c);
  }
  return [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
}
const KIND_WORD = [["added", "new"], ["modified", "changed"], ["removed", "removed"]];
const kindCounts = (cs) => KIND_WORD.map(([kind, word]) => { const n = cs.filter((c) => c.kind === kind).length; return n ? `${n} ${word}` : ""; }).filter(Boolean).join(" · ");
function handoffView() {
  const r = S.report, h = S.h;
  const devs = (r.team || []).filter((m) => m.role === "developer");
  const list = filteredChanges();
  const filters = `<div class="filters">
    <select data-bind="h.dev" aria-label="Developer"><option value="">All developers</option>${devs.map((d) => `<option value="${esc(d.tag || d.name)}" ${h.dev === (d.tag || d.name) ? "selected" : ""}>${esc(d.tag || d.name)} · ${esc((d.areas || []).map((a) => PAGE_LABEL[a] || a).join(", "))}</option>`).join("")}</select>
    <span class="seg" data-bind="h.show">${[["pending", "Waiting for developer"], ["all", "All changes"]].map(([v, l]) => `<button type="button" data-v="${v}" aria-pressed="${h.show === v}">${l}</button>`).join("")}</span>
    <span class="spacer"></span><button class="btn" type="button" data-copy-note ${list.length ? "" : "disabled"}>Copy handoff note</button></div>`;
  const vn = r.version_notes || [];
  const named = vn.length ? `<details class="card vnotes" style="margin:0 0 12px"><summary><b>Named Figma versions in this period</b> <span class="muted">(${vn.length}) · ${esc(vn.filter((n) => /ready for dev/i.test(n.label || "")).length)} marked “Ready for dev”</span></summary>
    <ul class="rows">${vn.map((n) => `<li><b>${esc(n.label || "(no label)")}</b>${n.description ? ` · ${esc(n.description)}` : ""} <span class="faint">· ${esc(n.by || "")} · ${esc(fmtDate(n.at))}</span></li>`).join("")}</ul></details>` : "";
  const groups = changeGroups(list);
  const empty = (r.changes || []).length ? "Every design change has been acknowledged." :
    "No design changes recorded yet. Changes appear here when a run sees a newer Figma version than the previous run (tip: <code>python -m whipo_audit baseline --days 14</code> records an older starting point).";
  if (!groups.length) return filters + named + `<div class="card"><ul class="rows"><li class="empty">${empty}</li></ul></div>`;
  const rows = groups.map(([k, cs]) => {
    const c0 = cs[0], pending = cs.filter((c) => !c.ack).length;
    return selRow("handoff", k, `<div class="srow-main"><span class="title">${esc(c0.frame.section)}</span></div>
      <div class="srow-sub">${esc(PAGE_LABEL[c0.page] || c0.page)} · ${cs.length} screen${cs.length === 1 ? "" : "s"} · ${kindCounts(cs)}</div>
      ${pending ? `<div class="srow-meta"><span class="chip sev-medium">${pending} waiting</span></div>` : ""}`);
  }).join("");
  const head = `<p class="muted" style="margin:0 0 8px">${list.length} screen change${list.length === 1 ? "" : "s"} in ${groups.length} section${groups.length === 1 ? "" : "s"}, biggest first.</p>`;
  const sel = groups.find(([k]) => k === S.sel.handoff);
  return filters + named + head + splitView("handoff", rows, sel ? handoffDetail(sel[0]) : "",
    "Select a section to see what changed on each screen, who is tagged, and acknowledge the changes.");
}
function handoffDetail(key) {
  const g = changeGroups(filteredChanges()).find(([k]) => k === key);
  if (!g) return "";
  const cs = g[1], c0 = cs[0];
  const pending = cs.filter((c) => !c.ack).map((c) => c.id);
  const last = cs.map((c) => c.detected_at || "").sort().pop();
  return `<div class="pd-head"><h2>${esc(c0.frame.section)}</h2></div>
    <div class="pd-sub muted">${esc(PAGE_LABEL[c0.page] || c0.page)} · ${cs.length} screen${cs.length === 1 ? "" : "s"} · ${kindCounts(cs)} · detected ${esc(fmtDate(last))}</div>
    <div class="pd-actions">${pending.length ? `<button class="btn small primary" type="button" data-ack-all="${esc(pending.join(","))}">Acknowledge all ${pending.length}</button>` : `<span class="chip triaged">all acknowledged</span>`}</div>
    <ul class="rows changes">${cs.map(changeRow).join("")}</ul>`;
}

/* ---------------------------------------------------------------- runs */
function runsView() {
  const runs = (S.runs || []).slice().reverse();
  const st = S.status || {};
  const r = S.report;
  const rows = runs.map((x) => `<tr><td>${esc(fmtDate(x.finished_at))}</td><td><span class="chip">${esc(x.mode)}</span></td>
    <td>${x.fetched ? "new design version" : "unchanged"}</td><td class="n">${esc(x.summary?.findings_open ?? "–")}</td>
    <td class="n">${esc(x.summary?.new_findings ?? "–")}</td><td class="n">${esc(x.summary?.client_comments_unresolved ?? "–")}</td>
    <td class="n">${esc(x.summary?.changes_pending_ack ?? "–")}</td></tr>`).join("");
  const pages = (r.pages || []).map((p) => `<tr><td>${esc(p.name)}</td><td>${platChip(p.platform)} ${esc(p.side)}</td><td class="n">${p.sections}</td><td class="n">${p.frames}</td></tr>`).join("");
  return `<div class="grid2" style="margin-top:0">
    <div class="card"><header><h3>Run history</h3><span class="muted">kept on this computer</span></header><div class="body">
      <table><thead><tr><th>Finished</th><th>Mode</th><th>Figma</th><th class="n">Open</th><th class="n">New</th><th class="n">Client threads</th><th class="n">Changes for devs</th></tr></thead><tbody>${rows}</tbody></table></div></div>
    <div class="card"><header><h3>Audited pages</h3><span class="muted">snapshot ${esc(fmtDate(r.file?.snapshot_taken))}</span></header><div class="body">
      <table><thead><tr><th>Page</th><th>Platform</th><th class="n">Sections</th><th class="n">Screens</th></tr></thead><tbody>${pages}</tbody></table>
      <p class="faint">Run ${esc(r.run?.id)} · ${esc(r.run?.api_calls ?? 0)} Figma API calls · local LLM: ${esc(r.run?.llm || "off")}</p></div></div>
  </div>
  <div class="card" style="margin-top:16px"><header><h3>Live log</h3><span class="muted">${st.running ? "running" : "idle"}</span></header><div class="body">
    <pre class="log">${esc((st.log || []).join("\n") || "No run in this server session yet.")}</pre>
    <p class="faint">Command line: <code>python -m whipo_audit run</code> · <code>run --offline</code> (re-analyse without network) · <code>run --force</code> · <code>watch --every 30</code></p></div></div>`;
}

/* ---------------------------------------------------------------- events */
function bindView(v = $("#view")) {
  v.querySelectorAll("[data-split]").forEach(bindSplit);
  v.querySelectorAll("[data-href]").forEach((el) => el.addEventListener("click", () => (location.hash = el.dataset.href)));
  v.querySelectorAll("[data-bind]").forEach((el) => {
    const [obj, key] = el.dataset.bind.split(".");
    if (el.classList.contains("seg")) {
      el.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { S[obj][key] = b.dataset.v; S.limit = 80; syncHash(); render(); }));
    } else if (el.tagName === "INPUT") {
      el.addEventListener("input", () => {
        S[obj][key] = el.value;
        clearTimeout(bindView._t);
        bindView._t = setTimeout(() => { S.limit = 80; render(); const n = $(`[data-bind="${obj}.${key}"]`); if (n) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); } }, 250);
      });
    } else {
      el.addEventListener("change", () => { S[obj][key] = el.value; S.limit = 80; syncHash(); render(); });
    }
  });
  v.querySelectorAll("[data-more]").forEach((b) => b.addEventListener("click", () => { S.limit += 80; render(); }));
  v.querySelectorAll("[data-clear-group]").forEach((b) => b.addEventListener("click", () => { S.f.group = ""; syncHash(); render(); }));
  v.querySelectorAll(".triage [data-tri]").forEach((b) => b.addEventListener("click", async (e) => {
    e.preventDefault();
    const box = b.closest(".triage"), id = box.dataset.id, status = b.dataset.tri;
    const note = box.querySelector("input")?.value || "";
    const res = await post("/api/triage", { id, status, note });
    if (!res.ok) return toast("Could not save");
    const rec = status === "open" ? null : { status, note, at: new Date().toISOString() };
    const f = S.report.findings.find((x) => x.id === id);
    if (f) { f.triage = rec; f.open = !rec || !["ignored", "fixed", "intended"].includes(status); }
    const c = (S.report.changes || []).find((x) => x.id === id);
    if (c) c.ack = rec;
    toast(status === "open" ? "Reopened" : `Marked ${status}`);
    render();
  }));
  v.querySelectorAll("[data-prompt-box]").forEach((d) => {
    const pre = d.querySelector("pre");
    getPrompt(d.dataset.promptBox).then((t) => { pre.textContent = t; }).catch((e) => { pre.textContent = e.message; });
  });
  v.querySelectorAll("[data-copy-prompt]").forEach((b) => b.addEventListener("click", async () => {
    try { await copyText(await getPrompt(b.dataset.copyPrompt)); toast("Fix prompt copied – paste it into Claude"); }
    catch (e) { toast(e.message); }
  }));
  v.querySelectorAll("[data-ack-all]").forEach((b) => b.addEventListener("click", async (e) => {
    e.preventDefault(); e.stopPropagation();
    const ids = b.dataset.ackAll.split(",").filter(Boolean);
    b.disabled = true;
    let res = await post("/api/triage", { ids, status: "acknowledged" });
    if (!res.ok && res.status === 400) {               // an older server without bulk support
      res = { ok: true };
      for (const id of ids) if (!(await post("/api/triage", { id, status: "acknowledged" })).ok) res = { ok: false };
    }
    if (!res.ok) { b.disabled = false; return toast("Could not save"); }
    const at = new Date().toISOString();
    for (const c of S.report.changes || []) if (ids.includes(c.id)) c.ack = { status: "acknowledged", note: "", at };
    toast(`Acknowledged ${ids.length} change${ids.length === 1 ? "" : "s"}`);
    render();
  }));
  v.querySelectorAll("[data-copy-note]").forEach((b) => b.addEventListener("click", async () => {
    await copyText(handoffNote(filteredChanges()));
    toast("Handoff note copied – paste it in your team chat");
  }));
  v.querySelectorAll("svg[data-spark]").forEach(bindSpark);
}

function bindSpark(svg) {
  const { values, labels } = JSON.parse(svg.dataset.spark);
  const tip = $("#tooltip"), cross = svg.querySelector(".cross");
  svg.addEventListener("mousemove", (e) => {
    const rect = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(values.length - 1, Math.round(((e.clientX - rect.left) / rect.width) * (values.length - 1))));
    const x = 3 + (i * (300 - 6)) / (values.length - 1);
    cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
    tip.innerHTML = `<b>${values[i]}</b> open findings<br>${esc(labels[i])}`;
    tip.hidden = false;
    tip.style.left = `${Math.min(window.innerWidth - 200, e.clientX + 12)}px`;
    tip.style.top = `${e.clientY - 44}px`;
  });
  svg.addEventListener("mouseleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
}

function syncHash() {
  if (S.tab === "findings") setQuery("findings", { ...S.f, show: S.f.show === "open" ? "" : S.f.show, sel: S.sel.findings });
  else if (S.tab === "pairs") setQuery("pairs", { ...S.p, sel: S.sel.pairs });
  else if (S.tab === "comments") setQuery("comments", { view: S.c.view === "client" ? "" : S.c.view, sel: S.sel.comments });
  else if (S.tab === "handoff") setQuery("handoff", { dev: S.h.dev, show: S.h.show === "pending" ? "" : S.h.show, sel: S.sel.handoff });
}

function route() {
  const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
  const p = new URLSearchParams(qs || "");
  S.tab = path || "overview";
  if (S.tab === "findings") {
    S.f = { q: p.get("q") || "", side: p.get("side") || "", platform: p.get("platform") || "", category: p.get("category") || "",
      severity: p.get("severity") || "", show: p.get("show") || "open", group: p.get("group") || "" };
    S.limit = 80;
  }
  if (S.tab === "pairs") S.p = { side: p.get("side") || "", status: p.get("status") || "" };
  if (S.tab === "comments") S.c.view = p.get("view") || "client";
  if (S.tab === "handoff") S.h = { dev: p.get("dev") || "", show: p.get("show") || "pending" };
  const sel = p.get("sel") || (S.tab === "pairs" && p.get("open")) || (S.tab === "findings" && /^[0-9a-f]{12}$/.test(S.f.q) && S.f.q) || "";
  if (sel && S.sel[S.tab] !== undefined) S.sel[S.tab] = sel;
  S.scrollSel = true;          // bring the selected row into view once the report is there
  render();
}

/* ---------------------------------------------------------------- boot */
(function boot() {
  const saved = localStorage.getItem("whipo-theme");
  if (saved) document.documentElement.dataset.theme = saved;
  $("#themebtn").addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("whipo-theme", next);
  });
  $("#runbtn").addEventListener("click", async () => {
    const res = await post("/api/run", {});
    if (res.status === 409) toast("A run is already in progress");
    else if (res.ok) { toast("Audit started"); S.status = { ...(S.status || {}), running: true }; renderRunState(); setTimeout(poll, 800); }
    else toast("Could not start the run");
  });
  window.addEventListener("hashchange", route);
  route();
  poll();
})();
