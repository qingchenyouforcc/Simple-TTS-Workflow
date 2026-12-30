const bars = document.querySelectorAll(".generation-progress");

let queue;
export function updateProgress(state, label, progress) {
  queue = state === "loading" ? progress : null;
  render(state, label, progress);
}

function render(state, label, progress) {
  for (const bar of bars) {
    bar.hidden = state !== "loading";
    if (bar.hidden) continue;
    bar.setAttribute("aria-label", label);
    if (progress) {
      bar.setAttribute("aria-valuemax", progress.total);
      bar.setAttribute("aria-valuenow", progress.processed);
      bar.style.setProperty("--done", (100 * progress.processed / progress.total) + "%");
    } else {
      bar.removeAttribute("aria-valuemax");
      bar.removeAttribute("aria-valuenow");
      bar.style.removeProperty("--done");
    }
  }
}


// Poll only while this POST is outstanding. A progress failure must never retry inference.
export async function requestWithProgress(url, options, report) {
  if (!["/api/generate", "/api/results/regenerate", "/api/agent/v1/analyze"].includes(url)) return fetch(url, options);
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
  const controller = new AbortController();
  const studio = document.querySelector("#studio-status");
  const results = document.querySelector("#result-status");
  const title = report ? "情绪分析" : studio.textContent;
  let timer;
  let previous;
  let since = performance.now();
  async function poll() {
    try {
      const response = await fetch("/api/progress/" + key, {signal: controller.signal, cache: "no-store"});
      if (!response.ok) throw new Error("进度暂不可用");
      const step = await response.json();
      if (step && !controller.signal.aborted) {
        if (previous !== step.label) since = performance.now();
        previous = step.label;
        // Keep each role or retry within its own segment of the overall bar.
        const progress = queue ? {
          processed: queue.processed * step.total + step.processed,
          total: queue.total * step.total,
        } : step;
        const seconds = Math.floor((performance.now() - since) / 1000);
        const elapsed = seconds >= 3 ? " · 已用 " + seconds + " 秒" : "";
        const percent = Math.floor(progress.processed * 100 / progress.total);
        const text = title + " · " + step.label + elapsed + (percent ? " · 总进度 " + percent + "%" : "");
        if (report) report(text);
        else {
          studio.textContent = text;
          results.textContent = text;
          const bytes = step.download;
          render("loading", text, bytes?.total
            ? {processed: bytes.received, total: bytes.total}
            : progress.processed ? progress : null);
        }
      }
    } catch { /* Continue generation if the status request failed. */ }
    if (!controller.signal.aborted) timer = setTimeout(poll, 800);
  }
  timer = setTimeout(poll, 350);
  try {
    return await fetch(url, {...options, headers: {...options.headers, "X-Progress-ID": key}});
  } finally {
    controller.abort();
    clearTimeout(timer);
  }
}
