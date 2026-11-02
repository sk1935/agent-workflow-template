// bloub bots (github.com/jeremy-prt/bloub): one live engine per stage station, frozen frames for lists.
import { h, s, motionOK } from "./util.js";

export const ROLES = ["manager", "owner", "worker", "human", "channel", "receiver"];
// Each role is a bloub bot: shape + colour + resting expression.
export const LOOK = {
  manager: { shape: "squircle", color: "#3b93f0", rest: "attentif" },
  owner: { shape: "cercle", color: "#f07a2e", rest: "neutre" },
  worker: { shape: "galet", color: "#2fbfa0", rest: "curieux" },
  human: { shape: "nuage", color: "#8b5cf6", rest: "neutre" },
  channel: { shape: "goutte", color: "#e152b0", rest: "excite" },
  receiver: { shape: "hexagone", color: "#f0b429", rest: "somnolent" },
};
export const COLOR = Object.fromEntries(ROLES.map((r) => [r, LOOK[r].color]));

const B = window.Bloub;
export const Bloub = B;
const VB = B ? B.DEMI_VIEWBOX : 158;
let uidSeq = 0;

// One live bot = one engine + one SVG, redrawn from `engine.sample(clock)`.
export class Bot {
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
export const loop = { bots: new Set(), clock: 0, last: 0, raf: 0 };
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
export function animate(bot) {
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
export function avatar(role, expr) {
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
