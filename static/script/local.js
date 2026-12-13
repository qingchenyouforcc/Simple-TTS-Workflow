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
