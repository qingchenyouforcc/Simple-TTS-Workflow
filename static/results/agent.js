import { labelTake } from "../script/roles.js";

// Keep Agent takes independent of role drafts and their FormData. The API
// publishes an ordered prefix after each section, including partial failures.
export function appendAgentTakes(batch, job, reopen = false) {
  const offset = batch.synced ?? batch.resultGroups.length;
  if (reopen && batch.hiddenGroups?.length) {
    batch.resultGroups.push(...batch.hiddenGroups);
    batch.hiddenGroups = [];
  }
  for (const item of job.items.slice(offset)) {
    const line = job.lines[item.index - 1];
    const instruction = line.instruction || line.style;
    const take = labelTake(item, item.role);
    take.downloadName = String(item.index).padStart(2, "0") + "_" + take.downloadName;
    batch.resultGroups.push({
      agentId: job.id, index: item.index, role: item.role, input: line.text, selected: 0,
      versions: [{ item: take, number: 1, analysis: instruction ? { instruction, description: line.description, keywords: line.keywords } : null }],
    });
  }
  batch.synced = Math.max(offset, job.items.length);
  if (reopen) batch.resultGroups.sort((a,b) => a.index - b.index);
}

export function agentResults(storage, render, notify) {
  let history = [];
  let active = "";
  const current = () => history.find(batch => batch.agentId === active);
  const ready = storage.load().then(saved => {
    if (!saved?.history?.length) return;
    ({ history, active } = saved);
    render();
  }).catch(() => notify("无法恢复 Agent 生成结果，可在 Agent 页重新打开任务。"));

  function save() {
    if (history.length) storage.save({history, active})
      .catch(() => notify("Agent 生成结果未能保存到浏览器，原录音仍在输出库。"));
  }

  function select(id, background = false, append = false) {
    active = id;
    render(undefined, background, append);
    save();
  }

  function sync(job, newest, open = false) {
    let batch = history.find(entry => entry.agentId === job.id);
    const follow = open || (!batch && newest);
    if (!batch) {
      batch = {agentId:job.id, title:job.title, created:job.created_at, resultGroups:[]};
      history.unshift(batch);
      history.sort((a,b) => (b.created || "").localeCompare(a.created || ""));
      history.length = Math.min(history.length, 50);
    }
    appendAgentTakes(batch, job, open);
    if (active && !current()) active = "";
    select(follow ? job.id : active, !follow && job.id !== active, !open);
  }

  return {
    ready, save, current, select, sync,
    history: () => history.filter(batch => batch.resultGroups.length),
    selected(id, index) {
      const batch = history.find(entry => entry.agentId === id);
      const group = batch?.resultGroups.find(g => g.index === index) || batch?.hiddenGroups?.find(g => g.index === index);
      return group?.versions[group.selected].item;
    },
    clear(batch, groups) {
      batch.synced ??= batch.resultGroups.length;
      batch.hiddenGroups = [...(batch.hiddenGroups || []), ...groups];
      batch.resultGroups = batch.resultGroups.filter(g => !groups.includes(g));
    },
    owner: group => history.find(batch => batch.resultGroups.includes(group)),
    changed(batch, group) {
      if (!batch.resultGroups.length && active === batch.agentId) active = "";
      render(group);
      save();
    },
    needs(job) {
      const batch = history.find(entry => entry.agentId === job.id);
      return !batch || job.completed > (batch.synced ?? batch.resultGroups.length);
    },
  };
}
