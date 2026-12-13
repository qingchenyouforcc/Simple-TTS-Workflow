import { parseAssistedSceneBlocks } from "../studio/scene.js";

export function roleLines(text, mode) {
  if (mode !== "auto") return parseAssistedSceneBlocks(text);
  const lines = text.split(/\r?\n/).filter(line => line.trim());
  const hasGuidance = lines.some(line => /^\s*keyword\s*[:：]/i.test(line));
  return {
    blockCount: lines.length,
    error: !lines.length ? "请填写台词" : hasGuidance ? "三行台词请使用提示词辅助，避免读出语气说明" : "",
  };
}

export function checkRole(name, text, existing, mode) {
  const clean = name.trim();
  if (!clean) return "请输入角色名";
  if (existing.some(role => role.name.toLowerCase() === clean.toLowerCase())) {
    return "已有同名角色，请直接切换到该角色";
  }
  if (!text.trim()) return "";
  return roleLines(text, mode).error;
}

export function scriptText(roles) {
  return roles.map(role => "【" + role.name + "】\n" + role.text.trim()).join("\n\n");
}

export function labelTake(item, role) {
  if (!role) return item;
  const prefix = role.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_");
  return { ...item, role, downloadName: prefix + "_" + item.filename };
}
