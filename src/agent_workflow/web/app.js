// Read-only studio view for the three-layer workflow store. Talks only to the local /api.
"use strict";

const ROLES = ["manager", "owner", "worker", "human", "channel", "receiver"];
// Each role is a bloub bot (github.com/jeremy-prt/bloub): shape + colour + resting expression.
const LOOK = {
  manager: { shape: "squircle", color: "#3b93f0", rest: "attentif" },
  owner: { shape: "cercle", color: "#f07a2e", rest: "neutre" },
  worker: { shape: "galet", color: "#2fbfa0", rest: "curieux" },
  human: { shape: "nuage", color: "#8b5cf6", rest: "neutre" },
  channel: { shape: "goutte", color: "#e152b0", rest: "excite" },
  receiver: { shape: "hexagone", color: "#f0b429", rest: "somnolent" },
};
const COLOR = Object.fromEntries(ROLES.map((r) => [r, LOOK[r].color]));

const NEXT_ZH = {
  "Owner prepares requirements and an execution request.": "负责人整理要求，准备交办执行。",
  "Owner arranges work for the current requirements.": "负责人按当前要求安排执行。",
  "Worker saves outputs and a continuation note.": "执行者保存成果，写好接续记录。",
  "Owner checks the actual output against current requirements.": "负责人对照当前要求检查实际成果。",
  "Owner reads saved work before deciding the next run.": "负责人先读已保存的工作，再决定下一轮。",
  "Human authorizes delivery of this exact version.": "使用者授权发送这一版。",
  "Delivery is confirmed; new feedback returns to the same owner.": "已确认送达；新的反馈回到同一位负责人。",
};

const I18N = {
  en: {
    title: "Agent Studio", langSwitch: "中文", live: "Live", offline: "Offline",
    filters: { all: "All", active: "In progress", attention: "Needs you", done: "Delivered" },
    noTasks: "No tasks yet — run the demo first.", pick: "Pick a task", loadFail: "Could not load this task.",
    owner: "Owner", destination: "Destination", revision: "Requirement", runs: "Runs", updated: "Updated",
    next: "Next", requirements: "Requirements", work: "Runs & outputs", delivery: "Approval & delivery", story: "Story",
    none: "Nothing yet", open: "Open", intact: "Intact", changed: "Changed on disk", missing: "Missing",
    truncated: "Truncated", round: (n) => `Run ${n}`, play: "Replay", pause: "Pause", liveBtn: "Live",
    approve: "Approved", authorize: "Authorized by", waitAuth: "Waiting for authorization",
    send: "Send", receipt: "Receipt", waitReceipt: "No receipt yet",
    flow: ["Ready", "Running", "Review", "Approved", "Delivered"],
    role: { manager: "Manager", owner: "Task owner", worker: "Worker", human: "Human", channel: "Channel", receiver: "Receiver" },
    name: { manager: "Blu", owner: "Mika", worker: "Pip", human: "You", channel: "Zip", receiver: "Box" },
    line: {
      manager: { idle: "Standing by", assigned: "Assigned", cancelled: "Called off" },
      owner: { plan: "Planning", review: "Reviewing", paused: "Paused", approved: "Approved", req: (v) => `Requirement v${v}` },
      worker: { idle: "Standing by", ready: "Getting ready", running: (n) => `Working · run ${n}`, done: (n) => `${n} run${n > 1 ? "s" : ""} done` },
      human: { watch: "Watching", authorize: "Your approval", input: "Your input", authorized: "Authorized" },
      channel: { idle: "Standing by", queued: "Ready to send", sending: "Sending", uncertain: "Awaiting receipt", not_sent: "Not sent", confirmed: "Delivered" },
      receiver: { wait: "Waiting", got: "Received" },
    },
    say: {
      "task.created": () => "New task in — over to the owner.",
      "requirement.added": (p) => `Requirement v${p.revision} logged.`,
      "requirement.unlocked": () => "Unlocked a requirement.",
      "run.queued": (p) => `Run requested for v${p.revision}.`,
      "run.claimed": () => "On it!",
      "run.heartbeat": () => "Still working — lease renewed.",
      "run.completed": () => "Output saved. Ready for review!",
      "run.recovered": () => "Recovered an expired run.",
      "run.stopped": () => "Stopped the run.",
      "task.control": (p, st) => `Task set to “${st(p.status)}”.`,
      "output.approved": () => "Looks right — approved!",
      "delivery.queued": () => "Go ahead and send it.",
      "delivery.started": () => "Off I go!",
      "delivery.result": (p) => (p.outcome === "not_sent" ? "Couldn't send it." : "Sent — waiting for a receipt."),
      "delivery.confirmed": () => "Got it — contents match!",
    },
    status: {
      ready: "Ready", running: "Running", review: "In review", approved: "Approved", delivered: "Delivered",
      waiting_input: "Waiting for input", paused: "Paused", cancelled: "Cancelled",
      queued: "Queued", completed: "Completed", interrupted: "Interrupted", active: "Active",
      valid: "Valid", superseded: "Superseded", sending: "Sending", uncertain: "Unconfirmed",
      not_sent: "Not sent", confirmed: "Confirmed", replaced: "Replaced", locked: "Locked",
    },
  },
  "zh-CN": {
    title: "Agent 工作室", langSwitch: "EN", live: "实时", offline: "已断开",
    filters: { all: "全部", active: "进行中", attention: "需要你", done: "已送达" },
    noTasks: "还没有任务，先运行演示。", pick: "选择一个任务", loadFail: "这个任务读取失败。",
    owner: "负责人", destination: "交付位置", revision: "要求", runs: "执行", updated: "更新",
    next: "下一步", requirements: "要求", work: "执行与成果", delivery: "批准与送达", story: "经过",
    none: "暂无", open: "查看", intact: "未改动", changed: "文件已被改动", missing: "文件缺失",
    truncated: "已截断", round: (n) => `第 ${n} 轮`, play: "回放", pause: "暂停", liveBtn: "实时",
    approve: "批准", authorize: "授权人", waitAuth: "等待授权",
    send: "发送", receipt: "签收", waitReceipt: "还没有回执",
    flow: ["待执行", "执行中", "待验收", "已批准", "已送达"],
    role: { manager: "总管", owner: "负责人", worker: "执行", human: "使用者", channel: "信使", receiver: "信箱" },
    name: { manager: "小蓝", owner: "小橙", worker: "小青", human: "你", channel: "小粉", receiver: "小黄" },
    line: {
      manager: { idle: "待命", assigned: "已分派", cancelled: "已收回" },
      owner: { plan: "安排中", review: "验收中", paused: "已暂停", approved: "已批准", req: (v) => `要求 v${v}` },
      worker: { idle: "待命", ready: "准备开工", running: (n) => `第 ${n} 轮执行中`, done: (n) => `完成 ${n} 轮` },
      human: { watch: "旁观中", authorize: "等你授权", input: "等你补充", authorized: "已授权" },
      channel: { idle: "待命", queued: "待发送", sending: "发送中", uncertain: "等待回执", not_sent: "未发出", confirmed: "已送达" },
      receiver: { wait: "等信中", got: "已签收" },
    },
    say: {
      "task.created": () => "新任务到了，交给负责人。",
      "requirement.added": (p) => `登记了要求 v${p.revision}。`,
      "requirement.unlocked": () => "解锁了一条要求。",
      "run.queued": (p) => `按要求 v${p.revision} 安排执行。`,
      "run.claimed": () => "收到，开工！",
      "run.heartbeat": () => "还在做，续一下租约。",
      "run.completed": () => "成果存好了，请验收！",
      "run.recovered": () => "回收了超时的执行。",
      "run.stopped": () => "这轮执行停下了。",
      "task.control": (p, st) => `任务改为「${st(p.status)}」。`,
      "output.approved": () => "没问题，批准这一版！",
      "delivery.queued": () => "可以发送。",
      "delivery.started": () => "出发，送过去！",
      "delivery.result": (p) => (p.outcome === "not_sent" ? "没能送出去。" : "送出去了，等对方确认。"),
      "delivery.confirmed": () => "收到啦，内容一致！",
    },
    status: {
      ready: "待执行", running: "执行中", review: "待验收", approved: "已批准", delivered: "已送达",
      waiting_input: "等待输入", paused: "已暂停", cancelled: "已取消",
      queued: "排队中", completed: "已完成", interrupted: "已中断", active: "有效",
      valid: "有效", superseded: "已失效", sending: "发送中", uncertain: "未确认",
      not_sent: "未发出", confirmed: "已确认", replaced: "已替换", locked: "已锁定",
    },
  },
};

const TONE = {
  delivered: "ok", confirmed: "ok", completed: "ok", valid: "ok", active: "ok", approved: "ok",
  running: "run", sending: "run", queued: "run", review: "run",
  waiting_input: "warn", paused: "warn", uncertain: "warn", interrupted: "warn",
  cancelled: "bad", not_sent: "bad",
};
const FLOW = ["ready", "running", "review", "approved", "delivered"];
const FILTERS = {
  all: () => true,
  active: (x) => ["ready", "running", "review"].includes(x.status),
  attention: (x) => ["approved", "waiting_input", "paused"].includes(x.status),
  done: (x) => x.status === "delivered",
};
const KIND_ROLE = {
  "task.created": "manager", "run.claimed": "worker", "run.completed": "worker", "run.heartbeat": "worker",
  "delivery.queued": "human", "delivery.started": "channel", "delivery.result": "channel", "delivery.confirmed": "receiver",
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
  mode: "live", // or "replay"
  cursor: 0, // events shown while replaying
  playing: null,
};
// The stage is built once per task and language, then updated in place so animations carry over.
const stage = { card: null, el: null, task: null, lang: null, stations: {}, bubble: null,
  bar: null, flow: null, slots: null, holder: null, at: -1, delivered: false, ro: null, beam: null };

const $ = (id) => document.getElementById(id);
const t = () => I18N[state.lang];
const motionOK = () => !matchMedia("(prefers-reduced-motion: reduce)").matches;
const statusName = (s) => t().status[s] || s;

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

const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}

/* ---------- bots ---------- */
const B = window.Bloub;
const VB = B ? B.DEMI_VIEWBOX : 158;
let uidSeq = 0;

// One live bot = one engine + one SVG, redrawn from `engine.sample(clock)`.
class Bot {
  constructor(role, opts = {}) {
    this.role = role;
    this.look = LOOK[role];
    this.ink = this.look.color;
    this.paper = opts.paper || "#ffffff";
    this.uid = "b" + (++uidSeq);
    this.engine = B ? new B.BotEngine(B.RAYON, opts.state || "idle",
      B.SHAPE_BY_ID.get(this.look.shape)?.radii ?? null, B.EXPRESSION_BY_ID.get(opts.expr || this.look.rest) ?? null) : null;
    this.el = s("svg", { viewBox: `${-VB} ${-VB} ${VB * 2} ${VB * 2}`, class: "bot", "aria-hidden": "true" });
    this.frozen = opts.frozen;
    this.draw(opts.frozen ?? 0);
  }
  set(state, expr, now) {
    if (!this.engine) return;
    if (state) this.engine.setState(state, now);
    if (expr !== undefined) this.engine.setExpression(B.EXPRESSION_BY_ID.get(expr) ?? null, now);
  }
  gaze(look, now) { this.engine?.setLook(look, now); }
  draw(t) {
    if (!this.engine) {
      this.el.replaceChildren(s("circle", { r: 100, fill: this.ink }));
      return;
    }
    const f = this.engine.sample(t);
    const mask = this.uid + "m";
    const kids = [];
    const grads = f.arcs.map((a) => s("linearGradient", { id: `${this.uid}-${a.id}`, gradientUnits: "userSpaceOnUse",
      x1: a.grad.x1, y1: a.grad.y1, x2: a.grad.x2, y2: a.grad.y2 },
      ...a.grad.stops.map((c, i) => s("stop", { offset: i / (a.grad.stops.length - 1), "stop-color": c }))));
    const holes = f.eyes.map((e) => s("path", { d: e.d, transform: e.matrix, opacity: e.alpha, fill: "#000" }));
    if (f.notch) holes.push(s("circle", { cx: f.notch.x, cy: f.notch.y, r: f.notch.r, fill: "#000" }));
    kids.push(s("defs", {}, s("mask", { id: mask, maskUnits: "userSpaceOnUse", x: -VB, y: -VB, width: VB * 2, height: VB * 2 },
      s("path", { d: f.bodyPath, fill: "#fff" }), ...holes), ...grads));
    const arcs = (side) => s("g", { fill: "none", "stroke-linecap": "round" },
      ...f.arcs.map((a) => s("path", { d: a[side], stroke: `url(#${this.uid}-${a.id})`, "stroke-width": a.width, opacity: a.opacity })));
    const dots = () => s("g", {}, ...f.dots.map((d) => {
      const fill = d.color ?? (d.depth === undefined ? this.ink : B.mixHex(this.paper, this.ink, d.depth));
      return d.d ? s("path", { d: d.d, fill, opacity: d.opacity, transform: `translate(${d.x} ${d.y}) rotate(${d.rot ?? 0}) scale(${B.RAYON})` })
        : s("circle", { cx: d.x, cy: d.y, r: d.r, fill, opacity: d.opacity });
    }));
    kids.push(arcs("back"));
    if (f.dotsBehind) kids.push(dots());
    kids.push(s("g", { opacity: f.bodyAlpha },
      s("path", { d: f.bodyPath, fill: "#fff", class: "eye-fill" }),
      s("g", { mask: `url(#${mask})` }, s("rect", { x: -VB, y: -VB, width: VB * 2, height: VB * 2, fill: this.ink }))));
    if (!f.dotsBehind) kids.push(dots());
    if (f.notif) kids.push(s("circle", { cx: f.notif.x, cy: f.notif.y, r: f.notif.r, fill: B.NOTIF_BLUE }));
    kids.push(arcs("front"));
    this.el.replaceChildren(...kids);
  }
}

// The one animation loop: runs only while live bots are on screen and the tab is visible.
const loop = { bots: new Set(), clock: 0, last: 0, raf: 0 };
function tick(ms) {
  loop.raf = 0;
  if (loop.last && ms - loop.last < 30) { // ~30 fps is plenty for drift and blinks
    loop.raf = requestAnimationFrame(tick);
    return;
  }
  const dt = loop.last ? Math.min((ms - loop.last) / 1000, 0.064) : 0;
  loop.last = ms;
  loop.clock += dt;
  for (const bot of loop.bots) {
    if (!bot.el.isConnected) { loop.bots.delete(bot); continue; }
    bot.draw(loop.clock);
  }
  if (loop.bots.size && !document.hidden) loop.raf = requestAnimationFrame(tick);
  else loop.last = 0;
}
function animate(bot) {
  if (!motionOK()) return bot;
  loop.bots.add(bot);
  if (!loop.raf && !document.hidden) loop.raf = requestAnimationFrame(tick);
  return bot;
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && loop.bots.size && !loop.raf) loop.raf = requestAnimationFrame(tick);
});

// Static face for lists and the story: one frozen frame, no loop.
const faceCache = new Map();
function avatar(role, expr) {
  const key = role + ":" + (expr || "");
  let svg = faceCache.get(key);
  if (!svg) {
    svg = new Bot(role, { expr, frozen: 0.9 }).el;
    svg.setAttribute("viewBox", "-118 -118 236 236"); // crop to the body for small faces
    faceCache.set(key, svg);
  }
  const el = h("span", { class: "ava", style: `--c:${COLOR[role]}` });
  el.append(svg.cloneNode(true));
  return el;
}

/* ---------- reading the story ---------- */
function roleOf(e, owner) {
  const a = e.actor || "";
  for (const r of ["manager", "worker", "human", "channel", "receiver"]) if (a === r || a.startsWith(r + ":")) return r;
  if (a === owner || a.startsWith("owner")) return "owner";
  return KIND_ROLE[e.kind] || "owner";
}

// Rebuild what the stage looked like after the first n events.
function sceneOf(events, n) {
  const sc = { status: null, revision: 0, queued: false, claimed: 0, completed: 0, delivery: null };
  for (const e of events.slice(0, n)) {
    const p = e.payload || {};
    switch (e.kind) {
      case "task.created": sc.status = "ready"; break;
      case "requirement.added":
        sc.revision = p.revision ?? sc.revision; sc.queued = false; sc.delivery = null;
        if (!["running", "paused", "waiting_input"].includes(sc.status)) sc.status = "ready";
        break;
      case "run.queued": sc.queued = true; break;
      case "run.claimed": sc.queued = false; sc.claimed++; sc.status = "running"; break;
      case "run.completed": sc.completed++; sc.status = "review"; break;
      case "run.recovered": case "run.stopped": sc.status = "ready"; break;
      case "task.control": sc.status = p.status || sc.status; sc.queued = false; sc.delivery = null; break;
      case "output.approved": sc.status = "approved"; sc.delivery = null; break;
      case "delivery.queued": sc.delivery = "queued"; break;
      case "delivery.started": sc.delivery = "sending"; break;
      case "delivery.result": sc.delivery = p.outcome || sc.delivery; break;
      case "delivery.confirmed": sc.delivery = "confirmed"; if (sc.status === "approved") sc.status = "delivered"; break;
    }
  }
  return sc;
}

function holderOf(sc) {
  switch (sc.status) {
    case null: return "manager";
    case "running": return "worker";
    case "ready": case "review": return sc.queued ? "worker" : "owner";
    case "approved": return sc.delivery ? "channel" : "human";
    case "delivered": return "receiver";
    case "waiting_input": return "human";
    case "cancelled": return "manager";
    default: return "owner";
  }
}

const LIST_FACE = { running: "curieux", review: "mefiant", approved: "surpris", delivered: "heureux",
  waiting_input: "surpris", paused: "somnolent", cancelled: "triste" };

function listHolder(status) {
  return { running: "worker", approved: "human", delivered: "receiver", waiting_input: "human", cancelled: "manager" }[status] || "owner";
}

function stationLine(role, sc, holder) {
  const L = t().line[role];
  switch (role) {
    case "manager": return sc.status === "cancelled" ? L.cancelled : sc.status ? L.assigned : L.idle;
    case "owner":
      if (sc.status === "paused") return L.paused;
      if (holder === "owner") return sc.status === "review" ? L.review : L.plan;
      if (["approved", "delivered"].includes(sc.status)) return L.approved;
      return sc.revision ? L.req(sc.revision) : L.plan;
    case "worker":
      if (sc.status === "running") return L.running(sc.claimed);
      if (sc.queued) return L.ready;
      return sc.completed ? L.done(sc.completed) : L.idle;
    case "human":
      if (sc.status === "waiting_input") return L.input;
      if (holder === "human") return L.authorize;
      return sc.delivery ? L.authorized : L.watch;
    case "channel": return L[sc.delivery] || L.idle;
    case "receiver": return sc.delivery === "confirmed" ? L.got : L.wait;
  }
  return "";
}

function sayOf(e) {
  const f = t().say[e.kind];
  return f ? f(e.payload || {}, statusName) : e.kind;
}

function quoteOf(e, runsById) {
  const p = e.payload || {};
  if (e.kind === "run.completed") return runsById[p.run_id]?.handoff || "";
  return p.text || p.objective || p.reason || p.evidence || p.evidence_id || "";
}

/* ---------- small pieces ---------- */
const chip = (status) => h("span", { class: "chip " + (TONE[status] || "") }, statusName(status));
const tag = (text) => h("span", { class: "tag" }, text);

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const sec = Math.round((Date.now() - d) / 1000);
  const rel = new Intl.RelativeTimeFormat(state.lang, { numeric: "auto" });
  if (sec < 60) return rel.format(-sec, "second");
  if (sec < 3600) return rel.format(-Math.round(sec / 60), "minute");
  if (sec < 86400) return rel.format(-Math.round(sec / 3600), "hour");
  return d.toLocaleDateString(state.lang, { month: "short", day: "numeric" });
}
const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString(state.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "");
const short = (id) => (id ? id.replace(/^([a-z]+-)?([0-9a-f]{6})[0-9a-f]+$/, "$1$2") : "");
const size = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const nextText = (s) => (state.lang === "zh-CN" && NEXT_ZH[s]) || s;

function dots(status) {
  const at = FLOW.indexOf(status);
  return h("span", { class: "dots" + (at < 0 ? " side" : "") },
    FLOW.map((_, i) => h("i", { class: i < at || status === "delivered" ? "on" : i === at ? "now" : "" })));
}

async function api(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(r.status);
  return r.json();
}

/* ---------- chrome and list ---------- */
function renderChrome() {
  document.documentElement.lang = state.lang;
  document.title = t().title;
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t()[el.dataset.i18n]));
  $("lang").textContent = t().langSwitch;
  $("filters").replaceChildren(...Object.keys(FILTERS).map((k) => {
    const n = state.tasks.filter(FILTERS[k]).length;
    return h("button", { class: "filter" + (state.filter === k ? " on" : ""), type: "button",
      onclick: () => { state.filter = k; renderChrome(); renderList(); } }, t().filters[k], h("b", {}, n));
  }));
}

function setLive(ok) {
  const el = $("live");
  el.textContent = ok ? t().live : t().offline;
  el.classList.toggle("down", !ok);
}

function renderList() {
  const rows = state.tasks.filter(FILTERS[state.filter]);
  if (!rows.length) {
    $("task-list").replaceChildren(h("li", { class: "empty" }, t().noTasks));
    return;
  }
  $("task-list").replaceChildren(...rows.map((task) => {
    const who = listHolder(task.status);
    return h("li", {}, h("button", { class: "task" + (task.id === state.current ? " on" : ""), type: "button",
      style: `--c:${COLOR[who]}`, onclick: () => select(task.id) },
      avatar(who, LIST_FACE[task.status]),
      h("div", { class: "task-main" },
        h("div", { class: "task-top" }, h("span", { class: "task-id" }, task.id), chip(task.status)),
        h("div", { class: "task-obj" }, task.objective),
        h("div", { class: "task-foot" }, dots(task.status),
          h("span", {}, `v${task.revision}`),
          h("span", {}, `${t().runs} ${task.runs_used}/${task.max_runs}`),
          h("span", { class: "grow" }, when(task.last_event_at || task.updated_at))))));
  }));
}

/* ---------- stage ---------- */
const ICON = {
  play: () => s("svg", { viewBox: "0 0 16 16", "aria-hidden": "true" }, s("path", { d: "M5 3.2v9.6c0 .5.6.8 1 .5l7.2-4.8a.6.6 0 0 0 0-1L6 2.7c-.4-.3-1 0-1 .5z", fill: "currentColor" })),
  pause: () => s("svg", { viewBox: "0 0 16 16", "aria-hidden": "true" }, s("rect", { x: 4, y: 3, width: 3, height: 10, rx: 1, fill: "currentColor" }), s("rect", { x: 9, y: 3, width: 3, height: 10, rx: 1, fill: "currentColor" })),
};

// What each bot is doing in a scene: a bloub state (the motion) and a resting expression.
function moodOf(role, sc, holder) {
  const hold = role === holder;
  const rest = LOOK[role].rest;
  if (sc.status === "cancelled") return { state: "sleep" };
  switch (role) {
    case "manager": return hold ? { state: "idle", expr: "attentif" } : { state: "idle", expr: sc.status === "delivered" ? "heureux" : rest };
    case "owner":
      if (sc.status === "paused") return { state: "sleep" };
      if (hold && sc.status === "review") return { state: "idle", expr: "mefiant" };
      if (hold) return { state: "idle", expr: "attentif" };
      return { state: "idle", expr: ["approved", "delivered"].includes(sc.status) ? "fier" : rest };
    case "worker":
      if (sc.status === "running") return { state: "thinking" };
      if (hold) return { state: "idle", expr: "excite" };
      return { state: "idle", expr: sc.completed ? "heureux" : "somnolent" };
    case "human":
      if (hold) return { state: "alert" };
      return { state: "idle", expr: sc.delivery ? "heureux" : rest };
    case "channel":
      if (sc.delivery === "sending") return { state: "comet" };
      if (sc.delivery === "uncertain") return { state: "notify" };
      if (sc.delivery === "not_sent") return { state: "idle", expr: "triste" };
      if (hold) return { state: "idle", expr: "excite" };
      return sc.delivery === "confirmed" ? { state: "idle", expr: "fier" } : { state: "idle", expr: "blase" };
    case "receiver":
      if (sc.delivery === "confirmed") return { state: "idle", expr: "hilare" };
      return { state: "idle", expr: sc.delivery ? "attentif" : "somnolent" };
  }
  return { state: "idle", expr: rest };
}

function buildStage() {
  stage.ro?.disconnect();
  const el = h("div", { class: "stage" });
  const crowd = h("div", { class: "crowd" });
  stage.stations = {};
  for (const r of ROLES) {
    const bot = animate(new Bot(r));
    const st = h("div", { class: "st", "data-role": r, style: `--c:${COLOR[r]}` },
      h("div", { class: "body" }, h("div", { class: "halo" }), bot.el),
      h("div", { class: "plate" }, h("b", {}, t().name[r]), h("span", {}, t().role[r])),
      h("div", { class: "st-status" }));
    st.bot = bot;
    st.addEventListener("pointermove", (e) => aimAt(st, e));
    st.addEventListener("pointerleave", () => bot.gaze(null, loop.clock));
    crowd.append(st);
    stage.stations[r] = st;
  }
  stage.beam = h("div", { class: "beam", "aria-hidden": "true" });
  stage.bubble = h("div", { class: "bubble", role: "status" }, h("span", { class: "bubble-who" }), h("span", { class: "bubble-text" }));
  el.append(stage.beam, crowd, stage.bubble);

  const play = h("button", { class: "rp-play", type: "button", onclick: togglePlay });
  const range = h("input", { class: "rp-range", type: "range", min: 0, max: 0, value: 0, step: 1,
    oninput: (e) => seek(+e.target.value) });
  const label = h("span", { class: "rp-step" });
  const live = h("button", { class: "rp-live", type: "button", onclick: goLive });
  stage.bar = { play, range, label, live };
  stage.flow = h("div", { class: "flow" });

  stage.el = el;
  stage.card = h("section", { class: "stage-card" }, el,
    h("div", { class: "stage-foot" }, stage.flow, h("div", { class: "replay" }, play, range, label, live)));
  stage.task = state.current;
  stage.lang = state.lang;
  stage.holder = null;
  stage.at = -1;
  stage.delivered = false;
  stage.ro = new ResizeObserver(() => placeAll());
  stage.ro.observe(el);
}

// Hovering a bot makes it look at the pointer, like bloub's follow mode.
function aimAt(st, e) {
  if (!B || e.pointerType === "touch") return;
  const box = st.bot.el.getBoundingClientRect();
  if (!box.width) return;
  const nx = Math.max(-1, Math.min(1, (e.clientX - (box.left + box.width / 2)) / box.width));
  const ny = Math.max(-1, Math.min(1, (e.clientY - (box.top + box.height / 2)) / box.height));
  st.bot.gaze({ ...B.lookTarget({ nx, ny, tour: 1, pointer: true }), yaw: nx * 22, spin: 0 }, loop.clock);
}

function centre(role) {
  const S = stage.el.getBoundingClientRect();
  const C = stage.stations[role].bot.el.getBoundingClientRect();
  return { x: C.left - S.left + C.width / 2, y: C.top - S.top + C.height / 2, w: C.width };
}

// Handoff: a glowing beam from the previous holder to the new one.
function handoff(from, to) {
  if (!from || from === to || !motionOK() || stage.el.classList.contains("narrow")) return;
  const a = centre(from), b = centre(to);
  const dx = b.x - a.x, dy = b.y - a.y;
  const len = Math.hypot(dx, dy);
  const beam = stage.beam;
  beam.style.width = len + "px";
  beam.style.left = a.x + "px";
  beam.style.top = a.y + "px";
  beam.style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
  beam.style.setProperty("--from", COLOR[from]);
  beam.style.setProperty("--to", COLOR[to]);
  beam.getAnimations().forEach((x) => x.cancel());
  beam.animate([
    { clipPath: "inset(0 100% 0 0)", opacity: 1 },
    { clipPath: "inset(0 0 0 0)", opacity: 1, offset: 0.55 },
    { clipPath: "inset(0 0 0 100%)", opacity: 0 },
  ], { duration: 950, easing: "cubic-bezier(.4,0,.2,1)" });
}

function placeBubble() {
  const b = stage.bubble;
  if (!b.classList.contains("on") || stage.el.classList.contains("narrow")) {
    b.style.left = b.style.top = "";
    return;
  }
  const S = stage.el.getBoundingClientRect();
  const C = stage.stations[b.dataset.role].bot.el.getBoundingClientRect();
  const cx = C.left - S.left + C.width / 2;
  const left = Math.max(12, Math.min(S.width - b.offsetWidth - 12, cx - b.offsetWidth / 2));
  b.style.left = left + "px";
  b.style.top = Math.max(10, C.top - S.top - b.offsetHeight - 6) + "px";
  b.style.setProperty("--tail", `${cx - left}px`);
}

function placeAll() {
  if (!stage.el?.isConnected) return;
  stage.el.classList.toggle("narrow", stage.el.clientWidth < 640);
  placeBubble();
}

function showBubble(e, pop) {
  const b = stage.bubble;
  if (!e) { b.classList.remove("on"); return; }
  const r = roleOf(e, state.snapshot.task.owner);
  b.dataset.role = r;
  b.style.setProperty("--c", COLOR[r]);
  b.querySelector(".bubble-who").textContent = t().name[r];
  b.querySelector(".bubble-text").textContent = sayOf(e);
  b.classList.add("on");
  placeBubble();
  if (!pop || !motionOK()) return;
  b.animate([{ transform: "translateY(6px) scale(.92)", opacity: 0 }, { transform: "none", opacity: 1 }],
    { duration: 260, easing: "cubic-bezier(.2,.8,.2,1)" });
  // the speaker reacts: a wink, or the event's own motion
  const st = stage.stations[r];
  const now = loop.clock;
  const flash = { "run.completed": "wide", "output.approved": "wink", "delivery.queued": "wink", "task.created": "notify",
    "requirement.added": "exclaim", "run.queued": "exclaim" }[e.kind];
  if (flash && st) {
    st.bot.set(flash, undefined, now);
    st.flashUntil = now + 1.3;
  }
}

function paintFlow(status) {
  const at = FLOW.indexOf(status);
  stage.flow.replaceChildren(...FLOW.map((f, i) => h("div", {
    class: "step" + (i < at || status === "delivered" ? " done" : "") + (i === at && status !== "delivered" ? " now" : ""),
  }, h("i", { class: "node" }), h("span", { class: "lbl" }, t().flow[i]))));
}

function paintBar(n, total, events) {
  const { play, range, label, live } = stage.bar;
  range.max = total;
  range.value = n;
  range.disabled = !total;
  range.style.setProperty("--p", total ? `${(n / total) * 100}%` : "0%");
  range.setAttribute("aria-label", t().play);
  label.textContent = `${n} / ${total}` + (n ? ` · ${clock(events[n - 1].created_at)}` : "");
  play.replaceChildren(state.playing ? ICON.pause() : ICON.play());
  play.setAttribute("aria-label", state.playing ? t().pause : t().play);
  play.title = state.playing ? t().pause : t().play;
  play.disabled = !total;
  live.textContent = t().liveBtn;
  live.classList.toggle("on", state.mode === "live");
}

function liveScene(snap) {
  const sc = sceneOf(snap.events, snap.events.length);
  sc.status = snap.task.status; // the stored status is authoritative
  return sc;
}

function paintStage(animate) {
  const snap = state.snapshot;
  const events = snap.events;
  const n = state.mode === "live" ? events.length : Math.min(state.cursor, events.length);
  const sc = state.mode === "live" ? liveScene(snap) : sceneOf(events, n);
  const holder = holderOf(sc);
  const moved = n !== stage.at;
  const now = loop.clock;
  for (const r of ROLES) {
    const st = stage.stations[r];
    st.classList.toggle("hold", r === holder);
    st.classList.toggle("ask", r === "human" && holder === "human");
    st.querySelector(".st-status").textContent = stationLine(r, sc, holder);
    st.setAttribute("aria-label", `${t().role[r]} · ${stationLine(r, sc, holder)}`);
    const m = moodOf(r, sc, holder);
    st.mood = m;
    if (!(animate && moved)) st.flashUntil = 0;
    if (!(st.flashUntil > now)) st.bot.set(m.state, m.expr ?? LOOK[r].rest, now);
    else st.bot.set(undefined, m.expr ?? LOOK[r].rest, now);
    if (!motionOK()) st.bot.draw(now + 1);
  }
  stage.el.classList.toggle("cancelled", sc.status === "cancelled");
  stage.el.classList.toggle("narrow", stage.el.clientWidth < 640);
  if (animate && moved) handoff(stage.holder, holder);
  stage.holder = holder;
  showBubble(n ? events[n - 1] : null, animate && moved);
  if (animate && moved && sc.status === "delivered" && !stage.delivered) {
    stage.stations.receiver.bot.set("burst", undefined, now);
    stage.stations.receiver.flashUntil = now + 2.5;
  }
  stage.delivered = sc.status === "delivered";
  stage.at = n;
  paintFlow(sc.status);
  paintBar(n, events.length, events);
}

// After a one-off reaction, settle back into the scene's mood.
setInterval(() => {
  if (!stage.el?.isConnected) return;
  const now = loop.clock;
  for (const st of Object.values(stage.stations)) {
    if (st.flashUntil && st.flashUntil <= now && st.mood) {
      st.flashUntil = 0;
      st.bot.set(st.mood.state, st.mood.expr ?? LOOK[st.dataset.role].rest, now);
    }
  }
}, 250);

/* ---------- replay ---------- */
function stopPlay() {
  clearInterval(state.playing);
  state.playing = null;
}

function step() {
  const total = state.snapshot?.events.length || 0;
  if (state.cursor >= total) return goLive();
  state.cursor++;
  paintStage(true);
  markStory();
}

function togglePlay() {
  if (!state.snapshot) return;
  if (state.playing) {
    stopPlay();
    paintStage(false);
    return;
  }
  const total = state.snapshot.events.length;
  if (!total) return;
  if (state.mode === "live" || state.cursor >= total) {
    state.mode = "replay";
    state.cursor = 0;
  }
  state.playing = setInterval(step, motionOK() ? 1200 : 700);
  paintStage(false);
  markStory();
}

function seek(n) {
  if (!state.snapshot) return;
  stopPlay();
  const total = state.snapshot.events.length;
  state.mode = n >= total ? "live" : "replay";
  state.cursor = Math.max(0, Math.min(n, total));
  paintStage(true);
  markStory();
}

function goLive() {
  stopPlay();
  state.mode = "live";
  if (state.snapshot && stage.el) {
    paintStage(true);
    markStory();
  }
}

function markStory() {
  const list = stage.slots?.grid.querySelector(".story");
  if (!list) return;
  const replaying = state.mode === "replay";
  list.classList.toggle("replaying", replaying);
  for (const li of list.children) {
    const i = +li.dataset.i;
    li.classList.toggle("future", replaying && i >= state.cursor);
    li.classList.toggle("now", replaying && i === state.cursor - 1);
  }
}

/* ---------- detail ---------- */
function card(title, count, body, cls = "") {
  return h("section", { class: "card " + cls },
    h("h2", {}, title, count != null ? h("span", { class: "count" }, count) : null),
    body.length ? body : h("div", { class: "none" }, t().none));
}

function headParts(snap) {
  const task = snap.task;
  const used = state.tasks.find((x) => x.id === task.id)?.runs_used ?? snap.runs.length;
  const fact = (k, v) => h("span", { class: "fact" }, k, h("b", {}, v));
  return [
    h("div", { class: "head" },
      h("div", { class: "head-main" }, h("div", { class: "task-id" }, task.id), h("h1", {}, task.objective)),
      chip(task.status)),
    h("div", { class: "facts" },
      fact(t().owner, task.owner), fact(t().destination, task.destination),
      fact(t().revision, `v${task.revision}`), fact(t().runs, `${used}/${task.max_runs}`),
      fact(t().updated, when(task.updated_at))),
  ];
}

function nextBanner(snap) {
  const sc = liveScene(snap);
  const who = holderOf(sc);
  const name = t().name[who] !== t().role[who] && who !== "receiver" ? ` ${t().name[who]}` : "";
  return h("div", { class: "next", style: `--c:${COLOR[who]}` }, avatar(who),
    h("div", { class: "next-body" },
      h("div", { class: "next-who" }, `${t().next} · ${t().role[who]}${name} · ${stationLine(who, sc, who)}`),
      h("div", { class: "next-what" }, nextText(snap.task.next_action))));
}

function storyCard(snap) {
  const owner = snap.task.owner;
  const runsById = Object.fromEntries(snap.runs.map((r) => [r.id, r]));
  const items = snap.events.map((e, i) => {
    const r = roleOf(e, owner);
    const q = quoteOf(e, runsById);
    return h("li", { "data-i": i, style: `--c:${COLOR[r]}` },
      h("button", { class: "line", type: "button", title: e.actor, onclick: () => seek(i + 1) },
        avatar(r),
        h("div", { class: "line-body" },
          h("div", { class: "line-head" }, h("b", {}, t().name[r]),
            t().name[r] !== t().role[r] ? h("span", { class: "line-role" }, t().role[r]) : null,
            h("time", { datetime: e.created_at }, clock(e.created_at))),
          h("div", { class: "line-say" }, sayOf(e)),
          q ? h("div", { class: "line-quote" }, q) : null)));
  });
  return card(t().story, snap.events.length, items.length ? [h("ol", { class: "story" }, items)] : [], "story-card");
}

function requirementsCard(reqs) {
  return card(t().requirements, reqs.length, reqs.map((r) => h("div", { class: "row" + (r.status === "replaced" ? " gone" : "") },
    tag(`v${r.revision}`),
    h("div", { class: "row-main" }, h("div", { class: "row-title" }, r.text), h("div", { class: "row-sub mono" }, r.source)),
    chip(r.status))));
}

function integrity(a) {
  if (a.intact) return h("span", { class: "chip ok" }, t().intact);
  if (a.size == null) return h("span", { class: "chip bad" }, t().missing);
  return h("span", { class: "chip bad" }, t().changed);
}

function workCard(runs, artifacts, approvals) {
  const byRun = Object.fromEntries(artifacts.map((a) => [a.run_id, a]));
  const approved = new Set(approvals.filter((a) => a.status === "valid").map((a) => a.artifact_id));
  return card(t().work, runs.length, runs.map((r, i) => {
    const a = byRun[r.id];
    return h("div", { class: "run-row" },
      h("div", { class: "run-head" }, h("b", {}, t().round(i + 1)), tag(`v${r.revision}`), chip(r.status),
        a && approved.has(a.id) ? chip("approved") : null,
        h("span", { class: "grow mono", title: r.worker || "" }, r.worker || "")),
      r.handoff ? h("div", { class: "quote" }, r.handoff) : null,
      a ? h("div", { class: "file" },
        h("span", { class: "file-name" }, a.path.split("/").pop()),
        a.size != null ? h("span", { class: "muted" }, size(a.size)) : null,
        h("span", { class: "muted mono", title: a.sha256 }, a.sha256.slice(0, 8)),
        h("span", { class: "grow" }),
        integrity(a),
        h("button", { class: "btn", type: "button", onclick: () => openArtifact(a) }, t().open)) : null);
  }));
}

function deliveryCard(approvals, deliveries) {
  const byApproval = Object.fromEntries(deliveries.map((d) => [d.approval_id, d]));
  return card(t().delivery, approvals.length, approvals.map((a) => {
    const d = byApproval[a.id];
    const stepRow = (role, done, text, extra) => h("li", { class: done ? "done" : "", style: `--c:${COLOR[role]}` },
      h("i", { class: "pip" }), h("span", { class: "chain-text" }, text), extra || null);
    return h("ol", { class: "chain" + (a.status === "superseded" ? " gone" : "") },
      stepRow("owner", true, `${t().approve} v${a.revision} · ${short(a.artifact_id)} → ${a.destination}`, chip(a.status)),
      stepRow("human", !!d, d ? `${t().authorize} ${d.authorized_by}` : t().waitAuth),
      stepRow("channel", d && !["queued", "not_sent"].includes(d.status), `${t().send}${d?.evidence_id && d.status !== "confirmed" ? " · " + d.evidence_id : ""}`,
        d ? chip(d.status === "confirmed" ? "confirmed" : d.status) : null),
      stepRow("receiver", d?.status === "confirmed",
        d?.status === "confirmed" ? `${t().receipt} · ${d.received_destination} · ${d.evidence_id}` : t().waitReceipt));
  }));
}

function renderDetail(animate = false) {
  const box = $("detail");
  const snap = state.snapshot;
  if (!state.current || !snap) {
    box.replaceChildren(h("div", { class: "hero" }, animate(new Bot("manager", { state: state.tasks.length ? "idle" : "sleep" })).el,
      h("div", { class: "hero-say" }, state.tasks.length ? t().pick : t().noTasks)));
    return;
  }
  if (!stage.card || stage.task !== snap.task.id || stage.lang !== state.lang || !box.contains(stage.card)) {
    stopPlay();
    state.mode = "live";
    buildStage();
    stage.slots = { head: h("div", { class: "slot-head" }), next: h("div", {}), grid: h("div", { class: "grid" }) };
    box.replaceChildren(stage.slots.head, stage.card, stage.slots.next, stage.slots.grid);
    animate = false;
  }
  stage.slots.head.replaceChildren(...headParts(snap));
  stage.slots.next.replaceChildren(nextBanner(snap));
  stage.slots.grid.replaceChildren(storyCard(snap),
    h("div", { class: "side" },
      requirementsCard(snap.requirements),
      workCard(snap.runs, snap.artifacts, snap.approvals),
      deliveryCard(snap.approvals, snap.deliveries)));
  paintStage(animate);
  markStory();
}

/* ---------- artifact viewer ---------- */
async function openArtifact(a) {
  const dlg = $("viewer");
  dlg.dataset.id = a.id;
  $("viewer-title").textContent = a.path;
  $("viewer-meta").replaceChildren(integrity(a), h("span", { class: "mono muted" }, a.sha256.slice(0, 16) + "…"));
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
      const grew = state.snapshot?.task.id === snap.task.id && snap.events.length > state.snapshot.events.length;
      state.sig.snap = sig;
      state.snapshot = snap;
      renderDetail(grew && state.mode === "live");
    }
  } catch {
    if (seq !== state.seq) return;
    state.snapshot = null;
    state.sig.snap = ""; // so the next successful read redraws
    stopPlay();
    $("detail").replaceChildren(h("div", { class: "hero" }, h("div", { class: "hero-say" }, t().loadFail)));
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

(() => {
  const logo = new Bot("owner", { frozen: 0.9 });
  logo.ink = "currentColor";
  logo.draw(0.9);
  logo.el.setAttribute("viewBox", "-112 -112 224 224");
  $("logo").append(logo.el);
  renderChrome();
  refresh();
  setInterval(refresh, 2000);
  // Relative times ("2 minutes ago") age without data changes.
  setInterval(() => { if (!$("viewer").open && !state.playing) { renderList(); if (state.snapshot) renderDetail(); } }, 30000);
})();
