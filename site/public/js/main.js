// Entry point: theme toggle and page motion, then load the two data files and start the
// side-by-side replay, the viewer and the charts. "Try it" fetches data/tryit.json only when
// its section comes near the screen. No network calls other than these local JSON files.

import { initHero, initViewer } from "./replay.js";
import { initTryit } from "./tryit.js";
import { initCharts } from "./charts.js";
import { initFlow } from "./flow.js";
import { initProgress, initReveal, initCountUp } from "./ui.js";
import { reducedMotion } from "./util.js";

function initTheme() {
  const btn = document.querySelector(".theme-toggle");
  const label = btn.querySelector(".theme-toggle-label");
  const sync = () => {
    const dark = document.documentElement.getAttribute("data-theme") === "dark";
    btn.setAttribute("aria-pressed", String(dark));
    btn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    label.textContent = dark ? "Light" : "Dark";
  };
  btn.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch { /* storage blocked */ }
    sync();
  });
  sync();
}

async function getJSON(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json();
}

async function start() {
  initTheme();
  initProgress();
  initReveal();
  initCountUp();
  initFlow();
  initTryit();
  try {
    const [replays, results] = await Promise.all([getJSON("data/replays.json"), getJSON("data/results.json")]);
    initHero(replays);
    const viewer = initViewer(replays);
    initCharts(results);
    document.querySelectorAll("[data-open-replay]").forEach((a) => {
      a.addEventListener("click", (e) => {
        e.preventDefault();
        document.getElementById("replay").scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth" });
        viewer.open(a.getAttribute("data-open-replay"));
      });
    });
  } catch (err) {
    console.error(err);
    const msg = "The saved runs could not be loaded. The text of the page still works.";
    for (const id of ["hero-shared", "viewer-task"]) {
      const n = document.getElementById(id);
      if (n) n.textContent = msg;
    }
  }
}

start();
