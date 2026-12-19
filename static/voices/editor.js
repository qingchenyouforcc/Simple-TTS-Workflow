import { localRequest } from "../script/local.js";

export function bindVoiceEditor(onSaved, form = document.querySelector("#voice-form")) {
  const dialog = form.closest("dialog");
  const { audio, name, ref_text: transcript } = form.elements;
  const preview = form.querySelector("audio");
  const error = form.querySelector("[role=alert]");
  const copy = form.querySelector("[data-copy]");
  const submit = form.querySelector("[type=submit]");
  let original, editing, afterSave, url;

  function describe() {
    form.querySelector("[data-title]").textContent = editing ? "编辑音色预设" : original ? "另存为音色预设" : "新建音色预设";
    form.querySelector("[data-help]").textContent = editing
      ? "保存后，所有使用这个音色的角色下次生成时都会使用新设置。已有成品不变。"
      : "音色独立保存在本机，可供多个角色使用。";
    form.querySelector("[data-file-label]").textContent = original
      ? "替换参考音频（留空沿用原音频）" : "参考音频";
    submit.textContent = editing ? "保存修改" : "保存音色预设";
    copy.hidden = !editing;
    name.readOnly = editing;
    audio.required = !original;
    error.textContent = "";
  }

  function sample() {
    form.querySelector("[data-audio-name]").textContent = audio.files[0]?.name || original?.audio_filename || "WAV、MP3、FLAC、M4A、OGG";
    preview.pause();
    if (url) URL.revokeObjectURL(url);
    url = audio.files.length ? URL.createObjectURL(audio.files[0]) : null;
    preview.hidden = !url && !original;
    if (!preview.hidden) preview.src = url || "/api/voice-presets/audio?name=" + encodeURIComponent(original.name);
    else preview.removeAttribute("src");
  }

  const cancel = form.querySelector("[type=button]");
  if (dialog) cancel.onclick = () => dialog.close();
  else cancel.hidden = true;
  copy.onclick = () => {
    editing = false;
    describe();
    form.dispatchEvent(new Event("input"));
    name.value = "";
    name.focus();
  };
  audio.onchange = sample;
  if (dialog) dialog.onclose = () => {
    form.reset();
    original = afterSave = null;
    sample();
  };
  if (dialog) dialog.oncancel = event => { if (form.inert) event.preventDefault(); };
  form.onsubmit = async event => {
    event.preventDefault();
    if (form.inert) return;
    if (!name.value.trim() || !transcript.value.trim()) {
      error.textContent = "请填写音色名称和参考逐字稿。";
      return;
    }
    form.inert = true;
    try {
      const body = new FormData(form);
      if (!audio.files.length) {
        body.delete("audio");
        if (!editing && original) {
          const response = await fetch("/api/voice-presets/audio?name=" + encodeURIComponent(original.name));
          if (!response.ok) throw new Error("读取原音频失败，请重新选择参考音频。");
          body.set("audio", await response.blob(), original.audio_filename);
        }
      }
      const voice = await localRequest("voice-presets", {method: editing ? "PUT" : "POST", body});
      dialog?.close();
      onSaved(voice);
      afterSave(voice, editing);
    } catch (exc) {
      error.textContent = exc.message;
    } finally {
      form.inert = false;
    }
  };

  return function open({preset, file, title, text} = {}, callback) {
    form.reset();
    original = preset;
    editing = Boolean(preset);
    afterSave = callback;
    name.value = preset?.name || title || "";
    transcript.value = preset?.ref_text || text || "";
    if (file) {
      const transfer = new DataTransfer();
      transfer.items.add(file);
      audio.files = transfer.files;
    }
    describe();
    sample();
    dialog?.showModal();
  };
}
