export function node(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  return element;
}

export const roleKey = role => role ? "role:" + role : "plain";
export const batchId = item => item.url?.match(/^\/outputs\/([^/]+)\//)?.[1];
export const matches = (item, query) => [item.role, item.text, item.filename, item.downloadName]
  .some(value => value?.toLowerCase().includes(query));

export function roleTabs(container, change) {
  let selected = "";
  function render(items) {
    const counts = new Map();
    for (const item of items) {
      const key = roleKey(item.role);
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    if (!counts.has(selected)) selected = "";
    const options = [["", items.length], ...counts];
    container.replaceChildren(...options.map(([key, count]) => {
      const name = !key ? "全部角色" : key === "plain" ? "未分角色" : key.slice(5);
      const button = node("button", name);
      button.append(node("span", count));
      button.setAttribute("aria-pressed", String(selected === key));
      button.onclick = () => {
        selected = key;
        change();
        container.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
      };
      return button;
    }));
    container.hidden = !items.length || (counts.size === 1 && counts.has("plain"));
  }
  return {
    render, select(key) { selected = key; },
    get value() { return selected; },
    includes(item) { return !selected || selected === roleKey(item.role); },
  };
}

export function focusTrack(row) {
  if (!row) return;
  row.tabIndex = -1;
  row.focus({preventScroll:true});
  row.scrollIntoView({block:"center", behavior:"instant"});
}

export function replaceTracks(list, rows) {
  for (const audio of list.querySelectorAll("audio")) audio.pause();
  list.replaceChildren(...rows);
}

function clock(seconds) {
  return Math.floor(seconds / 60) + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
}

export function track(item, index, notify) {
  const row = node("div", "", "recording");
  const copy = node("div", "", "recording-copy");
  const meta = node("div", "", "track-meta");
  meta.append(node("b", item.role || "未分角色"), node("span", item.filename));
  if (item.size != null) meta.append(node("span", fileSize(item.size)));
  copy.append(node("strong", item.text || item.filename), meta);
  const player = node("div", "", "track-player");
  const audio = new Audio();
  audio.preload = "none";
  audio.src = item.url;
  const play = node("button", "▶", "track-play");
  const seek = node("input");
  seek.type = "range";
  seek.min = 0;
  seek.max = 1;
  seek.step = "any";
  seek.value = 0;
  seek.disabled = true;
  seek.setAttribute("aria-label", "播放进度");
  const time = node("span", "–:––");
  const download = node("a", "↓", "track-download");
  download.href = item.url;
  download.download = item.downloadName || item.filename;
  download.title = "下载 " + download.download;
  download.setAttribute("aria-label", download.title);
  function update() {
    play.textContent = audio.paused ? "▶" : "Ⅱ";
    play.setAttribute("aria-label", (audio.paused ? "试听 " : "暂停 ") + (item.text || item.filename));
    row.classList.toggle("playing", !audio.paused);
  }
  update();
  play.onclick = () => {
    if (audio.paused) audio.play().catch(error => {
      if (error.name !== "AbortError") notify("无法播放，请检查输出文件是否存在");
    });
    else audio.pause();
  };
  audio.onplay = () => {
    for (const other of document.querySelectorAll(".recording audio")) if (other !== audio) other.pause();
    update();
  };
  audio.onpause = update;
  audio.onloadedmetadata = () => {
    if (!Number.isFinite(audio.duration)) return;
    seek.max = audio.duration;
    seek.disabled = false;
    time.textContent = clock(audio.duration);
  };
  audio.ontimeupdate = () => {
    seek.value = audio.currentTime;
    time.textContent = clock(audio.currentTime);
  };
  seek.oninput = () => { audio.currentTime = Number(seek.value); };
  player.append(audio, play, seek, time, download);
  row.append(node("span", String(index).padStart(2, "0"), "track-index"), copy, player);
  return row;
}

export function fileSize(bytes) {
  return bytes < 1048576 ? Math.ceil(bytes / 1024) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
}
