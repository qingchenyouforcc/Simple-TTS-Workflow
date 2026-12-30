import { parseAssistedSceneBlocks } from "./scene.js";

export const scene = actor => (actor.engine || "scene_dubbing") === "scene_dubbing";
export const assisted = actor => scene(actor) && actor.mode !== "auto";
export const keywords = value => value.split(/[,，、]/).map(word => word.trim()).filter(Boolean);

export function newLine(id) {
  return { id, text: "", description: "", keywords: [], instruction: "", locked: false };
}

function read(actor) {
  if (!actor.text?.trim()) return [];
  if (assisted(actor)) {
    const { items, error } = parseAssistedSceneBlocks(actor.text);
    if (error) throw new Error((actor.name || "提示词辅助") + " · " + error);
    return items;
  }
  const texts = actor.text.split(/\r?\n/).map(text => text.trim()).filter(Boolean);
  if (texts.some(text => /^keyword\s*[:：]/i.test(text))) {
    throw new Error("请切换到提示词辅助模式再打开三行台词。");
  }
  return texts.map(text => ({ text }));
}

export function serialize(rows, actor) {
  return rows.filter(row => row.id === actor.id).map(row => assisted(actor)
    ? [row.text, row.description, "keyword：" + row.keywords.join("，")].join("\n")
    : row.text).join(assisted(actor) ? "\n\n" : "\n");
}

// Compare the actual inference inputs. A locked take survives edits to its context.
export function invalidate(rows, actors) {
  const previous = [];
  for (const row of rows) {
    const actor = actors.get(row.id);
    const input = JSON.stringify([actor.name, actor.persona, row.text, row.description, row.keywords, previous]);
    if (!scene(actor) || (!row.locked && row.input && row.input !== input)) {
      row.instruction = "";
      row.locked = false;
    }
    row.input = input;
    previous.push([actor.name, row.text]);
    if (previous.length > 3) previous.shift();
  }
}

// Preserve interleaving when the ordinary role editor changes a subset of lines.
// Match repeated lines by occurrence, never transfer a lock to unrelated text.
export function reconcile(saved, actors) {
  const slots = new Map();
  for (const actor of actors.values()) {
    const old = saved.filter(row => row.id === actor.id);
    const unused = old.slice();
    const next = read(actor).map(item => {
      const index = unused.findIndex(row => row.text === item.text);
      const row = index < 0 ? newLine(actor.id) : unused.splice(index, 1)[0];
      return { ...row, ...item };
    });
    const removed = new Set(unused.slice(0, Math.max(0, old.length - next.length)));
    slots.set(actor.id, { next, removed });
  }
  const rows = [];
  for (const row of saved) {
    const slot = slots.get(row.id);
    if (slot && !slot.removed.has(row) && slot.next.length) rows.push(slot.next.shift());
  }
  for (const { next } of slots.values()) rows.push(...next);
  invalidate(rows, actors);
  return rows;
}

export function analysisLines(rows, actors, targets, reuse) {
  return rows.map(row => {
    const actor = actors.get(row.id);
    return {
      text: row.text, speaker: actor.name, persona: actor.persona,
      description: row.description, keywords: row.keywords, instruction: row.instruction,
      locked: row.locked || Boolean(reuse && row.instruction),
      context_only: !scene(actor) || !targets.has(row.id),
    };
  });
}

export function validateScript(rows, actors, saving = false) {
  if (!rows.length && !saving) throw new Error("请先添加台词。");
  if (rows.length > 200 || rows.reduce((n, row) => n + row.text.length, 0) > 40000) {
    throw new Error("每份剧本最多 200 句、40000 字，请分段处理。");
  }
  rows.forEach((row, i) => {
    const prefix = "第 " + (i + 1) + " 句 · ";
    if (!row.text || row.text.length > 4000) throw new Error(prefix + "请填写 1 至 4000 字台词。");
    if (row.keywords.length > 32 || row.keywords.some(word => word.length > 60)) {
      throw new Error(prefix + "最多 32 个关键词，每个不超过 60 字。");
    }
    if (saving && assisted(actors.get(row.id)) && !(row.description && row.keywords.length)) {
      throw new Error(prefix + "提示词辅助模式需要情感描述和关键词。");
    }
    if ((row.locked || row.instruction) && (row.instruction.length < 2 || row.instruction.length > 160)) {
      throw new Error(prefix + "请填写 2 至 160 字情绪指令。");
    }
  });
}


export function parseDialogue(value, actors) {
  const lines = value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (!lines.length) throw new Error("请先粘贴对白。");
  const names = Array.from(actors.values()).sort((a, b) => b.name.length - a.name.length);
  return lines.map((line, i) => {
    const actor = names.find(({ name }) => !name ||
      (line.startsWith(name) && /^\s*[:：]/.test(line.slice(name.length))));
    if (!actor) throw new Error("第 " + (i + 1) + " 行缺少已加入工作台的角色名或冒号。");
    const text = actor.name ? line.slice(actor.name.length).replace(/^\s*[:：]\s*/, "") : line;
    return { ...newLine(actor.id), text };
  });
}
