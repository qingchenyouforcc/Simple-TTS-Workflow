export function parseAssistedSceneBlocks(value) {
  const normalized = value.replace(/\r\n?/g, "\n").trim();
  if (!normalized) {
    return { items: [], blockCount: 0, error: "请至少填写一个辅助配音条目。" };
  }

  const blocks = normalized.split(/\n(?:[ \t]*\n)+/);
  const items = [];
  for (let index = 0; index < blocks.length; index += 1) {
    const lines = blocks[index].split("\n").map((line) => line.trim()).filter(Boolean);
    if (lines.length !== 3) {
      return {
        items,
        blockCount: blocks.length,
        error: "第 " + (index + 1) + " 个辅助条目必须包含原句、情感描述和 keyword 三行，当前为 " + lines.length + " 行。",
      };
    }
    const keywordMatch = lines[2].match(/^keyword\s*[:：]\s*(.*)$/i);
    if (!keywordMatch) {
      return {
        items,
        blockCount: blocks.length,
        error: "第 " + (index + 1) + " 个辅助条目的第三行必须使用 keyword：关键词 格式。",
      };
    }
    const keywords = keywordMatch[1].split(/[,，、]/).map((keyword) => keyword.trim()).filter(Boolean);
    if (keywords.length === 0) {
      return {
        items,
        blockCount: blocks.length,
        error: "第 " + (index + 1) + " 个辅助条目的 keyword 内容不能为空。",
      };
    }
    items.push({
      text: lines[0],
      description: lines[1],
      keywords,
    });
  }
  return { items, blockCount: blocks.length, error: "" };
}
