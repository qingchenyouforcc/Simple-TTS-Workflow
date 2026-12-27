import { localRequest } from "../script/local.js";
import { cloneModes } from "../studio/modes.js";

// v1.2 servers may still be running when the page is updated. Only fall
// back on a missing route, never retry an ambiguous inference failure.
export async function replay(request, group) {
  const item = group.versions[group.selected].item;
  if (!item.candidate_id) throw new Error("该录音没有可用的版本标识。");
  const response = await request("/api/results/regenerate", {
    method:"POST", headers:{"Content-Type":"application/json", "X-Folder-Picker":"1"},
    body:JSON.stringify({candidate_id:item.candidate_id}),
  });
  if (response.status !== 404) return response;
  const meta = await fetch(item.url.replace(/[^/]+$/, "metadata.json"), {cache:"no-store"});
  if (!meta.ok) throw new Error("无法读取原录音的生成记录。");
  const data = await legacyRequest(item, await meta.json());
  return request("/api/generate", {method:"POST", body:data});
}

export async function legacyRequest(item, meta) {
  const row = meta.items.find(entry => entry.filename === item.filename);
  if (!row || row.text !== item.text) throw new Error("录音与原台词不匹配。");
  const data = new FormData();
  data.set("batch_candidate", item.candidate_id);
  data.set("batch_lines", JSON.stringify([row.line_index ?? row.index]));
  data.set("mode", meta.mode);
  data.set("texts", item.text);
  data.set("emotion_instruction", meta.style_instruction || "");
  data.set("language", meta.language);
  data.set("design_ref_text", meta.reference_text);
  for (const key of ["cfg_value","inference_timesteps","normalize","denoise"]) {
    if (meta[key] != null) data.set(key, meta[key]);
  }
  if (meta.mode === "scene_dubbing") {
    const analysis = meta.emotion_analyses?.find(a => a.index === row.index);
    if (!analysis?.instruction) throw new Error("原录音缺少情绪指令。");
    data.set("scene_analyses", JSON.stringify([analysis]));
  }
  const missing = "无法确认原参考素材，请重启新版工作台后再试。";
  if (cloneModes.includes(meta.mode)) {
    const [, folder, file] = meta.reference_audio.match(/([^/\\]+)[/\\]([^/\\]+)$/) || [];
    const {presets} = await localRequest("voice-presets");
    const voice = presets.find(v => v.name === folder && v.audio_filename === file);
    if (!voice) throw new Error(missing);
    data.set("voice_preset", voice.name);
  }
  if (meta.mode === "gpt_sovits_v2") {
    const roles = await localRequest("characters");
    const saved = roles.find(role => role.name === item.role && role.engine === meta.mode)?.options;
    if (!saved || saved.ref_audio_path !== meta.reference_audio ||
        saved.gpt_weights !== meta.gpt_weights || saved.sovits_weights !== meta.sovits_weights) throw new Error(missing);
    for (const key of ["ref_audio_path","gpt_weights","sovits_weights"]) data.set(key, saved[key]);
    data.set("ref_text", meta.reference_text);
    data.set("text_lang", meta.language);
    data.set("prompt_lang", meta.prompt_lang);
  }
  return data;
}
