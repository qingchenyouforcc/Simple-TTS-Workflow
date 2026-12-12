const { test } = require("node:test");
const assert = require("node:assert/strict");
const { defaults, normalizePreferences, loadPreferences } = require("../../static/preferences/preferences.js");

test("invalid preferences fall back independently without losing valid settings", () => {
  assert.deepEqual(normalizePreferences({
    startMode: "constructor", count: -2, volume: 0, rate: 1.5, fontSize: 99, playNext: "false",
  }), { ...defaults, rate: 1.5, volume: 0 });
});

test("saved settings take priority over the old retry count", () => {
  const settings = { startMode: "scene_dubbing", count: 7, volume: 40, rate: 2, fontSize: 21, playNext: true };
  const storage = { getItem: key => key === "tts-regeneration-count" ? "2" : JSON.stringify(settings) };
  assert.deepEqual(loadPreferences(storage), settings);
  assert.deepEqual(loadPreferences({ getItem: () => "broken" }), defaults);
});
