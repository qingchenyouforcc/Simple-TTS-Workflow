import { bindWorkspace } from "./workspace/persistence.js";
import { bindAgent } from "./agent.js";
import { updateProgress, requestWithProgress } from "./generation/progress.js";
import { bindLibrary } from "./library/view.js";
import { prepareRoles } from "./script/batch.js";
import { createStudioForm } from "./studio/form.js";
import { createGeneration } from "./generation/session.js";
import { createResults } from "./results/view.js";
import { createMonitor } from "./monitor/player.js";
import { loadPreferences, bindPreferences } from "./preferences/preferences.js";
import { bindNavigation, showToast } from "./shared/navigation.js";

const form = document.querySelector("#tts-form");
const preferences = loadPreferences();
const generation = createGeneration({
  getRoles: () => studio.roles,
  request: requestWithProgress,
  notify: showToast,
  onDirty: () => scheduleSave(),
  onChange(groups, changedGroup) {
    monitor.sync(groups, changedGroup);
    const batches = generation.availableBatches();
    results.render(batches, changedGroup);
    library.sync(batches);
  },
  onBusy(busy) {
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
const library = bindLibrary(showToast, group => results.locate(group));
const results = createResults({
  saveReviews: () => scheduleSave(),
  openLibrary: library.open,
  select: generation.select,
  applyRecommendations: generation.applyRecommendations,
  regenerateOne: generation.regenerateOne,
  regenerate: generation.retryBatch,
  retain: generation.retainSelectedCandidates,
  clear: generation.clear,
  showToast,
});

function configure(next, previous = {}) {
  if (previous.fontSize !== next.fontSize) studio.setFontSize(next.fontSize);
  generation.setCount(next.count);
  monitor.configure(next, previous);
  results.setCount(next.count);
}

configure(preferences);
bindNavigation(bindPreferences(preferences, configure, showToast));
bindAgent(showToast, library.open);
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
results.render(generation.availableBatches());
document.documentElement.dataset.studioReady = "true";
