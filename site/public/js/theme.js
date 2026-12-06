// Runs in <head> before first paint. Light by default; a saved choice wins.
// The "js" class lets CSS hide scroll-reveal content only when JS can reveal it again.
(function () {
  var root = document.documentElement;
  root.classList.add("js");
  var saved = null;
  try { saved = localStorage.getItem("theme"); } catch (e) { /* storage blocked */ }
  if (saved === "dark" || saved === "light") root.setAttribute("data-theme", saved);
})();
