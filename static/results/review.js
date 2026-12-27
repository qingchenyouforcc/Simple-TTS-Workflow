import { node } from "../recordings/controls.js";

const labels = { pass: "通过", check: "需复听", error: "异常", unavailable: "未完成" };
const get = id => document.getElementById(id);
const pending = item => item.review && (item.decision || item.review.status) !== "pass";
export const needsReview = group => group.selected == null
  ? group.versions.some(v => pending(v.item)) : Boolean(pending(group.versions[group.selected].item));

export function showReview(card, group, decide) {
  const item = group.versions[group.selected].item;
  const report = item.review;
  const best = recommendation(group);
  const box = card.querySelector(".review-detail");
  box.replaceChildren();
  if (report) {
    const score = report.score == null ? "" : " · 匹配 " + report.score + "%";
    const acoustic = report.score == null && ["语气词", "笑声"].includes(report.category);
    const label = acoustic && report.status === "pass" ? "声学检查通过" : labels[report.status];
    const tone = report.speaker?.similarity;
    box.append(node("summary", [item.decision && "人工" + labels[item.decision], label + score,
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
  card.querySelectorAll(".take-choices button").forEach((button, i) => {
    const { number, item } = group.versions[i];
    button.textContent = "版本 " + number + (item.review ? " · " + labels[item.decision || item.review.status] : "")
      + (best === i ? " · 推荐" : "");
  });
}

export function createReview(groups, refresh, save) {
  const auto = get("review-auto");
  const run = get("review-run");
  const summary = get("review-summary");
  const items = () => groups().flatMap(group => group.versions.map(v => v.item));
  let running = false;
  let stopped = false;
  try { auto.ariaPressed = String(localStorage.getItem("auto-review") === "true"); }
  catch { auto.ariaPressed = "false"; }

  function update() {
    const all = items();
    const done = all.filter(item => item.review);
    const count = done.filter(pending).length;
    run.disabled = !running && !all.length;
    run.textContent = running ? "停止初审" : "初审全部版本";
    summary.textContent = (running ? "CPU 初审中 · " : "") + (done.length || running
      ? "全部版本 · 通过 " + (done.length - count) + " · 需复听 " + count + " · 待审 " + (all.length - done.length)
      : "本机 CPU 识别及音色匹配 · 首次下载约 267 MB");
  }

  async function start(force = false) {
    if (running) return;
    running = true;
    stopped = false;
    update();
    const queue = new Set(force ? items() : []);
    const sources = new Set();
    while (!stopped) {
      const item = items().find(i => queue.has(i) || (!i.review && auto.ariaPressed === "true"));
      if (!item) break;
      queue.delete(item);
      sources.add(groups()[0]?.agentId);
      try {
        const response = await fetch("/api/results/review", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({candidate_id: item.candidate_id, text: item.text}),
        });
        if (!response.ok) throw new Error();
        item.review = await response.json();
      } catch {
        item.review = {status: "unavailable", issues: ["请求失败，请重试"]};
      }
      refresh(item);
      update();
      if (item.review.status === "unavailable") break;
    }
    running = false;
    update();
    save(sources);
  }

  function setAuto(enabled) {
    auto.ariaPressed = String(enabled);
    try { localStorage.setItem("auto-review", auto.ariaPressed); }
    catch { /* This session can still run checks without persistent preferences. */ }
  }
  auto.onclick = () => {
    setAuto(auto.ariaPressed !== "true");
    if (auto.ariaPressed === "true") return start();
    stopped = true;
  };
  run.onclick = () => {
    if (!running) return start(true);
    stopped = true;
    setAuto(false);
  };
  return () => {
    update();
    if (auto.ariaPressed === "true" && items().some(i => !i.review)) start();
  };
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
  const rows = [["角色","台词序号","版本","文件名","选中","推荐","原文","类型","初审","人工确认","文字匹配度","音色相似度","音色备注","总秒数","发声秒数","转写","问题","估算位置"]];
  for (const group of groups) {
    const best = recommendation(group);
    group.versions.forEach(({item, number}, i) => {
      const r = item.review || {};
      rows.push([group.role, group.index, number, item.filename, group.selected === i ? "是" : "",
        best === i ? "是" : "", item.text, r.category, labels[r.status] || "待审", labels[item.decision],
        r.score, r.speaker?.similarity, r.speaker?.note, r.seconds, r.voiced_seconds, r.transcript,
        r.issues?.join(" / "), r.markers?.map(m => m.label + " " + m.time + "s").join(" / ")]);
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
