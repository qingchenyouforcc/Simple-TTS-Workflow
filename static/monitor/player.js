import { createPreview } from "../generation/preview.js";

// One transport for the previewed take. Audio decoding is only used to draw peaks.
export function createMonitor({ selectTake, retry, notify }) {
  const byId = id => document.getElementById(id);
  const audio = byId("monitor-audio");
  const canvas = byId("waveform");
  const seek = byId("seek");
  const clips = byId("clip");
  const takes = byId("take");
  const adopt = byId("adopt-clip");
  const preview = createPreview(selectTake);
  const play = byId("play");
  const label = byId("track-label");
  const download = byId("export-clip");
  const record = byId("retry-clip");
  let groups = [];
  let current = null;
  let peaks = [];
  let controller;
  let frame;
  let context;
  let continuous = false;

  function time(seconds) {
    const pad = n => String(Math.floor(n)).padStart(2, "0");
    return pad(seconds / 60) + ":" + pad(seconds % 60);
  }

  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const scale = devicePixelRatio;
    canvas.width = w * scale;
    canvas.height = h * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    const color = key => getComputedStyle(canvas).getPropertyValue("--" + key);
    const steps = Math.max(3, Math.floor(w / 96));
    const unit = w / steps;
    ctx.font = "11px Consolas, monospace";
    for (let i = 0; i < steps; i++) {
      const x = Math.round(i * unit);
      ctx.fillStyle = color("text-faint");
      const seconds = (audio.duration || steps * 5) * i / steps;
      const stamp = audio.duration && audio.duration < steps
        ? seconds.toFixed(audio.duration < 1 ? 2 : 1) + "s"
        : time(seconds);
      ctx.fillText(stamp, x + 6, 14);
      for (let j = 0; j < 10; j++) {
        ctx.fillStyle = color("border");
        ctx.fillRect(x + Math.round(j * unit / 10), j ? 21 : 16, 1, j ? 4 : h);
      }
    }
    ctx.fillStyle = color(peaks.length ? "primary" : "text-faint");
    ctx.globalAlpha = peaks.length ? .86 : .44;
    const bars = Math.ceil(w / 4);
    for (let i = 0; i < bars; i++) {
      let peak = 0;
      for (let k = Math.floor(i * peaks.length / bars); k < (i + 1) * peaks.length / bars; k++) {
        peak = Math.max(peak, peaks[k]);
      }
      const size = peaks.length ? Math.max(2, peak * (h - 34)) : 3;
      ctx.fillRect(i * 4, (h + 24 - size) / 2, 2, size);
    }
  }

  async function loadPeaks(url, signal) {
    try {
      context ??= new AudioContext();
      const response = await fetch(url, { signal });
      if (!response.ok || signal.aborted) return;
      const buffer = await context.decodeAudioData(await response.arrayBuffer());
      if (signal.aborted) return;
      const data = buffer.getChannelData(0);
      const stride = Math.max(1, Math.ceil(data.length / 2048));
      const values = [];
      for (let i = 0; i < data.length; i += stride) {
        let peak = 0;
        for (let j = i; j < Math.min(data.length, i + stride); j++) peak = Math.max(peak, Math.abs(data[j]));
        values.push(peak);
      }
      const max = Math.max(.01, ...values);
      peaks = values.map(v => v / max);
      draw();
    } catch { /* The native player can still play formats the decoder doesn't support. */ }
  }

  function tick() {
    cancelAnimationFrame(frame);
    const duration = audio.duration || 0;
    seek.value = duration ? audio.currentTime / duration : 0;
    byId("playhead").style.left = (Number(seek.value) * 100) + "%";
    byId("clock").firstChild.nodeValue = time(audio.currentTime) + " ";
    byId("clock").lastChild.textContent = "/ " + time(duration);
    if (!audio.paused) frame = requestAnimationFrame(tick);
  }

  function refresh() {
    const group = groups[clips.selectedIndex];
    const index = group ? preview.index(group) : -1;
    const version = group?.versions[index];
    const item = version?.item;
    clips.hidden = !group;
    takes.hidden = !group;
    record.hidden = download.hidden = !group;
    label.hidden = !!group;
    label.textContent = "等待生成";
    takes.replaceChildren(...(group?.versions || []).map((v,i) => new Option("版本 " + v.number
      + (i === group.selected ? (group.manualSelection ? " · 已锁定" : " · 已选") : " · 试听"))));
    takes.selectedIndex = index;
    adopt.hidden = !group || (group.versions.length < 2 && !group.manualSelection);
    adopt.textContent = group ? preview.label(group) : "";
    byId("prev").disabled = clips.selectedIndex < 1;
    byId("next").disabled = clips.selectedIndex >= groups.length - 1;
    if (current === item) return;
    current = item;
    audio.pause();
    controller?.abort();
    peaks = [];
    seek.disabled = true;
    play.disabled = !item;
    if (item) {
      download.href = audio.src = item.url;
      download.download = item.downloadName || item.filename || "";
      controller = new AbortController();
      loadPeaks(item.url, controller.signal);
    } else {
      audio.removeAttribute("src");
      audio.load();
    }
    tick();
    draw();
  }

  function sync(next, changedGroup) {
    if (changedGroup) {
      if (groups[clips.selectedIndex] === changedGroup) refresh();
      return;
    }
    const previous = groups[clips.selectedIndex];
    groups = next;
    clips.replaceChildren(...groups.map(group =>
      new Option((group.role ? group.role + " · " : "") + String(group.index).padStart(2, "0") + "  " + group.versions[group.selected].item.text)));
    if (groups.length) clips.selectedIndex = Math.max(0, groups.indexOf(previous));
    refresh();
  }
  const start = () => audio.play().catch(error => {
    if (error.name !== "AbortError") notify("音频无法播放，请检查输出文件");
  });
  function step(delta, playing = !audio.paused) {
    clips.selectedIndex += delta;
    refresh();
    if (playing) start();
  }
  audio.onended = () => {
    if (continuous && !audio.loop && clips.selectedIndex < groups.length - 1) {
      step(1, true);
    }
  };
  clips.onchange = () => {
    const playing = !audio.paused;
    refresh();
    if (playing) start();
  };
  takes.onchange = () => {
    const playing = !audio.paused;
    preview.listen(groups[clips.selectedIndex], takes.selectedIndex);
    refresh();
    if (playing) start();
  };
  adopt.onclick = () => preview.apply(groups[clips.selectedIndex]);
  record.onclick = () => retry(groups[clips.selectedIndex]);
  play.onclick = () => audio.paused ? start() : audio.pause();
  byId("prev").onclick = () => step(-1);
  byId("next").onclick = () => step(1);
  byId("volume").oninput = event => { audio.volume = Number(event.target.value); };
  byId("rate").onchange = event => { audio.defaultPlaybackRate = audio.playbackRate = Number(event.target.value); };
  byId("loop").onclick = event => {
    audio.loop = !audio.loop;
    event.currentTarget.setAttribute("aria-pressed", String(audio.loop));
  };
  seek.oninput = () => { audio.currentTime = Number(seek.value) * audio.duration; tick(); };
  audio.onloadedmetadata = () => { seek.disabled = false; draw(); tick(); };
  audio.onplay = audio.onpause = () => {
    play.setAttribute("aria-label", audio.paused ? "播放" : "暂停");
    play.querySelector("path").setAttribute("d", audio.paused ? "M7 4v16l13-8z" : "M6 5h4v14H6zM14 5h4v14h-4z");
    tick();
  };
  document.addEventListener("play", event => {
    if (event.target.tagName !== "AUDIO") return;
    for (const other of document.querySelectorAll("audio")) if (other !== event.target) other.pause();
  }, true);
  new ResizeObserver(draw).observe(canvas);
  new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return {
    sync,
    busy(value) { record.disabled = adopt.disabled = value; },
    configure({ count, rate, volume, playNext }, previous = {}) {
      continuous = playNext;
      if (previous.rate !== rate) {
        byId("rate").value = String(rate);
        audio.defaultPlaybackRate = audio.playbackRate = rate;
      }
      if (previous.volume !== volume) {
        byId("volume").value = String(volume / 100);
        audio.volume = volume / 100;
      }
      record.querySelector("span").textContent = "重录 " + count + " 次";
      record.title = "沿用已选版本的台词和声音设置，追加 " + count + " 个版本";
    },
    reveal() { canvas.closest(".monitor").scrollIntoView({ block: "nearest" }); },
  };
}
