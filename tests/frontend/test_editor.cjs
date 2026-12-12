const { test } = require("node:test");
const assert = require("node:assert/strict");
const { bindEditor, cueNumbers } = require("../../static/studio/editor.js");

function setup(assisted = false) {
  const controls = new Map();
  function control(name) {
    if (!controls.has(name)) {
      controls.set(name, Object.assign(new EventTarget(), {
        value: "", focus() {}, click() { this.dispatchEvent(new Event("click")); },
      }));
    }
    return controls.get(name);
  }
  const form = control("form");
  form.elements = { ref_audio: control("audio") };
  const target = control("target");
  const picker = control("#import-file");
  let done;
  bindEditor(form, target, message => done(message), () => assisted, { querySelector: control });
  function importText(contents) {
    return new Promise(resolve => {
      done = resolve;
      picker.files = [new File([contents], "lines.txt")];
      picker.dispatchEvent(new Event("change"));
    });
  }
  return { target, form, clear: control("#clear-text"), importText };
}

test("TXT import appends lines and clear can be undone", async () => {
  const { target, clear, importText } = setup();
  target.value = "第一句";
  await importText("第二句");
  assert.equal(target.value, "第一句\n第二句");
  clear.click();
  assert.equal(target.value, "");
  clear.click();
  assert.equal(target.value, "第一句\n第二句");
});

test("assisted import preserves block separators and rejects unreadable text", async () => {
  const { target, importText } = setup(true);
  target.value = "A\ncalm\nkeyword: calm";
  await importText("B\nsad\nkeyword: sad");
  const expected = "A\ncalm\nkeyword: calm\n\nB\nsad\nkeyword: sad";
  assert.equal(target.value, expected);
  assert.match(await importText(Uint8Array.of(255)), /UTF-8/);
  assert.equal(target.value, expected);
});

test("generation shortcut ignores composition and key repeat", () => {
  const { form } = setup();
  let calls = 0;
  form.requestSubmit = () => calls++;
  for (const options of [{ isComposing: true }, { repeat: true }, {}]) {
    form.dispatchEvent(Object.assign(new Event("keydown"), { key: "Enter", ctrlKey: true }, options));
  }
  assert.equal(calls, 1);
});


test("assisted cues number only the spoken line, including after multiple blank lines", () => {
  const lines = ["", "First?", "轻声询问", "keyword：疑惑", " ", "", "Second!", "大声", "keyword: 惊讶", ""];
  assert.deepEqual(cueNumbers(lines, true), ["", "01", "", "", "", "", "02", "", "", ""]);
  assert.deepEqual(cueNumbers(lines, false), ["", "01", "02", "03", "", "", "04", "05", "06", ""]);
});
