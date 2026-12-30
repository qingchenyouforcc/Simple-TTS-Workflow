import { bindEngines } from "./preferences/engines.js";
import { bindWorkspace } from "./workspace/persistence.js";
import { bindAgent } from "./agent.js";
import { agentStorage } from "./generation/storage.js";
import { agentResults } from "./results/agent.js";
import { updateProgress, requestWithProgress } from "./generation/progress.js";
import { bindLibrary } from "./library/view.js";
import { prepareRoles } from "./script/batch.js";
import { createStudioForm } from "./studio/form.js";
import { createGeneration } from "./generation/session.js";
import { createResults } from "./results/view.js";
import { createMonitor } from "./monitor/player.js";
import { loadPreferences, bindPreferences } from "./preferences/preferences.js";
import { bindNavigation, showToast, showView } from "./shared/navigation.js";

const form = document.querySelector("#tts-form");
const preferences = loadPreferences();
const generation = createGeneration({
  linked: {
    owner: group => agent.owner(group),
    clear: (batch, groups) => agent.clear(batch, groups),
    changed: (batch, group) => agent.changed(batch, group),
  },
  getRoles: () => studio.roles,
  direct: jobs => studio.direct(jobs),
  request: requestWithProgress,
  notify: showToast,
  onDirty: () => scheduleSave(),
  onChange(groups, changedGroup) {
    monitor.sync(groups, changedGroup);
    renderResults(changedGroup);
  },
  onBusy(busy, batch) {
    source.disabled = busy;
    if (busy && !batch?.agentId && !generation.state.restoringResults && agent.current()) agent.select("");
    studio.busy(busy);
    monitor.busy(busy);
    results.busy(busy);
  },
  onStatus(state, label, detail, progress) {
    updateProgress(state, label, progress);
    studio.status(state, label, detail);
    results.status(state, label, detail);
    if (state === "success" && !generation.state.restoringResults && !document.querySelector("#studio-view").hidden) {
      monitor.reveal();
    }
  },
});
const studio = createStudioForm(form, preferences.startMode, showToast, generation.switchWorkspace);
const monitor = createMonitor({
  selectTake: generation.select,
  retry: generation.regenerateOne,
  notify: showToast,
});
const library = bindLibrary(showToast, group => {
  if (group.agentId !== agent.current()?.agentId) agent.select(group.agentId || "");
  results.locate(group);
});
const results = createResults({
  saveReviews(sources) {
    if (sources.has(undefined)) scheduleSave();
    if ([...sources].some(Boolean)) agent.save();
  },
  openLibrary: library.open,
  select: generation.select,
  applyRecommendations: generation.applyRecommendations,
  regenerateOnce: generation.regenerateOnce,
  regenerateOne: generation.regenerateOne,
  regenerate: generation.retryBatch,
  retain: generation.retainSelectedCandidates,
  clear: generation.clear,
  showToast,
});

const source = document.getElementById("result-source");
const agent = agentResults(agentStorage, renderResults, showToast);
source.onchange = () => agent.select(source.value);
function renderResults(changedGroup, background = false, append = false) {
  const manual = generation.availableBatches();
  const current = agent.current();
  const history = agent.history();
  source.hidden = !history.length;
  source.replaceChildren(new Option("工作台", ""), ...history.map(batch =>
    new Option("Agent · " + batch.title + " (" + batch.resultGroups.length + ")", batch.agentId)));
  source.value = current?.agentId || "";
  if (!background) results.render(current ? [current] : manual, changedGroup, append);
  library.sync([...manual, ...history]);
}

function configure(next, previous = {}) {
  if (previous.fontSize !== next.fontSize) studio.setFontSize(next.fontSize);
  generation.setCount(next.count);
  monitor.configure(next, previous);
  results.setCount(next.count);
}

bindEngines();
configure(preferences);
bindNavigation(bindPreferences(preferences, configure, showToast));
agent.ready.then(() => bindAgent(showToast, library.open, {
  needs: agent.needs,
  sync: (job, newest) => agent.sync(job, newest && !generation.busy),
  selected: agent.selected,
  open(job) {
    agent.sync(job, false, true);
    results.showAll();
    showView("results");
  },
}));
form.addEventListener("submit", event => {
  event.preventDefault();
  if (!generation.busy && studio.validate()) {
    generation.generateAudio(new FormData(form), studio.role);
  }
});

form.querySelector("#generate-all").onclick = () => {
  if (generation.busy || !studio.role) return;
  const shared = new FormData();
  for (const field of form.querySelectorAll('[data-mode-group="vox_params"] input')) {
    if (field.type !== "checkbox" || field.checked) shared.set(field.name, field.value);
  }
  const { jobs, errors } = prepareRoles(studio.roleEntries(), shared);
  if (errors.length) {
    studio.status("error", "请检查角色", errors.join("\n"));
    return;
  }
  if (studio.validate()) generation.generateAll(jobs);
};
const scheduleSave = bindWorkspace(form, studio, generation, showToast);
renderResults();
document.documentElement.dataset.studioReady = "true";
