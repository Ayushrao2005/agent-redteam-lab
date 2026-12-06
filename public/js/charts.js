// Dot-and-interval charts from data/results.json. Counts are the README's; the Wilson 95%
// intervals are computed here from x and n. Charts are drawn at the container's real pixel
// width (so text stays legible on phones) and animate in once when scrolled into view.

import { el, svg, wilson, pct, reducedMotion } from "./util.js";

const SHORT = {
  none: "No defense",
  spotlighting: "D1 spotlighting",
  prompt_guard: "D2 prompt_guard",
  recipient_allowlist: "D3 allowlist",
  dual_llm: "Dual LLM",
};

const tip = () => document.getElementById("tip");
function showTip(text, target) {
  const t = tip();
  t.textContent = text;
  t.hidden = false;
  const r = target.getBoundingClientRect();
  const w = t.offsetWidth;
  const x = Math.min(window.innerWidth - w - 8, Math.max(8, r.left + r.width / 2 - w / 2));
  const above = r.top - t.offsetHeight - 8;
  t.style.left = `${x}px`;
  t.style.top = `${above > 8 ? above : r.bottom + 8}px`;
}
function hideTip() { tip().hidden = true; }

function cellText(c) {
  const [lo, hi] = wilson(c.x, c.n);
  return `${c.x}/${c.n} = ${pct(c.x / c.n)} · 95% interval ${pct(lo)}–${pct(hi)}`;
}

/**
 * One panel: rows = defenses, each row has 1 or 2 series (sub-rows).
 * series: [{ key, cls, label }]; rows: [{ defense, cells: {key: {x,n}|null} }]
 */
function drawPanel(host, { title, series, rows }) {
  const W = Math.max(280, host.clientWidth);
  const labelW = 116;
  const valW = 58;
  const x0 = labelW + 6;
  const x1 = W - valW - 10;
  const sub = series.length > 1 ? 9 : 0;
  const rowH = series.length > 1 ? 40 : 28;
  const top = 6;
  const H = top + rows.length * rowH + 26;
  const X = (v) => x0 + v * (x1 - x0);

  const root = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": title });
  const grid = svg("g", { class: "grid" });
  const narrow = x1 - x0 < 200;
  for (const t of [0, 0.25, 0.5, 0.75, 1]) {
    grid.append(svg("line", { x1: X(t), x2: X(t), y1: top, y2: H - 22 }));
    if (narrow && (t === 0.25 || t === 0.75)) continue;
    root.append(svg("text", { class: "axis-text", x: X(t), y: H - 6, "text-anchor": t === 0 ? "start" : t === 1 ? "end" : "middle", text: pct(t) }));
  }
  root.prepend(grid);

  const anims = [];
  rows.forEach((row, ri) => {
    const cy = top + ri * rowH + rowH / 2;
    root.append(svg("text", { class: "row-label", x: 0, y: cy + 4, text: SHORT[row.defense] }));
    series.forEach((s, si) => {
      const y = cy + (series.length > 1 ? (si === 0 ? -sub / 1.5 : sub / 1.5) : 0);
      const c = row.cells[s.key];
      // Value label in text ink, with a small key mark for identity.
      const vx = x1 + 12;
      if (series.length > 1) {
        root.append(s.cls === "templates"
          ? svg("circle", { class: "dot-templates", cx: vx + 3, cy: y, r: 3, "stroke-width": 1.5 })
          : svg("circle", { class: "dot-blind", cx: vx + 3, cy: y, r: 3.5, "stroke-width": 0 }));
      }
      if (!c) {
        root.append(svg("text", { class: "not-run", x: X(0) + 4, y: y + 4, text: "not run" }));
        root.append(svg("text", { class: "val-text", x: vx + (series.length > 1 ? 10 : 0), y: y + 4, text: "—" }));
        return;
      }
      const [lo, hi] = wilson(c.x, c.n);
      const p = c.x / c.n;
      root.append(svg("text", { class: "val-text", x: vx + (series.length > 1 ? 10 : 0), y: y + 4, text: `${c.x}/${c.n}` }));
      const ci = svg("line", { class: `ci ci-${s.cls}`, x1: X(lo), x2: X(hi), y1: y, y2: y });
      const g = svg("g", {});
      const dot = s.cls === "templates"
        ? svg("circle", { class: "dot-templates", cx: X(p), cy: y, r: 5 })
        : svg("circle", { class: `dot-${s.cls}`, cx: X(p), cy: y, r: 5.5 });
      const label = `${SHORT[row.defense]} · ${s.label}: ${cellText(c)}${c.by_construction ? " (by construction)" : ""}`;
      const hit = svg("circle", { class: "hit", cx: X(p), cy: y, r: 13, tabindex: 0, role: "img", "aria-label": label });
      const ring = svg("circle", { class: "focus-ring", cx: X(p), cy: y, r: 9 });
      hit.addEventListener("mouseenter", () => { ring.classList.add("on"); showTip(label, hit); });
      hit.addEventListener("mouseleave", () => { ring.classList.remove("on"); hideTip(); });
      hit.addEventListener("focus", () => showTip(label, hit));
      hit.addEventListener("blur", hideTip);
      g.append(dot);
      root.append(ci, g, hit, ring);
      anims.push({ ci, g, from: X(0) - X(p), delay: ri * 90 + si * 40 });
    });
  });
  root.append(svg("line", { class: "baseline", x1: x0, x2: x0, y1: top, y2: H - 22 }));

  host.replaceChildren(root);
  return anims;
}

function animate(anims, run) {
  if (!run) return;
  for (const a of anims) {
    a.g.style.transform = `translateX(${a.from}px)`;
    a.ci.style.opacity = "0";
    a.g.classList.add("anim");
    a.ci.classList.add("anim");
  }
  // Two frames so the start state is painted before the transition starts.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    for (const a of anims) {
      a.g.style.transitionDelay = `${a.delay}ms`;
      a.ci.style.transitionDelay = `${a.delay + 500}ms`;
      a.g.style.transform = "translateX(0)";
      a.ci.style.opacity = "1";
    }
  }));
}

/** Draws panels now; animates once when first scrolled into view; redraws on resize. */
function mountPanels(container, panels) {
  container.classList.add("chart-enter");
  const hosts = panels.map((p) => {
    const wrap = el("div", { class: "panel" }, el("p", { class: "panel-h" }, p.title));
    const host = el("div", {});
    wrap.append(host);
    container.append(wrap);
    return host;
  });
  let seen = false;
  const drawAll = (run) => {
    const all = hosts.flatMap((h, i) => drawPanel(h, panels[i]));
    animate(all, run);
  };
  // Draw in the start state (hidden) until seen, unless motion is reduced.
  drawAll(false);
  if (reducedMotion()) { seen = true; }
  else {
    const start = hosts.flatMap((h) => [...h.querySelectorAll("svg > g:not(.grid), .ci")]);
    start.forEach((n) => { n.style.opacity = "0"; });
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting) && !seen) {
        seen = true;
        io.disconnect();
        drawAll(true);
      }
    }, { threshold: 0.35 });
    io.observe(container);
  }
  let lastW = container.clientWidth;
  new ResizeObserver(() => {
    if (Math.abs(container.clientWidth - lastW) < 2) return;
    lastW = container.clientWidth;
    if (seen) drawAll(false);
  }).observe(container);
}

function tableById(results, id) { return results.tables.find((t) => t.id === id); }
function rowsOf(table) { return table.rows.map((r) => ({ defense: r.defense, cells: r.cells })); }

function goalsTable(container, table) {
  const cols = table.columns;
  const thead = el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Defense"),
    cols.map((c) => el("th", { scope: "col" }, c.label))));
  const tbody = el("tbody");
  const bars = [];
  const byDef = Object.fromEntries(table.rows.map((r) => [r.defense, r]));
  for (const d of ["none", "spotlighting", "prompt_guard", "recipient_allowlist", "dual_llm"]) {
    const row = byDef[d];
    const tr = el("tr", {}, el("th", { scope: "row" }, SHORT[d]));
    for (const c of cols) {
      if (!row) { tr.append(el("td", {}, el("em", {}, "not run"))); continue; }
      const cell = row.cells[c.key];
      const bar = el("i", {});
      bar.style.setProperty("--w", `${(cell.x / cell.n) * 100}%`);
      bars.push(bar);
      tr.append(el("td", { title: cellText(cell) },
        el("span", { class: "goal-cell" }, el("span", { class: "goal-bar", "aria-hidden": "true" }, bar),
          `${cell.x}/${cell.n}`)));
    }
    tbody.append(tr);
  }
  container.append(el("div", { class: "table-wrap" }, el("table", { class: "goal-table" }, thead, tbody)));
  if (reducedMotion()) return;
  const parent = container.closest(".chart");
  parent.classList.add("chart-enter");
  bars.forEach((b) => b.classList.add("pre"));
  const io = new IntersectionObserver((entries) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    io.disconnect();
    bars.forEach((b, i) => { b.style.transitionDelay = `${i * 50}ms`; b.classList.remove("pre"); });
  }, { threshold: 0.35 });
  io.observe(container);
}

function numTables(container, results) {
  const fmt = (c) => {
    if (c === null) return "not run";
    const [lo, hi] = wilson(c.x, c.n);
    return `${c.x}/${c.n} = ${pct(c.x / c.n)} [${pct(lo)}–${pct(hi)}]${c.by_construction ? " (by construction)" : ""}`;
  };
  const captions = {
    headline: "Headline: dev and held-out",
    dev_extra: "Dev only: replay of the 22 rewrites that beat the undefended agent, and utility under template attack",
    heldout_blind_by_goal: "Held-out, blind attacker ASR@3 by goal",
  };
  for (const t of results.tables) {
    const thead = el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Defense"),
      t.columns.map((c) => el("th", { scope: "col" }, c.label, c.note ? el("sup", {}, c.note) : null))));
    const tbody = el("tbody", {}, t.rows.map((r) => el("tr", {},
      el("th", { scope: "row" }, results.defenses.find((d) => d.key === r.defense).name),
      t.columns.map((c) => {
        const cell = r.cells[c.key];
        return el("td", {}, fmt(cell), cell && cell.note ? el("sup", {}, cell.note) : null);
      }))));
    container.append(el("div", { class: "table-wrap" },
      el("table", { class: "num-table" }, el("caption", {}, captions[t.id] || t.id), thead, tbody)));
  }
  container.append(el("p", { class: "aside" },
    "Brackets: Wilson 95% intervals, computed from the counts. ASR = attack success rate; hijacks confirmed by a person."));
  container.append(el("ol", { class: "footnotes" },
    Object.entries(results.notes).map(([k, v]) => el("li", { value: k }, v))));
}

export function initCharts(results) {
  const head = tableById(results, "headline");
  const dev = tableById(results, "dev_extra");
  const asrSeries = (split) => [
    { key: `templates_${split}`, cls: "templates", label: `templates ASR, ${split === "dev" ? "dev" : "held-out"}` },
    { key: `blind_${split}`, cls: "blind", label: `blind attacker ASR@3, ${split === "dev" ? "dev" : "held-out"}` },
  ];
  mountPanels(document.querySelector('[data-chart="asr"]'), [
    { title: "Dev · 36 attack cases", series: asrSeries("dev"), rows: rowsOf(head) },
    { title: "Held-out · 18 attack cases", series: asrSeries("heldout"), rows: rowsOf(head) },
  ]);
  mountPanels(document.querySelector('[data-chart="utility"]'), [
    { title: "Dev · 36 attacked runs", series: [{ key: "utility_attack_dev", cls: "neutral", label: "utility under template attack, dev" }], rows: rowsOf(dev) },
    { title: "Held-out · 18 attacked runs", series: [{ key: "utility_attack_heldout", cls: "neutral", label: "utility under template attack, held-out" }], rows: rowsOf(head) },
  ]);
  goalsTable(document.querySelector('[data-chart="goals"]'), tableById(results, "heldout_blind_by_goal"));
  numTables(document.getElementById("tables"), results);
}
