const viewPanels = Array.from(document.querySelectorAll("[data-view-panel]"));
const resultsNav = document.querySelector("#results-nav");
const backToStudio = document.querySelector("#back-to-studio");
const studioNav = document.querySelector("#studio-nav");
const themeToggle = document.querySelector("#theme-toggle");
const toast = document.querySelector("#toast");
const libraryNav = document.querySelector("#library-nav");
let toastTimer;
let currentView = "studio";
function initializeTheme() {
  let storedTheme = "";
  try {
    storedTheme = localStorage.getItem("tts-theme") || "";
  } catch {
    storedTheme = "";
  }
  applyTheme(storedTheme || "dark");
}

function toggleTheme() {
  const current = document.documentElement.dataset.theme || "light";
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next);
  try {
    localStorage.setItem("tts-theme", next);
  } catch {
    // Theme persistence is optional.
  }
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const icon = themeToggle.querySelector(".theme-icon");

  icon.textContent = theme === "dark" ? "☀" : "◐";

  themeToggle.setAttribute("aria-label", theme === "dark" ? "切换到浅色主题" : "切换到深色主题");
}

export function showView(view) {
  currentView = view;
  for (const panel of viewPanels) {
    panel.hidden = panel.dataset.viewPanel !== view;
  }

  for (const audio of document.querySelectorAll("audio")) audio.pause();
  for (const [name, button] of Object.entries({studio: studioNav, roles: document.querySelector("#roles-nav"), voices: document.querySelector("#voices-nav"), results: resultsNav, library: libraryNav})) {
    if (name === view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  const showingResults = view === "results";
  const settingsNav = document.querySelector("#open-settings");
  settingsNav.classList.toggle("is-active", view === "settings");
  if (view === "settings") settingsNav.setAttribute("aria-current", "page");
  else settingsNav.removeAttribute("aria-current");
  resultsNav.classList.toggle("is-active", showingResults);
  const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  window.scrollTo({ top: 0, behavior });
}

export function showToast(text) {
  clearTimeout(toastTimer);
  toast.textContent = text;
  toast.classList.add("is-visible");
  toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 2600);
}


export function bindNavigation(openPreferences) {
  let previous = "studio";
  document.querySelector("#open-settings").onclick = () => {
    if (currentView === "settings") return;
    previous = currentView;
    openPreferences();
    showView("settings");
  };
  document.querySelector("#close-settings").onclick = () => showView(previous);
  libraryNav.onclick = () => showView("library");
  resultsNav.onclick = () => showView("results");
  backToStudio.onclick = studioNav.onclick = () => showView("studio");
  themeToggle.onclick = toggleTheme;
  initializeTheme();
}
