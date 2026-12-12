import { labelTake } from "../script/roles.js";

const get = id => document.getElementById("lib-" + id);
const size = bytes => bytes < 1048576 ? Math.ceil(bytes / 1024) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
const title = batch => batch.alias || batch.id.replace(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d).*$/, "$1.$2.$3  $4:$5:$6");

function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

function track(item) {
  const row = node("div", "");
  const label = node("div", item.text);
  label.append(node("small", [item.role || item.engine, item.filename, size(item.size)].join(" · ")));
  const audio = new Audio();
  audio.controls = true;
  audio.preload = "none";
  audio.src = item.url;
  audio.onplay = () => {
    for (const other of get("files").querySelectorAll("audio")) if (other !== audio) other.pause();
  };
  const link = node("a", "下载");
  link.href = item.url;
  link.download = labelTake(item, item.role).downloadName || item.filename;
  row.append(label, audio, link);
  return row;
}

export function bindLibrary(notify) {
  let batches = [];
  let current;
  const key = batch => "tts-output:" + batch.id;
  const role = get("role");
  const search = get("search");
  const stars = get("stars");

  function matches(batch) {
    const query = search.value.toLowerCase().trim();
    if (!query || (title(batch) + batch.id).toLowerCase().includes(query)) return batch.items;
    return batch.items.filter(i => [i.role, i.filename, i.text].some(v => v.toLowerCase().includes(query)));
  }

  function showFiles() {
    const items = matches(current).filter(i => !role.value || i.role === role.value);
    get("count").textContent = items.length + " 个文件 · " + size(items.reduce((sum, i) => sum + i.size, 0));
    get("files").replaceChildren(...items.map(track));
  }

  function render(selected = current?.id) {
    const visible = batches.filter(b => (stars.ariaPressed !== "true" || b.star) && matches(b).length);
    current = visible.find(b => b.id === selected) || visible[0];
    get("list").replaceChildren(...visible.map(batch => {
      const button = node("button", (batch.star ? "★  " : "") + title(batch));
      button.setAttribute("aria-pressed", String(current === batch));
      const names = [...new Set(batch.items.map(i => i.role || i.engine))];
      button.append(node("small", batch.items.length + " 条 · " + names.join(" / ")));
      button.onclick = () => { role.value = ""; render(batch.id); };
      return button;
    }));
    get("empty").hidden = Boolean(current);
    get("detail").hidden = !current;
    if (!current) {
      get("files").replaceChildren();
      get("empty").textContent = batches.length ? "没有匹配的批次，请调整搜索或收藏筛选。" : "暂无音频，生成后可在这里按批次查看。";
      return;
    }
    get("title").textContent = title(current);
    get("path").textContent = current.path;
    get("star").textContent = current.star ? "★ 已收藏" : "☆ 收藏";
    get("zip").href = "/api/outputs/" + current.id + "/archive";
    const names = [...new Set(matches(current).map(i => i.role).filter(Boolean))];
    const previous = role.value;
    role.replaceChildren(new Option("全部角色", ""), ...names.map(n => new Option(n, n)));
    if (names.includes(previous)) role.value = previous;
    role.hidden = !names.length;
    showFiles();
  }

  function update(fields) {
    Object.assign(current, fields);
    const {alias, star} = current;
    try { localStorage.setItem(key(current), JSON.stringify({alias, star})); }
    catch { notify("浏览器无法保存，此次修改仅在当前页面有效"); }
    render();
  }

  async function refresh() {
    if (get("refresh").disabled) return;
    get("refresh").disabled = true;
    get("info").textContent = "正在读取输出目录…";
    try {
      const response = await fetch("/api/outputs", {cache:"no-store"});
      if (!response.ok) throw new Error();
      const newest = batches[0]?.id;
      batches = (await response.json()).batches;
      if (newest !== batches[0]?.id) current = null;
      let count = 0;
      for (const batch of batches) {
        count += batch.items.length;
        try {
          const saved = JSON.parse(localStorage.getItem(key(batch)));
          batch.alias = saved?.alias;
          batch.star = saved?.star;
        } catch { /* Local labels are optional. */ }
      }
      get("info").textContent = batches.length + " 个批次 · " + count + " 个音频文件";
      render();
    } catch {
      get("info").textContent = "读取失败，请刷新目录重试";
      get("empty").textContent = "无法读取本地输出目录";
    } finally {
      get("refresh").disabled = false;
    }
  }

  get("refresh").onclick = refresh;
  get("star").onclick = () => update({star: !current.star});
  get("rename").onclick = () => {
    const name = prompt("设置本机显示名，留空恢复默认名称。磁盘目录保持原样。", current.alias || "");
    if (name !== null) update({alias: name.trim()});
  };
  get("open").hidden = !["localhost", "127.0.0.1", "[::1]"].includes(location.hostname) || !navigator.userAgent.includes("Windows");
  get("open").onclick = async () => {
    try {
      const response = await fetch("/api/outputs/" + current.id + "/open", {
        method: "POST", headers: {"X-Folder-Picker": "1"},
      });
      if (!response.ok) throw new Error();
    } catch { notify("无法打开文件夹，请复制路径后手动打开"); }
  };
  get("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(current.path); notify("已复制文件夹路径"); }
    catch { notify("请手动选中路径复制"); }
  };
  stars.onclick = () => { stars.ariaPressed = String(stars.ariaPressed !== "true"); render(); };
  role.onchange = showFiles;
  search.oninput = () => { role.value = ""; render(); };
  const panel = document.getElementById("library");
  new MutationObserver(() => { if (!panel.hidden) refresh(); }).observe(panel, {attributeFilter:["hidden"]});
}
