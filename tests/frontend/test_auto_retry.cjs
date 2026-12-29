const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createReview } = require("../../static/results/review.js");
const { createGeneration } = require("../../static/generation/session.js");

const report = status => typeof status === "string"
  ? {status, action: {pass:"accept", check:"retry", error:"retry", unavailable:"retry_review"}[status]}
  : status;
const take = (id, status, decision) => ({
  item: { candidate_id: id, text: "Hello", review: report(status), decision }, number: 1,
});
const line = (id, status) => ({ index: 1, input: "Hello", selected: 0, versions: [take(id, status)] });

function setup(t, groups, reports, { agent = false, limit = 3, matches = () => true } = {}) {
  const controls = { "retry-limit": { value: String(limit) } };
  global.document = { getElementById: id => controls[id] ??= {} };
  global.localStorage = { getItem: () => null, setItem() {} };
  const calls = [];
  t.mock.method(global, "fetch", async (_, {body}) => {
    const id = JSON.parse(body).candidate_id;
    calls.push("review " + id);
    if (!reports[id]) throw new Error("offline");
    return Response.json(report(reports[id]));
  });
  let count = 0;
  const batch = {agentId: "job", resultGroups: groups};
  const session = createGeneration({
    linked: {owner: () => batch, changed: () => render()},
    onDirty() {}, onChange: () => render(), notify() {}, onStatus() {},
    onBusy(busy) { if (!busy) queueMicrotask(render); },
    async request(url, {body}) {
      const anchor = agent ? JSON.parse(body).candidate_id : body.get("batch_candidate");
      calls.push(url + " " + anchor);
      if (controls.beforeResponse) await controls.beforeResponse();
      return Response.json({items: [{candidate_id: "new" + ++count, text: "Hello"}]});
    },
  });
  if (agent) groups.forEach(g => g.agentId = batch.agentId);
  else {
    session.state.resultGroups = groups;
    session.state.lastGenerationData = new FormData();
  }
  const render = createReview(() => groups, () => {}, () => {}, {
    captureScope: () => ({ matches, label: "测试" }),
    busy: () => session.busy, regenerateOnce: session.regenerateOnce,
    applyRecommendations: session.applyRecommendations,
  });
  return { render, calls, session, controls, toggle: controls["retry-auto"], status: controls["retry-status"] };
}

test("manual workflow reviews one new take at a time, stops at pass and keeps the original", async t => {
  const group = line("original");
  const original = group.versions[0];
  const {render, calls, toggle, session} = setup(t, [group], {original:"check", new1:"error", new2:"pass"});
  await render();
  assert.deepEqual(calls, []);
  await toggle.onclick();
  await render();
  assert.deepEqual(calls, ["review original", "/api/generate original", "review new1", "/api/generate original", "review new2"]);
  assert.equal(group.versions[0], original);
  assert.equal(group.selected, 2);
  assert.equal(session.state.regenerationCount, 3);
});

test("Agent retries have independent budgets that survive busy renders and newly synced lines", async t => {
  const groups = [line("a", "error")];
  const {render, calls, toggle, status, session} = setup(t, groups, {new1:"check", new2:"check", new3:"pass"}, {agent:true, limit:2});
  session.state.generationInProgress = true;
  await toggle.onclick();
  assert.deepEqual(calls, []);
  session.state.generationInProgress = false;
  await render();
  await render();
  assert.match(status.textContent, /1 句已达上限/);
  groups.push({...line("b", "check"), agentId:"job"});
  await render();
  assert.deepEqual(calls, ["/api/results/regenerate a", "review new1", "/api/results/regenerate a", "review new2",
    "/api/results/regenerate b", "review new3"]);
  assert.deepEqual(groups.map(g => g.selected), [0,1]);
});

test("passes without a voice score, overrides, manual picks and out-of-scope lines are protected", async t => {
  const existing = line("bad", "check");
  existing.versions.push(take("good", "pass"));
  const manual = {...line("manual", "error"), manualSelection:true};
  const accepted = line("accepted","check");
  accepted.versions[0].item.decision = "pass";
  const excluded = line("excluded");
  const groups = [line("short","pass"), manual, accepted, existing, excluded, line("unknown","unavailable")];
  const {toggle, calls} = setup(t, groups, {}, {matches: g => g !== excluded});
  await toggle.onclick();
  assert.deepEqual(calls, []);
  assert.equal(existing.selected, 1);
  assert.equal(manual.selected, 0);
});

test("stopping during inference keeps the returned take and schedules no more requests", async t => {
  const group = line("a", "check");
  const {toggle, controls, calls, render} = setup(t, [group], {});
  controls.beforeResponse = () => toggle.onclick();
  await toggle.onclick();
  await render();
  assert.deepEqual(calls, ["/api/generate a"]);
  assert.equal(group.versions.length, 2);
  assert.equal(group.selected, 0);
  assert.equal(toggle.ariaPressed, "false");
});

test("network failures stop the session without replaying an ambiguous inference", async t => {
  const group = line("a", "check");
  const {toggle, controls, calls, render} = setup(t, [group], {});
  controls.beforeResponse = () => { throw Error("offline"); };
  await toggle.onclick();
  await render();
  assert.equal(toggle.ariaPressed, "false");
  assert.deepEqual(calls, ["/api/generate a"]);
  controls.beforeResponse = null;
  await toggle.onclick();
  await render();
  assert.equal(toggle.ariaPressed, "false");
  assert.deepEqual(calls, ["/api/generate a", "/api/generate a", "review new1"]);
});

test("a listen-only candidate prevents generation, including after a legacy review refresh", async t => {
  const mixed = line("invalid", "error");
  mixed.versions.push(take("uncertain", {status:"error", action:"listen"}));
  const old = line("old", {status:"check", issues:["旧版提示"]});
  const {calls,toggle,status} = setup(t, [mixed,old], {old:{status:"check",action:"listen"}});
  await toggle.onclick();
  assert.deepEqual(calls, ["review old"]);
  assert.match(status.textContent, /2 句建议复听/);
});

test("repeated normalized differences stop only the affected Agent line", async t => {
  const bad = {status:"error", action:"retry", retry_signature:[["delete",1,["not"],[]]]};
  const groups = [line("a", bad), line("b", "error")];
  const {calls,toggle,status} = setup(t, groups, {new1:bad,new2:"pass"}, {agent:true});
  await toggle.onclick();
  assert.deepEqual(calls, ["/api/results/regenerate a","review new1","/api/results/regenerate b","review new2"]);
  assert.deepEqual(groups.map(g=>g.selected), [0,1]);
  assert.match(status.textContent, /1 句连续出现相同/);
});

test("failed review can be retried separately without generating audio", async t => {
  const groups = [line("missing","unavailable"), line("ok","pass")];
  const {calls, controls, render} = setup(t, groups, {missing:"pass"});
  await render();
  assert.equal(controls["review-retry"].hidden, false);
  await controls["review-retry"].onclick();
  assert.deepEqual(calls, ["review missing"]);
  assert.equal(controls["review-retry"].hidden, true);
});

test("preview does not lock or save and adoption protects the selected version until unlocked", async t => {
  const {createPreview} = require("../../static/generation/preview.js");
  const g = line("a","check");
  g.versions.push(take("b","pass"));
  const {session,toggle,calls} = setup(t,[g],{});
  const preview = createPreview(session.select);
  const initial = structuredClone(g);
  preview.listen(g,1);
  assert.equal(preview.index(g),1);
  assert.deepEqual(g,initial);
  await toggle.onclick();
  assert.equal(g.selected,1);
  assert.equal(preview.index(g),1);
  await toggle.onclick();
  preview.listen(g,0);
  preview.apply(g);
  assert.equal(g.manualSelection,true);
  await toggle.onclick();
  assert.equal(g.selected,0);
  await toggle.onclick();
  preview.apply(g);
  assert.equal(g.manualSelection,false);
  await toggle.onclick();
  assert.equal(g.selected,1);
  assert.deepEqual(calls,[]);
  preview.listen(g,0);
  g.versions=[g.versions[1]];
  g.selected=0;
  assert.equal(preview.index(g),0);
});
