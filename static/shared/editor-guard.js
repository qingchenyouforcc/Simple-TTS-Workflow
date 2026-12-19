// Only the visible editor owns shortcuts and navigation prompts.
export function guardEditor(panel, form, save, isDirty, isBusy) {
  function mayLeave() {
    return !isBusy() && (!isDirty() || confirm("有尚未保存的修改，确定放弃吗？"));
  }
  document.querySelector(".mast").addEventListener("click", event => {
    if (panel.hidden || !event.target.closest("nav button:not([aria-current]), #open-settings")) return;
    if (!mayLeave()) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  window.addEventListener("beforeunload", event => {
    if (!panel.hidden && (isDirty() || isBusy())) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  document.addEventListener("keydown", event => {
    if (panel.hidden || document.querySelector("dialog[open]") || event.key.toLowerCase() !== "s" ||
        !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
    event.preventDefault();
    if (!event.repeat && !isBusy() && !save.disabled) form.requestSubmit(save);
  });
  return mayLeave;
}
