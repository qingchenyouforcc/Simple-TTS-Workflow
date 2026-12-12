export function bindEditor(form, target, notify, assisted, root = document) {
  const picker = root.querySelector("#import-file");
  const clear = root.querySelector("#clear-text");
  const input = form.elements.ref_audio;
  let previous = "";
  let draftId = 0;
  target.addEventListener("draftchange", () => {
    draftId += 1;
    previous = "";
  });
  function replace(value) {
    target.value = value;
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.focus();
  }

  target.addEventListener("input", () => {
    if (target.value) previous = "";
    clear.disabled = !target.value && !previous;
    clear.textContent = previous ? "撤销清空" : "清空";
  });
  clear.addEventListener("click", () => {
    if (previous) return replace(previous);
    previous = target.value;
    replace("");
  });
  root.querySelector("#import-text").addEventListener("click", () => picker.click());
  picker.addEventListener("change", async () => {
    const file = picker.files[0];
    picker.value = "";
    if (!file) return;
    const importingInto = draftId;
    try {
      const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      if (importingInto !== draftId) return notify("角色已切换，请重新选择文件");
      if (!text.trim()) return notify("文件中没有文本");
      const separator = assisted() ? "\n\n" : "\n";
      replace(target.value ? target.value + separator + text : text);
      notify("已追加 " + file.name);
    } catch {
      notify("读取失败，请选择 UTF-8 编码的 TXT 文件");
    }
  });
  form.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      if (!event.repeat) form.requestSubmit();
    }
  });
  root.querySelector("#remove-audio").addEventListener("click", () => {
    input.value = "";
    input.dispatchEvent(new Event("change", { bubbles: true }));
    input.focus();
  });
}

let previewFile = null;
export function previewAudio(file = null) {
  if (file === previewFile) return;
  const preview = document.querySelector("#preview");
  const player = preview.querySelector("audio");
  player.pause();
  if (previewFile) URL.revokeObjectURL(player.src);
  previewFile = file;
  preview.hidden = !file;
  if (file) player.src = URL.createObjectURL(file);
  else player.removeAttribute("src");
}

// Keep one gutter row per physical line for alignment, but count only spoken entries.
export function cueNumbers(lines, assisted) {
  let number = 0;
  let first = true;
  return lines.map(line => {
    if (!line.trim()) {
      first = true;
      return "";
    }
    if (assisted && !first) return "";
    first = false;
    return String(++number).padStart(2, "0");
  });
}

export function bindScriptLayout(target, assisted) {
  const gutter = document.querySelector("#gutter");
  const canvas = document.querySelector("#ribbon");
  const example = document.querySelector("#example");
  const size = document.querySelector("#font-size");
  const measure = document.createElement("div");
  measure.className = "measure";
  measure.setAttribute("aria-hidden", "true");
  target.parentElement.append(measure);
  function layout() {
    if (!target.clientWidth) return;
    const lines = target.value.split("\n");
    const numbers = cueNumbers(lines, assisted());
    canvas.hidden = !!target.value;
    example.hidden = !!target.value;
    measure.style.width = target.clientWidth + "px";
    measure.replaceChildren(...lines.map(line => {
      const row = document.createElement("div");
      row.textContent = line || " ";
      return row;
    }));
    const heights = Array.from(measure.children, row => row.offsetHeight);
    gutter.replaceChildren(...heights.map((height, i) => {
      const row = document.createElement("span");
      row.style.height = height + "px";
      row.textContent = numbers[i];
      return row;
    }));
    gutter.scrollTop = target.scrollTop;
  }
  size.onclick = () => {
    const next = {16: 18, 18: 21, 21: 16}[parseInt(getComputedStyle(target).fontSize)] || 16;
    target.parentElement.style.setProperty("--script-size", next + "px");
    layout();
  };
  example.onclick = () => {
    target.value = assisted()
      ? "傍晚，海风从打开的窗户吹进来。\n声音松弛，语气轻柔，像在回忆。\nkeyword：平静，怀念"
      : "傍晚，海风从打开的窗户吹进来。\n我听见远处的汽笛声，想起了那个夏天。";
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.focus();
    target.select();
  };
  target.addEventListener("input", layout);
  target.onscroll = () => { gutter.scrollTop = target.scrollTop; };
  new ResizeObserver(layout).observe(target);
  new ResizeObserver(() => paintRibbon(canvas)).observe(canvas);
  return {
    layout,
    setFontSize(fontSize) {
      target.parentElement.style.setProperty("--script-size", fontSize + "px");
      layout();
    },
  };
}

// Parametric dotted surface, only visible while the script is empty.
function paintRibbon(canvas) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const ratio = devicePixelRatio;
  canvas.width = w * ratio;
  canvas.height = h * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const gradient = ctx.createLinearGradient(0, 0, w, h);
  gradient.addColorStop(0, "#318c94");
  gradient.addColorStop(.46, "#53e5ac");
  gradient.addColorStop(.83, "#bdff5f");
  gradient.addColorStop(1, "#7fd856");
  ctx.fillStyle = gradient;
  for (let row = 0; row < 52; row++) {
    const z = row / 51;
    ctx.globalAlpha = .11 + .58 * (1-z) ** 2;
    for (let x = 0; x < w; x += 4) {
      const t = x / w;
      const y = .58 + .21*z + (.08 + .25*t) * Math.sin(9*t + 2.5*z + 1)
        + .09 * Math.sin(15*t - z*4) - .23*t;
      ctx.beginPath();
      ctx.arc(x, y*h, .95 - z*.36, 0, Math.PI*2);
      ctx.fill();
    }
  }
}
