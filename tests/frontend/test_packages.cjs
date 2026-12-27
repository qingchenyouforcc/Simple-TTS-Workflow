const {test} = require("node:test");
const assert = require("node:assert/strict");

class Element {
  children = [];
  dataset = {};
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  querySelector(tag) { return this[tag] ??= new Element(); }
  removeAttribute(key) { delete this[key]; }
  hasAttribute(key) { return key in this; }
  showModal() {}
  close() {}
  click() {}
}

test("pack export distinguishes same-name audio and includes shared V2 weights once", async t => {
  const {bindPackages} = await import("../../static/script/packages.js");
  const controls = {};
  const get = key => controls["package-" + key];
  global.document = {
    getElementById: key => controls[key] ??= new Element(),
    createElement: () => new Element(),
  };
  const weights = [{id:0, type:".ckpt", size:155312502}, {id:1, type:".pth", size:85007424}];
  const catalog = {
    characters: [{id:"key", name:"Neuro", v2:"Neuro", weights}],
    voices: [{name:"Neuro"}], v2: [{name:"Neuro", weights}],
  };
  const submitted = [];
  global.fetch = async (url, options) => {
    if (url.endsWith("/catalog")) return Response.json(catalog);
    submitted.push(JSON.parse(options.body));
    return new Response("demo", {headers: {"Content-Length": "4"}});
  };
  t.mock.method(global, "setTimeout", fn => fn());
  bindPackages({notify() {}});
  const input = name => get("list").children.find(row => row.children[0]?.name === name).children[0];
  function toggle(box, checked) {
    box.checked = checked;
    box.onchange();
  }

  await get("export").onclick();
  assert.ok(get("weights").hidden);
  toggle(input("voices"), true);
  assert.match(get("hint").textContent, /只选了普通音色/);
  toggle(input("voices"), false);
  toggle(input("characters"), true);
  assert.ok(input("v2").disabled && input("v2").checked);
  assert.equal(get("weights").hidden, false);
  assert.match(get("weights").small.textContent, /2 个文件 · .ckpt、.pth · 229.2 MiB/);
  await get("confirm").onclick();
  assert.equal(get("progress").value, 100);
  assert.ok(get("progress").hidden);
  assert.deepEqual(submitted[0], {characters:["key"], voices:[], v2:["Neuro"], include_weights:true});

  weights[0].size = 0;
  await get("export").onclick();
  toggle(input("v2"), true);
  assert.ok(get("confirm").disabled);
  toggle(get("weights").input, false);
  assert.equal(get("confirm").disabled, false);
  assert.match(get("note").textContent, /默认模型/);
  await get("confirm").onclick();
  assert.equal(submitted[1].include_weights, false);
});

test("shared dependencies follow their last owner and preserve manual choices", async () => {
  const {resolveSelection} = await import("../../static/script/pack-selection.js");
  const roles = ["甲", "乙"].map(name => ({key:"characters", manual:true, entry:{name, voices:"共享"}}));
  const voice = {key:"voices", entry:{name:"共享", audio_size:123}, manual:false};
  const rows = [...roles, voice];
  const plan = () => resolveSelection(rows, true);
  assert.equal(plan().size, 123);
  assert.deepEqual(voice.owners, ["甲", "乙"]);
  roles[0].manual = false;
  assert.equal(plan().selected.length, 2);
  assert.deepEqual(voice.owners, ["乙"]);
  roles[1].manual = false;
  assert.equal(plan().selected.length, 0);
  voice.manual = roles[0].manual = true;
  assert.equal(plan().selected.length, 2);
  roles[0].manual = false;
  assert.deepEqual(plan().selected, [voice]);
  assert.equal(voice.required, false);
  roles[0].manual = true;
  assert.match(resolveSelection(roles, true).error, /甲.*缺少关联预设.*共享/);
  voice.entry.audio_size = 0;
  assert.match(plan().error, /共享.*缺少参考音频/);
  voice.entry.audio_size = 65 * 1024 ** 2;
  assert.match(plan().error, /64 MiB/);
});

test("filtered selection, review, cancellation and retry keep the intended scope", async t => {
  const {bindPackages} = await import("../../static/script/packages.js");
  const controls = {};
  const get = key => controls["package-" + key];
  global.document = {
    getElementById: key => controls[key] ??= new Element(),
    createElement: () => new Element(),
  };
  const catalog = {
    characters:[{id:"a", name:"旁白", voices:"浅声"}, {id:"b", name:"访客", voices:"远声"}],
    voices:[{name:"浅声", audio_size:2048}, {name:"远声", audio_size:1024}], v2:[],
  };
  let attempts = 0;
  const submitted = [];
  global.fetch = async (url, options) => {
    if (url.endsWith("/catalog")) return Response.json(catalog);
    submitted.push(JSON.parse(options.body));
    if (++attempts === 1) return new Promise((resolve, reject) => {
      options.signal.addEventListener("abort", () => reject(options.signal.reason));
    });
    if (attempts === 2) return Response.json({detail:"磁盘空间不足"}, {status:400});
    return new Response("demo");
  };
  t.mock.method(global, "setTimeout", fn => fn());
  bindPackages({notify() {}});
  await get("export").onclick();
  const search = get("search");
  const all = get("all").input;
  const selectAll = checked => { all.checked = checked; all.onchange(); };
  const matches = () => get("list").children.filter(el => !el.hidden && el.children[0]?.name);
  search.value = "旁白";
  search.oninput();
  selectAll(true);
  assert.match(get("summary").textContent, /已选 2 项.*自动带入 1 项.*2 KiB/);
  get("only").onclick();
  assert.equal(search.value, "");
  assert.equal(matches().length, 2);
  selectAll(false);
  assert.equal(matches().length, 0);
  assert.ok(get("confirm").disabled);
  get("clear").onclick();
  assert.equal(matches().length, 4);
  selectAll(true);
  selectAll(false);
  assert.ok(get("confirm").disabled);
  search.value = "访客";
  search.oninput();
  selectAll(true);
  const pending = get("confirm").onclick();
  assert.equal(get("cancel").textContent, "停止导出");
  assert.ok(get("tools").inert);
  get("cancel").onclick();
  await pending;
  assert.ok(get("error").hidden && !get("confirm").disabled);
  await get("confirm").onclick();
  assert.equal(get("error").textContent, "磁盘空间不足");
  await get("confirm").onclick();
  assert.ok(get("error").hidden);
  assert.equal(submitted.length, 3);
  for (const body of submitted) assert.deepEqual(body, {characters:["b"], voices:["远声"], v2:[], include_weights:false});
});
