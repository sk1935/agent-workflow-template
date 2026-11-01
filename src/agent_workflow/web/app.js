// Read-only viewer for the three-layer workflow store. Talks only to the local /api.
"use strict";

const I18N = {
  en: {
    title: "Agent Workflow", langSwitch: "中文", live: "Live", offline: "Offline",
    all: "All", active: "Active", attention: "Waiting", done: "Delivered",
    noTasks: "No tasks yet. Run the demo first.", pick: "Select a task",
    owner: "Owner", destination: "Destination", revision: "Requirement version", runs: "Runs",
    updated: "Updated", next: "Next", requirements: "Requirements", runsTitle: "Runs",
    outputs: "Outputs", approvals: "Approvals & delivery", history: "History",
    none: "None yet", open: "Open", intact: "Intact", changed: "Changed on disk", missing: "Missing",
    replaced: "Replaced", locked: "Locked", rev: "v", bytes: "bytes", truncated: "Truncated",
    handoff: "Handoff", runsShort: "Runs", worker: "Worker", lease: "Lease until", authorized: "Authorized by",
    evidence: "Evidence", received: "Received", loadFail: "Could not load this task.",
    flow: ["Ready", "Running", "Review", "Approved", "Delivered"],
    status: {
      ready: "Ready", running: "Running", review: "In review", approved: "Approved", delivered: "Delivered",
      waiting_input: "Waiting for input", paused: "Paused", cancelled: "Cancelled",
      queued: "Queued", completed: "Completed", interrupted: "Interrupted", active: "Active",
      valid: "Valid", superseded: "Superseded", sending: "Sending", uncertain: "Unconfirmed",
      not_sent: "Not sent", confirmed: "Confirmed", replaced: "Replaced", locked: "Locked",
    },
    events: {
      "task.created": "Task created", "requirement.added": "Requirement added", "requirement.unlocked": "Requirement unlocked",
      "run.queued": "Run requested", "run.claimed": "Run started", "run.completed": "Output saved",
      "run.heartbeat": "Lease renewed", "run.recovered": "Expired run recovered", "run.stopped": "Run stopped",
      "task.control": "Task control changed", "output.approved": "Output approved",
      "delivery.queued": "Delivery authorized", "delivery.started": "Sending", "delivery.result": "Send result",
      "delivery.confirmed": "Receipt confirmed",
    },
  },
  "zh-CN": {
    title: "Agent 协作", langSwitch: "EN", live: "实时", offline: "已断开",
    all: "全部", active: "进行中", attention: "待处理", done: "已送达",
    noTasks: "还没有任务，先运行演示。", pick: "选择一个任务",
    owner: "负责人", destination: "交付位置", revision: "要求版本", runs: "执行轮数",
    updated: "更新", next: "下一步", requirements: "要求", runsTitle: "执行",
    outputs: "成果", approvals: "批准与送达", history: "经过",
    none: "暂无", open: "查看", intact: "未改动", changed: "文件已被改动", missing: "文件缺失",
    replaced: "已替换", locked: "已锁定", rev: "v", bytes: "字节", truncated: "已截断",
    handoff: "接续记录", runsShort: "执行", worker: "执行者", lease: "租约到", authorized: "授权人",
    evidence: "证据", received: "接收", loadFail: "这个任务读取失败。",
    flow: ["待执行", "执行中", "待验收", "已批准", "已送达"],
    status: {
      ready: "待执行", running: "执行中", review: "待验收", approved: "已批准", delivered: "已送达",
      waiting_input: "等待输入", paused: "已暂停", cancelled: "已取消",
      queued: "排队中", completed: "已完成", interrupted: "已中断", active: "有效",
      valid: "有效", superseded: "已失效", sending: "发送中", uncertain: "未确认",
      not_sent: "未发出", confirmed: "已确认", replaced: "已替换", locked: "已锁定",
    },
    events: {
      "task.created": "建立任务", "requirement.added": "登记要求", "requirement.unlocked": "解锁要求",
      "run.queued": "安排执行", "run.claimed": "开始执行", "run.completed": "保存成果",
      "run.heartbeat": "续租", "run.recovered": "回收过期执行", "run.stopped": "停止执行",
      "task.control": "调整任务状态", "output.approved": "批准成果",
      "delivery.queued": "授权发送", "delivery.started": "开始发送", "delivery.result": "发送结果",
      "delivery.confirmed": "确认送达",
    },
  },
};

const TONE = {
  locked: "",
  delivered: "ok", confirmed: "ok", completed: "ok", valid: "ok", active: "ok", approved: "ok",
  running: "run", sending: "run", queued: "run", review: "run",
  waiting_input: "warn", paused: "warn", uncertain: "warn", interrupted: "warn",
  cancelled: "bad", not_sent: "bad",
};
const FLOW = ["ready", "running", "review", "approved", "delivered"];
const SIDE = new Set(["waiting_input", "paused", "cancelled"]);
const FILTERS = {
  all: () => true,
  active: (t) => ["ready", "running", "review", "approved"].includes(t.status),
  attention: (t) => ["waiting_input", "paused"].includes(t.status),
  done: (t) => t.status === "delivered",
};

function hashId() {
  try { return decodeURIComponent(location.hash.slice(1)) || null; } catch { return null; }
}

const state = {
  lang: localStorage.getItem("awf.lang") || (navigator.language.startsWith("zh") ? "zh-CN" : "en"),
  filter: "all",
  tasks: [],
  current: hashId(),
  seq: 0,
  busy: false,
  snapshot: null,
  sig: { list: "", snap: "" },
};

const $ = (id) => document.getElementById(id);
const t = () => I18N[state.lang];

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const chip = (status) => h("span", { class: "chip " + (TONE[status] || "") }, t().status[status] || status);

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const s = Math.round((Date.now() - d) / 1000);
  const rel = new Intl.RelativeTimeFormat(state.lang, { numeric: "auto" });
  if (s < 60) return rel.format(-s, "second");
  if (s < 3600) return rel.format(-Math.round(s / 60), "minute");
  if (s < 86400) return rel.format(-Math.round(s / 3600), "hour");
  return d.toLocaleDateString(state.lang, { month: "short", day: "numeric" });
}
const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString(state.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "");
const short = (id) => (id ? id.replace(/^([a-z]+-)?([0-9a-f]{6})[0-9a-f]+$/, "$1$2") : "");

async function api(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(r.status);
  return r.json();
}

/* ---------- chrome ---------- */
function renderChrome() {
  document.documentElement.lang = state.lang;
  document.title = t().title;
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t()[el.dataset.i18n]));
  $("lang").textContent = t().langSwitch;
  const f = $("filters");
  f.replaceChildren(...Object.keys(FILTERS).map((k) => {
    const n = state.tasks.filter(FILTERS[k]).length;
    return h("button", { class: "filter" + (state.filter === k ? " on" : ""), type: "button",
      onclick: () => { state.filter = k; renderChrome(); renderList(); } }, `${t()[k]} ${n}`);
  }));
}

function setLive(ok) {
  const el = $("live");
  el.textContent = ok ? t().live : t().offline;
  el.classList.toggle("down", !ok);
}

/* ---------- list ---------- */
function renderList() {
  const list = $("task-list");
  const rows = state.tasks.filter(FILTERS[state.filter]);
  if (!rows.length) {
    list.replaceChildren(h("li", { class: "empty" }, t().noTasks));
    return;
  }
  list.replaceChildren(...rows.map((task) => h("li", {},
    h("button", { class: "task" + (task.id === state.current ? " on" : ""), type: "button", onclick: () => select(task.id) },
      h("div", { class: "task-top" }, h("span", { class: "task-id" }, task.id), chip(task.status)),
      h("div", { class: "task-obj" }, task.objective),
      h("div", { class: "task-foot" },
        h("span", { title: t().revision }, `${t().rev}${task.revision}`),
        h("span", { title: t().runs }, `${t().runsShort} ${task.runs_used}/${task.max_runs}`),
        h("span", {}, when(task.last_event_at || task.updated_at)))))));
}

/* ---------- detail ---------- */
function flowBar(status) {
  const at = FLOW.indexOf(status);
  const side = SIDE.has(status);
  const wrap = h("div", {});
  wrap.append(h("div", { class: "flow" }, FLOW.map((s, i) => h("div", {
    class: "step" + (i < at ? " done" : "") + (i === at ? " now" : "") + (side && s === "ready" ? " side" : ""),
  }, h("div", { class: "node" }), t().flow[i]))));
  return wrap;
}

function card(title, count, body, wide) {
  return h("section", { class: "card" + (wide ? " wide" : "") },
    h("h2", {}, title, count != null ? h("span", { class: "count" }, count) : null),
    body.length ? body : h("div", { class: "row-sub", style: "padding-bottom:8px" }, t().none));
}

function requirementsCard(reqs) {
  return card(t().requirements, reqs.length, reqs.map((r) => h("div", { class: "row" },
    h("div", { class: "row-main" },
      h("div", { class: "row-title", style: r.status === "replaced" ? "text-decoration:line-through;opacity:.6" : "" }, r.text),
      h("div", { class: "row-sub mono" }, r.source)),
    h("div", { style: "display:flex;gap:6px;align-items:center" },
      h("span", { class: "tag" }, t().rev + r.revision),
      chip(r.status)))));
}

function runsCard(runs, artifacts) {
  const byRun = Object.fromEntries(artifacts.map((a) => [a.run_id, a]));
  return card(t().runsTitle, runs.length, runs.map((r) => h("div", { class: "row" },
    h("div", { class: "row-main" },
      h("div", { class: "row-title" }, h("span", { class: "mono" }, short(r.id)), "  ",
        h("span", { class: "tag" }, t().rev + r.revision)),
      h("div", { class: "row-sub" }, [r.worker && `${t().worker} ${r.worker}`, r.resource].filter(Boolean).join(" · ")),
      r.handoff ? h("div", { class: "handoff" }, r.handoff) : null),
    h("div", { style: "display:flex;flex-direction:column;gap:6px;align-items:flex-end" },
      chip(r.status),
      byRun[r.id] ? h("button", { class: "btn", type: "button", onclick: () => openArtifact(byRun[r.id]) }, t().open) : null))));
}

function integrity(a) {
  if (a.intact) return h("span", { class: "chip ok" }, t().intact);
  if (a.size == null) return h("span", { class: "chip bad" }, t().missing);
  return h("span", { class: "chip bad" }, t().changed);
}

function outputsCard(artifacts, approvals) {
  const approved = new Set(approvals.filter((a) => a.status === "valid").map((a) => a.artifact_id));
  return card(t().outputs, artifacts.length, artifacts.map((a) => h("div", { class: "row" },
    h("div", { class: "row-main" },
      h("div", { class: "row-title" }, a.path.split("/").pop(), approved.has(a.id) ? h("span", { style: "margin-left:8px" }, chip("approved")) : null),
      h("div", { class: "row-sub mono" }, `${short(a.run_id)} · sha256 ${a.sha256.slice(0, 12)}…` + (a.size != null ? ` · ${a.size} ${t().bytes}` : ""))),
    h("div", { style: "display:flex;gap:6px;align-items:center" }, integrity(a),
      h("button", { class: "btn", type: "button", onclick: () => openArtifact(a) }, t().open)))));
}

function approvalsCard(approvals, deliveries) {
  const byApproval = Object.fromEntries(deliveries.map((d) => [d.approval_id, d]));
  return card(t().approvals, approvals.length, approvals.map((a) => {
    const d = byApproval[a.id];
    return h("div", { class: "row" },
      h("div", { class: "row-main" },
        h("div", { class: "row-title" }, h("span", { class: "mono" }, short(a.artifact_id)), "  →  ", a.destination),
        h("div", { class: "row-sub" }, `${t().rev}${a.revision} · ${when(a.created_at)}`),
        d ? h("div", { class: "row-sub" }, [
          `${t().authorized} ${d.authorized_by}`,
          d.evidence_id && `${t().evidence} ${d.evidence_id}`,
          d.received_destination && `${t().received} ${d.received_destination}`,
        ].filter(Boolean).join(" · ")) : null),
      h("div", { style: "display:flex;flex-direction:column;gap:6px;align-items:flex-end" }, chip(a.status), d ? chip(d.status) : null));
  }));
}

function eventDetail(e) {
  const p = e.payload || {};
  if (p.text) return p.text;
  if (p.objective) return p.objective;
  if (p.reason) return `${t().status[p.status] || p.status} · ${p.reason}`;
  if (p.outcome) return `${t().status[p.outcome] || p.outcome}` + (p.evidence_id ? ` · ${p.evidence_id}` : "");
  if (p.evidence_id) return p.evidence_id;
  return "";
}

function historyCard(events) {
  const items = [...events].reverse().map((e) => h("li", { class: "ev k-" + e.kind.split(".")[0] },
    h("div", { class: "ev-time", title: e.created_at }, clock(e.created_at)),
    h("div", { class: "ev-rail" }),
    h("div", { class: "ev-body" },
      h("div", {}, h("span", { class: "ev-what" }, t().events[e.kind] || e.kind), h("span", { class: "ev-who" }, e.actor)),
      eventDetail(e) ? h("div", { class: "ev-detail" }, eventDetail(e)) : null)));
  return card(t().history, events.length, items.length ? [h("ol", { class: "timeline" }, items)] : [], true);
}

function renderDetail() {
  const box = $("detail");
  const s = state.snapshot;
  if (!state.current || !s) {
    box.replaceChildren(h("div", { class: "empty" }, state.tasks.length ? t().pick : t().noTasks));
    return;
  }
  const task = s.task;
  const used = state.tasks.find((x) => x.id === task.id)?.runs_used ?? s.runs.length;
  box.replaceChildren(
    h("div", { class: "head" },
      h("div", {}, h("div", { class: "task-id" }, task.id), h("h1", {}, task.objective)),
      chip(task.status)),
    h("div", { class: "facts" },
      h("span", {}, `${t().owner} `, h("b", {}, task.owner)),
      h("span", {}, `${t().destination} `, h("b", {}, task.destination)),
      h("span", {}, `${t().revision} `, h("b", {}, task.revision)),
      h("span", {}, `${t().runs} `, h("b", {}, `${used}/${task.max_runs}`)),
      h("span", {}, `${t().updated} `, h("b", {}, when(task.updated_at)))),
    h("div", { class: "next" }, h("span", { class: "label" }, t().next), h("span", {}, task.next_action)),
    flowBar(task.status),
    h("div", { class: "grid" },
      requirementsCard(s.requirements),
      runsCard(s.runs, s.artifacts),
      outputsCard(s.artifacts, s.approvals),
      approvalsCard(s.approvals, s.deliveries),
      historyCard(s.events)));
}

/* ---------- artifact viewer ---------- */
async function openArtifact(a) {
  const dlg = $("viewer");
  dlg.dataset.id = a.id;
  $("viewer-title").textContent = a.path;
  $("viewer-meta").replaceChildren(integrity(a), h("span", { class: "mono", style: "color:var(--muted)" }, a.sha256.slice(0, 16) + "…"));
  $("viewer-body").textContent = "…";
  dlg.showModal();
  try {
    const full = await api(`/api/tasks/${encodeURIComponent(state.current)}/artifacts/${encodeURIComponent(a.id)}`);
    if (dlg.dataset.id !== a.id) return;
    $("viewer-body").textContent = full.content;
    if (full.truncated) $("viewer-meta").append(h("span", { class: "chip warn" }, t().truncated));
  } catch {
    if (dlg.dataset.id === a.id) $("viewer-body").textContent = t().missing;
  }
}

/* ---------- data ---------- */
async function select(id) {
  state.current = id;
  history.replaceState(null, "", "#" + encodeURIComponent(id));
  state.sig.snap = "";
  renderList();
  await refreshSnapshot();
}

async function refreshSnapshot() {
  if (!state.current) return renderDetail();
  const want = state.current;
  const seq = ++state.seq;
  try {
    const snap = await api(`/api/tasks/${encodeURIComponent(want)}`);
    if (seq !== state.seq || want !== state.current) return; // a newer request or another task took over
    const sig = JSON.stringify(snap);
    if (sig !== state.sig.snap) {
      state.sig.snap = sig;
      state.snapshot = snap;
      renderDetail();
    }
  } catch {
    if (seq !== state.seq) return;
    state.snapshot = null;
    state.sig.snap = ""; // so the next successful read redraws
    $("detail").replaceChildren(h("div", { class: "empty" }, t().loadFail));
  }
}

async function refresh() {
  if (state.busy) return;
  state.busy = true;
  try {
    const { tasks } = await api("/api/tasks");
    setLive(true);
    const sig = JSON.stringify(tasks);
    if (sig !== state.sig.list) {
      state.sig.list = sig;
      state.tasks = tasks;
      if (!state.current && tasks.length) state.current = tasks[0].id;
      renderChrome();
      renderList();
    }
    await refreshSnapshot();
  } catch {
    setLive(false);
  } finally {
    state.busy = false;
  }
}

$("lang").addEventListener("click", () => {
  state.lang = state.lang === "en" ? "zh-CN" : "en";
  localStorage.setItem("awf.lang", state.lang);
  renderChrome();
  renderList();
  renderDetail();
  setLive(!$("live").classList.contains("down"));
});
$("viewer-close").addEventListener("click", () => $("viewer").close());
$("viewer").addEventListener("click", (e) => { if (e.target === $("viewer")) $("viewer").close(); });
window.addEventListener("hashchange", () => {
  const id = hashId();
  if (id && id !== state.current) select(id);
});

renderChrome();
refresh();
setInterval(refresh, 2000);
// Relative times ("2 minutes ago") age without data changes.
setInterval(() => { if (!$("viewer").open) { renderList(); renderDetail(); } }, 30000);
