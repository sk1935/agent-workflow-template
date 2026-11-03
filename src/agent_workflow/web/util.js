// Shared state, DOM helpers, and formatting.
import { I18N, NEXT_ZH, NEXT_ZH_PATTERNS } from "./i18n.js";

export const state = {
  lang: localStorage.getItem("awf.lang") || (navigator.language.startsWith("zh") ? "zh-CN" : "en"),
  studio: false, // true when the engine reports mode "studio" (writes allowed)
  modeKnown: false, // /api/meta answered at least once for the current token
  me: null,
  version: "",
  projects: [],
  project: null, // current project id
  filter: "all",
  tasks: [],
  current: null, // current task id
  attention: [],
  running: 0,
  seq: 0,
  snapshot: null,
  sig: { list: "", snap: "", att: "", proj: "" },
  mode: "live", // or "replay"
  cursor: 0, // events shown while replaying
  playing: null,
  locked: false, // token missing or rejected
};

// Late-bound callbacks so modules don't import the controller (app.js) back.
export const hooks = { refresh: async () => {}, select: async () => {}, openArtifact: async () => {}, render: () => {} };

export const $ = (id) => document.getElementById(id);
// Inside the desktop app the shell grants this page a few commands (folder picker, projects).
export const shell = window.__TAURI__?.core?.invoke ? (cmd, args) => window.__TAURI__.core.invoke(cmd, args) : null;
export const t = () => I18N[state.lang];
export const motionOK = () => !matchMedia("(prefers-reduced-motion: reduce)").matches;
export const statusName = (s) => t().status[s] || s;

export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const NS = "http://www.w3.org/2000/svg";
export function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}

export const TONE = {
  delivered: "ok", confirmed: "ok", completed: "ok", valid: "ok", active: "ok", approved: "ok", resolved: "ok", registered: "ok",
  running: "run", sending: "run", queued: "run", review: "run",
  waiting_input: "warn", paused: "warn", uncertain: "warn", interrupted: "warn", open: "warn", received: "warn",
  needs_migration: "warn", busy: "warn",
  cancelled: "bad", not_sent: "bad", unavailable: "bad",
};
export const chip = (status, text) => h("span", { class: "chip " + (TONE[status] || "") }, text ?? statusName(status));
export const tag = (text) => h("span", { class: "tag" }, text);

// Display name for an actor: "you" for me, otherwise the part after the role prefix.
export function who(actor) {
  if (!actor) return "";
  if (state.me && actor === state.me) return t().you;
  const i = actor.indexOf(":");
  return i > 0 && i < actor.length - 1 ? actor.slice(i + 1) : actor;
}

// "folder:/Users/x/Outbox" -> "~/Outbox"
export function place(destination) {
  if (!destination) return "";
  const p = destination.startsWith("folder:") ? destination.slice(7) : destination;
  return p.replace(/^\/Users\/[^/]+(?=\/|$)/, "~");
}

export function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const sec = Math.round((Date.now() - d) / 1000);
  const rel = new Intl.RelativeTimeFormat(state.lang, { numeric: "auto" });
  if (sec < 60) return rel.format(-Math.max(0, sec), "second");
  if (sec < 3600) return rel.format(-Math.round(sec / 60), "minute");
  if (sec < 86400) return rel.format(-Math.round(sec / 3600), "hour");
  return d.toLocaleDateString(state.lang, { month: "short", day: "numeric" });
}
export const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString(state.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "");
export const short = (id) => (id ? id.replace(/^([a-z]+-)?([0-9a-f]{6})[0-9a-f]+$/, "$1$2") : "");
export const size = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
export const fileName = (path) => (path || "").split("/").pop();

export function nextText(text) {
  if (state.lang !== "zh-CN") return text;
  if (NEXT_ZH[text]) return NEXT_ZH[text];
  for (const [re, f] of NEXT_ZH_PATTERNS) {
    const m = text.match(re);
    if (m) return f(m, who);
  }
  return text;
}

export function requestKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

// Attention items for one task in the current project.
export const itemsFor = (taskId) => state.attention.filter((x) => x.project === state.project && x.task_id === taskId);
export const currentProject = () => state.projects.find((p) => p.id === state.project) || null;

let toastTimer = 0;
export function toast(text, tone = "") {
  const box = $("toast");
  box.replaceChildren(h("div", { class: "toast-in " + tone }, text));
  box.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("on"), 3200);
}
