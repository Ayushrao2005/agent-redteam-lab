// Page-level motion: reading progress, reveal on scroll, count-up figures.
// Every effect ends in the same final state that reduced-motion users see immediately.

import { reducedMotion } from "./util.js";

export function initProgress() {
  const bar = document.getElementById("progress-bar");
  if (!bar) return;
  let queued = false;
  const update = () => {
    queued = false;
    const max = document.documentElement.scrollHeight - window.innerHeight;
    bar.style.transform = `scaleX(${max > 0 ? Math.min(1, window.scrollY / max) : 0})`;
  };
  const onScroll = () => { if (!queued) { queued = true; requestAnimationFrame(update); } };
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll);
  update();
}

export function initReveal() {
  const items = [...document.querySelectorAll("[data-reveal]")];
  if (reducedMotion() || !("IntersectionObserver" in window)) {
    items.forEach((n) => n.classList.add("in"));
    return;
  }
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      // Small stagger for siblings revealed together.
      const sibs = [...e.target.parentElement.children].filter((c) => c.hasAttribute("data-reveal"));
      e.target.style.transitionDelay = `${Math.min(sibs.indexOf(e.target), 4) * 70}ms`;
      e.target.classList.add("in");
      io.unobserve(e.target);
    }
  }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
  items.forEach((n) => io.observe(n));
}

/** Counts the numerator of "x/n" figures up from 0 when first shown. */
export function initCountUp() {
  const figs = [...document.querySelectorAll("[data-count]")];
  if (reducedMotion()) return; // the HTML already holds the final values
  const run = (node) => {
    const target = Number(node.dataset.count);
    const of = node.dataset.of;
    const start = performance.now();
    const dur = 1100;
    const tick = (now) => {
      const t = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - t, 3);
      node.textContent = `${Math.round(target * eased)}/${of}`;
      if (t < 1) requestAnimationFrame(tick);
    };
    node.textContent = `0/${of}`;
    requestAnimationFrame(tick);
  };
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      run(e.target);
      io.unobserve(e.target);
    }
  }, { threshold: 0.5 });
  figs.forEach((n) => io.observe(n));
}
