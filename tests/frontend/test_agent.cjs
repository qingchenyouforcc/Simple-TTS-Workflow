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
  bindAgent(() => {}, () => {});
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
  Object.assign(job, {status:"completed", completed:2, progress:1, archive_url:"/archive"});
  await poll();
  assert.equal(get("lines").children[0], first);
  assert.equal(get("lines").children[1].querySelector(".track-download").href, "/outputs/2");
  assert.equal(get("download").href, "/archive");
  assert.equal(get("cancel").hidden, true);
});
