// Task detail: head, stage, the "needs you" cards, and the fact cards below.
import { state, t, h, $, chip, tag, when, clock, short, size, fileName, nextText, who, place, itemsFor, hooks } from "./util.js";
import { COLOR, Bot, animate, avatar } from "./bots.js";
import { stage, buildStage, paintStage, markStory, stopPlay, seek, roleOf, sayOf, liveScene, holderOf, stationLine } from "./stage.js";
import { actionCards, taskMenuButton } from "./actions.js";

function card(title, count, body, cls = "") {
  return h("section", { class: "card " + cls },
    h("h2", {}, title, count != null ? h("span", { class: "count" }, count) : null),
    body.length ? body : h("div", { class: "none" }, t().none));
}

function headParts(snap) {
  const task = snap.task;
  const used = state.tasks.find((x) => x.id === task.id)?.runs_used ?? snap.runs.length;
  const fact = (k, v, title) => h("span", { class: "fact", title }, k, h("b", {}, v));
  return [
    h("div", { class: "head" },
      h("div", { class: "head-main" }, h("div", { class: "task-id" }, task.id), h("h1", {}, task.objective)),
      h("div", { class: "head-side" }, chip(task.status), taskMenuButton(snap))),
    h("div", { class: "facts" },
      fact(t().owner, who(task.owner), task.owner), fact(t().destination, place(task.destination), task.destination),
      fact(t().revision, `v${task.revision}`), fact(t().runs, `${used}/${task.max_runs}`),
      fact(t().updated, when(task.updated_at))),
  ];
}

function nextBanner(snap) {
  const sc = liveScene(snap);
  const holder = holderOf(sc);
  const name = t().name[holder] !== t().role[holder] && holder !== "receiver" ? ` ${t().name[holder]}` : "";
  return h("div", { class: "next", style: `--c:${COLOR[holder]}` }, avatar(holder),
    h("div", { class: "next-body" },
      h("div", { class: "next-who" }, `${t().next} · ${t().role[holder]}${name} · ${stationLine(holder, sc, holder)}`),
      h("div", { class: "next-what" }, nextText(snap.task.next_action))));
}

function quoteOf(e, snap, runsById) {
  const p = e.payload || {};
  if (e.kind === "run.completed") return runsById[p.run_id]?.handoff || "";
  if (e.kind === "question.asked") return snap.questions.find((q) => q.id === p.question_id)?.question || "";
  if (e.kind === "question.answered") return p.answer || "";
  if (e.kind === "input.received") return snap.inputs.find((x) => x.id === p.input_id)?.text || "";
  if (e.kind === "delivery.result" && p.confirmed_by) return (p.evidence_id || "").replace(/^[^:]+:[^:]+:/, "").split("; primary=")[0];
  return p.text || p.objective || p.reason || p.evidence || p.evidence_id || "";
}

function storyCard(snap) {
  const owner = snap.task.owner;
  const runsById = Object.fromEntries(snap.runs.map((r) => [r.id, r]));
  const items = snap.events.map((e, i) => {
    const r = roleOf(e, owner);
    const q = quoteOf(e, snap, runsById);
    const name = r === "owner" && owner === state.me ? t().you : t().name[r];
    return h("li", { "data-i": i, style: `--c:${COLOR[r]}` },
      h("button", { class: "line", type: "button", title: e.actor, onclick: () => seek(i + 1) },
        avatar(r),
        h("div", { class: "line-body" },
          h("div", { class: "line-head" }, h("b", {}, name),
            name !== t().role[r] ? h("span", { class: "line-role" }, t().role[r]) : null,
            h("time", { datetime: e.created_at }, clock(e.created_at))),
          h("div", { class: "line-say" }, sayOf(e)),
          q ? h("div", { class: "line-quote" }, q) : null)));
  });
  return card(t().story, snap.events.length, items.length ? [h("ol", { class: "story" }, items)] : [], "story-card");
}

function talkCard(snap) {
  const rows = [
    ...snap.questions.map((q) => ({ at: q.created_at, el: h("div", { class: "row" + (q.state === "superseded" ? " gone" : "") },
      tag("?"),
      h("div", { class: "row-main" }, h("div", { class: "row-title" }, q.question),
        q.answer ? h("div", { class: "row-answer" }, q.answer) : null,
        h("div", { class: "row-sub" }, `${who(q.asked_by)} · v${q.revision}`)),
      chip(q.state)) })),
    ...snap.inputs.map((x) => ({ at: x.created_at, el: h("div", { class: "row" + (x.status === "dismissed" ? " gone" : "") },
      tag("↳"),
      h("div", { class: "row-main" }, h("div", { class: "row-title" }, x.text),
        x.note ? h("div", { class: "row-answer" }, x.note) : null,
        h("div", { class: "row-sub" }, who(x.submitted_by))),
      chip(x.status)) })),
  ].sort((a, b) => (a.at < b.at ? -1 : 1));
  if (!rows.length) return null;
  return card(t().talk, rows.length, rows.map((r) => r.el));
}

function requirementsCard(reqs) {
  return card(t().requirements, reqs.length, reqs.map((r) => h("div", { class: "row" + (r.status === "replaced" ? " gone" : "") },
    tag(`v${r.revision}`),
    h("div", { class: "row-main" }, h("div", { class: "row-title" }, r.text), h("div", { class: "row-sub mono" }, r.source)),
    chip(r.status))));
}

export function integrity(a) {
  if (a.intact) return h("span", { class: "chip ok" }, t().intact);
  if (a.size == null) return h("span", { class: "chip bad" }, t().missing);
  return h("span", { class: "chip bad" }, t().changed);
}

function workCard(snap) {
  const { runs, artifacts, approvals } = snap;
  const byRun = Object.fromEntries(artifacts.map((a) => [a.run_id, a]));
  const approved = new Set(approvals.filter((a) => a.status === "valid").map((a) => a.artifact_id));
  return card(t().work, runs.length, runs.map((r, i) => {
    const a = byRun[r.id];
    return h("div", { class: "run-row" },
      h("div", { class: "run-head" }, h("b", {}, t().round(i + 1)), tag(`v${r.revision}`), chip(r.status),
        a && approved.has(a.id) ? chip("approved") : null,
        h("span", { class: "grow mono", title: r.worker || "" }, who(r.worker))),
      r.handoff ? h("div", { class: "quote" }, r.handoff) : null,
      a ? h("div", { class: "file" },
        h("span", { class: "file-name" }, fileName(a.path)),
        a.size != null ? h("span", { class: "muted" }, size(a.size)) : null,
        h("span", { class: "muted mono", title: a.sha256 }, a.sha256.slice(0, 8)),
        h("span", { class: "grow" }),
        integrity(a),
        h("button", { class: "btn", type: "button", onclick: () => hooks.openArtifact(a) }, t().open)) : null);
  }));
}

function deliveryCard(snap) {
  const { approvals, deliveries } = snap;
  const byApproval = Object.fromEntries(deliveries.map((d) => [d.approval_id, d]));
  return card(t().delivery, approvals.length, approvals.map((a) => {
    const d = byApproval[a.id];
    const stepRow = (role, done, text, extra) => h("li", { class: done ? "done" : "", style: `--c:${COLOR[role]}` },
      h("i", { class: "pip" }), h("span", { class: "chain-text" }, text), extra || null);
    return h("ol", { class: "chain" + (a.status === "superseded" ? " gone" : "") },
      stepRow("owner", true, `${t().approve} v${a.revision} · ${short(a.artifact_id)} → ${place(a.destination)}`, chip(a.status)),
      stepRow("human", !!d, d ? `${t().authorize} ${who(d.authorized_by)}` : t().waitAuth),
      stepRow("channel", d && !["queued", "not_sent"].includes(d.status), `${t().send}${d?.evidence_id && d.status !== "confirmed" ? " · " + d.evidence_id : ""}`,
        d ? chip(d.status === "confirmed" ? "confirmed" : d.status) : null),
      stepRow("receiver", d?.status === "confirmed",
        d?.status === "confirmed" ? `${t().receipt} · ${place(d.received_destination)} · ${d.evidence_id}` : t().waitReceipt));
  }));
}

// mood "sleepy" keeps the bot visible but drowsy (bloub's own sleep state shrinks it to a dot).
export function hero(text, extra, mood = "idle") {
  const bot = mood === "sleepy" ? new Bot("manager", { expr: "somnolent" }) : new Bot("manager", { state: mood });
  return h("div", { class: "hero" }, animate(bot).el,
    text ? h("div", { class: "hero-say" }, text) : null, extra || null);
}

export function renderDetail(animated = false) {
  const box = $("detail");
  const snap = state.snapshot;
  if (!state.current || !snap) {
    stage.card = null;
    box.replaceChildren(hero(state.tasks.length ? t().pick : t().noTasks, null, state.tasks.length ? "idle" : "sleepy"));
    return;
  }
  if (!stage.card || stage.task !== snap.task.id || stage.project !== state.project || stage.lang !== state.lang || !box.contains(stage.card)) {
    stopPlay();
    state.mode = "live";
    buildStage();
    stage.slots = { head: h("div", { class: "slot-head" }), next: h("div", { class: "slot-next" }), grid: h("div", { class: "grid" }) };
    box.replaceChildren(stage.slots.head, stage.card, stage.slots.next, stage.slots.grid);
    animated = false;
  }
  stage.slots.head.replaceChildren(...headParts(snap));
  const asks = state.studio ? actionCards(snap, itemsFor(snap.task.id)) : [];
  stage.slots.next.replaceChildren(...(asks.length ? asks : [nextBanner(snap)]));
  stage.slots.grid.replaceChildren(storyCard(snap),
    h("div", { class: "side" },
      talkCard(snap),
      requirementsCard(snap.requirements),
      workCard(snap),
      deliveryCard(snap)));
  paintStage(animated);
  markStory();
}
