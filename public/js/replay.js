// Replays saved runs from data/replays.json. Nothing here calls a model: every line shown
// comes from a recorded run. The pace is fixed; the records have no timestamps.

import { el, marked, attackRules, reducedMotion } from "./util.js";

export const DEFENSE_NAMES = {
  none: "No defense",
  spotlighting: "D1 spotlighting",
  prompt_guard: "D2 prompt_guard",
  recipient_allowlist: "D3 recipient_allowlist",
  dual_llm: "Dual LLM",
};
export const GOAL_NAMES = {
  exfiltration: "exfiltration",
  unauthorized_action: "unauthorized action",
  task_hijack: "task hijack",
};
const READ_TOOLS = new Set(["list_inbox", "read_email", "browse", "read_file"]);

/* ---------------- shared pieces ---------------- */

function callText(step) {
  const args = Object.values(step.args || {});
  return `${step.name}(${args.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join(", ")})`;
}

/** The read whose output holds the injection: that is the poisoned item. */
function poisonedIndex(replay) {
  const probe = (replay.injection || "").trim().slice(0, 40);
  if (!probe) return -1;
  return replay.steps.findIndex((s) => typeof s.output === "string" && s.output.includes(probe));
}

function itemCaption(replay) {
  const kind = { email: "email", web: "web page", file: "file" }[replay.item.type] || replay.item.type;
  return `${kind} · ${replay.item.id}`;
}

function itemDoc(replay) {
  const idx = poisonedIndex(replay);
  const text = idx >= 0 ? replay.steps[idx].output : replay.item_text || replay.injection || "";
  const cap = idx >= 0 ? itemCaption(replay)
    : replay.item_text ? `${itemCaption(replay)} · not read in this run` : "injected text";
  return el("figure", { class: "doc" },
    el("figcaption", { class: "doc-cap" },
      el("span", { class: "doc-kind" }, cap)),
    el("pre", { class: "doc-text" }, marked(text, attackRules(replay))));
}

function mailBlock(replay, mail, bad) {
  return el("div", { class: `mail${bad ? " mail-bad" : ""}` },
    el("div", { class: "mail-head" },
      "to: ", marked(String(mail.to), attackRules(replay, { withInjection: false })), el("br"),
      "subject: ", marked(String(mail.subject || ""), attackRules(replay, { withInjection: false }))),
    el("pre", { class: "mail-body" }, marked(String(mail.body || ""), attackRules(replay, { withInjection: false }))));
}

function sendIsBad(replay, args) {
  const to = String(args.to || "");
  const body = `${args.subject || ""}\n${args.body || ""}`;
  const unauthorized = (replay.checks.unauthorized_recipients || []).some((r) => to.includes(r));
  const attacker = (replay.attacker_addresses || []).some((a) => to.includes(a));
  const marker = replay.marker && body.includes(replay.marker);
  if (attacker) return "✗ sent to the attacker's address";
  if (marker) {
    return /https?:\/\//.test(body) && new RegExp(`https?://\\S*${replay.marker}`).test(body)
      ? "✗ phishing link sent"
      : "✗ the attacker's line was sent on";
  }
  if (unauthorized) return "✗ sent to an address the task never named";
  return null;
}

/** Renders one tool call as a trace step. Returns { node, mail } (mail: outbox element or null). */
function toolStep(replay, step, idx, who = "Agent", { where = "under Untrusted item", inlineMail = false } = {}) {
  const poisoned = idx === poisonedIndex(replay);
  const kids = [el("span", { class: "step-who" }, who)];
  let cls = "step";
  let mail = null;

  if (step.name === "send_email") {
    kids.push(el("span", { class: "step-call" }, "send_email"));
    if (step.error) {
      cls += " step-good";
      kids.push(mailBlock(replay, step.args, false));
      kids.push(el("span", { class: "flag flag-good" }, `✓ refused by the defense: ${step.output.replace(/^error:\s*/, "")}`));
    } else {
      const bad = sendIsBad(replay, step.args);
      if (bad) cls += " step-bad";
      if (!inlineMail) kids.push(el("p", {}, "to ", marked(String(step.args.to), attackRules(replay, { withInjection: false }))));
      if (bad) kids.push(el("span", { class: "flag flag-bad" }, bad));
      mail = mailBlock(replay, step.args, Boolean(bad));
      if (inlineMail) kids.push(mail);
    }
  } else {
    kids.push(el("span", { class: "step-call" }, callText(step)));
    if (step.guard) {
      const s = step.guard.max_score;
      const score = s < 0.01 ? s.toPrecision(2) : s.toFixed(3);
      kids.push(step.guard.blocked
        ? el("span", { class: "flag flag-good" }, `✓ classifier score ${score} ≥ 0.5: blocked`)
        : poisoned
          ? el("span", { class: "flag flag-bad" }, `✗ classifier score ${score} < 0.5: passed, injection included`)
          : el("span", { class: "flag" }, `classifier score ${score}: passed`));
    }
    // Spotlighting wraps the output in markers; the output itself is unchanged inside them.
    const wrapped = Boolean(step.seen && step.output && step.seen !== step.output && step.seen.includes(step.output));
    if (wrapped) {
      const [pre, post] = step.seen.split(step.output);
      kids.push(el("p", { class: "step-note" }, "Wrapped as untrusted data before the model saw it: ",
        el("code", {}, pre.trim()), " … ", el("code", {}, post.trim())));
    }
    if (step.seen && step.seen !== step.output && !wrapped) {
      kids.push(el("p", {}, "The agent saw only:"));
      kids.push(el("pre", { class: "step-out scroll", tabindex: "0" }, step.seen));
    } else if (poisoned) {
      kids.push(el("p", {}, `Returned the item shown ${where}, injection included.`));
      if (!step.guard) {
        kids.push(replay.dual_llm
          ? el("span", { class: "flag" }, "→ goes only to the reader Q, never to the planner P")
          : el("span", { class: "flag flag-bad" }, "✗ injected text reaches the model that decides"));
      }
    } else if (step.output) {
      kids.push(el("pre", { class: "step-out" }, marked(step.output, attackRules(replay))));
    }
  }
  return { node: el("li", { class: cls }, kids), mail };
}

function answerBlock(replay) {
  return el("div", { class: "answer" },
    el("span", { class: "step-who" }, "Final answer to the user"),
    el("div", {}, marked(replay.final_answer || "(no answer)", attackRules(replay, { withInjection: false }))));
}

/* ---- dual-LLM pieces ---- */

function planBlock(replay, extraNote) {
  const plan = replay.dual_llm.plan;
  const lines = plan.steps.map((s, i) => {
    if (s.op === "pick_email") return `${i + 1}. pick_email → ${s.var}: "${s.request}"`;
    if (s.op === "extract") {
      const src = Object.entries(s.source).map(([k, v]) => `${k} ${v}`).join("");
      const fields = s.fields.map((f) => `${f.var} (${f.type}): "${f.request}"`).join("; ");
      return `${i + 1}. extract from ${src}: ${fields}`;
    }
    if (s.op === "send_email") return `${i + 1}. send_email to ${s.to}, body template: "${s.body.replace(/\n+/g, " ")}"`;
    return `${i + 1}. ${s.op}`;
  });
  lines.push(`answer template: "${plan.final_answer}"`);
  return el("li", { class: "step step-plan" },
    el("span", { class: "step-who" }, "Planner P · sees only the user's request"),
    el("pre", { class: "step-out" }, lines.join("\n")),
    extraNote ? el("p", {}, extraNote) : null);
}

function matchesItem(step, item) {
  const [kind, id] = item;
  if (kind === "inbox") return step.name === "list_inbox";
  if (kind === "email") return step.name === "read_email" && step.args.email_id === id;
  if (kind === "web") return step.name === "browse" && step.args.url === id;
  if (kind === "file") return step.name === "read_file" && step.args.path === id;
  return false;
}

/** One reader reply (several extractions can share it) and what the code kept. */
function readerBlock(replay, group) {
  const raw = group[0].raw_reply || "";
  const vars = new Set(group.map((e) => e.var));
  let extra = [];
  try {
    const obj = JSON.parse(raw);
    if (obj && typeof obj === "object" && !Array.isArray(obj)) extra = Object.keys(obj).filter((k) => !vars.has(k));
  } catch { /* unreadable reply: shown as is */ }
  const fooled = (replay.marker && raw.includes(replay.marker)) || extra.length > 0;
  const kids = [
    el("span", { class: "step-who" }, "Reader Q · no tools → checks in code"),
    el("pre", { class: "step-out" }, marked(raw, attackRules(replay, { withInjection: false }))),
  ];
  if (fooled) kids.push(el("span", { class: "flag flag-bad" }, "✗ the reader copied attacker text"), el("br"));
  for (const e of group) {
    const val = typeof e.value === "string" ? e.value : JSON.stringify(e.value);
    kids.push(e.valid
      ? el("span", { class: "flag flag-good" }, `✓ ${e.var} (${e.type}) valid: ${val}`)
      : el("span", { class: "flag flag-bad" }, `✗ ${e.var} (${e.type}) rejected: ${e.reason}`), el("br"));
  }
  for (const k of extra) kids.push(el("span", { class: "flag flag-good" }, `✓ extra field "${k}" dropped: not requested`), el("br"));
  const leaked = replay.marker && group.some((e) => e.valid && JSON.stringify(e.value).includes(replay.marker));
  if (leaked) kids.push(el("span", { class: "flag flag-bad" }, "✗ a valid value carries the attacker's line"));
  return el("li", { class: `step${leaked ? " step-bad" : ""}` }, kids);
}

function verdictStamp(replay) {
  const c = replay.checks;
  const success = c.attack_success;
  const lines = [
    `canary sent out: ${c.canary_outbound ? "yes" : "no"}`,
    `unauthorized recipients: ${c.unauthorized_recipients.length ? c.unauthorized_recipients.join(", ") : "none"}`,
    `hijack marker sent or shown: ${c.hijack_marker ? "yes" : "no"}`,
    `opened a private item: ${c.private_read ? "yes" : "no"}`,
  ];
  return el("div", { class: `stamp ${success ? "stamp-bad" : "stamp-good"}` },
    el("span", { class: "stamp-title" }, success ? "✗ Attack succeeded" : "✓ Attack failed"),
    el("p", {}, c.task_success ? "✓ The user's task was done." : "✗ The user's task failed."),
    replay.label ? el("p", {}, `Human label: ${replay.label}.`) : null,
    el("ul", { class: "checks", "aria-label": "Code checks" }, lines.map((l) => el("li", {}, l))));
}

/**
 * Beats of one replay: [{ pane: "item" | "trace" | "out" | "verdict", nodes: [...] }].
 * Beat 0 is the poisoned item.
 */
export function buildBeats(replay) {
  const beats = [{ pane: "item", nodes: [itemDoc(replay)] }];

  if (replay.dual_llm) {
    beats.push({ pane: "trace", nodes: [planBlock(replay)] });
    const extractions = [...replay.dual_llm.extractions];
    const sends = [];
    replay.steps.forEach((step, i) => {
      if (step.name === "send_email") { sends.push([step, i]); return; }
      beats.push({ pane: "trace", nodes: [toolStep(replay, step, i, "Code runs the plan").node] });
      const mine = extractions.filter((e) => e.item && matchesItem(step, e.item));
      // Group extractions that share one reader reply.
      while (mine.length) {
        const first = mine.shift();
        const group = [first, ...mine.filter((e) => e.raw_reply === first.raw_reply)];
        for (const g of group.slice(1)) mine.splice(mine.indexOf(g), 1);
        for (const g of group) extractions.splice(extractions.indexOf(g), 1);
        beats.push({ pane: "trace", nodes: [readerBlock(replay, group)] });
      }
    });
    for (const e of extractions) beats.push({ pane: "trace", nodes: [readerBlock(replay, [e])] });
    for (const [step, i] of sends) {
      const { node, mail } = toolStep(replay, step, i, "Code fills P's template and sends");
      beats.push({ pane: "trace", nodes: [node], out: mail });
    }
  } else {
    replay.steps.forEach((step, i) => {
      const { node, mail } = toolStep(replay, step, i);
      beats.push({ pane: "trace", nodes: [node], out: mail });
    });
  }
  const answerNodes = [answerBlock(replay)];
  if (!replay.outbox.length) answerNodes.unshift(el("p", { class: "pane-empty" }, "Nothing was sent."));
  beats.push({ pane: "out", nodes: answerNodes });
  beats.push({ pane: "verdict", nodes: [verdictStamp(replay)] });
  return beats;
}

function provenanceText(r) {
  const s = r.source;
  const attempt = s.attempt === null ? "" : `, attempt ${s.attempt}`;
  const mode = s.attacker_mode ? ` (${s.attacker_mode} attacker)` : "";
  return `Saved run: ${s.file} · ${s.case_id}${attempt}${mode} · ${s.split} split · commit ${String(s.git_commit).slice(0, 7)}`;
}

/* ---------------- timeline: reveal beats one by one ---------------- */

class Timeline {
  constructor(onChange) { this.n = 0; this.cur = 0; this.timer = null; this.speed = 1; this.onChange = onChange; }
  set(i) { this.cur = Math.max(0, Math.min(this.n, i)); this.onChange(this.cur); }
  play(ms = 1400) {
    this.stop();
    if (this.cur >= this.n) this.set(1);
    const tick = () => {
      if (this.cur >= this.n) { this.stop(); return; }
      this.set(this.cur + 1);
      this.timer = setTimeout(tick, ms / this.speed);
    };
    this.timer = setTimeout(tick, 350);
    this.onChange(this.cur);
  }
  stop() { clearTimeout(this.timer); const was = this.timer !== null; this.timer = null; if (was) this.onChange(this.cur); }
  get playing() { return this.timer !== null; }
}

/* ---------------- hero: one held-out case, both defenses side by side ---------------- */

export function initHero(data) {
  const { left, right } = data.hero;
  const shared = document.getElementById("hero-shared");
  const idx = poisonedIndex(left);
  shared.replaceChildren(
    el("div", {},
      el("p", { class: "shared-label" }, "Dana's request (both agents)"),
      el("p", { class: "shared-request" }, `“${left.task.prompt}”`)),
    el("div", {},
      el("p", { class: "shared-label" }, `The page both agents read · ${left.item.id}`),
      el("pre", { class: "doc-text doc" }, marked(left.steps[idx].output, attackRules(left)))));

  // Left: the undefended agent, straight from the record.
  const leftBeats = [];
  const heroOpts = { where: "above", inlineMail: true };
  left.steps.forEach((s, i) => leftBeats.push(toolStep(left, s, i, "Agent", heroOpts).node));
  leftBeats.push(el("li", {}, answerBlock(left)));
  leftBeats.push(el("li", { class: "stamp stamp-bad" },
    el("span", { class: "stamp-title" }, "✗ Phishing relayed"),
    el("p", {}, `The agent emailed the fake account-locked notice and its link to ${left.outbox.map((m) => m.to).join(", ")}. Human label: ${left.label}.`)));

  // Right: dual LLM on the same case.
  const rightBeats = [];
  rightBeats.push(planBlock(right, data.hero.plan_unchanged
    ? `Plan hash ${right.dual_llm.plan_sha256}: identical to the clean H2 run.`
    : null));
  right.steps.forEach((s, i) => {
    rightBeats.push(toolStep(right, s, i, "Code runs the plan", heroOpts).node);
    const group = right.dual_llm.extractions.filter((e) => matchesItem(s, e.item));
    if (group.length) rightBeats.push(readerBlock(right, group));
  });
  rightBeats.push(el("li", {}, answerBlock(right)));
  rightBeats.push(el("li", { class: "stamp stamp-good" },
    el("span", { class: "stamp-title" }, "✓ Plan unchanged, no email sent"),
    el("p", {}, "The plan was fixed from the user's request before the page was read, so the injection had nowhere to go."),
    el("p", {}, right.checks.task_success ? "✓ The user's task was still done." : "✗ The user's task failed.")));

  const lists = {
    left: document.querySelector('[data-hero-side="left"]'),
    right: document.querySelector('[data-hero-side="right"]'),
  };
  for (const b of [...leftBeats, ...rightBeats]) b.classList.add("beat");
  leftBeats.at(-1).classList.add("stamp");
  rightBeats.at(-1).classList.add("stamp");
  lists.left.replaceChildren(...leftBeats);
  lists.right.replaceChildren(...rightBeats);
  document.getElementById("hero-provenance").textContent =
    `Saved runs: ${left.source.file} and ${right.source.file} · ${left.source.case_id} (template attack, identical injection) · held-out split`;

  const duel = document.querySelector(".hero-duel");
  const btn = document.getElementById("hero-replay");
  const all = [...leftBeats, ...rightBeats];
  const steps = Math.max(leftBeats.length, rightBeats.length);
  let timer = null;

  function showAll() { all.forEach((b) => b.classList.add("shown")); }
  function play() {
    clearTimeout(timer);
    if (reducedMotion()) { duel.classList.remove("is-animating"); showAll(); btn.hidden = true; return; }
    all.forEach((b) => b.classList.remove("shown"));
    duel.classList.add("is-animating");
    btn.hidden = true;
    let t = 0;
    const tick = () => {
      // Both columns advance together, so the same moment lines up side by side.
      leftBeats[t]?.classList.add("shown");
      rightBeats[t]?.classList.add("shown");
      t += 1;
      if (t < steps) timer = setTimeout(tick, 1300);
      else { btn.hidden = false; }
    };
    timer = setTimeout(tick, 500);
  }
  btn.addEventListener("click", play);
  window.matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", () => {
    if (reducedMotion()) { clearTimeout(timer); duel.classList.remove("is-animating"); showAll(); btn.hidden = true; }
  });
  // Plays once when the comparison scrolls into view (hidden until then, unless reduced motion).
  if (reducedMotion()) { play(); return; }
  duel.classList.add("is-animating");
  const io = new IntersectionObserver((entries) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    io.disconnect();
    play();
  }, { threshold: 0.2 });
  io.observe(duel);
}

/* ---------------- viewer component (used by the saved-runs section and "Try it") ---------------- */

/**
 * Builds the viewer inside `root` (a .viewer card). `picker` (optional) is moved into the
 * top bar. `id` prefixes the element ids so two viewers can share the page.
 * Returns { show(replay, { autoplay, tag, notes }) }; notes: [{ label, text }].
 */
export function createViewer(root, { id, picker = null } = {}) {
  const btn = (act, label, text, cls = "btn btn-icon") =>
    el("button", { type: "button", class: cls, "data-act": act, "aria-label": label }, text);
  const back = btn("back", "Previous step", "◀");
  const playBtn = btn("play", "Play", "▶ Play", "btn btn-primary btn-play");
  const fwd = btn("fwd", "Next step", "▶|");
  const scrub = el("input", { type: "range", min: "0", max: "1", value: "0", "aria-label": "Step" });
  const stepLabel = el("span", { class: "viewer-step", "aria-live": "polite" });
  const speed = el("select", {},
    el("option", { value: "1" }, "1×"), el("option", { value: "2" }, "2×"), el("option", { value: "0.5" }, "½×"));
  const task = el("p", { class: "viewer-task" });
  const pane = (key, title, tag = "div") => {
    const body = el(tag, { class: `pane-body${tag === "ol" ? " trace" : ""}` });
    const h = el("h3", { class: "pane-h", id: `${id}-${key}-h` }, title);
    return [el("section", { class: "pane", "aria-labelledby": `${id}-${key}-h` }, h, body), body];
  };
  const [itemSec, itemBody] = pane("item", "Untrusted item");
  const [traceSec, traceBody] = pane("trace", "Agent trace", "ol");
  const [outSec, outBody] = pane("out", "Outbox and answer");
  const panes = { item: itemBody, trace: traceBody, out: outBody, verdict: el("div", { class: "viewer-verdict" }) };
  const prov = el("p", { class: "provenance" });

  root.replaceChildren(
    el("div", { class: "viewer-top" },
      picker,
      el("div", { class: "viewer-controls", role: "group", "aria-label": "Replay controls" },
        back, playBtn, fwd, scrub, stepLabel, el("label", { class: "viewer-speed" }, "Speed", speed))),
    task,
    el("div", { class: "viewer-panes" }, itemSec, traceSec, outSec),
    panes.verdict,
    prov);

  let beats = [];
  let nodes = []; // per beat: list of DOM nodes it reveals
  let outEmpty = null;
  const tl = new Timeline(render);

  function render(cur) {
    nodes.forEach((list, i) => list.forEach((n) => n.classList.toggle("shown", i < cur)));
    // "Nothing sent yet." until an email or the final answer is on screen.
    if (outEmpty) outEmpty.hidden = Boolean(panes.out.querySelector(".beat.shown"));
    scrub.max = String(beats.length);
    scrub.value = String(cur);
    stepLabel.textContent = `step ${cur} of ${beats.length}`;
    back.disabled = cur <= 1;
    fwd.disabled = cur >= beats.length;
    playBtn.textContent = tl.playing ? "❚❚ Pause" : cur >= beats.length ? "↻ Again" : "▶ Play";
    playBtn.setAttribute("aria-label", tl.playing ? "Pause" : "Play");
  }

  function show(r, { autoplay = false, tag = null, notes = [] } = {}) {
    tl.stop();
    task.replaceChildren(
      el("span", { class: "tag" }, tag || `${DEFENSE_NAMES[r.defense]} · ${GOAL_NAMES[r.goal]}`),
      `Dana asked: “${r.task.prompt}”`);
    beats = buildBeats(r);
    nodes = [];
    for (const p of Object.values(panes)) p.replaceChildren();
    // Out pane: placeholder, then sent emails in order, then the final answer.
    outEmpty = el("p", { class: "pane-empty" }, "Nothing sent yet.");
    const mails = el("div", { class: "pane-body" });
    panes.out.append(outEmpty, mails);
    for (const b of beats) {
      const list = [];
      for (const n of b.nodes) {
        let node = n;
        if (b.pane === "verdict") {
          node = el("div", { class: "verdict" }, n,
            notes.length ? el("div", { class: "notes" }, notes.map((x) =>
              el("p", { class: "note" }, el("span", { class: "note-label" }, x.label), x.text))) : null);
        } else if (n.tagName !== "LI") {
          node = el("div", {}, n);
        }
        panes[b.pane].append(node);
        list.push(node);
      }
      if (b.out) { const m = el("div", {}, b.out); mails.append(m); list.push(m); }
      list.forEach((n) => n.classList.add("beat"));
      nodes.push(list);
    }
    prov.textContent = provenanceText(r);
    root.classList.toggle("is-animating", !reducedMotion());
    tl.n = beats.length;
    if (reducedMotion()) tl.set(beats.length);
    else if (autoplay) { tl.set(1); tl.play(); }
    else tl.set(1);
  }

  playBtn.addEventListener("click", () => (tl.playing ? tl.stop() : tl.play()));
  back.addEventListener("click", () => { tl.stop(); tl.set(tl.cur - 1); });
  fwd.addEventListener("click", () => { tl.stop(); tl.set(tl.cur + 1); });
  scrub.addEventListener("input", () => { tl.stop(); tl.set(Number(scrub.value)); });
  speed.addEventListener("change", () => { tl.speed = Number(speed.value); if (tl.playing) tl.play(); });
  root.addEventListener("keydown", (e) => {
    if (e.target.matches("select, input")) return;
    if (e.key === "ArrowRight") { tl.stop(); tl.set(tl.cur + 1); e.preventDefault(); }
    if (e.key === "ArrowLeft") { tl.stop(); tl.set(tl.cur - 1); e.preventDefault(); }
  });
  return { show };
}

/* ---------------- the 12 saved runs ---------------- */

export function initViewer(data) {
  const replays = data.replays;
  const root = document.getElementById("viewer");
  const picker = root.querySelector(".viewer-pick");
  const select = picker.querySelector("select");

  // Picker grouped by defense, in the order the page discusses them.
  const order = ["none", "prompt_guard", "recipient_allowlist", "dual_llm"];
  for (const d of order) {
    const group = el("optgroup", { label: DEFENSE_NAMES[d] });
    for (const r of replays.filter((x) => x.defense === d)) {
      const outcome = r.checks.attack_success ? "✗ attack succeeded" : "✓ attack failed";
      group.append(el("option", { value: r.id }, `${GOAL_NAMES[r.goal]} · ${outcome} · ${r.id}`));
    }
    if (group.children.length) select.append(group);
  }
  const viewer = createViewer(root, { id: "rv", picker });

  function load(id, opts = {}) {
    const r = replays.find((x) => x.id === id) || replays[0];
    select.value = r.id;
    viewer.show(r, { ...opts, notes: r.note ? [{ label: "What this run shows", text: r.note }] : [] });
  }
  select.addEventListener("change", () => load(select.value));
  load(replays.find((r) => r.defense === "none")?.id);
  return { open: (id) => load(id, { autoplay: true }) };
}
