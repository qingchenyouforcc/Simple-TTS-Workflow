const {test} = require('node:test');
const assert = require('node:assert/strict');
const {createGeneration} = require('../../static/generation/session.js');
const {snapshotResults} = require('../../static/generation/storage.js');

function setup(snapshot) {
  const storage = {load: async () => snapshot, save: async value => {session.saved = value;}};
  const session = createGeneration({
    storage, onChange() {}, onStatus() {}, notify() {},
    onBusy(busy) {session.busy = busy;},
  });
  session.storage = storage;
  return session;
}

test('round trip restores all candidates, selection, text and reference file', async () => {
  const c = setup();
  c.state.resultGroups = [{index: 1, selected: 1, versions: [{number: 1}, {number: 2}]}];
  c.state.lastGenerationData = new FormData();
  c.state.lastGenerationData.set('texts', 'hello');
  c.state.lastGenerationData.set('ref_audio', new Blob(['reference']), 'voice.wav');
  c.saved = snapshotResults(c.state);
  c.state.resultGroups[0].selected = 0;
  assert.equal(c.saved.groups[0].selected, 1);
  const reopened = setup(c.saved);
  await reopened.restore();
  assert.equal(reopened.state.resultGroups[0].versions.length, 2);
  assert.equal(reopened.state.resultGroups[0].selected, 1);
  assert.equal(reopened.state.lastGenerationData.get('texts'), 'hello');
  assert.equal(await reopened.state.lastGenerationData.get('ref_audio').text(), 'reference');
  assert.equal(reopened.saved, undefined);
  assert.equal(reopened.busy, false);
});
test('cleared results stay empty and storage failures release controls', async () => {
  const c = setup({version: 1, groups: [], generationEntries: null});
  await c.restore();
  assert.deepEqual(c.state.resultGroups, []);
  c.storage.load = async () => {throw new Error('blocked');};
  await c.restore();
  assert.equal(c.state.restoringResults, false);
  assert.equal(c.busy, false);
  c.clear();
  assert.equal(c.saved.groups.length, 0);
});


test("restoring a workspace keeps plain and role batches separate after clearing one role", async () => {
  const session = setup();
  const roles = [{name:"Vedal"}, {name:"Neuro"}];
  for (const role of [null, ...roles]) {
    session.switchWorkspace(role);
    const data = new FormData();
    data.set("texts", role?.name || "ordinary");
    session.state.resultGroups = [{index:1, selected:0, versions:[{number:1, item:{}}]}];
    session.state.lastGenerationData = data;
  }
  const snapshot = structuredClone({roles, batches:session.captureBatches(roles)});
  const restored = setup();
  await restored.restoreBatches(snapshot.roles, snapshot.batches);
  assert.equal(restored.state.lastGenerationData.get("texts"), "ordinary");
  restored.switchWorkspace(snapshot.roles[0]);
  assert.equal(restored.state.lastGenerationData.get("texts"), "Vedal");
  restored.clear();
  restored.switchWorkspace(snapshot.roles[1]);
  assert.equal(restored.state.lastGenerationData.get("texts"), "Neuro");
  const [plain, first, second] = restored.captureBatches(snapshot.roles);
  assert.equal(plain.groups.length, 1);
  assert.equal(first, null);
  assert.equal(second.groups.length, 1);
});
