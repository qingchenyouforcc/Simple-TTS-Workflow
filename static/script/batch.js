import { cloneModes, visibility } from "../studio/modes.js";
import { roleLines } from "./roles.js";

export function prepareRoles(roles, formData) {
  const errors = [];
  const jobs = [];
  for (const role of roles) {
    const engine = role.engine || "scene_dubbing";
    const scene = engine === "scene_dubbing";
    const v2 = engine === "gpt_sovits_v2";
    const delivery = scene ? role.mode || "assisted" : "auto";
    const options = role.options || {};
    const preset = cloneModes.includes(engine) && role.preset;
    const path = v2 && options.ref_audio_path;
    const problems = [roleLines(role.text, delivery).error];
    if (visibility.reference_audio.includes(engine) && !preset && !path && !role.file) {
      problems.push("请选择音色或上传参考音频");
    }
    if (visibility.reference_text.includes(engine) && !preset && !options.ref_text?.trim()) {
      problems.push("请填写参考音频逐字稿");
    }
    if (["voice_design", "voice_design_then_clone"].includes(engine) && !options.emotion_instruction?.trim()) {
      problems.push("请填写语气描述");
    }
    if (engine === "voice_design_then_clone" && !options.design_ref_text?.trim()) {
      problems.push("请填写设计参考文本");
    }
    if (problems.some(Boolean)) {
      errors.push(role.name + " · " + problems.filter(Boolean).join(" "));
      continue;
    }
    const data = new FormData();
    data.set("mode", engine);
    data.set("texts", role.text);
    if (scene) data.set("scene_dubbing_mode", delivery);
    if (preset) data.set("voice_preset", preset);
    else if (visibility.reference_audio.includes(engine) && !path && role.file) data.set("ref_audio", role.file);
    if (visibility.vox_params.includes(engine)) {
      for (const key of ["cfg_value", "inference_timesteps", "normalize", "denoise"]) {
        if (formData.has(key)) data.set(key, formData.get(key));
      }
    }
    const keys = [];
    if (v2) keys.push("gpt_weights", "sovits_weights", "ref_audio_path", "text_lang", "prompt_lang");
    if (visibility.reference_text.includes(engine) && !preset) keys.push("ref_text");
    if (visibility.general_language.includes(engine)) keys.push("language");
    if (visibility.style.includes(engine)) keys.push("emotion_instruction");
    if (engine === "voice_design_then_clone") keys.push("design_ref_text");
    for (const key of keys) if (options[key]) data.set(key, options[key]);
    jobs.push({ role, data });
  }
  return { errors, jobs: errors.length ? [] : jobs };
}
