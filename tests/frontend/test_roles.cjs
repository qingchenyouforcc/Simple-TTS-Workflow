const {test} = require("node:test");
const assert = require("node:assert/strict");
const {checkRole, scriptText} = require("../../static/script/roles.js");
const {createGeneration} = require("../../static/generation/session.js");

const line = "Are you there?\n小心地询问，尾音上扬。\nkeyword：担忧、疑惑";

test("role drafts use the existing assisted three-line format", () => {
  assert.equal(checkRole("A", line + "\n\n" + line, []), "");
  assert.equal(checkRole("A", "", []), "");
  assert.match(checkRole("A", "Hello\n微笑", []), /keyword/);
  assert.match(checkRole("A", "Hello\n微笑\nkeyword：", []), /不能为空/);
  assert.match(checkRole("a", line, [{name:"A"}]), /同名/);
  assert.equal(scriptText([{name:"A", text:line}]), "【A】\n" + line);
});

test("switching roles isolates audio, retry input, selected version and clearing", async () => {
  const a = {name:"A"}, b = {name:"B"};
  const session = createGeneration({
    storage: {save: async () => {}},
    request: async (_, {body}) => {
      assert.equal(body.get("texts"), line);
      const voice = body.get("voice_preset");
      return Response.json({
        items:[{index:1, text:"Are you there?", filename: "line_001.wav", url:voice}],
        emotion_analyses:[{index:1, instruction:"疑惑"}],
      });
    },
    onChange() {}, onBusy() {}, onStatus() {}, notify() {},
  });
  session.setCount(1);
  for (const role of [a,b]) {
    session.switchWorkspace(role);
    assert.equal(session.state.resultGroups.length, 0);
    const data = new FormData();
    data.set("mode","scene_dubbing");
    data.set("scene_dubbing_mode","assisted");
    data.set("voice_preset",role.name);
    data.set("texts",line);
    await session.generateAudio(data,role.name);
  }
  session.switchWorkspace(a);
  const first = session.state.resultGroups[0];
  await session.regenerateOne(first);
  assert.equal(first.versions[1].item.url,"A");
  assert.equal(first.versions[1].item.downloadName,"A_line_001.wav");
  session.select(first,1);
  session.switchWorkspace(b);
  assert.equal(session.state.resultGroups[0].versions.length,1);
  session.clear();
  session.switchWorkspace(a);
  assert.equal(session.state.resultGroups[0].selected,1);
  session.switchWorkspace(null);
  assert.equal(session.state.lastGenerationData,null);
});


const {prepareRoles} = require("../../static/script/batch.js");

test("all role errors block the queue and uploads never override selected presets", () => {
  const upload = new File(["voice"], "reference.wav");
  const common = new FormData();
  common.set("voice_preset", "old");
  common.set("ref_audio", upload);
  const roles = [{name:"A",text:"bad",preset:"A",file:upload}, {name:"B",text:line}];
  const invalid = prepareRoles(roles, common);
  assert.equal(invalid.errors.length, 2);
  assert.equal(invalid.jobs.length, 0);
  roles[0].text = line;
  roles[1].file = upload;
  const [a,b] = prepareRoles(roles, common).jobs;
  assert.equal(a.data.get("voice_preset"), "A");
  assert.equal(a.data.get("ref_audio"), null);
  assert.equal(b.data.get("voice_preset"), null);
  assert.equal(b.data.get("ref_audio").name, upload.name);
});

test("one queue groups outputs, keeps failed role's previous takes and resumes", async () => {
  const roles = ["A","B","C"].map(name => ({name,text:line,preset:name}));
  const calls = [];
  const progress = [];
  const session = createGeneration({
    storage:{save:async()=>{}}, onChange(){}, onBusy(){}, notify(){},
    onStatus(state, label, detail, step) {
      if (state === "loading") progress.push(step);
    },
    request:async (_, {body}) => {
      const name = body.get("role_name");
      calls.push([name, body.get("output_batch")]);
      if (calls.length === 3) return Response.json({detail:"failed"}, {status:400});
      return Response.json({output_batch:"batch",items:[{index:1,filename:name+".wav",candidate_id:name}]});
    },
  });
  session.switchWorkspace(roles[1]);
  await session.generateAudio(new FormData(), "B");
  const previous = session.state.resultGroups;
  await session.generateAll(prepareRoles(roles, new FormData()).jobs);
  assert.deepEqual(progress, [undefined, ...[0, 1, 2].map(processed => ({processed, total:3}))]);
  assert.deepEqual(calls.slice(1), [["A",null],["B","batch"],["C","batch"]]);
  assert.equal(session.state.resultGroups, previous);
  assert.equal(session.busy, false);
  for (const role of roles) {
    session.switchWorkspace(role);
    assert.equal(session.state.lastGenerationData.get("batch_candidate"), role.name);
  }
});


test("saved role modes can share a batch without reading stage directions aloud", () => {
  const roles = [
    {name:"A", preset:"a", mode:"auto", text:"Hello\nHi"},
    {name:"B", preset:"b", text:line},
  ];
  const common = new FormData();
  common.set("scene_dubbing_mode", "auto");
  const {jobs} = prepareRoles(roles, common);
  assert.deepEqual(jobs.map(job => job.data.get("scene_dubbing_mode")), ["auto","assisted"]);
  roles[0].text = line;
  assert.match(prepareRoles(roles, common).errors[0], /提示词辅助/);
});


test("each role sends only the fields for its own studio mode", () => {
  const options = {
    emotion_instruction:"gentle", ref_text:"sample", design_ref_text:"sample",
    ref_audio_path:"voice.wav", gpt_weights:"g.ckpt", language:"English",
  };
  const modes = ["scene_dubbing","vox_controllable_clone","vox_hifi_clone","clone",
    "gpt_sovits_v2","vox_design","voice_design","voice_design_then_clone"];
  const roles = modes.map(engine => ({
    engine, name:engine, text:engine === "scene_dubbing" ? line : "Hello", preset:"voice", options,
  }));
  const shared = new FormData();
  shared.set("cfg_value","2.5");
  const {jobs,errors} = prepareRoles(roles,shared);
  assert.deepEqual(errors,[]);
  assert.deepEqual(jobs.map(({data}) => data.get("mode")),modes);
  assert.deepEqual(jobs.filter(j => j.data.has("voice_preset")).map(j => j.role.name),modes.slice(0,4));
  assert.equal(jobs[4].data.get("ref_audio_path"),"voice.wav");
  assert.equal(jobs[5].data.get("cfg_value"),"2.5");
  assert.equal(jobs[6].data.get("emotion_instruction"),"gentle");
  assert.equal(jobs[6].data.has("cfg_value"),false);
  assert.equal(jobs[7].data.get("design_ref_text"),"sample");
  assert.equal(jobs[7].data.has("ref_audio_path"),false);
  assert.equal(jobs[0].data.has("emotion_instruction"),false);
});

test("all-role review routes retries, selections and cleanup to the original voice", async () => {
  const roles = [{name:"Neuro"}, {name:"Vedal"}];
  const sent = [];
  const session = createGeneration({
    getRoles: () => roles, onChange() {}, onBusy() {}, onDirty() {}, onStatus() {}, notify() {},
    request: async (url, {body}) => {
      if (url.endsWith("/retain")) {
        assert.deepEqual(JSON.parse(body).groups, [{selected:"Neuro-3", discard:["Neuro-1","Neuro-4"]}]);
        return Response.json({removed:2});
      }
      const role = body.get("role_name");
      sent.push([role, body.get("voice_preset")]);
      return Response.json({items:[{index:1, filename:"line.wav", candidate_id:role+"-"+sent.length}]});
    },
  });
  session.switchWorkspace(roles[1]);
  session.setCount(1);
  await session.generateAll(roles.map(role => {
    const data = new FormData();
    data.set("texts","Hello");
    data.set("voice_preset",role.name);
    return {role, data};
  }));
  const [a,b] = session.availableBatches();
  const line = a.resultGroups[0];
  await session.regenerateOne(line);
  session.select(line,1);
  await session.retryBatch(line);
  assert.deepEqual(sent.slice(2), [["Neuro","Neuro"],["Neuro","Neuro"]]);
  assert.equal(session.state, b);
  assert.equal(b.resultGroups[0].versions.length,1);
  await session.retainSelectedCandidates(line);
  assert.equal(a.lastGenerationData.get("batch_candidate"),"Neuro-3");
  assert.equal(line.versions.length,1);
  session.clear(line);
  assert.deepEqual(session.availableBatches(),[b]);
  await session.regenerateOne(line);
  assert.equal(sent.length,4);
});
