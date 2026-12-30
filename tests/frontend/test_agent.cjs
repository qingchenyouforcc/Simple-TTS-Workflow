const { test } = require("node:test");
const assert = require("node:assert/strict");

class Element {
  children = [];
  dataset = {};
  classList = { add() {}, remove() {}, toggle() {} };
  get lastChild() { return this.children.at(-1); }
  append(...nodes) {
    for (const node of nodes) {
      node.parent = this;
      this.children.push(node);
    }
  }
  insertBefore(node, next) {
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, node);
    node.parent = this;
  }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  replaceWith(node) {
    const siblings = this.parent.children;
    siblings[siblings.indexOf(this)] = node;
    node.parent = this.parent;
  }
  setAttribute(k, v) { this[k] = v; }
  querySelectorAll() { return []; }
  querySelector(selector) {
    for (const child of this.children) {
      if ("." + child.className === selector) return child;
      const match = child.querySelector(selector);
      if (match) return match;
    }
  }
}

test("Agent poll syncs drafts, progress and partial audio without replacing a playing track", async t => {
  const { bindAgent } = await import("../../static/agent.js");
  const controls = {};
  const get = id => controls["agent-" + id];
  global.document = {
    getElementById: id => controls[id] ??= new Element(),
    createElement: () => new Element(), addEventListener() {},
  };
  global.Audio = Element;
  global.MutationObserver = class { observe() {} };
  let poll;
  t.mock.method(global, "setTimeout", fn => { poll = fn; });
  const lines = [1, 2].map(index => ({index, role:"甲", mode:"scene_dubbing", text:"台词" + index}));
  const job = {id:"abc", title:"试音", created_at:new Date().toISOString(),
    status:"draft", completed:0, total:2, stage:"", progress:0};
  const requests = [];
  global.fetch = async (url, options) => {
    requests.push([url, options.method, options.headers["X-Studio-Agent"]]);
    if (url.endsWith("/start")) job.status = "queued";
    const items = lines.slice(0, job.completed).map(line => ({
      ...line, url:"/outputs/" + line.index, filename:line.index + ".wav",
    }));
    return {ok:true, json:async () => url.endsWith("/jobs") ? {jobs:[{...job}]} : {...job, lines, items}};
  };
  const synchronized = [];
  bindAgent(() => {}, () => {}, {
    needs: job => job.completed > synchronized.length,
    sync: job => synchronized.push(job.items.length),
  });
  const flush = () => new Promise(resolve => setImmediate(resolve));
  await flush();
  assert.equal(get("start").hidden, false);
  assert.equal(get("lines").children.length, 2);
  await get("start").onclick();
  await flush();
  assert.deepEqual(requests[2], ["/api/agent/v1/jobs/abc/start", "POST", "1"]);
  assert.equal(requests.filter(([url]) => url.endsWith("/jobs/abc")).length, 1);
  assert.equal(get("start").hidden, true);
  Object.assign(job, {status:"running", completed:1, progress:.5});
  await poll();
  const first = get("lines").children[0];
  assert.equal(first.querySelector(".track-download").href, "/outputs/1");
  assert.equal(get("badge").textContent, "50%");
  assert.deepEqual(synchronized, [1]);
  get("view").hidden = true;
  Object.assign(job, {status:"completed", completed:2, progress:1, archive_url:"/archive"});
  await poll();
  assert.deepEqual(synchronized, [1, 2]);
  get("view").hidden = false;
  await poll();
  assert.deepEqual(synchronized, [1, 2]);
  assert.equal(get("lines").children[0], first);
  assert.equal(get("lines").children[1].querySelector(".track-download").href, "/outputs/2");
  assert.equal(get("download").href, "/archive");
  assert.equal(get("cancel").hidden, true);
});

test("Agent recordings preserve order, style, review and manual workspace across polls and reloads", async () => {
  const {agentResults} = await import("../../static/results/agent.js");
  let saved;
  const storage = {load:async () => structuredClone(saved), save:async data => {saved = structuredClone(data);}};
  const create = () => agentResults(storage, () => {}, assert.fail);
  const results = create();
  await results.ready;
  const job = {
    id:"lesson", title:"小课堂", created_at:"2026-12-27", completed:1,
    lines:[{text:"Hi",style:"warm"}, {text:"No.",instruction:"轻声"}, {text:"No.",style:"brief"}],
    items:[{index:1,role:"Miyune",filename:"line_001.wav",candidate_id:"one"}],
  };
  assert.ok(results.needs(job));
  results.sync(job, true);
  assert.ok(!results.needs(job));
  const groups = results.current().resultGroups;
  const first = groups[0].versions[0];
  first.item.review = {status:"check"};
  first.item.decision = "pass";
  assert.equal(first.analysis.instruction, "warm");
  results.select("");
  job.completed = 3;
  job.items.push({index:2,role:"Neuro",filename:"line_001.wav"}, {index:3,role:"Miyune",filename:"line_001.wav"});
  results.sync(job, true);
  assert.equal(results.current(), undefined);
  results.sync(job, false, true);
  assert.deepEqual(groups.map(g => g.role), ["Miyune","Neuro","Miyune"]);
  assert.equal(groups[1].versions[0].analysis.instruction, "轻声");
  assert.equal(groups[0].versions[0], first);
  assert.notEqual(first.item.downloadName, groups[2].versions[0].item.downloadName);
  results.sync({...job, id:"older", created_at:"2026-12-26"}, false);
  const restored = create();
  await restored.ready;
  assert.equal(restored.current().agentId, "lesson");
  assert.equal(restored.history().length, 2);
  assert.equal(restored.current().resultGroups[0].versions[0].item.decision, "pass");
  assert.equal(restored.current().resultGroups[0].versions[0].item.candidate_id, "one");
  assert.ok(!restored.needs(job));
});

test("Agent retries, picks, recommendations and cleanup stay scoped to the original group", async () => {
  const {agentResults} = await import("../../static/results/agent.js");
  const {createGeneration} = await import("../../static/generation/session.js");
  const storage = {load: async () => null, save:async () => {}};
  const linked = agentResults(storage, () => {}, assert.fail);
  await linked.ready;
  const job = {
    id:"story", completed:3, lines:[{text:"Hello"}, {text:"No"}, {text:"No"}],
    items:["A","B","A"].map((role,i) => ({index:i+1, role, text:i ? "No" : "Hello",
      candidate_id:"take"+i, filename:"line_001.wav"})),
  };
  linked.sync(job, true);
  const calls = [];
  let retained;
  const session = createGeneration({
    linked, onBusy() {}, onChange:assert.fail, onDirty:assert.fail, onStatus() {}, notify() {},
    async request(url, {body}) {
      if (url === "/api/results/retain") {
        retained = JSON.parse(body).groups;
        return Response.json({removed:2});
      }
      assert.equal(url, "/api/results/regenerate");
      const id = JSON.parse(body).candidate_id;
      calls.push(id);
      return Response.json({items:[{candidate_id:id+"-"+calls.length, filename:"line_001_v2.wav"}]});
    },
  });
  const [a,b,c] = linked.current().resultGroups;
  session.setCount(2);
  await session.regenerateOne(b);
  assert.deepEqual(calls, ["take1","take1"]);
  session.select(b,2);
  await session.retryBatch(a, [a,c]);
  assert.deepEqual(calls, ["take1","take1","take0","take2"]);
  session.applyRecommendations([[a,1],[b,1],[c,1]]);
  assert.deepEqual([a.selected,b.selected,c.selected], [1,2,1]);
  await session.retainSelectedCandidates(a,[a,c]);
  assert.deepEqual(retained.map(g => g.discard), [["take0"],["take2"]]);
  assert.equal(b.versions.length,3);
  assert.equal(a.versions[0].item.candidate_id, "take0-3");
  await session.regenerateOne(a);
  assert.equal(calls.at(-1), "take0-3");
  assert.equal(a.versions.at(-1).number,4);
  session.clear(b,[b]);
  assert.deepEqual(linked.current().resultGroups,[a,c]);
  assert.equal(linked.needs(job),false);
  session.clear(a,[a,c]);
  assert.equal(linked.history().length,0);
  assert.equal(linked.needs(job),false);
  linked.sync(job, false, true);
  assert.deepEqual(linked.current().resultGroups,[a,b,c]);
  assert.equal(linked.selected(job.id,1).candidate_id,"take0-3");
});

test("legacy retry uses the selected version's section index, not the script position", async () => {
  const {legacyRequest} = await import("../../static/generation/replay.js");
  const form = await legacyRequest({filename:"line_001_v3.wav", text:"No.", candidate_id:"abc", index:8}, {
    mode:"vox_design", language:"Auto", style_instruction:"calm", reference_text:"",
    items:[{filename:"line_001_v3.wav", text:"No.", line_index:1, index:3}],
  });
  assert.equal(form.get("batch_lines"), "[1]");
  assert.equal(form.get("batch_candidate"),"abc");
  assert.equal(form.get("emotion_instruction"),"calm");
});
