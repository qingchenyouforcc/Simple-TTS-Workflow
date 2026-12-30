import { replay } from "./replay.js";
import { labelTake } from "../script/roles.js";
import { parseResponse } from "../shared/api.js";
import { resultStorage, restoreSnapshot, snapshotResults } from "./storage.js";

function generationHint(data, appending) {
  if (data.get("mode") === "scene_dubbing") {
    return appending
      ? "正在沿用选中版本的情绪指令重新配音，不再进行情绪分析。"
      : data.get("scene_dubbing_mode") === "assisted"
      ? "Qwen3.5 正在根据描述与关键词生成情绪指令，随后将由 VoxCPM2 完成配音。首次使用需要下载模型，请保持页面开启。"
      : "Qwen3.5 正在自识别每行文本的情绪，随后将由 VoxCPM2 生成音频。首次使用需要下载模型，请保持页面开启。";
  } else {
    return data.get("mode") === "gpt_sovits_v2"
      ? "正在本机生成音频。首次使用需要下载 V2 权重和语言资源，请保持页面开启。"
      : "模型正在准备并生成音频。首次使用可能还需要下载权重，请保持页面开启。";
  }
}

export function splitInputs(data) {
  const texts = String(data.get("texts") || "").replace(/\r\n?/g, "\n").trim();
  if (data.get("mode") === "scene_dubbing" && data.get("scene_dubbing_mode") === "assisted") {
    return texts.split(/\n(?:[ \t]*\n)+/);
  }
  return texts.split("\n").map((line) => line.trim()).filter(Boolean);
}

export function createGeneration({
  direct, getRoles = () => [], linked, storage = resultStorage, onDirty, request = fetch, onChange, onBusy, onStatus: setResultState, notify: showToast,
}) {
  const state = {
    resultGroups: [], lastGenerationData: null, generationInProgress: false,
    restoringResults: false, regenerationCount: 3,
  };

  // Role identity links each draft to its own takes, even when voices are shared.
  const batches = new WeakMap();
  const plain = {};
  let workspace = plain;

  // Results can browse other roles without changing the draft or monitor.
  function availableBatches() {
    const keys = new Set([plain, ...getRoles(), workspace]);
    return Array.from(keys, key => key === workspace ? state : batches.get(key))
      .filter(batch => batch?.resultGroups.length);
  }

  function owner(group) {
    if (!group) return state;
    return availableBatches().find(batch => batch.resultGroups.includes(group)) || linked?.owner(group);
  }

  function switchWorkspace(role) {
    const next = role || plain;
    if (next === workspace || state.generationInProgress || state.restoringResults) return;
    batches.set(workspace, {
      resultGroups: state.resultGroups,
      lastGenerationData: state.lastGenerationData,
    });
    workspace = next;
    const batch = batches.get(next);
    state.resultGroups = batch?.resultGroups || [];
    state.lastGenerationData = batch?.lastGenerationData || null;
    onChange(state.resultGroups);
    setResultState("idle", state.resultGroups.length ? "已载入当前结果" : "等待生成");
  }

  function setLoading(value, batch) {
    state.generationInProgress = value;
    onBusy(value, batch);
  }

  function captureBatches(roles) {
    return [plain, ...roles].map(key => {
      const batch = key === workspace ? state : batches.get(key);
      return batch?.resultGroups.length ? snapshotResults(batch) : null;
    });
  }

  async function restoreBatches(roles, saved) {
    const [ordinary, ...recordings] = await Promise.all(saved.map(restoreSnapshot));
    roles.forEach((role, index) => {
      if (recordings[index]) batches.set(role, recordings[index]);
    });
    if (ordinary) Object.assign(state, ordinary);
    onChange(state.resultGroups);
  }

  function changed(group, batch = owner(group)) {
    if (batch?.agentId) return linked.changed(batch, group);
    onChange(state.resultGroups, group);
    if (onDirty) return onDirty();
    storage.save(snapshotResults(state)).catch(() => showToast("本地保存失败，请先下载需要的音频。"));
  }

  async function restore(snapshot) {
    state.restoringResults = true;
    onBusy(true);
    try {
      const saved = await restoreSnapshot(snapshot ?? await storage.load());
      if (!saved) return;
      Object.assign(state, saved);
      onChange(state.resultGroups);
      setResultState("success", "已恢复上次结果");
    } catch {
      showToast("无法读取本地结果记录，磁盘上的音频文件不受影响。");
    } finally {
      state.restoringResults = false;
      onBusy(false);
    }
  }

  function select(group, index, lock = true) {
    if (state.generationInProgress || state.restoringResults || !owner(group) || !group.versions[index]) return;
    group.selected = index;
    group.manualSelection = lock;
    changed(group);
  }

  function clear(group, scope) {
    const batch = owner(group);
    if (!batch) return;
    if (state.generationInProgress || state.restoringResults) return;
    if (batch.agentId) linked.clear(batch, scope || batch.resultGroups);
    else {
      batch.lastGenerationData = null;
      batch.resultGroups = [];
    }
    changed(undefined, batch);
    setResultState("idle", "等待生成");
  }

  async function runRole(data, role, groups = null) {
    const appending = Boolean(groups);
    if (role) data.set("role_name", role);
    const response = await request("/api/generate", {
      method: "POST",
      body: appending ? regenerationData(data, groups) : data,
    });
    const payload = await parseResponse(response);
    if (!response.ok) {
      throw new Error(payload.detail || "生成失败，请检查输入后重试。");
    }

    if (!payload.items?.length) throw new Error("服务器没有返回音频，已保留上次结果。");
    const analysesByIndex = new Map(
      (payload.emotion_analyses || []).map((analysis) => [analysis.index, analysis]),
    );
    if (appending && payload.items.length !== groups.length) {
      throw new Error("返回的音频条数与本次结果不一致，请重试。");
    }
    if (!appending) {
      if (payload.items[0]?.candidate_id) data.set("batch_candidate", payload.items[0].candidate_id);
      const inputs = splitInputs(data);
      groups = payload.items.map((item, index) => ({
        index: item.index, role, input: inputs[index], versions: [], selected: 0,
      }));
    }
    payload.items.forEach((item, index) => {
      const group = groups[index];
      group.versions.push({ item: labelTake(item, group.role), analysis: analysesByIndex.get(item.index), outputDir: payload.output_dir, number: (group.versions.at(-1)?.number || 0) + 1 });
    });
    return { batch: { resultGroups: groups, lastGenerationData: data }, outputBatch: payload.output_batch };
  }

  async function generateAll(jobs) {
    if (!jobs.length || state.restoringResults || state.generationInProgress) return;
    setLoading(true);
    const errors = [];
    let outputBatch;
    let count = 0;
    try {
      if (direct) {
        setResultState("loading", "正在准备剧本", "请保持页面开启");
        await direct(jobs);
      }
      for (const [index, { role, data, scriptIndices }] of jobs.entries()) {
        setResultState("loading", (index + 1) + "/" + jobs.length + " · 正在生成 " + role.name,
          "请保持页面开启", { processed: index, total: jobs.length });
        try {
          if (outputBatch) data.set("output_batch", outputBatch);
          const result = await runRole(data, role.name);
          outputBatch ||= result.outputBatch;
          if (scriptIndices) result.batch.resultGroups.forEach((group, i) => {
            group.scriptIndex = scriptIndices[i];
            group.scriptBatch = outputBatch;
          });
          batches.set(role, result.batch);
          count += result.batch.resultGroups.length;
          if (workspace === role) {
            Object.assign(state, result.batch);
            changed();
          } else changed();
        } catch (error) {
          errors.push(role.name + " · " + error.message);
        }
      }
      const label = (jobs.length - errors.length) + "/" + jobs.length + " 个角色完成，共 " + count + " 条音频";
      setResultState(errors.length ? "error" : "success", label, errors.join("\n"));
      showToast(label + (errors.length ? "，请检查失败角色" : "，可在输出库查看"));
    } catch (error) {
      setResultState("error", "剧本分析失败", error.message);
    } finally {
      setLoading(false);
    }
  }

  async function generateAudio(data, role = "", target = state) {
    if (state.restoringResults || state.generationInProgress) {
      return;
    }
    const appending = data === target.lastGenerationData && target.resultGroups.length > 0;
    setLoading(true);
    setResultState("loading", "正在生成", generationHint(data, appending));

    try {
      if (direct && !appending) await direct([{ role: workspace === plain ? null : workspace, data }]);
      const { batch } = await runRole(data, role, appending ? target.resultGroups : null);
      Object.assign(target, batch);
      changed();
      setResultState("success", "生成完成");
      showToast("已生成 " + target.resultGroups.length + " 个音频");
    } catch (error) {
      setResultState("error", "生成失败", error.message || "生成失败，请稍后重试。");
    } finally {
      setLoading(false);
    }
  }

  function regenerateOne(group) {
    return regenerateTakes(group, Array(state.regenerationCount).fill(group));
  }

  async function regenerateTakes(group, targets, { wholeGroup, automatic } = {}) {
    const batch = owner(group);
    if (state.restoringResults || state.generationInProgress || !batch) return;
    if (!batch.lastGenerationData && !batch.agentId) return;
    if (!targets.length || targets.some(g => !batch.resultGroups.includes(g))) return;
    const count = targets.length;
    let completed = 0;
    setLoading(true, batch);
    try {
      let requestData;
      if (batch.lastGenerationData) {
        requestData = regenerationData(batch.lastGenerationData, [group]);
        requestData.set("texts", group.input);
      }
      for (const target of targets) {
        setResultState("loading", "第 " + target.index + " 条 · 正在生成 " + (completed + 1) + "/" + count,
          undefined, { processed: completed, total: count });
        const response = requestData
          ? await request("/api/generate", { method: "POST", body: requestData })
          : await replay(request, target);
        const payload = await parseResponse(response);
        if (!response.ok) throw new Error(payload.detail || "重新生成失败，请重试。");
        if (payload.items?.length !== 1) throw new Error("服务器未返回单条音频，请重试。");
        const item = labelTake(payload.items[0], target.role);
        if (batch.agentId) item.downloadName = String(target.index).padStart(2, "0") + "_" + item.downloadName;
        target.versions.push({ item, analysis: payload.emotion_analyses?.[0] || target.versions[target.selected].analysis,
          outputDir: payload.output_dir, number: target.versions.at(-1).number + 1 });
        completed += 1;
        changed(target, batch);
      }
      setResultState("success", "新版本已生成");
      if (!automatic) showToast((wholeGroup ? "本组" : "第 " + group.index + " 条") + "已新增 " + completed + " 个版本，可切换试听后选择");
      return true;
    } catch (error) {
      setResultState("error", "重新生成失败");
      showToast("已生成 " + completed + "/" + count + " 个版本，已有版本已保留。" + (error.message || "请稍后重试"));
    } finally {
      setLoading(false);
    }
  }

  function regenerationData(data, groups) {
    const copy = new FormData();
    for (const [key, value] of data.entries()) copy.append(key, value);
    const anchor = data.get("batch_candidate") || owner(groups[0])?.resultGroups[0]?.versions[0]?.item?.candidate_id;
    if (anchor) {
      copy.set("batch_candidate", anchor);
      copy.set("batch_lines", JSON.stringify(groups.map(group => group.index)));
    }
    copy.delete("scene_analyses");
    if (data.get("mode") === "scene_dubbing") {
      const analyses = groups.map((group) => {
        const version = group.versions[group.selected];
        if (!version.analysis?.instruction) throw new Error("选中版本缺少情绪指令，请重新创作此条音频。");
        return { text: version.item.text, instruction: version.analysis.instruction };
      });
      copy.set("scene_analyses", JSON.stringify(analyses));
    }
    return copy;
  }

  async function retainSelectedCandidates(group, scope) {
    const batch = owner(group);
    if (!batch) return;
    if (state.restoringResults || state.generationInProgress) return;
    const targets = scope || batch.resultGroups;
    if (targets.some(g => !batch.resultGroups.includes(g))) return;
    const groups = targets.filter((group) => group.versions.length > 1).map((group) => ({
      selected: group.versions[group.selected].item.candidate_id,
      discard: group.versions.filter((_, index) => index !== group.selected).map((version) => version.item.candidate_id),
    }));
    if (!groups.length) return;
    if (groups.some((group) => !group.selected || group.discard.some((id) => !id))) {
      showToast("部分版本不支持文件清理，请重新生成后重试");
      return;
    }
    setLoading(true, batch);
    setResultState("loading", "正在保留选中版本");
    try {
      const response = await request("/api/results/retain", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ groups }),
      });
      const payload = await parseResponse(response);
      if (!response.ok) throw new Error(payload.detail || "清理失败，请重试。");
      for (const group of targets) {
        group.versions = [group.versions[group.selected]];
        group.selected = 0;
      }
      const anchor = batch.resultGroups[0]?.versions[0]?.item.candidate_id;
      if (anchor) batch.lastGenerationData?.set("batch_candidate", anchor);
      changed(undefined, batch);
      setResultState("success", "已保留选中版本");
      showToast("已删除 " + payload.removed + " 个未选中的候选音频");
    } catch (error) {
      setResultState("error", "清理失败");
      showToast(error.message || "清理失败，请重试");
    } finally {
      setLoading(false);
    }
  }


  function retryBatch(group, scope) {
    const batch = owner(group);
    if (batch?.agentId) return regenerateTakes(group, scope || [...batch.resultGroups], {wholeGroup: true});
    if (batch?.lastGenerationData) return generateAudio(batch.lastGenerationData, "", batch);
  }

  return {
    regenerateOnce(group) { return regenerateTakes(group, [group], {automatic: true}); },
    refreshResults() { onChange(state.resultGroups); },
    applyRecommendations(choices) {
      if (state.generationInProgress || state.restoringResults) return;
      for (const [group, index] of choices) {
        if (!group.manualSelection && group.versions[index]) group.selected = index;
      }
      changed(undefined, owner(choices[0]?.[0]));
    },
    state, availableBatches, restore, captureBatches, restoreBatches, select, clear, switchWorkspace, generateAll, generateAudio, regenerateOne, retainSelectedCandidates, retryBatch,
    setCount(count) { state.regenerationCount = count; },
    get busy() { return state.generationInProgress || state.restoringResults; },
  };
}
