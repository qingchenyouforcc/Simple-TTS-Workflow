// Run with: node --test tests/frontend/test_candidates_frontend.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const {createGeneration, splitInputs} = require('../../static/generation/session.js');
const {loadPreferences} = require('../../static/preferences/preferences.js');

function harness() {
  const session = createGeneration({
    storage: {save: async () => {}},
    request: async (...args) => {
      const {ok, payload} = await session.fetch(...args);
      return Response.json(payload, {status: ok ? 200 : 400});
    },
    onChange() {}, onStatus(state) { session.status = state; }, onBusy() {}, notify() {},
  });
  session.state.lastGenerationData = new FormData();
  session.state.regenerationCount = 1;
  return session;
}

test('single-item input preserves an entire assisted block and skips blank normal lines', () => {
  const data = new FormData();
  data.set('texts', ' first\r\n\r\n second ');
  assert.equal(splitInputs(data)[1], 'second');
  data.set('mode', 'scene_dubbing');
  data.set('scene_dubbing_mode', 'assisted');
  data.set('texts', 'One\r\ncalm\r\nkeyword: calm\r\n \r\nTwo\r\nangry\r\nkeyword: angry');
  assert.equal(splitInputs(data)[1], 'Two\nangry\nkeyword: angry');
});

test('whole-batch regeneration also appends versions and failed new batches keep existing results', async () => {
  const c = harness();
  const data = new FormData();
  data.set('texts', 'first\nsecond');
  c.fetch = async () => ({ok: true, payload: {items: [{index: 1}, {index: 2}], output_dir: 'out'}});
  await c.generateAudio(data);
  assert.equal(c.state.resultGroups.length, 2);
  assert.equal(c.state.resultGroups[1].input, 'second');
  await c.generateAudio(c.state.lastGenerationData);
  assert.equal(c.state.resultGroups[0].versions.length, 2);
  assert.equal(c.state.resultGroups[1].versions.length, 2);
  const previousGroups = c.state.resultGroups;
  c.fetch = async () => ({ok: false, payload: {detail: 'failed'}});
  await c.generateAudio(new FormData());
  assert.equal(c.state.resultGroups, previousGroups);
  assert.equal(c.state.lastGenerationData, data);
  assert.equal(c.status, 'error');
});

test('repeated single retries keep earlier candidates and other lines; failure is non-destructive', async () => {
  const c = harness();
  c.state.lastGenerationData.set('texts', 'first\nsecond');
  c.state.lastGenerationData.set('voice_preset', 'narrator');
  const group = {index: 2, input: 'second', selected: 0, versions: [{number: 1, item: {candidate_id: 'original'}}]};
  const other = {index: 1, versions: [{item: {candidate_id: 'other'}}]};
  c.state.resultGroups = [other, group];
  let calls = 0;
  c.fetch = async (_, options) => {
    calls++;
    assert.equal(options.body.get('texts'), 'second');
    assert.equal(options.body.get('voice_preset'), 'narrator');
    assert.equal(c.state.generationInProgress, true);
    await c.regenerateOne(group); // duplicate attempts must not create a request
    return {ok: true, payload: {items: [{candidate_id: 'v' + calls}], emotion_analyses: [], output_dir: 'out'}};
  };
  await c.regenerateOne(group);
  await c.regenerateOne(group);
  assert.equal(calls, 2);
  assert.equal(group.versions.length, 3);
  assert.equal(group.selected, 0);
  assert.equal(other.versions.length, 1);
  assert.equal(c.state.lastGenerationData.get('texts'), 'first\nsecond');
  c.fetch = async () => { throw new Error('offline'); };
  await c.regenerateOne(group);
  assert.equal(group.versions.length, 3);
  assert.equal(c.state.generationInProgress, false);
});

test('configured retries run sequentially and preserve partial success', async () => {
  const c = harness();
  c.state.regenerationCount = 3;
  const group = {index: 1, input: 'hello', selected: 0, versions: [{number: 1, item: {}}]};
  c.state.resultGroups = [group];
  let calls = 0;
  c.fetch = async () => {
    calls++;
    return {ok: true, payload: {items: [{index: 1}], output_dir: 'out'}};
  };
  await c.regenerateOne(group);
  assert.equal(calls, 3);
  assert.equal(group.versions.length, 4);
  assert.equal(group.selected, 0);
  calls = 0;
  c.fetch = async () => {
    if (++calls === 2) throw new Error('offline');
    return {ok: true, payload: {items: [{index: 1}], output_dir: 'out'}};
  };
  await c.regenerateOne(group);
  assert.equal(calls, 2);
  assert.equal(group.versions.length, 5);
  assert.equal(c.state.generationInProgress, false);
});

test('scene retries freeze the selected delivery for every attempt', async () => {
  const c = harness();
  c.state.regenerationCount = 3;
  c.state.lastGenerationData.set('mode', 'scene_dubbing');
  const group = {index: 2, input: 'Ow!', selected: 1, versions: [
    {number: 1, item: {text: 'Ow!'}, analysis: {instruction: 'old'}},
    {number: 2, item: {text: 'Ow!'}, analysis: {instruction: 'selected delivery'}},
  ]};
  c.state.resultGroups = [group];
  let calls = 0;
  c.fetch = async (_, options) => {
    calls++;
    assert.deepEqual(JSON.parse(options.body.get('scene_analyses')), [{text: 'Ow!', instruction: 'selected delivery'}]);
    return {ok: true, payload: {items: [{index: 1, text: 'Ow!'}], emotion_analyses: [{instruction: 'selected delivery'}]}};
  };
  await c.regenerateOne(group);
  assert.equal(calls, 3);
  assert.equal(group.versions.length, 5);
  assert.equal(c.state.lastGenerationData.has('scene_analyses'), false);
});

test('settings default to three and validate stored counts', () => {
  for (const [stored, expected] of [[null, 3], ['5', 5], ['0', 3], ['21', 3], ['1.5', 3], ['bad', 3]]) {
    const storage = {getItem: key => key === 'tts-regeneration-count' ? stored : null};
    assert.equal(loadPreferences(storage).count, expected);
  }
  assert.equal(loadPreferences({getItem() { throw new Error('denied'); }}).count, 3);
});

test('retaining choices submits exact discard IDs and only prunes after success', async () => {
  const c = harness();
  const group = {selected: 1, versions: ['a', 'b', 'c'].map(candidate_id => ({item: {candidate_id}}))};
  c.state.resultGroups = [group];
  c.fetch = async (url, options) => {
    assert.equal(url, '/api/results/retain');
    assert.deepEqual(JSON.parse(options.body), {groups: [{selected: 'b', discard: ['a', 'c']}]});
    return {ok: false, payload: {detail: 'failed'}};
  };
  await c.retainSelectedCandidates();
  assert.equal(group.versions.length, 3);
  c.fetch = async () => ({ok: true, payload: {removed: 2}});
  await c.retainSelectedCandidates();
  assert.equal(group.versions.length, 1);
  assert.equal(group.versions[0].item.candidate_id, 'b');
  assert.equal(group.selected, 0);
  assert.equal(c.state.generationInProgress, false);
});

test('retry stays in the original batch after replacing the first line', async () => {
  const c = harness();
  const data = new FormData();
  data.set('texts', 'first');
  c.fetch = async () => ({ok: true, payload: {
    items: [{index: 1, candidate_id: 'original'}], output_dir: 'original-dir',
  }});
  await c.generateAudio(data);
  c.state.resultGroups[0].versions[0].item.candidate_id = 'replacement';
  let retry;
  c.fetch = async (_, options) => {
    retry = options.body;
    return {ok: true, payload: {items: [{index: 1}]}};
  };
  await c.retryBatch();
  assert.equal(retry.get('batch_candidate'), 'original');
  assert.equal(retry.get('batch_lines'), '[1]');
});
