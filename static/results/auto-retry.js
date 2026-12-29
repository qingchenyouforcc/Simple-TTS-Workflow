const verdict = item => item.decision || item.review?.status;

// Only consecutive, identical text differences can short-circuit the retry budget.
export function repeatedDifference(items) {
  const latest = items.at(-1);
  const previous = items.at(-2);
  const signature = latest?.review?.retry_signature;
  return Boolean(signature?.length && !latest.decision && !previous?.decision
    && JSON.stringify(signature) === JSON.stringify(previous?.review?.retry_signature));
}

// One budget per line and activation. Renders and incoming Agent takes preserve group identity.
export function createAutoRetry({ captureScope, busy, regenerateOnce, applyRecommendations }, start, recommendation) {
  const toggle = document.getElementById("retry-auto");
  const limit = document.getElementById("retry-limit");
  const status = document.getElementById("retry-status");
  let session;

  function stop(message = "") {
    session = null;
    toggle.ariaPressed = "false";
    toggle.textContent = "自动重生成";
    limit.disabled = false;
    status.textContent = message;
  }

  toggle.onclick = () => {
    if (session) return stop("已关闭自动重生成，已提交的请求会继续完成。");
    const cap = Number(limit.value);
    if (!Number.isInteger(cap) || cap < 1 || cap > 5) return stop("请先选择每句重生成次数上限");
    session = { ...captureScope(), attempts: new WeakMap(), limit: cap, count: 0, adopted: 0 };
    toggle.ariaPressed = "true";
    toggle.textContent = "停止自动重生成";
    limit.disabled = true;
    status.textContent = session.label + " · 正在检查已有版本";
    return start();
  };

  function next(groups) {
    if (!session) return;
    const { matches, label, attempts, limit, count } = session;
    if (busy()) {
      status.textContent = label + " · 等待当前生成结束";
      return;
    }
    const choices = [];
    let target;
    let exhausted = 0;
    let incomplete = 0;
    let listen = 0;
    let repeated = 0;
    for (const group of groups) {
      if (!matches(group) || group.manualSelection) continue;
      const items = group.versions.map(v => v.item);
      if (verdict(items[group.selected]) === "pass") continue;
      if (items.some(item => verdict(item) === "pass")) {
        const best = recommendation(group);
        if (best >= 0) choices.push([group, best]);
      } else if (!items.every(item => ["check", "error"].includes(verdict(item)))) {
        incomplete++;
      } else if (items.some(item => !item.decision && item.review.action !== "retry")) {
        listen++;
      } else if (repeatedDifference(items)) {
        repeated++;
      } else if (attempts.get(group) >= limit) {
        exhausted++;
      } else {
        target ||= group;
      }
    }
    if (choices.length) {
      applyRecommendations(choices);
      session.adopted += choices.length;
    }
    status.textContent = label + " · 已补录 " + count + " 次"
      + " · 已切换 " + session.adopted + " 句到通过版本"
      + (listen ? " · " + listen + " 句建议复听，暂不补录" : "")
      + (repeated ? " · " + repeated + " 句连续出现相同文字差异，已暂停补录" : "")
      + (exhausted ? " · " + exhausted + " 句已达上限，需人工复听" : "")
      + (incomplete ? " · " + incomplete + " 句初审未完成" : "")
      + " · 等待新结果";
    return target;
  }

  async function generate(group) {
    const current = session;
    const attempt = (current.attempts.get(group) || 0) + 1;
    current.attempts.set(group, attempt);
    const line = (group.role || "未分角色") + " · 第 " + group.index + " 句";
    status.textContent = line + " · 自动重生成 " + attempt + "/" + current.limit;
    const ok = await regenerateOnce(group);
    if (current !== session) return;
    if (!ok) return stop(line + " · 生成失败，已停止自动重生成");
    current.count++;
    status.textContent = line + " · 正在复审第 " + attempt + " 次补录";
  }

  return {
    stop, next, generate,
    get active() { return Boolean(session); },
    includes: group => session?.matches(group),
  };
}
