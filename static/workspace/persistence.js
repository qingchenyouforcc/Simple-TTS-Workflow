import { resultStorage } from "../generation/storage.js";

export function bindWorkspace(form, studio, generation, notify) {
  const button = form.querySelector("#save-workspace");
  const label = button.querySelector("span");
  let ready = false;
  let restoreFailed = false;
  let timer;
  let revision = 0;

  function status(state, text) {
    button.dataset.state = state;
    label.textContent = text;
  }

  async function save(manual = false) {
    if (!ready) return;
    if (restoreFailed && (!manual || !confirm("未能恢复旧工作区。是否用当前内容覆盖浏览器中的草稿和生成记录？"))) return;
    clearTimeout(timer);
    timer = undefined;
    const current = ++revision;
    status("saving", "保存中…");
    try {
      const draft = studio.captureDraft();
      const batches = generation.captureBatches(draft.roles);
      await resultStorage.save({ version: 2, draft, batches });
      restoreFailed = false;
      if (current !== revision) return;
      status("saved", "已保存");
      if (manual) notify("工作区已保存到当前浏览器");
    } catch {
      if (current !== revision) return;
      status("error", "保存失败 · 重试");
      notify("本地保存失败，请检查浏览器存储空间并备份台词");
    }
  }

  function schedule() {
    if (!ready || restoreFailed) return;
    ++revision;
    clearTimeout(timer);
    status("pending", "待保存");
    timer = setTimeout(save, 350);
  }

  async function restore() {
    form.inert = true;
    try {
      const [saved] = await Promise.all([resultStorage.load(), studio.ready]);
      if (saved && ![1, 2].includes(saved.version)) throw new Error("工作区版本不兼容");
      if (saved?.version === 2) {
        await generation.restoreBatches(saved.draft.roles, saved.batches);
        studio.restoreDraft(saved.draft);
        generation.refreshResults();
        status("saved", "已恢复");
      } else {
        if (saved?.version === 1) await generation.restore(saved);
        status("idle", "保存工作区");
      }
    } catch (error) {
      console.error("工作区恢复失败", error);
      restoreFailed = true;
      status("error", "恢复失败 · 手动保存");
      notify("自动保存已暂停，请检查浏览器存储权限或刷新重试");
    } finally {
      form.inert = false;
      button.disabled = false;
      ready = true;
    }
  }

  button.onclick = () => save(true);
  form.addEventListener("input", schedule);
  form.addEventListener("change", schedule, true);
  document.addEventListener("keydown", event => {
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "s" ||
        event.altKey || event.shiftKey || document.querySelector("dialog[open]") ||
        document.querySelector("#studio-view").hidden) return;
    event.preventDefault();
    if (!event.repeat) save(true);
  });
  const flush = () => { if (timer !== undefined) save(); };
  document.addEventListener("visibilitychange", () => { if (document.hidden) flush(); });
  window.addEventListener("pagehide", flush);
  restore();
  return schedule;
}
