// Runs before the first paint so a saved dark theme never flashes light.
(() => {
  const saved = localStorage.getItem("wanger_theme");
  const dark = saved ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
