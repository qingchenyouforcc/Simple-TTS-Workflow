import { parseResponse } from "../shared/api.js";

export async function localRequest(path, options = {}) {
  const response = await fetch("/api/" + path, {cache:"no-store", ...options});
  const result = await parseResponse(response);
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "本地保存失败，请检查输入。");
  return result;
}

export async function saveCharacter(profile, key) {
  const {file, name, engine = "scene_dubbing", mode, preset, options} = profile;
  const body = new FormData();
  body.set("config", JSON.stringify({name,engine,mode,preset,options}));
  if (key) body.set("key", key);
  if (file) body.set("audio", file);
  return localRequest("characters", {method:"POST", body});
}

export async function referenceFile(entry) {
  if (!entry.filename || !entry.id) return entry.file;
  const response = await fetch("/api/characters/" + entry.id + "/audio", {cache:"no-store"});
  if (!response.ok) throw new Error("无法读取本地角色参考音频");
  const blob = await response.blob();
  return new File([blob], entry.filename, {type:blob.type});
}

export function bindVoiceEditor(onSaved) {
  const dialog = document.querySelector("#voice-dialog");
  const form = dialog.querySelector("form");
  const input = form.elements.audio;
  const preview = form.querySelector("audio");
  const error = form.querySelector("[role=alert]");
  let url;
  document.querySelector("#voice-new").onclick = () => dialog.showModal();
  form.querySelector("[type=button]").onclick = () => dialog.close();
  input.onchange = () => {
    if (url) URL.revokeObjectURL(url);
    preview.hidden = !input.files.length;
    if (input.files.length) preview.src = url = URL.createObjectURL(input.files[0]);
  };
  dialog.onclose = () => {
    preview.pause();
    form.reset();
    input.onchange();
    error.textContent = "";
  };
  dialog.oncancel = event => { if (form.inert) event.preventDefault(); };
  form.onsubmit = async event => {
    event.preventDefault();
    form.inert = true;
    try {
      const voice = await localRequest("voice-presets", {method:"POST",body:new FormData(form)});
      dialog.close();
      await onSaved(voice);
    } catch (exc) {
      error.textContent = exc.message;
    } finally {
      form.inert = false;
    }
  };
}
