// Human actions: the "needs you" cards, the task menu, and every dialog that writes.
// Buttons follow the engine's `allowed` object; the Store still decides.
import { state, t, h, $, who, place, size, requestKey, toast, hooks, currentProject, shell } from "./util.js";
import { COLOR, avatar } from "./bots.js";
import { api, T, P, ApiError } from "./api.js";

/* ---------- writing ---------- */
// Run one write; on failure show why, refresh, and keep the dialog open for invalid input.
async function act(fn, { ok, keepOpen, errors = {} } = {}) {
  try {
    const result = await fn();
    if (ok) toast(typeof ok === "function" ? ok(result) : ok, "good");
    closeDialog();
    await hooks.refresh();
    return result;
  } catch (e) {
    const code = e instanceof ApiError ? e.code : "other";
    const custom = typeof errors[code] === "function" ? errors[code](e) : errors[code];
    toast(custom || t().err[code] || e.message || t().err.other, "bad");
    if (keepOpen && (code === "invalid" || code === "network")) return null;
    closeDialog();
    await hooks.refresh();
    return null;
  }
}

const deliveryToast = (d) => d?.status === "confirmed" ? t().toast.delivered(place(d.received_destination))
  : d?.status === "not_sent" ? t().toast.notSent : t().toast.uncertain;

const authorize = (taskId, approvalId) => act(() => api(T(taskId, "/deliveries"), { approval_id: approvalId }), { ok: deliveryToast });
const retry = (taskId, id) => act(() => api(T(taskId, `/deliveries/${encodeURIComponent(id)}/retry`), {}), { ok: deliveryToast });
const reconcile = (taskId, id) => act(() => api(T(taskId, `/deliveries/${encodeURIComponent(id)}/reconcile`), {}),
  { ok: (d) => (d?.status === "confirmed" ? deliveryToast(d) : t().toast.stillUncertain) });
const approve = (taskId, artifactId) => act(() => api(T(taskId, "/approve"), { artifact_id: artifactId }), { ok: t().toast.approved });
const control = (taskId, status, reason) => act(() => api(T(taskId, "/control"), { status, reason }), { ok: t().toast.saved, keepOpen: true });
const owner = (taskId, value, reason) => act(() => api(T(taskId, "/owner"), { owner: value, reason }), { ok: t().toast.saved, keepOpen: true });
// One registration per input: the key is derived from the input, so a repeat is idempotent.
const register = (taskId, id) => act(() => api(T(taskId, `/inputs/${encodeURIComponent(id)}/register`), { request_key: "register:" + id }), { ok: t().toast.saved });
const dismiss = (taskId, id) => act(() => api(T(taskId, `/inputs/${encodeURIComponent(id)}/dismiss`), { reason: t().reason.dismiss }), { ok: t().toast.saved });

/* ---------- dialog ---------- */
export function closeDialog() {
  const dlg = $("act");
  if (dlg.open) dlg.close();
}

// A modal form. fields: [{ name, el }]; submit(values) returns a promise.
function openDialog({ title, sub, body = [], fields = [], submit, submitText, danger }) {
  const dlg = $("act");
  const form = h("form", { class: "act-form", method: "dialog" });
  const go = h("button", { class: "pill" + (danger ? " danger" : " primary"), type: "submit" }, submitText || t().act.confirm);
  const values = () => Object.fromEntries(fields.map((f) => [f.name, f.value ? f.value() : f.el.value.trim()]));
  const valid = () => fields.every((f) => (f.optional ? true : f.value ? f.value() !== "" : f.el.value.trim() !== ""));
  const sync = () => { go.disabled = !valid(); };
  form.addEventListener("input", sync);
  form.addEventListener("change", sync);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!valid() || go.disabled) return;
    go.disabled = true;
    form.classList.add("working");
    await submit(values());
    form.classList.remove("working");
    sync();
  });
  form.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); form.requestSubmit(); }
  });
  form.append(...[
    h("div", { class: "act-head" }, h("div", { class: "act-title" }, title),
      h("button", { class: "icon", type: "button", "aria-label": t().act.close, onclick: closeDialog }, "✕")),
    sub ? h("div", { class: "act-sub" }, sub) : null,
    ...body,
    ...fields.map((f) => f.el),
    h("div", { class: "act-foot" }, h("button", { class: "pill", type: "button", onclick: closeDialog }, t().act.back), go),
  ].filter(Boolean));
  dlg.replaceChildren(form);
  sync();
  dlg.showModal();
  const first = form.querySelector("textarea, input:not([type=radio]), select");
  (first || go).focus();
}

const area = (name, placeholder, value = "") => {
  const el = h("textarea", { class: "field", name, placeholder, rows: 3, maxlength: 20000 });
  el.value = value;
  return { name, el };
};

/* ---------- dialogs per action ---------- */
function authorizeDialog(snap, item) {
  const d = item.detail;
  const artifact = snap.artifacts.find((a) => a.id === d.artifact_id);
  const preview = h("pre", { class: "act-preview" }, "…");
  api(T(snap.task.id, `/artifacts/${encodeURIComponent(d.artifact_id)}`))
    .then((full) => { preview.textContent = full.content; })
    .catch(() => { preview.textContent = t().missing; });
  const kv = (k, v, title) => h("div", { class: "kv" }, h("span", {}, k), h("b", { title }, v));
  openDialog({
    title: t().act.authorize,
    body: [h("div", { class: "kvs" },
      kv(t().dlg.file, d.filename),
      kv(t().dlg.version, `v${d.revision}`),
      kv(t().dlg.checksum, d.sha256.slice(0, 12), d.sha256),
      kv(t().dlg.sendTo, place(d.destination), d.destination)),
      artifact && !artifact.intact ? h("div", { class: "act-warn" }, t().changed) : null,
      preview],
    submitText: t().act.authorize,
    submit: () => authorize(snap.task.id, d.approval_id),
  });
}

function answerDialog(snap, q, preset = "") {
  const field = area("answer", t().dlg.answerPh, preset);
  const opts = q.options.length ? h("div", { class: "opts" }, q.options.map((o) => h("button", {
    class: "opt" + (o === preset ? " on" : ""), type: "button", onclick: (e) => {
      field.el.value = o;
      field.el.dispatchEvent(new Event("input", { bubbles: true }));
      e.currentTarget.parentElement.querySelectorAll(".opt").forEach((b) => b.classList.toggle("on", b === e.currentTarget));
    },
  }, o))) : null;
  openDialog({
    title: t().act.answer,
    sub: q.question,
    body: [opts],
    fields: [field],
    submitText: t().act.answer,
    submit: (v) => act(() => api(T(snap.task.id, `/questions/${encodeURIComponent(q.id)}/answer`), { answer: v.answer }),
      { ok: t().toast.answered, keepOpen: true }),
  });
}

function inputDialog(snap, title = t().act.input) {
  const key = requestKey(); // one key per dialog: resubmitting after an error can't add a second input
  openDialog({
    title,
    sub: snap.task.objective,
    fields: [area("text", t().dlg.inputPh)],
    submitText: title,
    submit: (v) => act(() => api(T(snap.task.id, "/inputs"), { request_key: key, text: v.text }),
      { ok: t().toast.saved, keepOpen: true }),
  });
}

function reworkDialog(snap) {
  // As owner, feedback becomes the next requirement revision right away.
  inputDialog(snap, t().act.rework);
}

function notSentDialog(snap, id) {
  openDialog({
    title: t().act.notSent,
    sub: place(snap.task.destination),
    fields: [area("reason", t().dlg.notSentPh)],
    submitText: t().act.notSent,
    danger: true,
    submit: (v) => act(() => api(T(snap.task.id, `/deliveries/${encodeURIComponent(id)}/not-sent`), { reason: v.reason }),
      { ok: t().toast.notSent, keepOpen: true, errors: { conflict: (e) => (/matching candidate/i.test(e.message) ? t().err.matchExists : t().err.conflict) } }),
  });
}

function controlDialog(snap, status) {
  const key = status === "cancelled" ? "cancel" : "pause";
  openDialog({
    title: status === "cancelled" ? t().dlg.cancelTitle : t().dlg.pauseTitle,
    sub: snap.task.objective,
    fields: [area("reason", t().dlg.reasonPh, t().reason[key])],
    submitText: status === "cancelled" ? t().act.cancel : t().act.pause,
    danger: status === "cancelled",
    submit: (v) => control(snap.task.id, status, v.reason),
  });
}

function ownerDialog(snap, value) {
  const mine = value === "me";
  openDialog({
    title: mine ? t().dlg.takeOverTitle : t().dlg.handBackTitle,
    sub: snap.task.objective,
    body: [h("div", { class: "swap" }, avatarFor(snap.task.owner), h("span", { class: "swap-arrow" }, "→"),
      avatarFor(mine ? state.me : value))],
    fields: [area("reason", t().dlg.reasonPh, mine ? t().reason.takeOver : t().reason.handBack)],
    submitText: mine ? t().act.takeOver : t().act.handBack(who(value)),
    submit: (v) => owner(snap.task.id, value, v.reason),
  });
}

function avatarFor(actor) {
  const human = actor?.startsWith("human:");
  return h("span", { class: "swap-who" }, avatar(human ? "human" : "owner"), h("b", {}, who(actor)));
}

/* ---------- needs-you cards ---------- */
// While a card's write runs, all of that card's buttons are disabled, so a double click sends once.
const btn = (text, onclick, kind = "") => h("button", { class: "pill " + kind, type: "button", onclick: async (e) => {
  const group = e.currentTarget.closest(".ask-card, .menu-wrap") || e.currentTarget.parentElement;
  const buttons = [...group.querySelectorAll("button")];
  if (buttons.some((b) => b.dataset.busy)) return;
  buttons.forEach((b) => { b.dataset.busy = "1"; b.disabled = true; });
  try { await onclick(e); } finally { buttons.forEach((b) => { delete b.dataset.busy; b.disabled = false; }); }
} }, text);

function askCard(kind, role, title, sub, buttons, extra) {
  return h("div", { class: "ask-card", "data-kind": kind, style: `--c:${COLOR[role]}` },
    avatar(role, role === "human" ? undefined : "attentif"),
    h("div", { class: "ask-body" },
      h("div", { class: "ask-kind" }, t().kind[kind]),
      h("div", { class: "ask-title" }, title),
      sub ? h("div", { class: "ask-sub" }, sub) : null,
      extra || null),
    h("div", { class: "ask-acts" }, buttons));
}

export function actionCards(snap, items) {
  const a = snap.allowed;
  if (!a) return [];
  const tid = snap.task.id;
  const cards = [];
  for (const item of items) {
    const d = item.detail;
    switch (item.kind) {
      case "authorize_delivery": {
        const file = d.filename;
        const ok = a.authorize === d.approval_id;
        cards.push(askCard(item.kind, "owner",
          t().card.authorize(who(d.approved_by), file, d.revision, d.sha256.slice(0, 6)),
          !d.intact ? t().changed : d.channel ? t().card.sendTo(place(d.destination)) : t().card.noChannel,
          [btn(t().act.preview, () => hooks.openArtifact(snap.artifacts.find((x) => x.id === d.artifact_id))),
            ok ? btn(t().act.authorize, () => authorizeDialog(snap, item), "primary") : null]));
        break;
      }
      case "answer_question": {
        const q = snap.questions.find((x) => x.id === item.object_id);
        if (!q || !a.answer.includes(q.id)) break;
        const stale = q.revision !== snap.task.revision;
        cards.push(askCard(item.kind, "owner", q.question,
          [t().card.asks(who(q.asked_by)), stale ? t().card.oldRevision(q.revision) : null].filter(Boolean).join(" · "),
          [btn(t().act.answer, () => answerDialog(snap, q), "primary")],
          q.options.length ? h("div", { class: "opts inline" }, q.options.map((o) => h("button", {
            class: "opt", type: "button", onclick: () => answerDialog(snap, q, o),
          }, o))) : null));
        break;
      }
      case "review_output": {
        const art = snap.artifacts.find((x) => x.id === d.artifact_id);
        cards.push(askCard(item.kind, "worker", t().card.review(d.filename, d.revision),
          art?.size != null ? `${art.sha256.slice(0, 6)} · ${size(art.size)}` : null,
          [btn(t().act.preview, () => art && hooks.openArtifact(art)),
            a.input ? btn(t().act.rework, () => reworkDialog(snap)) : null,
            a.approve.includes(d.artifact_id) ? btn(t().act.approve, () => approve(tid, d.artifact_id), "primary") : null]));
        break;
      }
      case "delivery_blocked":
        cards.push(askCard(item.kind, "channel", t().card.blocked(place(d.destination)), d.evidence,
          [a.retry_delivery.includes(d.delivery_id) ? btn(t().act.retry, () => retry(tid, d.delivery_id), "primary") : null]));
        break;
      case "check_delivery":
        cards.push(askCard(item.kind, "channel", t().card.check(place(d.destination)), d.evidence,
          [a.confirm_not_sent.includes(d.delivery_id) ? btn(t().act.notSent, () => notSentDialog(snap, d.delivery_id)) : null,
            a.reconcile_delivery.includes(d.delivery_id) ? btn(t().act.reconcile, () => reconcile(tid, d.delivery_id), "primary") : null]));
        break;
      case "handle_input": {
        const ok = a.handle_input.includes(d.input_id);
        cards.push(askCard(item.kind, "human", d.text, t().card.input(who(d.submitted_by)),
          ok ? [btn(t().act.dismiss, () => dismiss(tid, d.input_id)), btn(t().act.register, () => register(tid, d.input_id), "primary")] : []));
        break;
      }
      case "waiting_input":
        cards.push(askCard(item.kind, "owner", d.reason, t().card.waiting(who(snap.task.owner)),
          [a.resume ? btn(t().act.resume, () => control(tid, "ready", t().reason.resume)) : null,
            a.input ? btn(t().act.supply, () => inputDialog(snap, t().act.supply), "primary") : null]));
        break;
      case "paused":
        cards.push(askCard(item.kind, "owner", d.reason, t().card.paused,
          [a.resume ? btn(t().act.resume, () => control(tid, "ready", t().reason.resume), "primary") : null]));
        break;
    }
  }
  return cards;
}

/* ---------- task menu ---------- */
export function taskMenuButton(snap) {
  if (!state.studio || !snap.allowed) return null;
  const a = snap.allowed;
  const tid = snap.task.id;
  const entries = [
    a.input && [t().act.input, () => inputDialog(snap)],
    a.resume && [t().act.resume, () => control(tid, "ready", t().reason.resume)],
    a.pause && [t().act.pause, () => controlDialog(snap, "paused")],
    a.take_over && [t().act.takeOver, () => ownerDialog(snap, "me")],
    ...a.hand_back.map((o) => [t().act.handBack(who(o)), () => ownerDialog(snap, o)]),
    a.cancel && ["—"],
    a.cancel && [t().act.cancel, () => controlDialog(snap, "cancelled"), "danger"],
  ].filter(Boolean);
  if (!entries.length) return null;
  const menu = h("div", { class: "menu", role: "menu" }, entries.map(([text, fn, cls]) => text === "—"
    ? h("hr", {})
    : h("button", { class: "menu-item " + (cls || ""), type: "button", role: "menuitem",
      onclick: () => { menu.classList.remove("on"); fn(); } }, text)));
  const toggle = h("button", { class: "icon more", type: "button", "aria-label": t().act.more, title: t().act.more,
    "aria-haspopup": "menu",
    onclick: (e) => { e.stopPropagation(); menu.classList.toggle("on"); } }, "···");
  return h("div", { class: "menu-wrap" }, toggle, menu);
}
document.addEventListener("click", () => document.querySelectorAll(".menu.on").forEach((m) => m.classList.remove("on")));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.querySelectorAll(".menu.on").forEach((m) => m.classList.remove("on"));
});

/* ---------- new task ---------- */
// Desktop app only: the system folder picker fills the destination.
function pickButton(input) {
  return h("button", { class: "pill", type: "button", onclick: async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    try {
      const path = await shell("pick_folder", { start: input.value.trim() || null });
      if (path) {
        input.value = path;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    } catch { /* closed or not allowed */ }
    b.disabled = false;
  } }, t().set.choose);
}

export function newTaskDialog() {
  const project = currentProject();
  const lastDest = localStorage.getItem("awf.dest:" + state.project) || (project ? `${project.root}/outbox` : "");
  const objective = area("objective", t().dlg.objectivePh);
  const dest = h("input", { class: "field", name: "destination", placeholder: "/Users/…/Outbox", spellcheck: "false", autocomplete: "off" });
  dest.value = lastDest.replace(/^folder:/, "");
  const agent = h("input", { class: "field small", name: "agent", placeholder: "owner:…", spellcheck: "false", autocomplete: "off" });
  agent.value = localStorage.getItem("awf.agent") || "owner:";
  const runs = h("input", { class: "field small", name: "max_runs", type: "number", min: 1, max: 99, value: 4 });
  const ownerPick = h("div", { class: "seg" },
    h("label", {}, h("input", { type: "radio", name: "owner", value: "me", checked: true }), h("span", {}, t().dlg.me)),
    h("label", {}, h("input", { type: "radio", name: "owner", value: "agent" }), h("span", {}, t().dlg.agent)));
  const agentRow = h("div", { class: "agent-row", hidden: true }, agent);
  ownerPick.addEventListener("change", () => { agentRow.hidden = ownerPick.querySelector("input:checked").value !== "agent"; });
  const label = (text, ...kids) => h("label", { class: "lab" }, h("span", {}, text), ...kids);
  const pickOwner = () => {
    const v = ownerPick.querySelector("input:checked").value;
    return v === "me" ? "me" : agent.value.trim().length > agent.value.trim().indexOf(":") + 1 ? agent.value.trim() : "";
  };
  // Same content resubmitted (e.g. after a network error) reuses its key, so it can't create two tasks.
  let last = { content: "", key: "" };
  openDialog({
    title: t().newTask,
    fields: [
      objective,
      { name: "owner", el: label(t().dlg.ownerLabel, ownerPick, agentRow), value: pickOwner },
      { name: "destination", el: label(t().dlg.destLabel, shell ? h("div", { class: "dest-row" }, dest, pickButton(dest)) : dest),
        value: () => dest.value.trim() },
      { name: "max_runs", el: label(t().dlg.maxRuns, runs), value: () => runs.value.trim() },
    ],
    submitText: t().act.create,
    submit: async (v) => {
      const path = v.destination.replace(/^folder:/, "").replace(/^~(?=\/|$)/, project?.root.match(/^\/Users\/[^/]+/)?.[0] || "~");
      if (!path.startsWith("/")) { toast(t().err.dest, "bad"); return; }
      const content = { objective: v.objective, destination: "folder:" + path, owner: v.owner,
        max_runs: Math.max(1, parseInt(v.max_runs, 10) || 4) };
      const sig = JSON.stringify(content);
      if (sig !== last.content) last = { content: sig, key: requestKey() };
      const task = await act(() => api(P("/tasks"), { request_key: last.key, ...content }),
        { ok: t().toast.created, keepOpen: true, errors: { invalid: t().err.dest } });
      if (task) {
        localStorage.setItem("awf.dest:" + state.project, path);
        if (v.owner !== "me") localStorage.setItem("awf.agent", v.owner);
        await hooks.select(task.id);
      }
    },
  });
}

/* ---------- migration ---------- */
export function migrate(projectId) {
  return act(() => api(`/api/projects/${encodeURIComponent(projectId)}/migrate`, {}),
    { ok: (r) => t().migrated(place(r.backup)) });
}
