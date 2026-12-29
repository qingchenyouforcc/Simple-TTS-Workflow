import { node } from "../recordings/controls.js";
import { createAutoRetry, repeatedDifference } from "./auto-retry.js";

const labels = { pass: "通过", check: "需复听", error: "异常", unavailable: "未完成" };
const actionLabels = { accept: "可采用", listen: "人工复听，暂不补录", retry: "建议补录", retry_review: "重试初审" };
const get = id => document.getElementById(id);
const pending = item => item.review && (item.decision || item.review.status) !== "pass";
export const needsReview = group => group.selected == null
  ? group.versions.some(v => pending(v.item)) : Boolean(pending(group.versions[group.selected].item));

export function showReview(card, group, decide, listening = group.selected) {
  const item = group.versions[listening].item;
  const report = item.review;
  const best = recommendation(group);
  const box = card.querySelector(".review-detail");
  box.replaceChildren();
  if (report) {
    const score = report.score == null ? "" : " · 匹配 " + report.score + "%";
    const acoustic = report.score == null && ["语气词", "笑声"].includes(report.category);
    const label = acoustic && report.status === "pass" ? "声学检查通过" : labels[report.status];
    const tone = report.speaker?.similarity;
    const repeated = report.action === "retry" && listening === group.versions.length - 1
      && repeatedDifference(group.versions.map(v => v.item));
    const advice = repeated ? "连续相同文字差异，暂停补录" : actionLabels[report.action];
    box.append(node("summary", [item.decision && "人工" + labels[item.decision], label + score,
      !item.decision && report.status !== "pass" && advice,
      report.category, tone != null && "音色 " + tone.toFixed(3), ...report.issues].filter(Boolean).join(" · "), item.decision || report.status));
    if (report.speaker?.note) box.append(node("p", report.speaker.note));
    if (report.voiced_seconds != null) {
      box.append(node("p", "有效发声约 " + report.voiced_seconds + " 秒 · 总时长 " + report.seconds + " 秒"));
    }
    if (report.transcript) box.append(node("p", "识别文本 · " + report.transcript));
    const actions = node("div", "", "review-actions");
    for (const marker of report.markers || []) {
      const button = node("button", "▶ " + marker.label + " ≈ " + marker.time + "s");
      button.onclick = () => playSegment(card.querySelector("audio"), marker.time);
      actions.append(button);
    }
    for (const [value, title] of [["pass","人工通过"], ["error","标记异常"]]) {
      const button = node("button", item.decision === value ? "撤销" + title : title);
      button.onclick = () => {
        item.decision = item.decision === value ? null : value;
        decide(item);
      };
      actions.append(button);
    }
    box.append(actions);
  }
  box.hidden = !report;
  card.querySelectorAll(".take-choices [aria-pressed]").forEach((button, i) => {
    const { number, item } = group.versions[i];
    button.textContent = (i === listening && i !== group.selected ? "试听 " : "版本 ") + number
      + (i === group.selected ? (group.manualSelection ? " · 已锁定" : " · 已选") : "")
      + (item.review ? " · " + labels[item.decision || item.review.status] : "")
      + (best === i ? " · 推荐" : "");
  });
}

export function createReview(groups, refresh, save, retryOptions) {
  const auto = get("review-auto");
  const run = get("review-run");
  const retryReview = get("review-retry");
  const summary = get("review-summary");
  const items = () => groups().flatMap(group => group.versions.map(v => v.item));
  const queue = new Set();
  const retry = createAutoRetry(retryOptions, () => {
    // Refresh stored pre-policy failures once, without reinterpreting translated messages.
    for (const group of groups()) {
      if (!retry.includes(group) || group.manualSelection) continue;
      for (const {item} of group.versions) {
        if (!item.decision && !item.review?.action && ["check","error"].includes(item.review?.status)) {
          queue.add(item);
        }
      }
    }
    return start();
  }, recommendation);
  let running = false;
  try { auto.ariaPressed = String(localStorage.getItem("auto-review") === "true"); }
  catch { auto.ariaPressed = "false"; }

  function update() {
    const all = items();
    const done = all.filter(item => item.review);
    const count = done.filter(pending).length;
    const unavailable = done.filter(item => item.review.status === "unavailable").length;
    retryReview.hidden = !unavailable;
    retryReview.disabled = running;
    retryReview.textContent = "重试未完成初审 (" + unavailable + ")";
    run.disabled = !running && !all.length;
    run.textContent = running ? "停止初审" : "初审全部版本";
    summary.textContent = (running ? (retry.active ? "自动处理中 · " : "CPU 初审中 · ") : "") + (done.length || running
      ? "全部版本 · 通过 " + (done.length - count) + " · 需复听 " + count + " · 待审 " + (all.length - done.length)
      : "本机 CPU 识别及音色匹配 · 首次下载约 267 MB");
  }

  function pendingItem() {
    for (const group of groups()) {
      const checkNew = auto.ariaPressed === "true" || retry.includes(group);
      const version = group.versions.find(({item}) => queue.has(item) || (checkNew && !item.review));
      if (version) return version.item;
    }
  }

  async function start(force = false) {
    if (running) return;
    running = true;
    if (force) items().forEach(item => queue.add(item));
    update();
    const sources = new Set();
    try {
      while (true) {
        const item = pendingItem();
        if (!item) {
          const target = retry.next(groups());
          if (!target) break;
          await retry.generate(target);
          continue;
        }
        queue.delete(item);
        const source = groups()[0]?.agentId;
        sources.add(source);
        try {
          const response = await fetch("/api/results/review", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({candidate_id: item.candidate_id, text: item.text}),
          });
          if (!response.ok) throw new Error();
          item.review = await response.json();
        } catch {
          item.review = {status: "unavailable", action: "retry_review", issues: ["请求失败，请重试"]};
        }
        if (groups()[0]?.agentId !== source) continue;
        refresh(item);
        update();
        if (item.review.status === "unavailable") {
          if (retry.active) retry.stop("初审未完成，已停止自动重生成。请检查初审详情后重试。");
          break;
        }
      }
    } finally {
      queue.clear();
      running = false;
      update();
      if (sources.size) save(sources);
    }
  }

  function setAuto(enabled) {
    auto.ariaPressed = String(enabled);
    try { localStorage.setItem("auto-review", auto.ariaPressed); }
    catch { /* This session can still run checks without persistent preferences. */ }
  }
  auto.onclick = () => {
    setAuto(auto.ariaPressed !== "true");
    if (auto.ariaPressed === "true") return start();
    if (!retry.active) queue.clear();
  };
  retryReview.onclick = () => {
    for (const item of items()) if (item.review?.status === "unavailable") queue.add(item);
    return start();
  };
  run.onclick = () => {
    if (!running) return start(true);
    queue.clear();
    if (retry.active) retry.stop();
    setAuto(false);
  };
  function render() {
    update();
    if (!running && (retry.active || pendingItem())) return start();
  }
  render.stopRetry = () => retry.stop();
  return render;
}
export function recommendation(group) {
  const versions = group.versions;
  if (versions.length < 2 || versions.some(v => !v.item.review || v.item.review.status === "unavailable")) return -1;
  const eligible = versions.map((v, i) => i).filter(i => {
    const item = versions[i].item;
    return item.decision === "pass" || (!item.decision && item.review.status === "pass");
  });
  if (!eligible.length) return -1;
  if (eligible.length === 1) return eligible[0];
  const accepted = eligible.filter(i => versions[i].item.decision === "pass");
  if (accepted.length === 1) return accepted[0];
  const pool = accepted.length ? accepted : eligible;
  const score = i => versions[i].item.review.speaker?.similarity;
  if (!pool.every(i => Number.isFinite(score(i)))) return -1;
  pool.sort((a,b) => score(b) - score(a));
  return score(pool[0]) - score(pool[1]) >= 0.03 ? pool[0] : -1;
}

export function exportReport(groups) {
  const rows = [["角色","台词序号","版本","文件名","选中","推荐","原文","类型","初审","人工确认","文字匹配度","音色相似度","音色备注","总秒数","发声秒数","转写","问题","估算位置","单版建议","问题代码"]];
  for (const group of groups) {
    const best = recommendation(group);
    group.versions.forEach(({item, number}, i) => {
      const r = item.review || {};
      rows.push([group.role, group.index, number, item.filename, group.selected === i ? "是" : "",
        best === i ? "是" : "", item.text, r.category, labels[r.status] || "待审", labels[item.decision],
        r.score, r.speaker?.similarity, r.speaker?.note, r.seconds, r.voiced_seconds, r.transcript,
        r.issues?.join(" / "), r.markers?.map(m => m.label + " " + m.time + "s").join(" / "),
        actionLabels[r.action], r.findings?.map(f => f.code).join(" / ")]);
    });
  }
  function cell(value) {
    let text = String(value ?? "");
    if (typeof value === "string" && /^\s*[=+@-]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"','""') + '"';
  }
  const text = rows.map(row => row.map(cell).join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\uFEFF", text], {type:"text/csv;charset=utf-8"}));
  link.download = "初审报告.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

function playSegment(audio, time) {
  audio.pause();
  audio.currentTime = Math.max(0, time - 1.2);
  function stop() {
    if (audio.currentTime >= time + 1.5) audio.pause();
  }
  const cleanup = () => audio.removeEventListener("timeupdate", stop);
  audio.addEventListener("timeupdate", stop);
  audio.addEventListener("pause", cleanup, {once:true});
  audio.play().catch(cleanup);
}
