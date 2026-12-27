import { showView } from "../shared/navigation.js";
import { createReview, needsReview, showReview, recommendation, exportReport } from "./review.js";
import { batchId, focusTrack, matches, node, replaceTracks, roleKey, roleTabs, track } from "../recordings/controls.js";

const get = id => document.getElementById(id);
const selected = group => group.versions[group.selected];

export function createResults({ select, applyRecommendations, regenerateOnce, regenerateOne, regenerate, clear, retain, showToast, openLibrary, saveReviews }) {
  const list = get("result-list");
  const search = get("result-search");
  const multiple = get("result-multiple");
  const tabs = roleTabs(get("result-roles"), draw);
  const empty = get("empty-results");
  const locate = get("locate-output");
  const actions = [get("regenerate-button"), get("retain-candidates"), get("clear-results")];
  let batches = [];
  let busy = false;
  let count = 3;
  const filter = get("review-filter");
  filter.onclick = () => { filter.ariaPressed = String(filter.ariaPressed !== "true"); draw(); };
  const groupsInWorkspace = () => batches.flatMap(batch => batch.resultGroups);
  const review = createReview(groupsInWorkspace, refreshReview, saveReviews, {
    busy: () => busy, regenerateOnce, applyRecommendations,
    captureScope() {
      const role = tabs.value;
      const query = search.value.trim().toLowerCase();
      const multi = multiple.ariaPressed === "true";
      const name = !role ? "全部角色" : role === "plain" ? "未分角色" : role.slice(5);
      return {
        label: [name, multi && "仅多版本", query && "搜索「" + query + "」"].filter(Boolean).join(" · "),
        matches: group => (!role || roleKey(group.role) === role)
          && (!multi || group.versions.length > 1)
          && (!query || group.versions.some(version => matches(version.item, query))),
      };
    },
  });
  function refreshReview(item) {
    if (filter.ariaPressed === "true") return draw();
    const i = visible.findIndex(group => group.versions.some(v => v.item === item));
    if (i >= 0) showReview(list.children[i], visible[i], decide);
  }
  function decide(item) {
    refreshReview(item);
    saveReviews(new Set([batches[0]?.agentId]));
    review();
  }
  get("review-export").onclick = () => exportReport(groupsInWorkspace());
  get("review-apply").onclick = () => {
    const choices = visible.map(group => [group, recommendation(group)])
      .filter(([g,i]) => i >= 0 && g.selected !== i && !g.manualSelection && selected(g).item.decision !== "pass");
    if (!choices.length) return showToast("当前列表没有可替换的推荐版本");
    if (confirm("将当前列表中的 " + choices.length + " 句切换到推荐版本，保留全部录音和人工选择。")) {
      applyRecommendations(choices);
    }
  };

  function row(group) {
    const { item, analysis } = selected(group);
    const card = track(item, group.index, showToast);
    const copy = card.querySelector(".recording-copy");
    copy.append(node("details", "", "review-detail"));
    if (analysis) {
      const details = node("details");
      details.append(node("summary", "配音指令"));
      for (const text of [analysis.description, analysis.keywords?.join("、"), analysis.instruction]) {
        if (text) details.append(node("p", text));
      }
      copy.append(details);
    }
    if (group.versions.length > 1) {
      const choices = node("div", "", "take-choices");
      for (const [index, version] of group.versions.entries()) {
        const button = node("button", "版本 " + version.number);
        button.setAttribute("aria-pressed", String(index === group.selected));
        button.disabled = busy;
        button.onclick = () => {
          if (index !== group.selected) select(group, index);
          const current = list.children[visible.indexOf(group)];
          current?.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
          current?.querySelector(".track-play").click();
        };
        choices.append(button);
      }
      copy.append(choices);
    }
    const tools = node("div", "", "track-actions");
    const retry = node("button", "↻ 重生成 ×" + count, "regenerate-one");
    retry.disabled = busy;
    retry.title = "沿用这句的音色与参数，新增 " + count + " 个版本";
    retry.onclick = () => regenerateOne(group);
    const jump = node("button", "↗");
    jump.title = "在输出库定位这组音频";
    jump.setAttribute("aria-label", jump.title);
    jump.onclick = () => openLibrary(batchId(item), roleKey(item.role), item.url);
    tools.append(retry, jump);
    card.append(tools);
    showReview(card, group, decide);
    return card;
  }

  let visible = [];
  function draw(changedGroup, append = false) {
    const groups = batches.flatMap(batch => batch.resultGroups);
    tabs.render(groups);
    const query = search.value.trim().toLowerCase();
    const scoped = groups.filter(group => tabs.includes(group));
    const versions = scoped.filter(group => group.versions.length > 1);
    multiple.hidden = !versions.length;
    if (!versions.length) multiple.ariaPressed = "false";
    const filtered = query || multiple.ariaPressed === "true" || filter.ariaPressed === "true";
    const next = scoped.filter(group => (multiple.ariaPressed !== "true" || group.versions.length > 1)
      && (filter.ariaPressed !== "true" || needsReview(group))
      && (!query || group.versions.some(version => matches(version.item, query))));
    const index = next.indexOf(changedGroup);
    if (index >= 0 && next.length === visible.length && next.every((group, i) => visible[i] === group)) {
      const old = list.children[index];
      old.querySelector("audio").pause();
      old.replaceWith(row(changedGroup));
    } else if (append && visible.every((group, i) => next[i] === group)) {
      // A new section can arrive while a previous line is playing.
      for (const group of next.slice(visible.length)) list.append(row(group));
    } else replaceTracks(list, next.map(row));
    visible = next;
    get("results-count").textContent = groups.length;
    get("results-count").hidden = !groups.length;
    const total = groups.reduce((sum, group) => sum + group.versions.length, 0);
    const source = batches[0]?.agentId ? "Agent · " + batches[0].title : "当前工作区 · " + batches.length + " 组";
    get("result-summary").textContent = groups.length
      ? source + " · " + groups.length + " 句台词 · " + total + " 个音频版本"
      : "工作台生成的音频会显示在这里。";
    get("result-count").textContent = groups.length ? "显示 " + visible.length + " / " + groups.length + " 句" : "";
    empty.hidden = busy || Boolean(next.length);
    empty.textContent = groups.length ? "没有匹配的台词，请调整筛选条件。" : "还没有生成内容，请先在工作台生成音频。";
    const ids = new Set(next.map(group => batchId(selected(group).item)));
    locate.textContent = ids.size === 1 ? "在输出库查看 ↗" : "打开输出库 ↗";
    locate.onclick = () => openLibrary(ids.size === 1 ? [...ids][0] : null, tabs.value);
    const first = scoped[0];
    const single = first && batches.some(batch => batch.agentId ? batch.agentId === first.agentId :
      batch.resultGroups[0] === first && batch.resultGroups.length === scoped.length);
    for (const action of actions) action.hidden = !single || Boolean(filtered);
    actions[1].hidden ||= !versions.length;
    const name = first?.agentId && !tabs.value ? batches[0].title : first?.role || "未分角色";
    const directory = first && !first.agentId && selected(first).outputDir;
    const copy = get("copy-result-directory");
    copy.hidden = !single || !(directory || first.agentId);
    copy.title = directory || "复制整批录音的输出目录";
    copy.onclick = async () => {
      try {
        let path = directory;
        if (!path) {
          const { batches } = await (await fetch("/api/outputs", {cache:"no-store"})).json();
          path = batches.find(batch => batch.id === batchId(selected(first).item))?.path;
        }
        if (!path) throw new Error();
        await navigator.clipboard.writeText(path);
        showToast("已复制输出目录");
      }
      catch { showToast("无法复制，请在输出库中查看目录"); }
    };
    actions[0].title = "为「" + name + "」的 " + scoped.length + " 句各新增一个版本";
    actions[0].onclick = () => regenerate(first, scoped);
    actions[1].onclick = () => {
      const discard = versions.reduce((sum, group) => sum + group.versions.length - 1, 0);
      if (confirm("将永久删除「" + name + "」未选中的 " + discard + " 个音频文件，确认继续？")) retain(first, scoped);
    };
    actions[2].onclick = () => {
      if (confirm("清空「" + name + "」的 " + scoped.length + " 句结果？磁盘文件会保留。")) clear(first, scoped);
    };
  }

  multiple.onclick = () => { multiple.ariaPressed = String(multiple.ariaPressed !== "true"); draw(); };
  search.oninput = () => draw();
  function resetFilters() {
    search.value = "";
    filter.ariaPressed = multiple.ariaPressed = "false";
    tabs.select("");
  }
  return {
    showAll() { resetFilters(); draw(); },
    locate(group) {
      search.value = "";
      filter.ariaPressed = "false";
      multiple.ariaPressed = "false";
      tabs.select(roleKey(group.role));
      draw();
      showView("results");
      focusTrack(list.children[visible.indexOf(group)]);
    },
    render(next, changedGroup, append) {
      if (batches[0]?.agentId !== next[0]?.agentId) {
        review.stopRetry();
        resetFilters();
      }
      batches = next;
      draw(changedGroup, append);
      review();
    },
    busy(value) {
      busy = value;
      // New takes are rendered before the generation lock is released.
      if (!busy) queueMicrotask(review);
      get("review-apply").disabled = busy;
      empty.hidden = busy || Boolean(visible.length);
      for (const control of [...actions, ...list.querySelectorAll(".regenerate-one, .take-choices button")]) control.disabled = busy;
    },
    status(state, label, detail) {
      const status = get("result-status");
      status.hidden = state === "idle";
      status.className = "result-status is-" + state;
      status.textContent = label;
      const message = get("message");
      message.hidden = !detail || detail === label;
      message.textContent = detail || "";
      message.classList.toggle("is-error", state === "error");
    },
    setCount(value) {
      if (value === count) return;
      count = value;
      draw();
    },
  };
}
