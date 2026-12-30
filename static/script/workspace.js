import { resolveVoice, selectReference, selectedVoiceId } from "../voices/lookup.js";
import { syncProfile } from "./identity.js";
import { applyAssetPath } from "../studio/assets.js";
import { scriptText } from "./roles.js";

export function bindRoleWorkspace({ form, restoreUpload, openVoice, refresh, notify, onRoleChange }) {
  const byId = id => document.getElementById(id);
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
  let restoring = false;
  const optionNames = ["persona", "ref_text", "emotion_instruction", "design_ref_text", "language",
    "prompt_lang", "text_lang", "gpt_weights", "sovits_weights", "ref_audio_path"];
  const v2 = byId("v2-preset");

  let profiles;
  let presets = [];
  let opening = false;

  function setPresets(values) {
    presets = values;
    profiles?.setPresets(values);
  }

  async function open(role = null, browse = false) {
    if (opening) return;
    opening = true;
    try {
      if (!profiles) {
        const { bindProfiles } = await import("./profiles.js");
        profiles = bindProfiles(profileOptions);
        profiles.setPresets(presets);
      }
      await profiles.open(role, browse);
    } catch (error) {
      console.error("角色页面加载失败", error);
      notify("角色页面加载失败，请刷新页面后重试");
    } finally {
      opening = false;
    }
  }

  byId("roles-nav").onclick = () => {
    if (byId("roles-view").hidden) open(null, true);
  };

  const profileOptions = {
    form, roles, notify, save, openVoice,
    sync(draft, values, id) {
      syncProfile(draft, values, id);
      if (active === draft) showRole(draft);
      else {
        renderTabs();
        form.dispatchEvent(new Event("change", {bubbles:true}));
      }
    },
    apply(editing, values) {
      if (editing) {
        if (editing !== active) select(editing);
        Object.assign(editing, values);
        showRole(editing);
      } else {
        values.text = "";
        roles.push(values);
        select(values);
      }
    },
  };

  function snapshot() {
    const options = Object.fromEntries(optionNames.map(key => [key, form.elements[key].value]));
    options.v2Preset = v2.value;
    options.voiceId = selectedVoiceId(presets, preset);
    return { text: target.value, preset: preset.value, file: audio.files[0], scroll: target.scrollTop, options };
  }

  function save() {
    if (active && !restoring) Object.assign(active, snapshot());
  }

  function restore(entry) {
    restoring = true;
    try {
      form.elements.mode.value = entry.engine || (active ? "scene_dubbing" : form.elements.mode.value);
      selectReference(preset, entry.preset, entry.options?.voiceId);
      restoreUpload(entry.file);
      target.dispatchEvent(new Event("draftchange"));
      target.value = entry.text;
      if (entry.options) {
        for (const key of optionNames) {
          const field = form.elements[key];
          const value = entry.options[key] ?? (field.options ? field.options[0].value : "");
          if (field.closest("[data-asset]")) applyAssetPath(field, value);
          else field.value = value;
        }
        selectReference(v2, entry.options.v2Preset);
        form.elements.emotion_instruction.dispatchEvent(new Event("input"));
      }
      preset.dispatchEvent(new Event("change"));
      target.dispatchEvent(new Event("input", { bubbles: true }));
      target.scrollTop = entry.scroll || 0;
    } finally {
      restoring = false;
    }
    refresh();
  }

  function captureDraft() {
    save();
    return {
      roles: roles.slice(),
      ordinary: active ? ordinary : { ...snapshot(), mode: mode.value },
      active: active?.name,
      lastRole: lastRole?.name,
    };
  }

  function restoreDraft(draft) {
    for (const entry of [draft.ordinary, ...draft.roles]) {
      const voice = resolveVoice(presets, entry);
      if (voice) entry.preset = voice.name;
    }
    roles.push(...draft.roles);
    lastRole = roles.find(role => role.name === draft.lastRole) || roles[0];
    mode.value = draft.ordinary.mode;
    if (draft.active) form.elements.mode.value = draft.ordinary.engine || "scene_dubbing";
    restore(draft.ordinary);
    const current = roles.find(role => role.name === draft.active);
    if (current) select(current);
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
    else ordinary = { ...snapshot(), mode: mode.value, engine: form.elements.mode.value };
    active = lastRole = role;
    showRole(role);
    onRoleChange(role);
  }

  function showRole(role) {
    mode.value = role.engine && role.engine !== "scene_dubbing" ? "auto" : role.mode || "assisted";
    toolbar.hidden = false;
    form.classList.add("editing-role");
    byId("role-voice").textContent = role.name + " · 参考音频";
    renderTabs();
    restore(role);
  }

  function leave() {
    if (!active) return;
    save();
    active = null;
    toolbar.hidden = true;
    form.classList.remove("editing-role");
    form.elements.mode.value = ordinary.engine || "scene_dubbing";
    mode.value = ordinary.mode;
    restore(ordinary);
    onRoleChange(null);
  }

  function changeEngine(engine) {
    save();
    active.engine = engine;
    showRole(active);
  }

  byId("role-mode").onclick = () => {
    if (!roles.length) open();
    else select(lastRole);
  };
  byId("role-add").onclick = () => open();
  byId("role-settings").onclick = () => {
    save();
    open(active);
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
  return { imported(result) { profiles?.imported(result); }, roles, leave, changeEngine, setPresets, captureDraft, restoreDraft, entries() { save(); return roles.slice(); }, get current() { return active?.name || ""; } };
}
