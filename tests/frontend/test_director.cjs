const { test } = require("node:test");
const assert = require("node:assert/strict");
const { analysisLines, invalidate, newLine, reconcile, serialize, validateScript } = require("../../static/studio/script.js");

function cast() {
  return new Map([
    ["a", { id: "a", name: "甲", persona: "少言", text: "早\n早", mode: "auto" }],
    ["b", { id: "b", name: "乙", persona: "", text: "来了？\n质疑\nkeyword：急、短", mode: "assisted" }],
  ]);
}

test("interleaved dialogue round-trips with repeated lines and guided blocks", () => {
  const actors = cast();
  const [one, two, other] = reconcile([], actors);
  const script = [one, other, two];
  two.locked = true;
  two.instruction = "提高音量";
  invalidate(script, actors);
  const restored = reconcile(structuredClone(script), actors);
  assert.deepEqual(restored, script);
  assert.equal(serialize(restored, actors.get("b")), "来了？\n质疑\nkeyword：急，短");
  assert.equal(serialize(restored, actors.get("a")), "早\n早");
  const lines = analysisLines(restored, actors, new Set(["a"]), false);
  assert.deepEqual(lines.map(line => line.context_only), [false, true, false]);
  assert.equal(lines[2].locked, true);
  assert.equal(lines[0].persona, "少言");
  assert.deepEqual(lines[1].keywords, ["急", "短"]);
  actors.get("a").text = "早\n别走";
  const updated = reconcile(restored, actors);
  assert.equal(updated[2].locked, false);
  assert.equal(updated[2].instruction, "");
});

test("only the previous three spoken lines affect unlocked instructions", () => {
  const actors = cast();
  const rows = Array.from("一二三四五", text => ({ ...newLine("a"), text, instruction: "克制" }));
  invalidate(rows, actors);
  rows[1].locked = true;
  rows[0].text = "六";
  invalidate(rows, actors);
  assert.deepEqual(rows.map(row => row.instruction), ["", "克制", "", "", "克制"]);
  actors.get("a").persona = "爱开玩笑";
  invalidate(rows, actors);
  assert.equal(rows[4].instruction, "");
  assert.equal(rows[1].instruction, "克制");
});

test("standalone analysis replaces unlocked edits, synthesis reuses them", () => {
  const actors = cast();
  const rows = reconcile([], actors);
  rows[0].instruction = "惊讶";
  assert.equal(analysisLines(rows, actors, actors, true)[0].locked, true);
  assert.equal(analysisLines(rows, actors, actors, false)[0].locked, false);
  rows[2].description = "";
  assert.throws(() => validateScript(rows, actors, true), /第 3 句/);
  rows[1].locked = true;
  assert.throws(() => validateScript(rows, actors), /第 2 句/);
  actors.get("b").text = "格式错误";
  assert.throws(() => reconcile([], actors), /乙/);
});

test("paste resolves exact speakers without splitting dialogue punctuation", () => {
  const {parseDialogue} = require("../../static/studio/script.js");
  const actors = cast();
  const rows = parseDialogue("甲：你好\n乙: 早上 10:00。\n\n甲 ：好", actors);
  assert.deepEqual(rows.map(row => row.id), ["a", "b", "a"]);
  assert.equal(rows[1].text, "早上 10:00。");
  assert.throws(() => parseDialogue("甲：好\n丙：你好", actors), /第 2 行/);
  assert.deepEqual(parseDialogue("原句：不分角色", new Map([["plain", {id:"plain", name:""}]])),
    [{...newLine("plain"), text:"原句：不分角色"}]);
});
