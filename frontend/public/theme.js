// Runs before first paint so the page never flashes the wrong theme (external file: CSP blocks inline scripts).
(() => {
  const saved = localStorage.getItem("arthascope-theme");
  const dark = saved ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.classList.toggle("dark", dark);
})();
