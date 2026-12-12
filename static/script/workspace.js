import { checkRole, scriptText } from "./roles.js";

export function bindRoleWorkspace({ form, restoreUpload, refresh, notify, onRoleChange }) {
  const byId = id => document.getElementById(id);
  const dialog = byId("role-dialog");
  const source = byId("role-source");
  const rolePreset = byId("role-preset");
  const name = byId("role-name");
  const feedback = byId("role-feedback");
  const toolbar = byId("role-bar");
  const tabs = byId("role-tabs");
  const mode = form.elements.scene_dubbing_mode;
  const target = form.elements.texts;
  const preset = form.elements.voice_preset;
  const audio = form.elements.ref_audio;
  const roles = [];
  let active = null;
  let ordinary;
  let lastRole;

  function setPresets(presets) {
    byId("role-preset-field").hidden = !presets.length;
    rolePreset.replaceChildren(
      new Option("稍后选择音色或上传参考音频", ""),
      ...presets.map(item => new Option(item.name, item.name)),
    );
  }

  let suggestedName = "";
  rolePreset.onchange = () => {
    if (!name.value.trim() || name.value === suggestedName) {
      suggestedName = Array.from(rolePreset.value).slice(0, name.maxLength).join("");
      name.value = suggestedName;
    }
  };
  name.oninput = () => { suggestedName = ""; };

  function snapshot() {
    return { text: target.value, preset: preset.value, file: audio.files[0], scroll: target.scrollTop };
  }

  function save() {
    if (active) Object.assign(active, snapshot());
  }

  function restore(entry) {
    preset.value = entry.preset || "";
    restoreUpload(entry.file);
    target.dispatchEvent(new Event("draftchange"));
    target.value = entry.text;
    preset.dispatchEvent(new Event("change"));
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.scrollTop = entry.scroll || 0;
    refresh();
  }

  function renderTabs() {
    byId("generate-all").hidden = roles.length < 2;
    byId("generate-all").textContent = "生成全部角色（" + roles.length + "）";
    tabs.replaceChildren(...roles.map(role => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = role.name;
      button.setAttribute("aria-pressed", String(active === role));
      button.onclick = () => select(role);
      return button;
    }));
    tabs.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  function select(role) {
    if (active === role) return;
    if (active) save();
    else ordinary = { ...snapshot(), mode: mode.value };
    active = lastRole = role;
    mode.value = "assisted";
    toolbar.hidden = false;
    form.classList.add("editing-role");
    byId("role-voice").textContent = role.name + " · 参考音频";
    renderTabs();
    restore(role);
    onRoleChange(role);
  }

  function leave() {
    if (!active) return;
    save();
    active = null;
    toolbar.hidden = true;
    form.classList.remove("editing-role");
    mode.value = ordinary.mode;
    restore(ordinary);
    onRoleChange(null);
  }

  function open() {
    feedback.textContent = "每条由原句、语气说明和 keyword 三行组成，多条之间留一个空行。";
    byId("role-use-current").disabled = !target.value.trim();
    dialog.showModal();
  }

  byId("role-use-current").onclick = () => { source.value = target.value; };
  byId("role-mode").onclick = () => {
    if (!roles.length) open();
    else select(lastRole);
  };
  byId("role-add").onclick = open;
  byId("role-close").onclick = byId("role-cancel").onclick = () => dialog.close();
  byId("role-form").onsubmit = event => {
    event.preventDefault();
    if (form.querySelector("#submit-button").disabled) return;
    const error = checkRole(name.value, source.value, roles);
    if (error) {
      feedback.textContent = error;
      return;
    }
    const role = { name: name.value.trim(), text: source.value.trim(), preset: rolePreset.value };
    roles.push(role);
    event.target.reset();
    suggestedName = "";
    dialog.close();
    select(role);
    notify(role.preset ? role.name + " 已使用预设音色 " + role.preset : "已创建 " + role.name + "，请选择音色");
  };
  byId("role-remove").onclick = () => {
    if (!active || !confirm("移除「" + active.name + "」的台词草稿与音色选择？已生成的文件会保留。")) return;
    const index = roles.indexOf(active);
    roles.splice(index, 1);
    if (roles.length) select(roles[Math.min(index, roles.length - 1)]);
    else {
      leave();
      lastRole = null;
      renderTabs();
    }
  };
  byId("role-export").onclick = () => {
    save();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([scriptText(roles)], { type: "text/plain;charset=utf-8" }));
    link.download = "分角色台词.txt";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  return { leave, setPresets, entries() { save(); return roles.slice(); }, get current() { return active?.name || ""; } };
}
