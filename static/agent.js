import { node, replaceTracks, track } from "./recordings/controls.js";
import { labelTake } from "./script/roles.js";
import { modeMeta } from "./studio/modes.js";

const labels = {
  draft: "待确认", queued: "排队中", running: "配音中", cancelling: "正在停止",
  completed: "已完成", failed: "生成失败", cancelled: "已取消",
};
const active = job => ["running", "cancelling"].includes(job.status);
const get = id => document.getElementById("agent-" + id);

async function api(path, method = "GET") {
  const response = await fetch("/api/agent/v1/" + path, {
    method, headers: {"X-Studio-Agent": "1"}, cache: "no-store", signal: AbortSignal.timeout(8000),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "无法读取任务");
  return data;
}

export function bindAgent(notify, openLibrary, results) {
  const panel = get("view");
  const list = get("list");
  const lines = get("lines");
  const badge = get("badge");
  const sync = get("sync");
  let jobs = [];
  let pinned = "";
  let shown;
  let timer, polling = false, again = false;
  let initialized = false;

  async function example() {
    if (get("example").textContent) return;
    const catalog = await api("catalog");
    const source = catalog.characters.length ? {character: catalog.characters[0].name}
      : catalog.voices.length ? {voice: catalog.voices[0]}
      : catalog.v2.length ? {v2: catalog.v2[0]} : {character: "请先在角色页保存角色"};
    const body = {title: "试音", start: false, lines: [{...source, text: "你好，欢迎来到配音工作台。"}]};
    get("example").textContent = [
      "POST " + location.origin + "/api/agent/v1/jobs",
      "X-Studio-Agent: 1", "Content-Type: application/json", "", JSON.stringify(body, null, 2),
    ].join("\n");
  }
  get("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(get("example").textContent); notify("已复制请求示例"); }
    catch { notify("请手动复制请求示例"); }
  };

  function renderList(selected) {
    const buttons = new Map(Array.from(list.children, b => [b.dataset.id, b]));
    for (const [i, job] of jobs.entries()) {
      let button = buttons.get(job.id);
      if (!button) {
        button = node("button");
        button.dataset.id = job.id;
        button.append(node("strong", job.title), node("small"));
        button.onclick = () => { pinned = job.id; refresh(); };
        list.insertBefore(button, list.children[i] || null);
      }
      buttons.delete(job.id);
      button.setAttribute("aria-pressed", String(job.id === selected.id));
      button.lastChild.textContent = labels[job.status] + " · " + job.completed + "/" + job.total +
        " · " + new Date(job.created_at).toLocaleTimeString("zh-CN", {hour12:false});
    }
    for (const button of buttons.values()) button.remove();
    get("count").textContent = jobs.length;
  }

  function pending(line) {
    const row = node("div", "", "recording pending");
    const copy = node("div", "", "recording-copy");
    const meta = node("div", "", "track-meta");
    meta.append(node("b", line.role), node("span", modeMeta[line.mode]?.title || line.mode));
    if (line.instruction || line.style) meta.append(node("span", line.instruction || line.style));
    copy.append(node("strong", line.text), meta);
    row.append(node("span", String(line.index).padStart(2, "0"), "track-index"), copy, node("span", "", "track-player"));
    return row;
  }

  function renderJob(job) {
    if (shown?.id !== job.id) {
      replaceTracks(lines, job.lines.map(pending));
      get("title").textContent = job.title;
    }
    // Do not replace existing players on progress updates or when a new section arrives.
    const offset = shown?.id === job.id ? shown.items.length : 0;
    for (const item of job.items) {
      const selected = results?.selected?.(job.id, item.index) || labelTake(item, item.role);
      if (item.index <= offset && lines.children[item.index - 1].dataset.url === selected.url) continue;
      const row = track(selected, item.index, notify);
      row.dataset.url = selected.url;
      const line = job.lines[item.index - 1];
      row.querySelector(".track-meta").append(node("span", modeMeta[line.mode]?.title || line.mode));
      if (line.instruction || line.style) row.querySelector(".track-meta").append(node("span", line.instruction || line.style));
      lines.children[item.index - 1].replaceWith(row);
    }
    if (shown?.id !== job.id || shown.status !== job.status || offset !== job.completed) {
      for (let i = job.completed; i < job.total; i++) {
        const row = lines.children[i];
        const current = active(job) && i === job.completed;
        row.classList.toggle("current", current);
        row.lastChild.textContent = current || !active(job) && job.status !== "queued" ? labels[job.status] : "等待中";
      }
    }
    shown = job;
    get("state").textContent = [labels[job.status], job.completed + "/" + job.total + " 句", job.stage,
      job.status === "cancelling" ? "当前分段结束后停止" : ""].filter(Boolean).join(" · ");
    get("progress").value = job.progress;
    get("error").hidden = !job.error;
    get("error").textContent = job.error;
    get("start").hidden = job.status !== "draft";
    get("cancel").hidden = !["draft", "queued", "running"].includes(job.status);
    get("library").hidden = !job.output_batch;
    get("results").hidden = !job.completed;
    get("results").onclick = () => results.open(job);
    get("library").onclick = () => openLibrary(job.output_batch);
    get("download").hidden = !job.archive_url || active(job);
    if (job.archive_url) get("download").href = job.archive_url;
  }

  async function refresh() {
    clearTimeout(timer);
    if (polling) { again = true; return; }
    polling = true;
    let delay = 3000;
    try {
      const previous = jobs;
      jobs = (await api("jobs")).jobs;
      const running = jobs.find(active);
      const waiting = jobs.filter(job => job.status === "queued" || job.status === "draft").length;
      badge.hidden = !running && !waiting;
      badge.textContent = running ? Math.floor(running.progress * 100) + "%" : String(waiting);
      if (initialized && jobs.length && jobs[0].id !== previous[0]?.id) {
        if (panel.hidden) notify("Agent · " + jobs[0].title + " · " + labels[jobs[0].status]);
        if (!lines.querySelector(".playing")) pinned = "";
      }
      if (panel.hidden && initialized) {
        const finished = jobs.find(job => ["completed", "failed"].includes(job.status) &&
          previous.some(old => old.id === job.id && old.status !== job.status));
        if (finished) notify("Agent · " + finished.title + " · " + labels[finished.status]);
      }
      initialized = true;
      delay = running || !panel.hidden ? 1000 : 3000;
      const recorded = jobs.filter(job => job.completed > 0);
      // Catch up one batch per poll, newest first, even with the Agent tab hidden.
      const missing = results && recorded.find(results.needs);
      let detail;
      if (missing) {
        detail = await api("jobs/" + missing.id);
        results.sync(detail, missing === recorded[0]);
      }
      if (!panel.hidden) {
        get("empty").hidden = Boolean(jobs.length);
        get("grid").hidden = !jobs.length;
        if (!jobs.length) await example();
        else {
          const selected = jobs.find(job => job.id === pinned) || running || jobs[0];
          renderList(selected);
          if (shown?.id !== selected.id || shown.completed !== selected.completed) {
            if (detail?.id !== selected.id) detail = await api("jobs/" + selected.id);
            if (!again) renderJob(detail);
          } else renderJob({...shown, ...selected});
        }
      }
      sync.textContent = "本机已连接";
      sync.classList.remove("offline");
    } catch (error) {
      sync.textContent = "连接异常，正在重试";
      sync.classList.add("offline");
      badge.hidden = false;
      badge.textContent = "!";
      delay = 5000;
    } finally {
      polling = false;
      timer = setTimeout(refresh, again ? 0 : delay);
      again = false;
    }
  }

  for (const action of ["start", "cancel"]) {
    const button = get(action);
    button.onclick = async () => {
      const id = shown.id;
      button.disabled = true;
      try { await api("jobs/" + id + "/" + action, "POST"); }
      catch (error) { notify(error.message); }
      finally { button.disabled = false; refresh(); }
    };
  }
  new MutationObserver(() => {
    if (!panel.hidden) { pinned = ""; refresh(); }
  }).observe(panel, {attributeFilter:["hidden"]});
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  refresh();
}
