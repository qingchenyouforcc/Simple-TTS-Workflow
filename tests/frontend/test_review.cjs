const { test } = require("node:test");
const assert = require("node:assert/strict");

test("review queues all versions and auto only picks up new items", async () => {
  const { createReview, needsReview } = await import("../../static/results/review.js");
  const auto = {}, run = {}, summary = {};
  const controls = {"review-auto": auto, "review-run": run, "review-summary": summary, "review-retry": {},
    "retry-auto": {}, "retry-limit": {}, "retry-status": {}};
  global.document = { getElementById: id => controls[id] };
  global.localStorage = { getItem: () => null, setItem: () => {} };
  const calls = [];
  global.fetch = async (url, {body}) => {
    assert.equal(url, "/api/results/review");
    const {candidate_id} = JSON.parse(body);
    calls.push(candidate_id);
    return {ok: true, json: async () => ({status: candidate_id === "b" ? "check" : "pass"})};
  };
  const version = candidate_id => ({item: {candidate_id, text: "Hi"}});
  const group = {versions: [version("a"), version("b")]};
  const render = createReview(() => [group], () => {}, () => {}, {});
  render();
  assert.deepEqual(calls, []);
  await run.onclick();
  assert.deepEqual(calls, ["a", "b"]);
  assert.ok(needsReview(group));
  await auto.onclick();
  group.versions.push(version("c"));
  render();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ["a", "b", "c"]);
  assert.match(summary.textContent, /通过 2 · 需复听 1 · 待审 0/);
});

test("recommend only reviewed passing takes, respecting decisions and close scores", async () => {
  const { recommendation, needsReview } = await import("../../static/results/review.js");
  const take = (similarity, status="pass") => ({item:{review:{speaker:{similarity},status}}});
  const group = {selected:0, versions:[take(0.61),take(0.83),take(0.99,"error")]};
  assert.equal(recommendation(group),1);
  assert.equal(needsReview(group),false);
  group.versions[0] = take(0.82);
  assert.equal(recommendation(group),-1);
  group.versions[0].item.decision = "error";
  assert.equal(needsReview(group),true);
  assert.equal(recommendation(group),1);
  group.versions[2].item.decision = "pass";
  assert.equal(recommendation(group),2);
  group.versions.push({item:{}});
  assert.equal(recommendation(group),-1);
});
