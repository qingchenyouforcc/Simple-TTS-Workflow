import { resolveVoice, selectReference, selectedVoiceId } from "../voices/lookup.js";
import { localRequest, saveCharacter, referenceFile } from "./local.js";
import { cloneModes, modeMeta, modeNotes, visibility } from "../studio/modes.js";
import { roleStorage } from "../generation/storage.js";
import { showView } from "../shared/navigation.js";
import { roleRows, sameName, linkedDraft } from "./identity.js";
import { guardEditor } from "../shared/editor-guard.js";
import { bindPackages } from "./packages.js";

const get = id => document.getElementById(id);
const initial = name => Array.from(name.trim())[0]?.toUpperCase() || "+";

export function bindProfiles({ form, roles, notify, save, openVoice, registerVoice, sync, apply }) {
  const editor = get("role-form");
  const engine = editor.elements.engine;
  const name = get("role-name");
  const preset = get("role-preset");
  const mode = get("role-delivery");
  const feedback = get("role-feedback");
  const search = get("role-search");
  const v2 = get("role-v2");
  const preview = get("role-preview");
  const fields = {
    ref_text: get("profile-transcript"),
    emotion_instruction: get("profile-style"),
    design_ref_text: get("profile-design"),
  };
  let profiles = [];
  let legacy = [];
  let presets = [];
  let selected, editing, stored, file, options, previewUrl;
  let dirty = false;
  let busy = false;

  const mayLeave = guardEditor(get("roles-view"), editor, get("profile-save"), () => dirty, () => busy);
  const rows = () => roleRows(profiles, roles, legacy);
  const status = get("role-state");
  function changed() {
    dirty = true;
    updateApplyLabel();
    status.textContent = "未保存";
    message();
  }

  bindPackages({
    available: () => ({ profiles, presets, selected, busy, dirty }),
    notify,
    async imported(result) {
      profiles.push(...result.characters);
      legacy = legacy.filter(item => !profiles.some(saved => sameName(item.name, saved.name)));
      for (const voice of result.voices) registerVoice(voice);
      for (const config of result.v2) {
        const option = new Option(config.name, config.name);
        option.dataset.config = JSON.stringify(config);
        v2.add(option);
        get("v2-preset").add(option.cloneNode(true));
      }
      search.value = "";
      const first = result.characters[0];
      if (!dirty && first) await choose(first, true);
      else renderList();
      const count = result.characters.length + result.voices.length + result.v2.length;
      message("已导入 " + count + " 项。" + (result.v2.length ? "V2 预设可在跨语言克隆中选择。" : ""));
    },
  });

  function setPresets(values) {
    const current = preset.value;
    presets = values;
    preset.replaceChildren(new Option("使用参考音频", ""),
      ...values.map(item => new Option(item.name, item.name)));
    selectReference(preset, current, options?.voiceId);
  }

  function message(text = "", error = false) {
    feedback.hidden = !text;
    feedback.textContent = text;
    feedback.classList.toggle("failure", error);
  }

  function renderList() {
    const list = get("role-list");
    list.replaceChildren();
    const query = search.value.trim().toLowerCase();
    for (const {entry, stored: saved, draft, legacy: old} of rows()) {
      if (!entry.name.toLowerCase().includes(query)) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-pressed", String(entry === selected || Boolean(draft && draft === selected)));
      const avatar = document.createElement("span");
      avatar.className = "cast-avatar";
      avatar.textContent = initial(entry.name);
      const label = document.createElement("span");
      label.textContent = entry.name;
      const detail = document.createElement("small");
      detail.textContent = modeMeta[entry.engine || "scene_dubbing"].title + " · " +
        (old ? "旧版角色" : !saved ? "仅工作台" : draft?.profileId ? "已关联" : "本地");
      label.append(detail);
      button.append(avatar, label);
      button.onclick = () => choose(entry);
      list.append(button);
    }
    if (!list.childElementCount) {
      const empty = document.createElement("p");
      empty.textContent = query ? "没有匹配的角色" : "还没有角色。填写右侧设置后即可保存。";
      list.append(empty);
    }
  }

  function updateApplyLabel() {
    get("role-apply").textContent = dirty && stored ? "保存并应用 →" :
      !stored ? "临时使用 →" : editing ? "应用到工作台 →" : "加入工作台 →";
  }

  function describe() {
    const id = engine.value;
    const scene = id === "scene_dubbing";
    const usePreset = cloneModes.includes(id) && preset.value;
    get("engine-help").textContent = modeNotes[id];
    get("role-analysis").hidden = !scene;
    get("role-preset-field").hidden = !cloneModes.includes(id);
    get("profile-voice-save").hidden = !cloneModes.includes(id) || !file;
    get("role-voices-link").hidden = !cloneModes.includes(id);
    get("sample-name").textContent = usePreset || "";
    const available = presets.some(item => item.name === usePreset);
    get("voice-sample").hidden = !available;
    const sample = get("preset-audio");
    sample.pause();
    if (available) {
      sample.src = "/api/voice-presets/audio?name=" + encodeURIComponent(usePreset);
      get("preset-transcript").textContent = presets.find(item => item.name === usePreset)?.ref_text || "";
    } else sample.removeAttribute("src");
    get("role-v2-field").hidden = id !== "gpt_sovits_v2";
    get("profile-reference").hidden = !visibility.reference_audio.includes(id) || Boolean(usePreset);
    get("role-file-note").textContent = id === "gpt_sovits_v2" && options.ref_audio_path
      ? options.ref_audio_path : file?.name || "未选择文件";
    fields.ref_text.parentElement.hidden = !visibility.reference_text.includes(id) || Boolean(usePreset);
    fields.emotion_instruction.parentElement.hidden = !visibility.style.includes(id);
    fields.design_ref_text.parentElement.hidden = id !== "voice_design_then_clone";
    const draftNote = get("role-draft");
    draftNote.hidden = !editing && !stored;
    draftNote.textContent = editing ? (stored && editing.profileId !== stored.id
      ? "工作台存在同名旧草稿。确认关联后才会同步设置，原台词和录音会保留。"
      : "已在工作台 · 保存会同步配音设置，保留现有台词和录音。")
      : "加入工作台后即可编辑台词。";
    get("role-avatar").textContent = initial(name.value);
    updateApplyLabel();
    get("profile-delete").hidden = !stored;
    get("profile-save").textContent = stored ? "保存更改" : "保存角色";
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    preview.removeAttribute("src");
    preview.hidden = !file || get("profile-reference").hidden || Boolean(id === "gpt_sovits_v2" && options.ref_audio_path);
    if (!preview.hidden) preview.src = previewUrl = URL.createObjectURL(file);
  }

  async function choose(entry, force = false) {
    if (busy || (!force && !mayLeave())) return;
    if (entry?.filename) {
      const audio = await perform(() => referenceFile(entry));
      if (!audio) {
        await choose(null, true);
        message("无法读取「" + entry.name + "」的专用参考音频。原角色未修改，请检查文件后重试。", true);
        return;
      }
      entry.file = audio;
    }
    editor.reset();
    selected = entry;
    stored = profiles.includes(entry) ? entry : profiles.find(item => item.id === entry?.profileId) || null;
    editing = roles.includes(entry) ? entry : linkedDraft(roles, stored);
    const profile = entry || {};
    name.value = profile.name || "";
    engine.value = profile.engine || "scene_dubbing";
    mode.value = profile.mode || "assisted";
    const voice = resolveVoice(presets, profile);
    selectReference(preset, voice?.name || profile.preset, profile.options?.voiceId);
    file = profile.file;
    options = {...profile.options};
    selectReference(v2, options.v2Preset);
    for (const [key, field] of Object.entries(fields)) field.value = options[key] || "";
    status.textContent = stored && entry === stored ? "已保存" : editing ? "工作台设置" : "新角色";
    dirty = false;
    message();
    describe();
    if (profile.preset && !voice) message("音色预设已不可用，请重新选择音色。", true);
    else if (roles.includes(entry) && stored) message("正在编辑工作台设置，点击左侧角色可查看本地默认值。");
    renderList();
  }

  async function open(role = null, browse = false) {
    if (busy || get("submit-button").disabled || form.inert) return notify("请等待工作台准备完成");
    save();
    const source = document.querySelector("[data-view-panel]:not([hidden])");
    try {
      profiles = await localRequest("characters");
      const old = await roleStorage.load().catch(() => null);
      legacy = (old || []).filter(item => !profiles.some(saved => sameName(item.name, saved.name)));
      get("profile-save").disabled = false;
    } catch {
      profiles = [];
      get("profile-save").disabled = true;
      legacy = [];
      notify("无法读取角色，仍可在工作台使用角色");
    }
    if (source?.hidden) return;
    search.value = "";
    showView("roles");
    const current = rows().find(row => row.entry === selected || (stored && row.stored?.id === stored.id));
    await choose(role || (browse && (current || rows()[0])?.entry) || null, true);
    if (get("profile-save").disabled) message("无法读取本地角色，保存已暂停。请重新打开此页重试。", true);
  }

  async function perform(action) {
    busy = true;
    editor.inert = true;
    try {
      return await action();
    } catch (exc) {
      message(exc.message || "本机读写失败，请重试。", true);
      return false;
    } finally {
      busy = false;
      editor.inert = false;
    }
  }

  function voiceSaved(voice, updated) {
    if (cloneModes.includes(engine.value)) {
      preset.value = voice.name;
      if (!updated) changed();
      describe();
    }
    renderList();
    message("音色预设「" + voice.name + "」已保存到本机。");
  }
  get("role-voices-link").onclick = () => openVoice({}, voiceSaved);
  get("profile-voice-save").onclick = () => {
    preview.pause();
    openVoice({file, title: name.value, text: fields.ref_text.value}, voiceSaved);
  };
  get("role-back").onclick = () => get("studio-nav").click();
  get("role-new").onclick = () => { choose(null); name.focus(); };
  search.oninput = renderList;
  editor.oninput = changed;
  name.oninput = () => { get("role-avatar").textContent = initial(name.value); };
  for (const radio of editor.querySelectorAll('[name="engine"]')) radio.onchange = describe;
  mode.onchange = describe;
  preset.onchange = describe;
  v2.onchange = () => {
    const config = JSON.parse(v2.selectedOptions[0].dataset.config || "{}");
    for (const key of ["ref_audio_path", "sovits_weights", "gpt_weights", "prompt_lang", "text_lang"]) {
      if (config[key]) options[key] = config[key];
      else delete options[key];
    }
    fields.ref_text.value = config.ref_text || "";
    describe();
  };
  get("profile-upload").onclick = () => get("profile-file").click();
  get("profile-file").onchange = event => {
    if (!event.target.files.length) return;
    file = event.target.files[0];
    options.ref_audio_path = "";
    v2.value = "";
    event.target.value = "";
    describe();
  };
  get("profile-delete").onclick = async () => {
    if (!stored || !confirm("删除本地角色「" + stored.name + "」及其专用参考音频？共享音色预设和已生成音频会保留。")) return;
    if (await perform(() => localRequest("characters/" + stored.id, {method:"DELETE"}))) {
      profiles = profiles.filter(item => item !== stored);
      if (editing?.profileId === stored.id) {
        delete editing.profileId;
        form.dispatchEvent(new Event("change", {bubbles:true}));
      }
      choose(null, true);
    }
  };
  editor.onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    const id = engine.value;
    const voice = cloneModes.includes(id) ? preset.value : "";
    const profile = {
      name: name.value.trim(), engine: id, mode: mode.value, preset: voice,
      file: !voice && visibility.reference_audio.includes(id) ? file : undefined,
      options: {...options, v2Preset: v2.value},
    };
    for (const [key, field] of Object.entries(fields)) profile.options[key] = field.value;
    if (!profile.name) return message("请填写角色名。", true);
    profile.options.voiceId = voice ? selectedVoiceId(presets, preset) : "";
    const goToStudio = event.submitter === get("role-apply");
    const saving = !goToStudio || (dirty && stored);
    if (id !== "gpt_sovits_v2") profile.options.v2Preset = "";
    const collision = profiles.find(item => sameName(item.name, profile.name) && item !== stored);
    const draft = editing || roles.find(role => sameName(role.name, profile.name));
    if (roles.some(role => role !== draft && sameName(role.name, profile.name))) {
      return message("工作台已有同名角色，请修改名称。", true);
    }
    if (collision && (stored || !editing || !sameName(editing.name, collision.name))) {
      return message("已有同名本地角色，请从列表选择该角色或修改名称。", true);
    }
    const local = stored || collision;
    if (draft && local && draft.profileId !== local.id) {
      if (draft.profileId) return message("工作台的同名角色已关联其他记录，请先改名。", true);
      if (!confirm("关联同名工作台草稿「" + draft.name + "」并用当前设置同步？台词和录音将保留。")) return;
    } else if (!editing && draft && !confirm("将当前设置应用到工作台的同名角色？")) return;
    if (saving) {
      if (get("profile-save").disabled) return;
      if (local?.filename && !profile.file &&
          !confirm("这次保存会移除角色专用的参考音频。若要保留，请先将它另存为音色预设。确定继续吗？")) return;
      const updated = await perform(() => saveCharacter(profile, local?.id));
      if (!updated) return;
      profiles = [...profiles.filter(item => item.id !== updated.id), updated];
      legacy = legacy.filter(item => !sameName(item.name, updated.name));
      selected = stored = updated;
      file = profile.file;
      editing = draft;
      if (draft && !goToStudio) sync(draft, profile, updated.id);
      dirty = false;
      status.textContent = "已保存";
      describe();
      renderList();
      message(draft ? "已保存并同步到工作台，台词和录音已保留。" : "已保存到本地角色库。");
      if (!goToStudio) return;
    }
    showView("studio");
    apply(draft, {...profile, profileId: local?.id});
    dirty = false;
    notify("已应用 " + profile.name + " · 台词请在工作台编辑");
  };
  return { open, setPresets };
}
