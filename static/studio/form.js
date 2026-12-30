import { resolveVoice, selectReference } from "../voices/lookup.js";
import { bindPackages } from "../script/packages.js";
import { bindVoiceLibrary } from "../voices/library.js";
import { bindVoiceEditor } from "../voices/editor.js";
import { bindDirector } from "./director.js";
import { roleLines } from "../script/roles.js";
import { bindRoleWorkspace } from "../script/workspace.js";
import { applyAssetPath, bindAssetPickers, bindSovitsPresets } from "./assets.js";
import { bindEditor, bindScriptLayout, previewAudio } from "./editor.js";
import { modeMeta, modeNotes, visibility, cloneModes } from "./modes.js";
import { parseAssistedSceneBlocks } from "./scene.js";
import { parseResponse } from "../shared/api.js";

export function createStudioForm(form, startMode, showToast, onRoleChange) {
  const modeInput = document.querySelector("#mode-select");
  const modeCards = Array.from(document.querySelectorAll("[data-mode-value]"));
  const modeNote = document.querySelector("#mode-note");
  const modeCategory = document.querySelector("#mode-category");
  const pageTitle = document.querySelector("#page-title");
  const sidebar = document.querySelector("#app-sidebar");
  const sidebarOpen = document.querySelector("#sidebar-open");
  const sidebarClose = document.querySelector("#sidebar-close");
  const voicePresetSelect = document.querySelector("#voice-preset-select");
  const voicePresetNote = document.querySelector("#voice-preset-note");
  const refAudioInput = document.querySelector("#ref-audio-input");
  const uploadField = document.querySelector(".upload-field");
  const fileName = document.querySelector("#file-name");
  const targetTexts = document.querySelector("#target-texts");
  const targetLabelText = document.querySelector("#target-label-text");
  const lineCount = document.querySelector("#line-count");
  const charCount = document.querySelector("#char-count");
  const sceneDubbingModeInput = document.querySelector("#scene-dubbing-mode");
  const sceneDubbingModeButtons = Array.from(document.querySelectorAll("[data-scene-dubbing-mode]"));
  const sceneModeHelp = document.querySelector("#scene-mode-help");
  const batchTipText = document.querySelector("#batch-tip-text");
  const readiness = document.querySelector(".generation-readiness");
  const readinessText = document.querySelector("#readiness-text");
  let sovitsTranscript = "";
  let otherTranscript = "";

  let voicePresets = [];
  let presetError = "";
  let activePresetName = "";
  let manualRefText = "";
  modeInput.value = startMode;
  const { setFontSize, layout } = bindScriptLayout(targetTexts, isAssistedSceneMode);
  bindEditor(form, targetTexts, showToast, isAssistedSceneMode);
  bindAssetPickers(form, showToast, select => {
    clearInvalidState(select);
    updateUploadState();
    updateReadiness();
  });
  bindSovitsPresets(form, showToast, updateReadiness);
  let sovitsAudio = null;
  let otherAudio = null;
  function restoreUpload(file) {
    const transfer = new DataTransfer();
    if (file) transfer.items.add(file);
    refAudioInput.files = transfer.files;
  }
  const voiceAction = document.querySelector("#studio-voice");
  function registerVoice(voice) {
    const existing = voicePresets.find(item => item.name === voice.name);
    if (existing) Object.assign(existing, voice);
    else voicePresets.push(voice);
    presetError = "";
    renderVoicePresetOptions();
    roles.setPresets(voicePresets);
    if (voicePresetSelect.value === voice.name) {
      voicePresetSelect.dispatchEvent(new Event("change", {bubbles:true}));
    }
    updateModeUI();
  }
  const openVoice = bindVoiceEditor(registerVoice);
  voiceAction.onclick = () => {
    document.querySelector("#preview audio").pause();
    openVoice({
      preset: getSelectedVoicePreset(), file: voicePresetSelect.value ? null : refAudioInput.files[0],
      title: roles.current, text: form.elements.ref_text.value,
    }, (voice, updated) => {
      if (!updated) {
        voicePresetSelect.value = voice.name;
        voicePresetSelect.dispatchEvent(new Event("change", {bubbles:true}));
      }
      showToast("音色预设「" + voice.name + "」已保存到本机");
    });
  };
  const roles = bindRoleWorkspace({
    form, restoreUpload, openVoice, refresh: updateModeUI, notify: showToast, onRoleChange,
  });
  const director = bindDirector(form, roles, showToast);
  const updateLibrary = bindVoiceLibrary({form, presets: () => voicePresets, registerVoice, notify: showToast});
  bindPackages({
    notify: showToast,
    imported(result) {
      if (result.voices.length) {
        presetError = "";
        voicePresets.push(...result.voices);
        renderVoicePresetOptions();
        roles.setPresets(voicePresets);
        updateModeUI();
      }
      for (const config of result.v2) {
        const option = new Option(config.name, config.name);
        option.dataset.config = JSON.stringify(config);
        document.getElementById("role-v2").add(option);
        document.getElementById("v2-preset").add(option.cloneNode(true));
      }
      roles.imported(result);
      updateLibrary(result);
    },
  });
  for (const card of modeCards) {
    card.addEventListener("click", () => {
      if (roles.current) {
        roles.changeEngine(card.dataset.modeValue);
        sidebar.close();
        return;
      }
      const transcript = form.elements.ref_text;
      if (modeInput.value !== card.dataset.modeValue) {
        if (card.dataset.modeValue === "gpt_sovits_v2") {
          otherAudio = refAudioInput.files[0];
          restoreUpload(sovitsAudio);
          otherTranscript = transcript.value;
          transcript.value = sovitsTranscript;
        } else if (modeInput.value === "gpt_sovits_v2") {
          sovitsAudio = refAudioInput.files[0];
          restoreUpload(otherAudio);
          sovitsTranscript = transcript.value;
          transcript.value = otherTranscript;
        }
      }
      modeInput.value = card.dataset.modeValue;
      updateModeUI();
      modeInput.dispatchEvent(new Event("change", { bubbles: true }));
      sidebar.close();
    });
  }

  sidebarOpen.addEventListener("click", () => {
    sidebar.showModal();
    sidebar.querySelector(".is-active")?.focus();
  });
  sidebarClose.addEventListener("click", () => sidebar.close());
  sidebar.addEventListener("click", event => {
    if (event.target === sidebar) {
      const rect = sidebar.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) sidebar.close();
    }
  });

  voicePresetSelect.addEventListener("change", applyPresetSelection);
  refAudioInput.addEventListener("change", () => { clearInvalidState(refAudioInput); updateUploadState(); updateReadiness(); });
  targetTexts.addEventListener("input", updateTextStats);

  for (const button of sceneDubbingModeButtons) {
    button.addEventListener("click", () => {
      roles.leave();
      modeInput.value = "scene_dubbing";
      sceneDubbingModeInput.value = button.dataset.sceneDubbingMode;
      sceneDubbingModeInput.dispatchEvent(new Event("change", { bubbles: true }));
      updateModeUI();
      clearInvalidState(targetTexts);
    });
  }

  form.addEventListener("input", ({ target }) => {
    if (!target.name || target === refAudioInput) return;
    clearInvalidState(target);
    if (target !== targetTexts) updateReadiness();
  });

  const chips = form.querySelectorAll("[data-style-prompt]");
  form.elements.emotion_instruction.addEventListener("input", event => {
    for (const chip of chips) {
      chip.setAttribute("aria-pressed", String(chip.dataset.stylePrompt === event.target.value));
    }
  });
  for (const chip of chips) {
    chip.addEventListener("click", () => {
      const styleField = form.elements.emotion_instruction;
      styleField.value = chip.dataset.stylePrompt;
      styleField.dispatchEvent(new Event("input", { bubbles: true }));
      styleField.focus();
    });
  }

  for (const eventName of ["dragenter", "dragover"]) {
    uploadField.addEventListener(eventName, () => uploadField.classList.add("is-dragging"));
  }
  for (const eventName of ["dragleave", "drop"]) {
    uploadField.addEventListener(eventName, () => uploadField.classList.remove("is-dragging"));
  }

  function highlightMode(mode) {
    for (const card of modeCards) {
      const isActive = card.dataset.modeValue === mode;
      card.classList.toggle("is-active", isActive);
      if (isActive) {
        card.setAttribute("aria-current", "page");
      } else {
        card.removeAttribute("aria-current");
      }
    }
  }

  function updateModeUI() {
    clearAllInvalidStates();
    const mode = modeInput.value;
    const meta = modeMeta[mode];
    const selectedPreset = cloneModes.includes(mode) ? getSelectedVoicePreset() : null;
    modeNote.textContent = modeNotes[mode];
    pageTitle.textContent = meta.title;
    modeCategory.textContent = meta.category;

    highlightMode(mode);

    for (const group of form.querySelectorAll("[data-mode-group]")) {
      const modes = visibility[group.dataset.modeGroup] || group.dataset.modeGroup.split(" ");
      group.hidden = !modes.includes(mode) && !(roles.current && group.classList.contains("scene-mode-panel"));
    }

    for (const field of form.querySelectorAll("[data-required-when]")) {
      const modes = field.dataset.requiredWhen.split(" ");
      field.required = modes.includes(mode) && !selectedPreset;
    }

    for (const label of form.querySelectorAll("[data-required-label]")) {
      label.hidden = !label.dataset.requiredLabel.split(" ").includes(mode);
    }

    voicePresetSelect.disabled = !cloneModes.includes(mode) || voicePresets.length === 0 && !voicePresetSelect.value;
    form.elements.ref_text.readOnly = Boolean(selectedPreset);
    updatePresetNote(selectedPreset);

    const styleField = form.elements.emotion_instruction;
    document.querySelector("#optional-style").hidden = styleField.required;
    for (const field of form.querySelectorAll("[data-mode-group] input, [data-mode-group] textarea, [data-mode-group] select")) {
      if (field !== voicePresetSelect && field !== refAudioInput) {
        field.disabled = Boolean(field.closest("[data-mode-group][hidden]"));
      }
    }
    sceneDubbingModeInput.disabled = mode !== "scene_dubbing";
    updateSceneDubbingUI();
    updateUploadState();
    updateTextStats();
  }

  function applyPresetSelection() {
    const selectedPreset = cloneModes.includes(modeInput.value) ? getSelectedVoicePreset() : null;
    const refTextField = form.elements.ref_text;

    if (roles.current || form.elements.mode.value === "gpt_sovits_v2") {
      if (selectedPreset) refTextField.value = selectedPreset.ref_text;
      updateModeUI();
      return;
    }
    if (selectedPreset) {
      if (!activePresetName) {
        manualRefText = refTextField.value;
      }
      refTextField.value = selectedPreset.ref_text;
      activePresetName = selectedPreset.name;
    } else if (activePresetName) {
      refTextField.value = manualRefText;
      activePresetName = "";
    }

    updateModeUI();
  }

  function updatePresetNote(selectedPreset) {
    voicePresetSelect.closest("label").hidden = (!voicePresets.length && !voicePresetSelect.value) || !cloneModes.includes(modeInput.value);
    if (selectedPreset) {
      voicePresetNote.textContent = "正在使用音色预设：" + selectedPreset.audio_filename;
    } else {
      voicePresetNote.textContent = voicePresetSelect.value ? "音色不可用，请重新选择或取消使用预设" : presetError;
    }
  }

  function updateUploadState() {
    const selectedPreset = cloneModes.includes(modeInput.value) ? getSelectedVoicePreset() : null;
    const reference = form.elements.ref_audio_path;
    const usingLocalPath = modeInput.value === "gpt_sovits_v2" && (reference.value !== "" || reference.required);
    refAudioInput.disabled = !visibility.reference_audio.includes(modeInput.value) || Boolean(selectedPreset) || usingLocalPath;
    voiceAction.hidden = !cloneModes.includes(modeInput.value);
    voiceAction.textContent = selectedPreset ? "编辑音色预设" : refAudioInput.files.length ? "保存为音色预设" : "新建音色预设";
    uploadField.hidden = refAudioInput.disabled;
    previewAudio(refAudioInput.disabled ? null : refAudioInput.files[0]);
    uploadField.classList.toggle("has-file", Boolean(selectedPreset) || refAudioInput.files.length > 0);


    if (refAudioInput.files.length > 0) {
      const file = refAudioInput.files[0];
      fileName.textContent = file.name + " · " + formatFileSize(file.size);
    } else {
      fileName.textContent = "支持 WAV、MP3、FLAC、M4A、OGG";
    }
  }

  function isAssistedSceneMode() {
    return modeInput.value === "scene_dubbing" && sceneDubbingModeInput.value === "assisted";
  }

  function updateSceneDubbingUI() {
    layout();
    const assisted = isAssistedSceneMode();
    form.querySelector("#submit-button .button-label").textContent = roles.current ? "生成当前角色" : "开始生成";
    const roleMode = document.querySelector("#role-mode");
    roleMode.classList.toggle("is-active", Boolean(roles.current));
    roleMode.setAttribute("aria-pressed", String(Boolean(roles.current)));
    for (const button of sceneDubbingModeButtons) {
      const active = !roles.current && button.dataset.sceneDubbingMode === sceneDubbingModeInput.value;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    }

    if (modeInput.value !== "scene_dubbing") {
      sceneModeHelp.textContent = roles.current ? modeMeta[modeInput.value].title + " · 每行一句，仅填写要朗读的台词。" : "";
      targetLabelText.textContent = "目标文本";
      targetTexts.placeholder = "在这里输入或粘贴台词…";
      replaceBatchTip("批量生成", "每个非空行会输出一个 WAV 文件。");
      return;
    }

    if (assisted) {
      modeNote.textContent = "为每条原句补充情感描述和关键词，Qwen3.5 会据此生成 VoxCPM2 所需的情感指令。";
      targetLabelText.textContent = "原句与情绪提示";
      targetTexts.placeholder = [
        "Alright, I should probably fix the filter first…",
        "体现疲惫与无奈，但保持稳定，不破音。",
        "keyword：疲惫，无奈，认命，倦怠，无力，勉强接受",
        "",
        "多条内容之间请留一个空行。",
      ].join("\n");
      sceneModeHelp.textContent = roles.current
        ? "可一次生成全部角色。每句三行，组间空一行。草稿会自动保存到当前浏览器。"
        : "每条写原句、情感描述、keyword：关键词三行，多条之间空一行。";
      replaceBatchTip("三行一组", "每个有效条目会输出一个 WAV 文件。");
    } else {
      modeNote.textContent = "Qwen3.5 会结合前文设计每句的情绪与表达，再由 VoxCPM2 使用指定音色完成配音。";
      targetLabelText.textContent = "目标文本";
      targetTexts.placeholder = "在这里输入或粘贴台词…";
      sceneModeHelp.textContent = "每行一句。Qwen 参考前三句对白，也可打开导演面板先分析再修改。";
      replaceBatchTip("批量生成", "每个非空行会输出一个 WAV 文件。");
    }
  }

  function replaceBatchTip(title, description) {
    const strong = document.createElement("strong");
    strong.textContent = title;
    batchTipText.replaceChildren(strong, document.createTextNode(description));
  }

  function getTargetEntryState() {
    if (isAssistedSceneMode()) {
      const parsed = parseAssistedSceneBlocks(targetTexts.value);
      return {
        count: parsed.blockCount,
        valid: !parsed.error,
        error: parsed.error,
      };
    }
    if (roles.current) {
      const info = roleLines(targetTexts.value, sceneDubbingModeInput.value);
      return { count: info.blockCount, valid: !info.error, error: info.error };
    }
    const count = targetTexts.value
      .split(String.fromCharCode(10))
      .filter((line) => line.trim()).length;
    return { count, valid: count > 0, error: "" };
  }

  function updateTextStats() {
    const value = targetTexts.value;
    const entryState = getTargetEntryState();
    const characters = Array.from(value).filter((character) => character.trim()).length;
    lineCount.textContent = entryState.count + (isAssistedSceneMode() ? " 条" : " 行");
    charCount.textContent = characters + " 字";
    updateReadiness(entryState);
  }

  const fieldNames = {
    texts: "目标文本", ref_audio: "参考音频", ref_audio_path: "参考音频路径",
    ref_text: "参考文本", emotion_instruction: "情绪与语气", design_ref_text: "设计参考文本",
    gpt_weights: "GPT 权重", sovits_weights: "SoVITS 权重",
  };

  function missingFields() {
    return Array.from(form.querySelectorAll("[required]:enabled")).filter(field =>
      field.type === "file" ? !field.files.length : !field.value.trim(),
    );
  }

  function updateReadiness(entryState = getTargetEntryState()) {
    const missing = missingFields();
    const invalidNumber = form.querySelector('input[type="number"]:enabled:invalid');
    const isReady = entryState.valid && entryState.count > 0 && !missing.length && !invalidNumber;
    readiness.classList.toggle("is-ready", isReady);
    if (isReady) {
      const entries = roles.current ? roles.entries() : [];
      if (entries.length > 1) {
        const total = entries.reduce((sum, role) => sum + roleLines(role.text, role.engine && role.engine !== "scene_dubbing" ? "auto" : role.mode).blockCount, 0);
        readinessText.textContent = "全部 " + total + " 句 · 当前 " + roles.current + " " + entryState.count + " 句";
      } else {
        readinessText.textContent = (roles.current || "设置完成") + " · 将生成 " + entryState.count + " 个音频";
      }
    } else if (entryState.count && entryState.error) {
      readinessText.textContent = entryState.error;
    } else if (invalidNumber) {
      readinessText.textContent = "请检查高级生成参数";
    } else {
      readinessText.textContent = "请补全" + missing.map(field => fieldNames[field.name] || "必填项").join("、");
    }
  }

  function validateForm() {
    clearAllInvalidStates();
    const missing = missingFields();
    if (missing.length) {
      missing.forEach(markInvalid);
      showToast("请填写或选择" + (fieldNames[missing[0].name] || "必填项"));
      missing[0].focus();
      return false;
    }

    for (const field of form.querySelectorAll("input[type='number']")) {
      if (!field.disabled && !field.checkValidity()) {
        const details = field.closest("details");
        if (details) details.open = true;
        markInvalid(field);
        showToast("生成参数超出有效范围");
        field.focus();
        return false;
      }
    }
    if (roles.current || isAssistedSceneMode()) {
      const parsed = roleLines(targetTexts.value, sceneDubbingModeInput.value);
      if (parsed.error) {
        markInvalid(targetTexts);
        showToast(parsed.error);
        targetTexts.focus();
        return false;
      }
    }
    return true;
  }

  function markInvalid(field) {
    const container = field.closest(".field, .upload-field, .textarea-wrap");
    if (container) {
      container.classList.add("is-invalid");
    }
    field.setAttribute("aria-invalid", "true");
  }

  function clearInvalidState(field) {
    const container = field.closest(".field, .upload-field, .textarea-wrap");
    if (container) {
      container.classList.remove("is-invalid");
    }
    field.removeAttribute("aria-invalid");
  }

  function clearAllInvalidStates() {
    for (const field of form.querySelectorAll("[aria-invalid='true']")) {
      clearInvalidState(field);
    }
  }

  async function loadVoicePresets() {
    try {
      const response = await fetch("/api/voice-presets", { signal: AbortSignal.timeout(8000) });
      const payload = await parseResponse(response);
      if (!response.ok) {
        throw new Error(payload.detail || "无法加载音色预设");
      }
      presetError = "";
      voicePresets = payload.presets || [];
      renderVoicePresetOptions();
      roles.setPresets(voicePresets);
    } catch (error) {
      voicePresets = [];
      presetError = error instanceof Error ? error.message : "无法加载音色预设";
    } finally {
      updateModeUI();
    }
  }

  function renderVoicePresetOptions() {
    const currentValue = voicePresetSelect.value;
    const missingId = voicePresetSelect.selectedOptions[0]?.dataset.missing;
    voicePresetSelect.replaceChildren(new Option("不使用音色预设", ""));
    for (const preset of voicePresets) {
      voicePresetSelect.appendChild(new Option(preset.name, preset.name));
    }
    selectReference(voicePresetSelect, currentValue, missingId);
  }

  function getSelectedVoicePreset() {
    const selectedName = voicePresetSelect.value;
    return voicePresets.find((preset) => preset.name === selectedName) || null;
  }

  function formatFileSize(size) {
    if (size < 1024 * 1024) {
      return Math.max(1, Math.round(size / 1024)) + " KB";
    }
    return (size / (1024 * 1024)).toFixed(1) + " MB";
  }

  // Capture disabled fields too, so changing engines doesn't discard their settings.
  function captureDraft() {
    const fields = {};
    for (const field of form.elements) {
      if (!field.name || ["texts", "voice_preset", "ref_audio", "scene_dubbing_mode"].includes(field.name)) continue;
      fields[field.name] = field.type === "checkbox" ? field.checked : field.value;
    }
    return {
      ...roles.captureDraft(), director: director.capture(), fields, manualRefText, activePresetName,
      sovitsTranscript, otherTranscript, sovitsAudio, otherAudio,
      v2Preset: document.querySelector("#v2-preset").value,
    };
  }

  function restoreDraft(draft) {
    if (!Object.hasOwn(modeMeta, draft.fields.mode)) throw new Error("未知配音模式");
    for (const [key, value] of Object.entries(draft.fields)) {
      const field = form.elements.namedItem(key);
      if (!field || field.type === "file") continue;
      if (field.closest("[data-asset]")) applyAssetPath(field, value);
      else if (field.type === "checkbox") field.checked = value;
      else field.value = value;
    }
    sovitsAudio = draft.sovitsAudio;
    otherAudio = draft.otherAudio;
    sovitsTranscript = draft.sovitsTranscript;
    otherTranscript = draft.otherTranscript;
    manualRefText = draft.manualRefText;
    activePresetName = draft.activePresetName;
    const picker = document.querySelector("#v2-preset");
    picker.value = draft.v2Preset;
    if (picker.selectedIndex < 0) picker.value = "";
    const missing = [draft.ordinary, ...draft.roles].filter(entry =>
      entry.preset && !resolveVoice(voicePresets, entry));
    director.restore(draft.director);
    roles.restoreDraft(draft);
    form.elements.emotion_instruction.dispatchEvent(new Event("input"));
    if (missing.length) showToast("部分音色预设不可用，请检查音色后再生成");
  }

  updateModeUI();
  const ready = loadVoicePresets();
  const submit = form.querySelector("#submit-button");
  const status = form.querySelector("#studio-status");
  form.addEventListener("input", () => {
    if (!submit.disabled) status.hidden = true;
  });
  return {
    ready, captureDraft, restoreDraft, direct: director.direct,
    validate: validateForm,
    roleEntries: roles.entries,
    roles: roles.roles,
    get role() { return roles.current; },
    setFontSize,
    busy(value) {
      submit.disabled = value;
      for (const control of form.querySelectorAll("#generate-all, #studio-voice, #sidebar-open, .scene-mode-switch button, #role-bar button, #director-open")) {
        control.disabled = value;
      }
      submit.classList.toggle("is-loading", value);
      submit.querySelector(".button-label").textContent = value ? "正在处理…" : roles.current ? "生成当前角色" : "开始生成";
    },
    status(state, label, detail) {
      status.hidden = state !== "loading" && state !== "error";
      status.textContent = state === "error" && detail ? detail : label;
    },
  };
}
