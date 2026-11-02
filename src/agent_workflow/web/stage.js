// The robot stage and its replay: who holds the task, what each bot says, and the timeline bar.
import { state, t, h, s, motionOK, statusName, clock, who, itemsFor } from "./util.js";
import { ROLES, LOOK, COLOR, Bot, Bloub as B, loop, animate } from "./bots.js";

export const FLOW = ["ready", "running", "review", "approved", "delivered"];
const KIND_ROLE = {
  "task.created": "manager", "run.claimed": "worker", "run.completed": "worker", "run.heartbeat": "worker",
  "delivery.queued": "human", "delivery.started": "channel", "delivery.result": "channel", "delivery.confirmed": "receiver",
};

// Built once per task and language, then updated in place so animations carry over.
export const stage = { card: null, el: null, task: null, lang: null, stations: {}, bubble: null,
  bar: null, flow: null, slots: null, holder: null, at: -1, delivered: false, ro: null, beam: null };

/* ---------- reading the story ---------- */
export function roleOf(e, owner) {
  const a = e.actor || "";
  for (const r of ["manager", "worker", "human", "channel", "receiver"]) if (a === r || a.startsWith(r + ":")) return r;
  if (a === owner || a.startsWith("owner")) return "owner";
  return KIND_ROLE[e.kind] || "owner";
}

// Rebuild what the stage looked like after the first n events.
export function sceneOf(events, n) {
  // supplied: input or a question arrived after the latest control, so waiting_input is back with the owner.
  const sc = { status: null, revision: 0, queued: false, claimed: 0, completed: 0, delivery: null, asks: 0, supplied: false, ask: null };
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
      case "task.control":
        sc.status = p.status || sc.status; sc.queued = false; sc.supplied = false;
        if (p.status === "cancelled") { sc.delivery = null; sc.asks = 0; }
        break;
      case "question.asked": sc.asks++; sc.supplied = true; break;
      case "input.received": sc.supplied = true; break;
      case "question.answered": case "question.withdrawn": sc.asks = Math.max(0, sc.asks - 1); break;
      case "output.approved": sc.status = "approved"; sc.delivery = null; break;
      case "delivery.queued": sc.delivery = "queued"; break;
      case "delivery.started": sc.delivery = "sending"; break;
      case "delivery.result": sc.delivery = p.outcome || sc.delivery; break;
      case "delivery.confirmed": sc.delivery = "confirmed"; if (sc.status === "approved") sc.status = "delivered"; break;
    }
  }
  if (sc.asks && sc.status !== "cancelled") sc.ask = "answer_question";
  return sc;
}

// Live scene: the stored status and the engine's attention list are authoritative.
export function liveScene(snap) {
  const sc = sceneOf(snap.events, snap.events.length);
  sc.status = snap.task.status;
  sc.ask = itemsFor(snap.task.id)[0]?.kind || null;
  return sc;
}

export function holderOf(sc) {
  if (sc.ask && sc.status !== "cancelled") return "human";
  switch (sc.status) {
    case null: return "manager";
    case "running": return "worker";
    case "ready": case "review": return sc.queued ? "worker" : "owner";
    case "approved": return sc.delivery ? "channel" : "human";
    case "delivered": return "receiver";
    case "waiting_input": return sc.supplied ? "owner" : "human";
    case "cancelled": return "manager";
    default: return "owner";
  }
}

export const LIST_FACE = { running: "curieux", review: "mefiant", approved: "surpris", delivered: "heureux",
  waiting_input: "surpris", paused: "somnolent", cancelled: "triste" };

export function listHolder(status, asks) {
  if (asks && status !== "cancelled") return "human";
  return { running: "worker", approved: "human", delivered: "receiver", waiting_input: "human", cancelled: "manager" }[status] || "owner";
}

export function stationLine(role, sc, holder) {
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
      if (holder === "human" && sc.ask) return L[sc.ask] || L.authorize;
      if (holder === "human" && sc.status === "waiting_input") return L.input;
      if (holder === "human") return L.authorize;
      return sc.delivery ? L.authorized : L.watch;
    case "channel": return L[sc.delivery] || L.idle;
    case "receiver": return sc.delivery === "confirmed" ? L.got : L.wait;
  }
  return "";
}

export function sayOf(e) {
  const f = t().say[e.kind];
  return f ? f(e.payload || {}, { status: statusName, who }) : e.kind;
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

export function buildStage() {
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
  stage.project = state.project;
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
    "requirement.added": "exclaim", "run.queued": "exclaim", "question.asked": "exclaim", "question.answered": "wink" }[e.kind];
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

export function paintStage(animated) {
  const snap = state.snapshot;
  const events = snap.events;
  const n = state.mode === "live" ? events.length : Math.min(state.cursor, events.length);
  const sc = state.mode === "live" ? liveScene(snap) : sceneOf(events, n);
  const holder = holderOf(sc);
  const moved = n !== stage.at;
  const now = loop.clock;
  const mine = state.me && snap.task.owner === state.me;
  stage.stations.owner.querySelector(".plate b").textContent = mine ? t().you : t().name.owner;
  for (const r of ROLES) {
    const st = stage.stations[r];
    st.classList.toggle("hold", r === holder);
    st.classList.toggle("ask", r === "human" && holder === "human");
    st.querySelector(".st-status").textContent = stationLine(r, sc, holder);
    st.setAttribute("aria-label", `${t().role[r]} · ${stationLine(r, sc, holder)}`);
    const m = moodOf(r, sc, holder);
    st.mood = m;
    if (!(animated && moved)) st.flashUntil = 0;
    if (!(st.flashUntil > now)) st.bot.set(m.state, m.expr ?? LOOK[r].rest, now);
    else st.bot.set(undefined, m.expr ?? LOOK[r].rest, now);
    if (!motionOK()) st.bot.draw(now + 1);
  }
  stage.el.classList.toggle("cancelled", sc.status === "cancelled");
  stage.el.classList.toggle("narrow", stage.el.clientWidth < 640);
  if (animated && moved) handoff(stage.holder, holder);
  stage.holder = holder;
  showBubble(n ? events[n - 1] : null, animated && moved);
  if (animated && moved && sc.status === "delivered" && !stage.delivered) {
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
export function stopPlay() {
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

export function seek(n) {
  if (!state.snapshot) return;
  stopPlay();
  const total = state.snapshot.events.length;
  state.mode = n >= total ? "live" : "replay";
  state.cursor = Math.max(0, Math.min(n, total));
  paintStage(true);
  markStory();
}

export function goLive() {
  stopPlay();
  state.mode = "live";
  if (state.snapshot && stage.el) {
    paintStage(true);
    markStory();
  }
}

export function markStory() {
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
