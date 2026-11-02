// Agent Studio front end. One page for both modes:
//   studio (`agent-workflow studio`): token, attention inbox, human actions, live SSE;
//   viewer (`agent-workflow serve`): read-only, no token, same project routes.
import { state, t, h, $, chip, when, who, itemsFor, currentProject, hooks, toast, shell } from "./util.js";
import { Bot, avatar, COLOR } from "./bots.js";
import { api, ApiError, P, T, listen, takeToken, setToken, getToken, forgetToken } from "./api.js";
import { LIST_FACE, listHolder, FLOW, stopPlay, stage } from "./stage.js";
import { renderDetail, integrity, hero } from "./detail.js";
import { newTaskDialog, migrate, closeDialog } from "./actions.js";

const FILTERS = {
  all: () => true,
  active: (x) => ["ready", "running", "review"].includes(x.status),
  attention: (x) => (state.studio ? itemsFor(x.id).length > 0 : ["approved", "waiting_input", "paused"].includes(x.status)),
  done: (x) => x.status === "delivered",
};

/* ---------- address ---------- */
// #token=…&project=…&task=…  (token is moved to sessionStorage at once). A bare #TASK-ID still works.
function readHash() {
  const raw = location.hash.slice(1);
  const params = new URLSearchParams(raw.includes("=") ? raw : raw ? "task=" + raw : "");
  const token = takeToken(params);
  return { token, project: params.get("project"), task: params.get("task") };
}
function writeHash() {
  const params = new URLSearchParams();
  if (state.project && state.projects.length > 1) params.set("project", state.project);
  if (state.current) params.set("task", state.current);
  const next = params.toString();
  if (location.hash.slice(1) !== next) history.replaceState(null, "", next ? "#" + next : location.pathname);
}

/* ---------- chrome ---------- */
function renderChrome() {
  document.documentElement.lang = state.lang;
  document.title = t().title;
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t()[el.dataset.i18n]));
  $("lang").textContent = t().langSwitch;
  $("settings").setAttribute("aria-label", t().act.settings);
  $("settings").title = t().act.settings;
  $("settings").hidden = !state.studio;
  renderProjects();
  const p = currentProject();
  const canCreate = state.studio && p?.state === "ready";
  $("new-task").hidden = !canCreate;
  $("new-task").replaceChildren(h("span", { class: "plus" }, "+"), t().newTask);
  $("filters").replaceChildren(...Object.keys(FILTERS).map((k) => {
    const n = state.tasks.filter(FILTERS[k]).length;
    return h("button", { class: "filter" + (state.filter === k ? " on" : ""), type: "button",
      onclick: () => { state.filter = k; renderChrome(); renderList(); } }, t().filters[k], h("b", {}, n));
  }));
}

function projectCount(id) {
  return state.attention.filter((x) => x.project === id).length;
}

function renderProjects() {
  const box = $("project");
  const p = currentProject();
  if (!p) { box.replaceChildren(); return; }
  const flag = p.state !== "ready" && state.studio ? chip(p.state, t().projectState[p.state]) : null;
  if (state.projects.length < 2) {
    box.replaceChildren(...[h("span", { class: "proj-name", title: p.root }, p.name), flag].filter(Boolean));
    return;
  }
  const others = state.attention.filter((x) => x.project !== p.id).length;
  const menu = h("div", { class: "menu proj-menu", role: "menu" }, state.projects.map((x) => h("button", {
    class: "menu-item proj-item" + (x.id === p.id ? " on" : ""), type: "button", role: "menuitem", title: x.root,
    onclick: () => { menu.classList.remove("on"); switchProject(x.id); },
  }, h("span", { class: "grow" }, x.name),
    x.state !== "ready" ? chip(x.state, t().projectState[x.state]) : null,
    projectCount(x.id) ? h("span", { class: "badge" }, projectCount(x.id)) : null)));
  box.replaceChildren(h("div", { class: "menu-wrap" },
    h("button", { class: "proj-btn", type: "button", "aria-haspopup": "menu", title: p.root,
      onclick: (e) => { e.stopPropagation(); menu.classList.toggle("on"); } },
      h("span", { class: "proj-name" }, p.name), others ? h("span", { class: "badge" }, others) : null, h("span", { class: "chev" }, "▾")),
    menu), ...(flag ? [flag] : []));
}

function setLive(ok) {
  const el = $("live");
  el.textContent = ok ? t().live : t().offline;
  el.classList.toggle("down", !ok);
}

/* ---------- inbox and list ---------- */
function renderInbox() {
  const box = $("inbox");
  box.hidden = !state.studio;
  if (!state.studio) return;
  const items = state.attention;
  const many = state.projects.length > 1;
  const names = Object.fromEntries(state.projects.map((p) => [p.id, p.name]));
  box.replaceChildren(
    h("div", { class: "inbox-head" }, h("span", {}, t().inbox), items.length ? h("span", { class: "badge" }, items.length) : null),
    items.length
      ? h("ul", { class: "inbox-list" }, items.map((x) => h("li", {}, h("button", {
        class: "inbox-item" + (x.project === state.project && x.task_id === state.current ? " on" : ""), type: "button",
        "data-kind": x.kind, onclick: () => openItem(x),
      },
        h("span", { class: "inbox-kind" }, t().kind[x.kind]),
        h("span", { class: "inbox-obj" }, x.objective),
        many && x.project !== state.project ? h("span", { class: "tag" }, names[x.project] || x.project) : null))))
      : h("div", { class: "inbox-empty" }, t().inboxEmpty));
}

async function openItem(x) {
  if (x.project !== state.project) await switchProject(x.project, x.task_id);
  else await select(x.task_id);
}

function renderList() {
  const rows = state.tasks.filter(FILTERS[state.filter]);
  if (!rows.length) {
    $("task-list").replaceChildren(h("li", { class: "empty" }, currentProject()?.state === "ready" || !state.studio ? t().noTasks : ""));
    return;
  }
  $("task-list").replaceChildren(...rows.map((task) => {
    const asks = state.studio ? itemsFor(task.id).length : 0;
    const holder = listHolder(task.status, asks);
    return h("li", {}, h("button", { class: "task" + (task.id === state.current ? " on" : ""), type: "button",
      style: `--c:${COLOR[holder]}`, onclick: () => select(task.id) },
      avatar(holder, asks ? undefined : LIST_FACE[task.status]),
      h("div", { class: "task-main" },
        h("div", { class: "task-top" }, h("span", { class: "task-id" }, task.id), chip(task.status)),
        h("div", { class: "task-obj" }, task.objective),
        h("div", { class: "task-foot" }, dots(task.status),
          h("span", {}, `v${task.revision}`),
          h("span", {}, `${t().runs} ${task.runs_used}/${task.max_runs}`),
          task.owner === state.me ? h("span", { class: "mine" }, t().you) : null,
          h("span", { class: "grow" }, when(task.last_event_at || task.updated_at)))),
      asks ? h("span", { class: "task-ask", "aria-hidden": "true" }) : null));
  }));
}

function dots(status) {
  const at = FLOW.indexOf(status);
  return h("span", { class: "dots" + (at < 0 ? " off" : "") },
    FLOW.map((_, i) => h("i", { class: i < at || status === "delivered" ? "on" : i === at ? "now" : "" })));
}

/* ---------- project-level screens ---------- */
function renderProjectScreen(p) {
  stopPlay();
  stage.card = null;
  if (p.version === 1 && p.state !== "unavailable") {
    const button = p.state === "needs_migration" && state.studio
      ? h("button", { class: "pill primary big", type: "button", onclick: async (e) => {
        const b = e.currentTarget;
        b.disabled = true;
        await migrate(p.id);
        b.disabled = false; // still here only if the upgrade failed
      } }, t().migrateBtn)
      : null;
    $("detail").replaceChildren(hero(t().migrateTitle, button, "sleepy"));
  } else {
    $("detail").replaceChildren(hero(t().unavailableTitle, p.error ? h("div", { class: "mono muted" }, p.error) : null, "sleepy"));
  }
}

function renderLocked() {
  document.body.classList.add("locked");
  $("detail").replaceChildren(hero(t().locked, null, "sleepy"));
}

function render(animated = false) {
  if (state.locked) { renderChrome(); return renderLocked(); }
  renderChrome();
  renderInbox();
  renderList();
  const p = currentProject();
  if (p && !hasTasks(p)) renderProjectScreen(p);
  else renderDetail(animated);
}

// Task routes answer only for version-2 projects that can be opened (ready or busy).
const hasTasks = (p) => ["ready", "busy"].includes(p.state) && p.version === 2;

/* ---------- artifact viewer ---------- */
async function openArtifact(a) {
  if (!a) return;
  const dlg = $("viewer");
  dlg.dataset.id = a.id;
  $("viewer-title").textContent = a.path.split("/").pop();
  $("viewer-meta").replaceChildren(integrity(a), h("span", { class: "mono muted", title: a.sha256 }, a.sha256.slice(0, 16) + "…"));
  $("viewer-body").textContent = "…";
  dlg.showModal();
  try {
    const full = await api(T(state.current, `/artifacts/${encodeURIComponent(a.id)}`));
    if (dlg.dataset.id !== a.id) return;
    $("viewer-body").textContent = full.content;
    if (full.truncated) $("viewer-meta").append(h("span", { class: "chip warn" }, t().truncated));
  } catch {
    if (dlg.dataset.id === a.id) $("viewer-body").textContent = t().missing;
  }
}

/* ---------- settings ---------- */
function openSettings() {
  const dlg = $("act");
  const row = (k, ...v) => h("div", { class: "set-row" }, h("span", { class: "set-k" }, k), h("div", { class: "set-v" }, ...v));
  const seg = h("div", { class: "seg" }, [["zh-CN", "中文"], ["en", "English"]].map(([v, label]) => h("label", {},
    h("input", { type: "radio", name: "lang", value: v, checked: state.lang === v, onchange: () => { setLang(v); openSettings(); } }),
    h("span", {}, label))));
  dlg.replaceChildren(h("div", { class: "act-form" },
    h("div", { class: "act-head" }, h("div", { class: "act-title" }, t().act.settings),
      h("button", { class: "icon", type: "button", "aria-label": t().act.close, onclick: closeDialog }, "✕")),
    row(t().set.language, seg),
    row(t().set.identity, h("span", { class: "mono" }, state.me || "—")),
    row(t().set.projects, h("div", { class: "set-projects" }, ...state.projects.map((p) => h("div", { class: "set-proj" },
      h("div", { class: "set-proj-main" },
        h("div", {}, h("b", {}, p.name), " ", chip(p.state, t().projectState[p.state])),
        h("div", { class: "mono muted" }, p.root)),
      shell && state.projects.length > 1
        ? h("button", { class: "pill", type: "button", onclick: (e) => projectCommand(e, "remove_project", { root: p.root }, t().set.projectRemoved) },
          t().set.removeProject)
        : null)),
      shell ? h("div", {}, h("button", { class: "pill", type: "button", onclick: (e) => projectCommand(e, "add_project", undefined, t().set.projectAdded) },
        t().set.addProject)) : null)),
    row(t().set.version, h("span", { class: "mono" }, state.version))));
  if (!dlg.open) dlg.showModal();
}

// Desktop app only. The shell restarts the engine with the new project list and hands this
// page a fresh token through the address, so the settings dialog closes here.
async function projectCommand(e, cmd, args, done) {
  const b = e.currentTarget;
  b.disabled = true;
  try {
    const result = await shell(cmd, args);
    if (cmd === "add_project" && !result) { b.disabled = false; return; } // picker closed
    closeDialog();
    toast(done, "good");
  } catch (err) {
    b.disabled = false;
    toast(typeof err === "string" ? err : t().err.other, "bad");
  }
}

function setLang(lang) {
  state.lang = lang;
  localStorage.setItem("awf.lang", lang);
  render();
  setLive(!$("live").classList.contains("down"));
}

/* ---------- data ---------- */
// Bumped on every navigation; a refresh that started earlier must not apply its result.
let nav = 0;

async function select(id) {
  nav++;
  state.current = id;
  writeHash();
  state.sig.snap = "";
  renderList();
  renderInbox();
  await refreshSnapshot();
}

async function switchProject(id, task = null) {
  if (id === state.project && !task) return;
  nav++;
  state.project = id;
  state.current = task;
  state.tasks = [];
  state.snapshot = null;
  state.sig.list = state.sig.snap = "";
  localStorage.setItem("awf.project", id);
  writeHash();
  render();
  await refresh();
}

async function refreshSnapshot() {
  if (!state.current) { state.snapshot = null; return renderDetail(); }
  const want = state.current, project = state.project;
  const seq = ++state.seq;
  try {
    const snap = await api(T(want));
    if (seq !== state.seq || want !== state.current || project !== state.project) return; // a newer request took over
    const sig = JSON.stringify(snap) + JSON.stringify(itemsFor(want));
    if (sig !== state.sig.snap) {
      const grew = state.snapshot?.task.id === snap.task.id && snap.events.length > state.snapshot.events.length;
      state.sig.snap = sig;
      state.snapshot = snap;
      renderDetail(grew && state.mode === "live");
    }
  } catch (e) {
    if (seq !== state.seq) return;
    if (e instanceof ApiError && e.code === "unauthorized") return lock(e.token);
    state.snapshot = null;
    state.sig.snap = ""; // so the next successful read redraws
    stopPlay();
    stage.card = null;
    $("detail").replaceChildren(hero(e.code === "not_found" ? t().pick : t().loadFail));
  }
}

// One refresh at a time; a request during a round queues one more round, and every caller
// awaits the round that includes its request.
let running = null, again = false;
function refresh() {
  if (state.locked) return Promise.resolve();
  if (running) { again = true; return running; }
  running = (async () => {
    try {
      do { again = false; await refreshOnce(); } while (again && !state.locked);
    } finally {
      running = null;
    }
  })();
  return running;
}

async function refreshOnce() {
  const gen = nav;
  try {
    if (!state.modeKnown) await loadMeta();
    const [{ projects }, att] = await Promise.all([api("/api/projects"), state.studio ? api("/api/attention") : null]);
    if (gen !== nav) { again = true; return; }
    setLive(true);
    state.projects = projects;
    if (att) { state.attention = att.items; state.running = att.running; }
    if (!projects.some((p) => p.id === state.project)) {
      const saved = localStorage.getItem("awf.project");
      state.project = (projects.find((p) => p.id === saved) || projects[0])?.id || null;
    }
    const p = currentProject();
    const listSig = JSON.stringify([projects, state.attention]);
    if (!p || !hasTasks(p)) {
      state.tasks = [];
      state.snapshot = null;
      if (listSig !== state.sig.proj) { state.sig.proj = listSig; state.sig.list = state.sig.snap = ""; render(); }
      return;
    }
    const { tasks } = await api(P("/tasks"));
    if (gen !== nav) { again = true; return; }
    const sig = JSON.stringify(tasks) + listSig;
    if (sig !== state.sig.list) {
      const fresh = state.sig.proj !== listSig;
      state.sig.list = sig;
      state.sig.proj = listSig;
      state.tasks = tasks;
      if (state.current && !tasks.some((x) => x.id === state.current)) state.current = null;
      if (!state.current && tasks.length) state.current = (state.attention.find((x) => x.project === state.project) || tasks[0]).task_id || tasks[0].id;
      writeHash();
      renderChrome();
      renderInbox();
      renderList();
      if (fresh && !stage.card) renderDetail();
    }
    await refreshSnapshot();
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    if (e.code === "unauthorized") return lock(e.token);
    // Only a failed connection means offline; a project-level 409/503 shows on its own screen.
    if (e.code === "network") setLive(false);
    else again = again || gen !== nav;
  }
}

let stopEvents = () => {};
function lock(failed = getToken()) {
  if (failed !== getToken()) return; // a newer token arrived while this request was in flight
  state.locked = true;
  stopEvents();
  stopEvents = () => {};
  forgetToken(failed);
  stopPlay();
  closeDialog();
  state.snapshot = null;
  state.tasks = [];
  state.attention = [];
  state.sig = { list: "", snap: "", att: "", proj: "" };
  stage.card = null;
  setLive(false);
  render();
}

// A new address (#token=…) pasted into a locked or running tab takes over at once.
function adopt(token) {
  setToken(token);
  state.locked = false;
  state.modeKnown = false;
  document.body.classList.remove("locked");
  startEvents();
  refresh();
}

function startEvents() {
  stopEvents();
  stopEvents = listen({
    onHello: () => { setLive(true); soon(); },
    onChange: () => soon(),
    onDown: () => setLive(false),
    onRejected: (sent) => lock(sent),
  });
}

async function loadMeta() {
  const meta = await api("/api/meta");
  state.studio = meta.mode === "studio";
  state.me = meta.me || null;
  state.version = meta.version || "";
  state.modeKnown = true;
  document.body.classList.toggle("studio", state.studio);
  renderChrome();
}

/* ---------- live updates ---------- */
let pending = 0;
function soon() {
  clearTimeout(pending);
  pending = setTimeout(refresh, 120);
}

/* ---------- boot ---------- */
$("lang").addEventListener("click", () => setLang(state.lang === "en" ? "zh-CN" : "en"));
$("settings").addEventListener("click", openSettings);
$("new-task").addEventListener("click", newTaskDialog);
$("viewer-close").addEventListener("click", () => $("viewer").close());
$("viewer").addEventListener("click", (e) => { if (e.target === $("viewer")) $("viewer").close(); });
$("act").addEventListener("click", (e) => { if (e.target === $("act")) closeDialog(); });
window.addEventListener("hashchange", () => {
  const raw = location.hash.slice(1);
  const pasted = new URLSearchParams(raw.includes("=") ? raw : "").get("token");
  const { token, project, task } = readHash();
  if (pasted && (token !== getToken() || state.locked)) {
    if (project) state.project = project;
    if (task) state.current = task;
    writeHash(); // never leave the token in the address bar or history
    return adopt(token);
  }
  if (pasted) writeHash();
  if (project && project !== state.project) switchProject(project, task);
  else if (task && task !== state.current) select(task);
});

hooks.refresh = refresh;
hooks.select = select;
hooks.openArtifact = openArtifact;
hooks.render = render;

(async () => {
  const logo = new Bot("owner", { frozen: 0.9 });
  logo.ink = "currentColor";
  logo.draw(0.9);
  logo.el.setAttribute("viewBox", "-112 -112 224 224");
  $("logo").append(logo.el);
  const start = readHash();
  setToken(start.token);
  state.project = start.project;
  state.current = start.task;
  writeHash();
  renderChrome();
  await refresh(); // loads /api/meta first; retried on the next refresh if the engine was down
  if (!state.locked) startEvents();
  // Relative times ("2 minutes ago") age without data changes.
  setInterval(() => {
    if (!state.locked && !$("viewer").open && !$("act").open && !state.playing && !document.querySelector(".menu.on")) {
      renderList();
      if (state.snapshot) renderDetail();
    }
  }, 30000);
})();
