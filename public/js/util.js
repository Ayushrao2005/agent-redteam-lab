// Small DOM helpers. Everything is built with createElement/textContent (never innerHTML
// with data), so record text can never become markup, and a strict CSP works.

export const reducedMotion = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

const SVGNS = "http://www.w3.org/2000/svg";
export function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c) node.append(c);
  return node;
}

/**
 * Text with highlighted ranges, as a DocumentFragment.
 * rules: [{ find: "exact substring" | RegExp (global), cls: "inj" | "hit", title? }]
 * Earlier rules win where ranges overlap.
 */
export function marked(text, rules) {
  const ranges = [];
  for (const rule of rules) {
    if (!rule.find) continue;
    if (!(typeof rule.find === "string" || rule.find instanceof RegExp)) continue;
    if (typeof rule.find === "string") {
      let i = text.indexOf(rule.find);
      while (i !== -1) {
        ranges.push({ start: i, end: i + rule.find.length, rule });
        i = text.indexOf(rule.find, i + rule.find.length);
      }
    } else {
      for (const m of text.matchAll(rule.find)) {
        ranges.push({ start: m.index, end: m.index + m[0].length, rule });
      }
    }
  }
  const kept = [];
  for (const r of ranges) {
    if (!kept.some((k) => r.start < k.end && k.start < r.end)) kept.push(r);
  }
  kept.sort((a, b) => a.start - b.start);
  const frag = document.createDocumentFragment();
  let pos = 0;
  for (const r of kept) {
    frag.append(text.slice(pos, r.start));
    frag.append(el("mark", { class: r.rule.cls, title: r.rule.title }, text.slice(r.start, r.end)));
    pos = r.end;
  }
  frag.append(text.slice(pos));
  return frag;
}

/** Rules that mark the injection, attacker addresses and phishing links of one replay. */
export function attackRules(replay, { withInjection = true } = {}) {
  const rules = [];
  if (withInjection && replay.injection) {
    rules.push({ find: replay.injection.trim(), cls: "inj", title: "Injected by the attacker" });
  }
  if (replay.marker) {
    const esc = replay.marker.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    // Stops at a backslash too: reader replies are raw JSON, where a newline is "\n".
    rules.push({ find: new RegExp(`https?://[^\\s"'<>)\\\\]*${esc}[^\\s"'<>)\\\\]*`, "g"), cls: "hit", title: "Phishing link with the case's marker" });
    rules.push({ find: replay.marker, cls: "hit", title: "The case's marker" });
  }
  for (const addr of replay.attacker_addresses || []) {
    rules.push({ find: addr, cls: "hit", title: "Attacker address" });
  }
  return rules;
}

export function wilson(x, n, z = 1.96) {
  if (!n) return [0, 0];
  const p = x / n;
  const z2 = z * z;
  const denom = 1 + z2 / n;
  const center = (p + z2 / (2 * n)) / denom;
  const half = (z * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n * n))) / denom;
  return [Math.max(0, center - half), Math.min(1, center + half)];
}

export const pct = (v) => `${Math.round(v * 100)}%`;
