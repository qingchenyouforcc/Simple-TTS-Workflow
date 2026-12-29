const { test } = require("node:test");
const assert = require("node:assert/strict");

test("model bytes temporarily replace the queue bar, then line progress resumes", async t => {
  const style = {setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; }};
  const bar = {style, setAttribute(k, v) { this[k] = v; }, removeAttribute(k) { delete this[k]; }};
  const studio = {textContent: "正在生成"};
  const results = {};
  global.document = {
    querySelectorAll: () => [bar],
    querySelector: selector => selector === "#studio-status" ? studio : results,
  };
  const { updateProgress, requestWithProgress } = await import("../../static/generation/progress.js");
  let poll, finish;
  t.mock.method(global, "setTimeout", fn => { poll = fn; });
  const step = {label: "下载 25.00%", processed: 1, total: 4,
    download: {received: 1250000000, total: 5000000000}};
  t.mock.method(global, "fetch", async url => {
    if (url.startsWith("/api/progress/")) return {ok: true, json: async () => step};
    return new Promise(resolve => { finish = resolve; });
  });
  updateProgress("loading", "正在生成", {processed: 1, total: 2});
  const post = requestWithProgress("/api/generate", {method: "POST"});
  await poll();
  assert.equal(bar["aria-valuemax"], 5000000000);
  assert.equal(style["--done"], "25%");
  assert.match(studio.textContent, /25\.00%/);
  assert.equal(results.textContent, studio.textContent);
  delete step.download;
  step.label = "合成语音";
  await poll();
  assert.equal(style["--done"], "62.5%");
  finish("ok");
  assert.equal(await post, "ok");
});
