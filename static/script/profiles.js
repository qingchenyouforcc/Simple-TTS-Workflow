import { localRequest, saveCharacter, referenceFile } from "./local.js";
import { cloneModes, modeMeta, modeNotes, visibility } from "../studio/modes.js";
import { roleStorage } from "../generation/storage.js";
import { showView } from "../shared/navigation.js";
import { checkRole } from "./roles.js";
import { bindPackages } from "./packages.js";

const get = id => document.getElementById(id);
const sameName = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();
const initial = name => Array.from(name.trim())[0]?.toUpperCase() || "+";

export function bindProfiles({ form, roles, notify, save, openVoice, registerVoice, apply }) {
  const editor = get("role-form");
  const engine = editor.elements.engine;
  const name = get("role-name");
  const preset = get("role-preset");
  const source = get("role-source");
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
      const first = result.characters[0] || presets.find(p => p.name === result.voices[0]?.name);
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
    preset.value = current;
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
    for (const [title, entries] of [
      ["工作台", roles], ["本地角色", profiles], ["浏览器中的旧角色 · 选中后可保存到本机", legacy], ["音色预设", presets],
    ]) {
      const items = entries.filter(entry => entry.name.toLowerCase().includes(query));
      if (!items.length) continue;
      const heading = document.createElement("h3");
      heading.textContent = title + " · " + items.length;
      list.append(heading);
      for (const entry of items) {
        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("aria-pressed", String(selected === entry));
        const avatar = document.createElement("span");
        avatar.className = "cast-avatar";
        avatar.textContent = initial(entry.name);
        const label = document.createElement("span");
        label.textContent = entry.name;
        const detail = document.createElement("small");
        detail.textContent = entry.audio_filename || modeMeta[entry.engine || "scene_dubbing"].title;
        label.append(detail);
        button.append(avatar, label);
        button.onclick = () => choose(entry);
        if (entries !== presets) {
          list.append(button);
          continue;
        }
        const row = document.createElement("div");
        row.className = "voice-entry";
        const edit = document.createElement("button");
        edit.type = "button";
        edit.textContent = "编辑";
        edit.setAttribute("aria-label", "编辑音色预设 " + entry.name);
        edit.onclick = () => {
          if (busy) return;
          get("preset-audio").pause();
          openVoice({preset: entry}, voice => {
            describe();
            renderList();
            message("音色预设「" + voice.name + "」已保存到本机。");
          });
        };
        row.append(button, edit);
        list.append(row);
      }
    }
    if (!list.childElementCount) {
      const empty = document.createElement("p");
      empty.textContent = query ? "没有匹配的角色或预设" : "还没有角色。填写右侧设置后即可保存。";
      list.append(empty);
    }
  }

  function describe() {
    const id = engine.value;
    const scene = id === "scene_dubbing";
    const usePreset = cloneModes.includes(id) && preset.value;
    get("engine-help").textContent = modeNotes[id];
    get("role-analysis").hidden = !scene;
    get("role-preset-field").hidden = !cloneModes.includes(id) || !presets.length;
    get("profile-voice-save").hidden = !cloneModes.includes(id) || !file;
    get("voice-sample").hidden = !usePreset;
    const sample = get("preset-audio");
    sample.pause();
    if (usePreset) {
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
    source.placeholder = scene && mode.value === "assisted"
      ? "Wait... really?\n先迟疑，短暂停顿后轻声反问。\nkeyword：犹豫，惊讶" : "每行一句，只填写要朗读的内容";
    get("role-avatar").textContent = initial(name.value);
    get("role-apply").textContent = editing ? "应用到工作台 →" : "加入工作台 →";
    get("profile-delete").hidden = !stored;
    get("profile-save").textContent = stored ? "保存更改" : "保存角色";
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    preview.removeAttribute("src");
    preview.hidden = !file || get("profile-reference").hidden || Boolean(id === "gpt_sovits_v2" && options.ref_audio_path);
    if (!preview.hidden) preview.src = previewUrl = URL.createObjectURL(file);
  }

  async function choose(entry, force = false) {
    if (busy || (!force && dirty && !confirm("切换后会放弃当前未应用的编辑，继续吗？"))) return;
    if (entry?.filename) {
      const audio = await perform(() => referenceFile(entry));
      if (!audio) return;
      entry.file = audio;
    }
    editor.reset();
    selected = entry;
    stored = profiles.includes(entry) ? entry : null;
    editing = roles.includes(entry) ? entry : roles.find(role => entry && sameName(role.name, entry.name));
    const profile = presets.includes(entry) ? {name: entry.name, preset: entry.name} : entry || {};
    name.value = profile.name || "";
    engine.value = profile.engine || "scene_dubbing";
    mode.value = profile.mode || "assisted";
    preset.value = profile.preset || "";
    if (preset.selectedIndex < 0) preset.value = "";
    file = profile.file;
    options = {...profile.options};
    v2.value = options.v2Preset || "";
    if (v2.selectedIndex < 0) v2.value = "";
    for (const [key, field] of Object.entries(fields)) field.value = options[key] || "";
    source.value = editing?.text || "";
    get("role-use-current").disabled = !form.elements.texts.value.trim();
    dirty = false;
    message();
    describe();
    if (profile.preset && !preset.value) message("音色预设已不可用，请重新选择音色。", true);
    renderList();
  }

  async function open(role = null, browse = false) {
    if (busy || get("submit-button").disabled || form.inert) return notify("请等待工作台准备完成");
    save();
    try {
      profiles = await localRequest("characters");
      const old = await roleStorage.load().catch(() => null);
      legacy = (old || []).filter(item => !profiles.some(saved => sameName(item.name, saved.name)));
      get("profile-save").disabled = false;
    } catch {
      profiles = [];
      get("profile-save").disabled = true;
      notify("无法读取角色，仍可在工作台使用角色");
    }
    search.value = "";
    showView("roles");
    await choose(role || (browse && (profiles[0] || legacy[0])) || null, true);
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
      if (!name.value.trim()) name.value = voice.name;
      if (!updated) dirty = true;
      describe();
    }
    renderList();
    message("音色预设「" + voice.name + "」已保存到本机。");
  }
  get("voice-new").onclick = () => openVoice({}, voiceSaved);
  get("profile-voice-save").onclick = () => {
    preview.pause();
    openVoice({file, title: name.value, text: fields.ref_text.value}, voiceSaved);
  };
  get("profile-voice-edit").onclick = () => {
    get("preset-audio").pause();
    openVoice({preset: presets.find(item => item.name === preset.value)}, voiceSaved);
  };
  document.querySelector(".mast").addEventListener("click", event => {
    if (get("roles-view").hidden || !event.target.closest("nav button:not(#roles-nav)")) return;
    if (busy || (dirty && !confirm("离开将放弃暂未保存或应用的内容，继续吗？"))) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
  get("role-back").onclick = () => get("studio-nav").click();
  get("role-new").onclick = () => { choose(null); name.focus(); };
  search.oninput = renderList;
  editor.oninput = () => { dirty = true; message(); };
  name.oninput = () => { get("role-avatar").textContent = initial(name.value); };
  for (const radio of editor.querySelectorAll('[name="engine"]')) radio.onchange = describe;
  mode.onchange = describe;
  preset.onchange = () => {
    if (!name.value.trim()) name.value = preset.value;
    describe();
  };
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
      choose(null, true);
    }
  };
  get("role-use-current").onclick = () => {
    source.value = form.elements.texts.value;
    source.dispatchEvent(new Event("input", {bubbles:true}));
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
    if (event.submitter === get("profile-save")) {
      const previous = profiles.find(item => sameName(item.name, profile.name));
      if (previous && !stored && !confirm("更新已保存的「" + previous.name + "」？")) return;
      if (previous && stored && previous !== stored) return message("已有同名角色，请修改名称。", true);
      const updated = await perform(() => saveCharacter(profile, (stored || previous)?.id));
      if (!updated) return;
      profiles = [...profiles.filter(item => item.id !== updated.id), updated];
      legacy = legacy.filter(item => !sameName(item.name, updated.name));
      selected = stored = updated;
      dirty = source.value !== (editing?.text || "");
      describe();
      renderList();
      message("角色已保存到本机。台词可随角色一起带入工作台。");
      return;
    }
    const target = editing || roles.find(role => sameName(role.name, profile.name));
    const text = source.value.trim() || (!editing && target?.text) || "";
    const delivery = id === "scene_dubbing" ? mode.value : "auto";
    const error = checkRole(profile.name, text, roles.filter(role => role !== target), delivery);
    if (error) return message(error, true);
    if (target && !editing && !confirm("将设置应用到工作台的「" + target.name + "」？")) return;
    showView("studio");
    apply(target, {...profile, text});
    dirty = false;
    notify("已应用 " + profile.name + " · " + modeMeta[id].title);
  };
  return { open, setPresets };
}
