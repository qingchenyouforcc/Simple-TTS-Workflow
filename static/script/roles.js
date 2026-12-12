import { parseAssistedSceneBlocks } from "../studio/scene.js";

export function checkRole(name, text, existing) {
  const clean = name.trim();
  if (!clean) return "请输入角色名";
  if (existing.some(role => role.name.toLowerCase() === clean.toLowerCase())) {
    return "已有同名角色，请直接切换到该角色";
  }
  if (!text.trim()) return "";
  return parseAssistedSceneBlocks(text).error;
}

export function scriptText(roles) {
  return roles.map(role => "【" + role.name + "】\n" + role.text.trim()).join("\n\n");
}

export function labelTake(item, role) {
  if (!role) return item;
  const prefix = role.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_");
  return { ...item, role, downloadName: prefix + "_" + item.filename };
}
