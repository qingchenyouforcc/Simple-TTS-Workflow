import { labelTake } from "../script/roles.js";
import { showView } from "../shared/navigation.js";
import { fileSize, focusTrack, matches, node, replaceTracks, roleTabs, track } from "../recordings/controls.js";

const get = id => document.getElementById("lib-" + id);
const title = batch => batch.alias || batch.id.replace(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d).*$/, "$1.$2.$3  $4:$5:$6");

export function bindLibrary(notify, locateResult) {
  const takes = new Map();

  function recording(item, index) {
    const row = track(labelTake(item, item.role), index + 1, notify);
    const take = takes.get(item.url);
    if (take) {
      const {group, version} = take;
      const selected = group.versions[group.selected] === version;
      const jump = node("button", (selected ? "✓ 已选" : "候选") + " · 版本 " + version.number + " ↗", "take-link");
      jump.classList.toggle("chosen", selected);
      jump.title = "返回生成结果对比这句台词的版本";
      jump.onclick = () => locateResult(group);
      row.querySelector(".track-meta").append(jump);
    }
    return row;
  }

  let batches = [];
  let current;
  const key = batch => "tts-output:" + batch.id;
  const tabs = roleTabs(get("role"), () => render());
  let pending;
  const search = get("search");
  const stars = get("stars");

  function render(selected = current?.id) {
    tabs.render(batches.flatMap(batch => batch.items));
    const query = search.value.toLowerCase().trim();
    const visible = [];
    for (const batch of batches) {
      if (stars.ariaPressed === "true" && !batch.star) continue;
      const all = !query || (title(batch) + batch.id).toLowerCase().includes(query);
      const items = batch.items.filter(item => tabs.includes(item) && (all || matches(item, query)));
      if (items.length) visible.push({batch, items});
    }
    const active = visible.find(entry => entry.batch.id === selected) || visible[0];
    current = active?.batch;
    get("batches").textContent = visible.length + " 个批次";
    get("list").replaceChildren(...visible.map(({batch, items}) => {
      const button = node("button", (batch.star ? "★  " : "") + title(batch));
      button.setAttribute("aria-pressed", String(current === batch));
      const names = [...new Set(items.map(item => item.role || item.engine || "未分角色"))];
      button.append(node("small", items.length + " 条 · " + names.join(" / ")));
      button.onclick = () => render(batch.id);
      return button;
    }));
    get("empty").hidden = Boolean(current);
    get("detail").hidden = !current;
    if (!current) {
      replaceTracks(get("files"), []);
      get("empty").textContent = batches.length ? "没有匹配的批次，请调整筛选条件。" : "暂无音频，生成后可在这里查看。";
      return;
    }
    get("title").textContent = title(current);
    get("path").textContent = current.path;
    get("star").textContent = current.star ? "★ 已收藏" : "☆ 收藏";
    const role = tabs.value ? active.items[0].role : null;
    get("zip").href = "/api/outputs/" + current.id + "/archive" +
      (role === null ? "" : "?role=" + encodeURIComponent(role));
    get("zip").textContent = role === null ? "整批下载 ZIP" : "本批该角色 ZIP";
    get("zip").title = "包含所选范围内的所有版本，不受关键词搜索影响";
    const items = active.items;
    get("count").textContent = items.length + " 个文件 · " + fileSize(items.reduce((sum, item) => sum + item.size, 0));
    replaceTracks(get("files"), items.map(recording));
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
      batches = (await response.json()).batches;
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
      render(pending?.id);
      if (pending?.id && current?.id !== pending.id) notify("未找到对应批次，请检查输出目录");
      get("list").querySelector('[aria-pressed="true"]')?.scrollIntoView({block:"nearest"});
      if (pending?.url && current?.id === pending.id) {
        const row = Array.from(get("files").children).find(row => row.querySelector("audio").getAttribute("src") === pending.url);
        focusTrack(row);
      }
      pending = null;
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
  search.oninput = () => render();
  get("results").onclick = () => showView("results");
  const panel = document.getElementById("library");
  new MutationObserver(() => { if (!panel.hidden) refresh(); }).observe(panel, {attributeFilter:["hidden"]});
  return {
    sync(batches) {
      takes.clear();
      for (const batch of batches) {
        for (const group of batch.resultGroups) {
          for (const version of group.versions) takes.set(version.item.url, {group, version});
        }
      }
      if (!panel.hidden) refresh();
    },
    open(id, role, url) {
      pending = {id, url};
      search.value = "";
      stars.ariaPressed = "false";
      tabs.select(role);
      showView("library");
    },
  };
}
