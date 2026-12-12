import { parseAssistedSceneBlocks } from "../studio/scene.js";

export function prepareRoles(roles, formData) {
  const errors = [];
  const jobs = [];
  for (const role of roles) {
    const problems = [parseAssistedSceneBlocks(role.text).error];
    if (!role.preset && !role.file) problems.push("请选择音色或上传参考音频");
    if (problems.some(Boolean)) {
      errors.push(role.name + " · " + problems.filter(Boolean).join(" "));
      continue;
    }
    const data = new FormData();
    for (const [key, value] of formData) {
      if (!["texts", "voice_preset", "ref_audio"].includes(key)) data.append(key, value);
    }
    data.set("texts", role.text);
    if (role.preset) data.set("voice_preset", role.preset);
    else data.set("ref_audio", role.file);
    jobs.push({ role, data });
  }
  return { errors, jobs: errors.length ? [] : jobs };
}
