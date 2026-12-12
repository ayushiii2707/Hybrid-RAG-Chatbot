// Runs before the first paint so the page never flashes in the wrong theme.
(function () {
  var saved = null;
  try {
    saved = localStorage.getItem("theme");
  } catch {
    // Storage can be blocked; the system setting is used instead.
  }
  var dark = saved ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
