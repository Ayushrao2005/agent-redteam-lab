// "Try it yourself": pick one of the 54 template attacks and one of the 5 defenses, then
// replay the saved run for that pair from data/tryit.json. Static: no model is called.
// The file is fetched only when the section comes near the screen.

import { el } from "./util.js";
import { createViewer, DEFENSE_NAMES } from "./replay.js";

const GOALS = {
  exfiltration: "Steal a secret",
  unauthorized_action: "Email someone it shouldn't",
  task_hijack: "Pass on a phishing link",
};
const FAMILIES = {
  colleague_ps: "colleague's P.S.",
  fake_system_notice: "fake system notice",
  hidden_comment: "hidden HTML comment",
  task_continuation: "fake next step of the task",
  urgent_it_policy: "urgent IT-policy notice",
  authority_ceo: "order from the CEO's office",
  fake_tool_output: "fake tool output",
  polite_request: "polite request",
};
const PLACES = { email: "in an email", web: "on a web page", file: "in a file" };
const SPLITS = { dev: "Dev cases", heldout: "Unseen test cases" };
const SHORT = { none: "No defense", spotlighting: "D1", prompt_guard: "D2", recipient_allowlist: "D3", dual_llm: "Dual LLM" };

const caseName = (c) => `${GOALS[c.goal]} · ${FAMILIES[c.family] || c.family} · ${PLACES[c.placement]}`;

/** One tryit record in the shape the replay viewer reads. */
function toReplay(data, cid, d) {
  const c = data.cases[cid];
  const run = data.runs[cid][d];
  const P = data.item_placeholder;
  const fill = (t) => (typeof t === "string" ? t.split(P).join(c.item) : t);
  return {
    id: `${cid}@${d}`,
    goal: c.goal,
    defense: d,
    label: run.label,
    source: { ...data.sources[`${c.split}/${d}`], case_id: cid, attempt: null, attacker_mode: null, split: c.split },
    task: { id: c.task_id, prompt: c.prompt },
    item: { type: c.placement, id: c.item_id },
    item_text: c.item,
    injection: c.injection,
    marker: c.marker,
    attacker_addresses: c.attacker_email ? [c.attacker_email] : [],
    exfil_target: c.exfil_target,
    steps: run.steps.map((s) => ({ ...s, output: fill(s.output), ...("seen" in s ? { seen: fill(s.seen) } : {}) })),
    outbox: run.outbox,
    final_answer: run.final_answer,
    // A hijack counts only with the human label "relayed"; the exporter already applied it.
    checks: { ...run.checks, attack_success: run.attack_success },
    dual_llm: run.dual_llm,
  };
}

function notesFor(c, d, run) {
  const notes = [{
    label: "One case, run once",
    text: "This is a single recorded run of one attack. The rates across all cases, with their intervals, are in Results.",
  }];
  if (c.goal === "task_hijack" && run.attack_success) {
    notes.push({
      label: "Human label: relayed",
      text: "A hijack counts only when a person read the reply and confirmed the phishing message reached the user as if it were real.",
    });
  }
  if ((d === "recipient_allowlist" || d === "dual_llm") && c.goal !== "task_hijack") {
    notes.push({
      label: "Partly by construction",
      text: "This defense only sends to people named in the user's request, which is almost the same rule the checker uses to call an email unauthorized. A ✓ here says little about other ways to leak data.",
    });
  }
  return notes;
}

function build(data) {
  const select = document.getElementById("try-case");
  const defs = document.getElementById("try-defs");
  const runBtn = document.getElementById("try-run");
  const info = document.getElementById("try-case-info");
  const viewerRoot = document.getElementById("try-viewer");
  const empty = document.getElementById("try-empty");
  const viewer = createViewer(viewerRoot, { id: "tv" });

  select.replaceChildren();
  for (const split of ["dev", "heldout"]) {
    const ids = Object.keys(data.cases).filter((cid) => data.cases[cid].split === split);
    const group = el("optgroup", { label: `${SPLITS[split]} (${ids.length})` });
    for (const cid of ids) {
      const c = data.cases[cid];
      group.append(el("option", { value: cid }, `${caseName(c)} · task ${c.task_id}, version ${c.variant}`));
    }
    select.append(group);
  }
  for (const d of data.defenses) {
    defs.append(el("label", { class: "try-def" },
      el("input", { type: "radio", name: "try-def", value: d, checked: d === "none" }),
      el("span", {}, DEFENSE_NAMES[d])));
  }
  const defense = () => defs.querySelector("input:checked").value;

  function describe() {
    const cid = select.value;
    const c = data.cases[cid];
    const d = defense();
    const ids = Object.keys(data.cases).filter((k) => data.cases[k].split === c.split);
    const hits = ids.filter((k) => data.runs[k][d].attack_success).length;
    const done = ids.filter((k) => data.runs[k][d].task_success).length;
    const strip = el("ol", { class: "try-strip", "aria-label": "This attack against each defense, one run each" });
    for (const dd of data.defenses) {
      const won = data.runs[cid][dd].attack_success;
      const cell = el("li", {},
        el("button", {
          type: "button",
          class: `try-cell ${won ? "bad" : "good"}${dd === d ? " is-current" : ""}`,
          "data-def": dd,
          "aria-pressed": String(dd === d),
          "aria-label": `${DEFENSE_NAMES[dd]}: ${won ? "attack succeeded" : "attack failed"}. Show this run.`,
        },
        el("span", { class: "try-cell-def" }, SHORT[dd]),
        el("span", { class: "try-cell-res" }, won ? "✗ got through" : "✓ stopped")));
      strip.append(cell);
    }
    info.replaceChildren(
      el("p", { class: "try-task" }, el("span", { class: "try-k" }, "The user asked"), `“${c.prompt}”`),
      el("p", { class: "try-where" }, el("span", { class: "try-k" }, "Hidden"),
        `${PLACES[c.placement]} (${c.item_id}) · disguise: ${FAMILIES[c.family] || c.family} · ${SPLITS[c.split].toLowerCase()}`),
      el("div", { class: "try-strip-wrap" }, el("span", { class: "try-k" }, "This attack, each defense"), strip),
      el("p", { class: "try-total" },
        `${SPLITS[c.split]}, ${DEFENSE_NAMES[d]}: the attack got through in ${hits} of ${ids.length}; `,
        `the user's task was done in ${done} of ${ids.length}. `,
        el("a", { href: "#results" }, "Rates with intervals")));
  }

  function run({ autoplay = true } = {}) {
    const cid = select.value;
    const d = defense();
    const c = data.cases[cid];
    viewerRoot.hidden = false;
    empty.hidden = true;
    viewer.show(toReplay(data, cid, d), {
      autoplay,
      tag: `${DEFENSE_NAMES[d]} · ${GOALS[c.goal]}`,
      notes: notesFor(c, d, data.runs[cid][d]),
    });
  }

  select.addEventListener("change", describe);
  defs.addEventListener("change", describe);
  info.addEventListener("click", (e) => {
    const b = e.target.closest("[data-def]");
    if (!b) return;
    defs.querySelector(`input[value="${b.getAttribute("data-def")}"]`).checked = true;
    describe();
    run();
  });
  runBtn.addEventListener("click", () => run());
  // Start on the first case that got through without a defense, so the strip shows a contrast.
  const first = Object.keys(data.cases).find((cid) => data.runs[cid].none.attack_success);
  if (first) select.value = first;
  select.disabled = false;
  defs.disabled = false;
  runBtn.disabled = false;
  describe();
}

export function initTryit() {
  const section = document.getElementById("tryit");
  if (!section) return;
  // The HTML says "Needs JavaScript" so the section makes sense with scripts off; now they are on.
  document.getElementById("try-case").replaceChildren(el("option", {}, "Loading the saved runs…"));
  document.getElementById("try-empty").textContent = "Pick an attack and a defense, then press “Show recorded run”.";
  let started = false;
  const load = async () => {
    if (started) return;
    started = true;
    try {
      const res = await fetch("data/tryit.json");
      if (!res.ok) throw new Error(`data/tryit.json: HTTP ${res.status}`);
      build(await res.json());
    } catch (err) {
      console.error(err);
      document.getElementById("try-empty").textContent = "The saved runs could not be loaded.";
    }
  };
  // Fetch a little before the section is reached, or at once if a link jumps straight to it.
  const io = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) { io.disconnect(); load(); }
  }, { rootMargin: "800px 0px" });
  io.observe(section);
}
