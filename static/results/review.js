import { node } from "../recordings/controls.js";

const labels = { pass: "通过", check: "需复听", error: "异常", unavailable: "未完成" };
const get = id => document.getElementById(id);
export const needsReview = group => group.versions.some(({item}) => item.review && item.review.status !== "pass");

export function showReview(card, group) {
  const report = group.versions[group.selected].item.review;
  const box = card.querySelector(".review-detail");
  box.replaceChildren();
  if (report) {
    const score = report.score == null ? "" : " · 匹配 " + report.score + "%";
    const acoustic = report.score == null && ["语气词", "笑声"].includes(report.category);
    const label = acoustic && report.status === "pass" ? "声学检查通过" : labels[report.status];
    box.append(node("summary", [label + score, report.category, ...report.issues].filter(Boolean).join(" · "), report.status));
    if (report.voiced_seconds != null) {
      box.append(node("p", "有效发声约 " + report.voiced_seconds + " 秒 · 总时长 " + report.seconds + " 秒"));
    }
    if (report.transcript) box.append(node("p", "识别文本 · " + report.transcript));
  }
  box.hidden = !report;
  card.querySelectorAll(".take-choices button").forEach((button, i) => {
    const { number, item } = group.versions[i];
    button.textContent = "版本 " + number + (item.review ? " · " + labels[item.review.status] : "");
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
    const count = done.filter(item => item.review.status !== "pass").length;
    run.disabled = !running && !all.length;
    run.textContent = running ? "停止初审" : "初审全部版本";
    summary.textContent = (running ? "CPU 初审中 · " : "") + (done.length || running
      ? "通过 " + (done.length - count) + " · 需复听 " + count + " · 待审 " + (all.length - done.length)
      : "本机 CPU 识别 · 首次使用下载约 240 MB");
  }

  async function start(force = false) {
    if (running) return;
    running = true;
    stopped = false;
    update();
    const queue = new Set(force ? items() : []);
    while (!stopped) {
      const item = items().find(i => queue.has(i) || (!i.review && auto.ariaPressed === "true"));
      if (!item) break;
      queue.delete(item);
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
    save();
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
