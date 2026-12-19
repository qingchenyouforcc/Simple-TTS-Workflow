const test = require("node:test");
const assert = require("node:assert/strict");

test("linked roles survive renames and retain takes and script on sync", async () => {
  const { roleRows, syncProfile } = await import("../../static/script/identity.js");
  const saved = {id: "1", name: "Neuro"};
  const draft = {profileId: "1", name: "Old", text: "One line"};
  const takes = new WeakMap([[draft, "take 2"]]);
  const unrelated = {name: "Neuro", profileId: "2"};
  const rows = roleRows([saved], [unrelated, draft], []);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].draft, draft);
  syncProfile(draft, {name: saved.name, engine: "scene_dubbing"}, saved.id);
  assert.equal(draft.text, "One line");
  assert.equal(takes.get(draft), "take 2");
  assert.equal(draft.name, saved.name);
});

test("legacy name matching offers a link without mutating the draft", async () => {
  const { roleRows } = await import("../../static/script/identity.js");
  const draft = Object.freeze({name: "neuro", text: "Old line"});
  const saved = {id: "1", name: "Neuro"};
  const rows = roleRows([saved], [draft], [{name: "Neuro"}, {name: "Vedal"}]);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].draft, draft);
  assert.equal(rows[1].legacy, true);
});

test("voice identity takes priority, old presets resolve only by explicit reference", async () => {
  const { resolveVoice } = await import("../../static/voices/lookup.js");
  const voices = [{name: "Neuro", voice_id: "A"}, {name: "New", voice_id: "B"}];
  assert.equal(resolveVoice(voices, {name: "Neuro"}), undefined);
  assert.equal(resolveVoice(voices, {preset: "Neuro"}), voices[0]);
  assert.equal(resolveVoice(voices, {preset: "Neuro", options: {voiceId: "B"}}), voices[1]);
});
