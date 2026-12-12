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
  notify: showToast,
  onChange(groups, changedGroup) {
    monitor.sync(groups, changedGroup);
    results.render(groups, changedGroup);
  },
  onBusy(busy) {
    studio.busy(busy);
    monitor.busy(busy);
    results.busy(busy);
  },
  onStatus(state, label, detail) {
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
const results = createResults({
  select: generation.select,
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
bindLibrary(showToast);
bindNavigation(bindPreferences(preferences, configure, showToast));
form.addEventListener("submit", event => {
  event.preventDefault();
  if (!generation.busy && studio.validate()) {
    generation.generateAudio(new FormData(form), studio.role);
  }
});

form.querySelector("#generate-all").onclick = () => {
  if (generation.busy || !studio.role) return;
  const { jobs, errors } = prepareRoles(studio.roleEntries(), new FormData(form));
  if (errors.length) {
    studio.status("error", "请检查角色", errors.join("\n"));
    return;
  }
  if (studio.validate()) generation.generateAll(jobs);
};
generation.restore();
