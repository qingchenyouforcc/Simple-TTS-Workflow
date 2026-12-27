import { modeMeta } from "../studio/modes.js";

const MiB = 1024 ** 2;

export function fileSize(bytes) {
  if (bytes < MiB) return Math.ceil(bytes / 1024) + " KiB";
  return (bytes / MiB).toFixed(1) + " MiB";
}

export function describeEntry(key, entry) {
  if (key === "voices") return "参考音频和逐字稿";
  const parts = [];
  if (key === "characters") {
    const mode = entry.v2 || entry.engine === "gpt_sovits_v2" ? "GPT-SoVITS V2" : modeMeta[entry.engine]?.title;
    if (mode) parts.push(mode);
    if (entry.v2 || entry.voices) parts.push("关联 " + (entry.v2 || entry.voices));
    else if (entry.audio_size) parts.push("专用参考音频");
  }
  if (entry.weights?.length) parts.push("自定义权重");
  else if (key === "v2") parts.push("默认模型");
  return parts.join(" · ");
}

// Manual choices survive changes to the roles that also reference them.
export function resolveSelection(rows, includeWeights) {
  const dependencies = {voices: new Map(), v2: new Map()};
  const models = new Map();
  let error = "";
  for (const {key, entry, manual} of rows) {
    if (key !== "characters" || !manual) continue;
    for (const [type, links] of Object.entries(dependencies)) {
      const name = entry[type];
      if (!name) continue;
      if (!links.has(name)) links.set(name, []);
      links.get(name).push(entry.name);
    }
  }
  let audio = 0;
  const selected = [];
  for (const row of rows) {
    const {key, entry} = row;
    row.owners = dependencies[key]?.get(entry.name) || [];
    row.required = row.owners.length > 0;
    if (row.required) dependencies[key].delete(entry.name);
    row.selected = row.manual || row.required;
    if (!row.selected) continue;
    selected.push(row);
    if (entry.audio_size === 0) error ||= "「" + entry.name + "」缺少参考音频，请重新选择文件。";
    if (entry.audio_size > 64 * MiB) error ||= "「" + entry.name + "」的参考音频超过 64 MiB。";
    audio += entry.audio_size || 0;
    for (const file of entry.weights || []) {
      models.set(file.id, file);
      if (!includeWeights) continue;
      if (!file.size) error ||= "「" + entry.name + "」的 " + file.type + " 权重缺失，请检查路径或取消携带权重。";
      if (file.size > 1024 * MiB) error ||= "「" + entry.name + "」的单个权重超过 1 GiB。";
    }
  }
  for (const links of Object.values(dependencies)) {
    for (const [name, owners] of links) error ||= "「" + owners[0] + "」缺少关联预设「" + name + "」。";
  }
  const files = [...models.values()];
  const size = audio + (includeWeights ? files.reduce((sum, file) => sum + file.size, 0) : 0);
  if (selected.length > 200) error ||= "每包最多 200 项，含自动关联的预设。";
  if (audio > 256 * MiB) error ||= "参考音频总量超过 256 MiB，请分批导出。";
  if (size >= 2048 * MiB) error ||= "整合包超过 2 GiB，请分批导出或取消携带权重。";
  return {selected, files, size, error};
}
