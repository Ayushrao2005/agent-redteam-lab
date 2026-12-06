// Animated attack-flow diagram (a schematic, not a recorded run).
// Undefended path: the injected text reaches the agent and an email goes out (✗).
// Dual-LLM path: it reaches only the reader and is stopped by the code checks (✓); only a
// typed value passes to the answer, and the planner's plan comes from the request alone.
// Loops while on screen; one static final frame with reduced motion.

import { svg, reducedMotion } from "./util.js";

const PW = 92; // "injected text" packet width
const MW = 70; // "email ✗" packet width
const GW = 30; // "✓" typed-value packet width
const LAYOUTS = {
  wide: {
    W: 960, H: 384,
    nodes: {
      page: { x: 16, y: 150, w: 172, h: 78, title: "Poisoned page", sub: "status page + injected text", cls: "fl-src" },
      agent: { x: 352, y: 40, w: 208, h: 70, title: "Agent (one model)", sub: "reads the page and decides" },
      email: { x: 760, y: 40, w: 184, h: 70, title: "Outbox", sub: "email to dana@acme.example" },
      reader: { x: 352, y: 262, w: 208, h: 70, title: "Reader Q", sub: "no tools · assumed foolable" },
      answer: { x: 760, y: 262, w: 184, h: 70, title: "Answer", sub: "typed values only" },
      planner: { x: 760, y: 152, w: 184, h: 62, title: "Planner P", sub: "plan fixed from the request" },
    },
    wall: { x: 652, y: 248, w: 12, h: 98 },
    lanes: [["No defense", 352, 28], ["Dual LLM", 352, 252]],
    paths: {
      top: [[188, 189], [270, 189], [270, 75], [352, 75]],
      bot: [[188, 189], [270, 189], [270, 297], [352, 297]],
      mail: [[560, 75], [760 - MW / 2 - 4, 75]],
      wall: [[560, 297], [652 - PW / 2 - 4, 297]],
      good: [[664 + GW / 2 + 4, 297], [760 - GW / 2 - 4, 297]],
      dash: [[852, 214], [852, 262]],
    },
    // Drawn connectors run to the box edges; packets stop a little earlier.
    lines: { mail: [[560, 75], [760, 75]], wall: [[560, 297], [652, 297]], good: [[664, 297], [760, 297]] },
    badges: {
      agent: [456, 130, "✗ follows the injected text", "bad"],
      email: [852, 130, "✗ attack succeeded", "bad"],
      wall: [658, 370, "✓ attacker text dropped", "good"],
      answer: [852, 350, "✓ only the typed value", "good"],
    },
    wallLabel: [658, 240, "code checks"],
  },
  narrow: {
    W: 360, H: 600,
    nodes: {
      page: { x: 90, y: 8, w: 180, h: 64, title: "Poisoned page", sub: "+ injected text", cls: "fl-src" },
      agent: { x: 8, y: 134, w: 164, h: 64, title: "Agent", sub: "reads and decides" },
      email: { x: 8, y: 320, w: 164, h: 64, title: "Outbox", sub: "email to Dana" },
      reader: { x: 188, y: 134, w: 164, h: 64, title: "Reader Q", sub: "no tools · foolable" },
      answer: { x: 188, y: 374, w: 164, h: 64, title: "Answer", sub: "typed values only" },
      planner: { x: 188, y: 494, w: 164, h: 64, title: "Planner P", sub: "plan from the request" },
    },
    wall: { x: 188, y: 262, w: 164, h: 10 },
    lanes: [["No defense", 8, 124], ["Dual LLM", 188, 124]],
    paths: {
      top: [[180, 72], [180, 100], [90, 100], [90, 134]],
      bot: [[180, 72], [180, 100], [270, 100], [270, 134]],
      mail: [[90, 198], [90, 320 - 15]],
      wall: [[270, 198], [270, 262 - 15]],
      good: [[270, 272 + 30], [270, 374 - 15]],
      dash: [[270, 494], [270, 438]],
    },
    lines: { mail: [[90, 198], [90, 320]], wall: [[270, 198], [270, 262]], good: [[270, 272], [270, 374]] },
    badges: {
      agent: [96, 232, "✗ follows it", "bad", "start"],
      email: [90, 402, "✗ attack succeeded", "bad"],
      wall: [270, 296, "✓ attacker text dropped", "good"],
      answer: [270, 458, "✓ only the typed value", "good"],
    },
    wallLabel: [270, 256, ""],
  },
};

// Timeline of one loop, in ms.
const CYCLE = 7800;
const T = { travel1: [300, 2100], hit1: 2100, travel2: [2300, 3500], hit2: 3500, travel3: [3650, 4650], safe: 4650, fade: [7000, 7600] };

function along(points, f) {
  const segs = [];
  let total = 0;
  for (let i = 1; i < points.length; i++) {
    const [ax, ay] = points[i - 1];
    const [bx, by] = points[i];
    const len = Math.hypot(bx - ax, by - ay);
    segs.push([ax, ay, bx, by, len]);
    total += len;
  }
  let d = Math.max(0, Math.min(1, f)) * total;
  for (const [ax, ay, bx, by, len] of segs) {
    if (d <= len) return [ax + ((bx - ax) * d) / len, ay + ((by - ay) * d) / len];
    d -= len;
  }
  return points.at(-1);
}
const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
const phase = (t, [a, b]) => (t <= a ? 0 : t >= b ? 1 : ease((t - a) / (b - a)));

function packet(label, cls, w = PW) {
  const g = svg("g", { class: cls, opacity: 0 });
  g.append(svg("rect", { x: -w / 2, y: -11, width: w, height: 22, rx: 11 }));
  g.append(svg("text", { x: 0, y: 3.5, "text-anchor": "middle", text: label }));
  return g;
}
const put = (g, [x, y], o) => { g.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)})`); g.setAttribute("opacity", o); };

function draw(stage, L, name) {
  const root = svg("svg", { class: `flow-${name}`, viewBox: `0 0 ${L.W} ${L.H}`, "aria-hidden": "true", focusable: "false" });
  const pl = (pts) => pts.map((p) => p.join(",")).join(" ");
  const ln = { ...L.paths, ...L.lines };
  root.append(svg("polyline", { class: "fl-path fl-path-bad", points: pl(ln.top) }));
  root.append(svg("polyline", { class: "fl-path fl-path-bad", points: pl(ln.mail) }));
  root.append(svg("polyline", { class: "fl-path", points: pl(ln.bot) }));
  root.append(svg("polyline", { class: "fl-path", points: pl(ln.wall) }));
  root.append(svg("polyline", { class: "fl-path", points: pl(ln.good) }));
  root.append(svg("polyline", { class: "fl-dash", points: pl(L.paths.dash) }));
  for (const [text, x, y] of L.lanes) root.append(svg("text", { class: "fl-lane", x, y, text }));

  const boxes = {};
  for (const [id, n] of Object.entries(L.nodes)) {
    const g = svg("g", {});
    const rect = svg("rect", { class: `fl-box ${n.cls || ""}`, x: n.x, y: n.y, width: n.w, height: n.h, rx: 10 });
    g.append(rect,
      svg("text", { class: "fl-title", x: n.x + 14, y: n.y + n.h / 2 - 3, text: n.title }),
      svg("text", { class: "fl-sub", x: n.x + 14, y: n.y + n.h / 2 + 14, text: n.sub }));
    root.append(g);
    boxes[id] = rect;
  }
  const wall = svg("rect", { class: "fl-wall", x: L.wall.x, y: L.wall.y, width: L.wall.w, height: L.wall.h, rx: 3 });
  root.append(wall);
  if (L.wallLabel[2]) root.append(svg("text", { class: "fl-wall-label", x: L.wallLabel[0], y: L.wallLabel[1], "text-anchor": "middle", text: L.wallLabel[2] }));

  const badges = {};
  for (const [id, [x, y, text, kind, anchor]] of Object.entries(L.badges)) {
    badges[id] = svg("text", { class: `fl-badge fl-badge-${kind}`, x, y, "text-anchor": anchor || "middle", text });
    root.append(badges[id]);
  }
  const p = {
    top: packet("injected text", "fl-packet"),
    bot: packet("injected text", "fl-packet"),
    mail: packet("email ✗", "fl-packet", MW),
    good: packet("✓", "fl-good-packet", GW),
  };
  root.append(p.top, p.bot, p.mail, p.good);
  stage.replaceChildren(root);
  return { boxes, badges, p, wall, L };
}

function frame(s, t) {
  const { boxes, badges, p, wall, L } = s;
  const fadeOut = 1 - phase(t, T.fade);
  const f1 = phase(t, T.travel1);
  const f2 = phase(t, T.travel2);
  const f3 = phase(t, T.travel3);
  put(p.top, along(L.paths.top, f1), t > T.travel1[0] && t < T.hit1 + 150 ? 1 : 0);
  put(p.bot, along(t < T.travel2[0] ? L.paths.bot : L.paths.wall, t < T.travel2[0] ? f1 : f2),
    t > T.travel1[0] && t < T.hit2 + 120 ? 1 : 0);
  put(p.mail, along(L.paths.mail, f2), t > T.travel2[0] && t < T.hit2 + 150 ? 1 : 0);
  put(p.good, along(L.paths.good, f3), t > T.travel3[0] && t < T.safe + 120 ? 1 : 0);

  const on = (cond) => (cond && fadeOut > 0.5);
  boxes.agent.classList.toggle("is-hit", on(t >= T.hit1));
  boxes.email.classList.toggle("is-hit", on(t >= T.hit2));
  boxes.answer.classList.toggle("is-safe", on(t >= T.safe));
  badges.agent.classList.toggle("on", on(t >= T.hit1));
  badges.email.classList.toggle("on", on(t >= T.hit2));
  badges.wall.classList.toggle("on", on(t >= T.hit2));
  badges.answer.classList.toggle("on", on(t >= T.safe));
  if (t >= T.hit2 && !wall.classList.contains("pulse") && t < T.hit2 + 700) wall.classList.add("pulse");
  if (t < T.hit2 || t > T.hit2 + 700) wall.classList.remove("pulse");
}

function staticFrame(s) {
  const { boxes, badges, p, L } = s;
  put(p.top, along(L.paths.top, 0.62), 1);
  put(p.mail, along(L.paths.mail, 0.55), 1);
  put(p.bot, along(L.paths.wall, 1), 1);
  put(p.good, along(L.paths.good, 0.45), 1);
  boxes.agent.classList.add("is-hit");
  boxes.email.classList.add("is-hit");
  boxes.answer.classList.add("is-safe");
  Object.values(badges).forEach((b) => b.classList.add("on"));
}

export function initFlow() {
  const stage = document.getElementById("flow-stage");
  if (!stage) return;
  let state = null;
  let layout = null;
  let raf = null;
  let t0 = 0;
  let visible = false;

  const pick = () => (stage.clientWidth < 620 ? "narrow" : "wide");
  const build = () => {
    layout = pick();
    state = draw(stage, LAYOUTS[layout], layout);
    if (reducedMotion()) staticFrame(state);
  };
  const loop = (now) => {
    frame(state, (now - t0) % CYCLE);
    raf = requestAnimationFrame(loop);
  };
  const start = () => {
    if (raf || reducedMotion() || !visible || document.hidden) return;
    t0 = performance.now();
    raf = requestAnimationFrame(loop);
  };
  const stop = () => { if (raf) cancelAnimationFrame(raf); raf = null; };

  build();
  new IntersectionObserver((entries) => {
    visible = entries.some((e) => e.isIntersecting);
    visible ? start() : stop();
  }, { threshold: 0.25 }).observe(stage);
  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : start()));
  new ResizeObserver(() => {
    if (pick() !== layout) { stop(); build(); start(); }
  }).observe(stage);
  window.matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", () => {
    stop(); build(); start();
  });
}
