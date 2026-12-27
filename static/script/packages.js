import { localRequest } from "./local.js";
import { parseResponse } from "../shared/api.js";

const get = id => document.getElementById("package-" + id);
const labels = { characters: "本地角色", voices: "音色预设", v2: "GPT-SoVITS V2 预设" };
const headers = { "X-Folder-Picker": "1" };

async function download(choices) {
  const selected = { characters: [], voices: [], v2: [] };
  for (const input of choices) selected[input.name].push(input.value);
  const response = await fetch("/api/packages/export", {
    method: "POST", headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(selected),
  });
  if (!response.ok) {
    const {detail} = await parseResponse(response);
    throw new Error(typeof detail === "string" ? detail : "无法导出，请尝试分批打包。");
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  const name = choices[0].dataset.title.replace(/[<>:"/\\|?*]/g, "_");
  link.download = "整合包-" + name + (choices.length > 1 ? "等" + choices.length + "项" : "") + ".ttspack";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

function upload(file, preview) {
  const body = new FormData();
  body.set("file", file);
  return localRequest("packages/import?preview=" + preview, { method: "POST", headers, body });
}

export function bindPackages({ imported, notify }) {
  const dialog = get("dialog");
  const list = get("list");
  const confirm = get("confirm");
  const cancel = get("cancel");
  const all = get("all").querySelector("input");
  const error = get("error");
  const file = get("file");
  let working = false;
  const rows = [];
  const groups = new Map();
  const checked = () => rows.filter(row => row.input.checked).map(row => row.input);

  function mark(box, items) {
    const count = items.filter(row => row.input.checked).length;
    box.checked = count > 0 && count === items.length;
    box.indeterminate = count > 0 && !box.checked;
  }

  function update() {
    const roles = rows.filter(row => row.input.name === "characters" && row.manual);
    for (const {input, entry, manual, label} of rows) {
      const required = input.name !== "characters" && roles.some(role => role.entry[input.name] === input.value);
      input.disabled = required;
      input.checked = required || manual;
      label.textContent = entry.name + (required ? "（角色引用）" : "");
    }
    for (const [key, box] of groups) mark(box, rows.filter(row => row.input.name === key));
    mark(all, rows);
    const count = checked().length;
    confirm.disabled = !count || count > 200;
    confirm.textContent = count > 200 ? "最多选择 200 项" : count ? "导出所选 " + count + " 项" : "请选择内容";
  }

  function select(checked, key) {
    for (const row of rows) {
      if (!key || row.input.name === key) row.manual = checked;
    }
    update();
  }

  function open(title, hint) {
    get("title").textContent = title;
    get("hint").textContent = hint;
    get("all").hidden = true;
    get("note").textContent = "";
    rows.length = 0;
    groups.clear();
    list.replaceChildren();
    error.hidden = true;
    confirm.hidden = true;
    cancel.textContent = "取消";
    dialog.showModal();
  }

  function section(key) {
    const heading = document.createElement("h3");
    heading.textContent = labels[key];
    list.append(heading);
    return heading;
  }

  async function run(task, label) {
    working = true;
    cancel.disabled = confirm.disabled = list.inert = all.disabled = true;
    error.hidden = true;
    const previous = confirm.textContent;
    confirm.textContent = label;
    try {
      await task();
    } catch (exc) {
      error.textContent = exc.message || "操作失败，请重试。";
      error.hidden = false;
    } finally {
      working = false;
      cancel.disabled = confirm.disabled = list.inert = all.disabled = false;
      confirm.textContent = previous;
    }
  }

  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (working) event.preventDefault(); };
  all.onchange = () => select(all.checked);
  get("export").onclick = async () => {
    open("导出整合包", "正在读取本机角色和预设…");
    await run(async () => {
      const catalog = await localRequest("packages/catalog", {headers});
      for (const key of Object.keys(labels)) {
        const entries = catalog[key];
        if (!entries.length) continue;
        const heading = section(key);
        const group = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.onchange = () => select(box.checked, key);
        groups.set(key, box);
        group.append(box, labels[key] + " · " + entries.length);
        heading.replaceChildren(group);
        for (const entry of entries) {
          const item = document.createElement("label");
          const input = document.createElement("input");
          const label = document.createElement("span");
          input.type = "checkbox";
          input.name = key;
          input.dataset.title = entry.name;
          input.value = entry.id || entry.name;
          const row = {entry, input, label, manual: false};
          rows.push(row);
          input.onchange = () => { row.manual = input.checked; update(); };
          item.append(input, label);
          list.append(item);
        }
      }
    }, "");
    if (!error.hidden) {
      get("hint").textContent = "无法读取清单，请关闭后重试。";
      return;
    }
    if (!rows.length) {
      get("hint").textContent = "还没有可导出的内容。请先保存角色或音色预设。";
      return;
    }
    get("all").hidden = confirm.hidden = false;
    get("hint").textContent = "勾选要迁移的内容。角色使用的预设会自动选中，共享音色只打包一次。";
    get("note").textContent = "包含已保存的设置、参考音频和逐字稿，不含工作台台词、生成结果和模型权重。分享前请确认声音授权。";
    update();
    confirm.onclick = () => run(async () => {
      await download(checked());
      dialog.close();
      notify("整合包已生成，在另一台设备的设置中导入即可");
    }, "正在打包…");
  };

  get("import").onclick = () => file.click();
  file.onchange = () => {
    const archive = file.files[0];
    file.value = "";
    if (archive) preview(archive);
  };
  const panel = get("panel");
  panel.ondragover = event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    panel.classList.add("dragging");
  };
  panel.ondragleave = event => {
    if (!panel.contains(event.relatedTarget)) panel.classList.remove("dragging");
  };
  panel.ondrop = event => {
    event.preventDefault();
    panel.classList.remove("dragging");
    const files = event.dataTransfer.files;
    if (files.length !== 1) return notify("请每次拖入一个整合包");
    preview(files[0]);
  };

  async function preview(archive) {
    open("导入整合包", "正在读取 " + archive.name + "…");
    cancel.textContent = "关闭";
    await run(async () => {
      if (archive.size > 256 * 1024 * 1024) throw new Error("请选择 256 MB 以内的整合包。");
      const result = await upload(archive, true);
      let count = 0;
      for (const key of Object.keys(labels)) {
        const entries = Object.entries(result[key]);
        if (!entries.length) continue;
        section(key);
        for (const [from, to] of entries) {
          const row = document.createElement("div");
          row.textContent = from === to ? from : from + " → " + to + "（重名）";
          list.append(row);
          count++;
        }
      }
      get("hint").textContent = "将导入 " + count + " 项。同名内容会自动改名，原有内容会保留。";
      get("note").textContent = result.custom_weights_omitted
        ? "原作者使用了自定义权重。导入后将使用默认 V2 模型，声音可能不同。"
        : "参考音频和设置将保存到本机。只导入来自可信来源的整合包。";
      confirm.hidden = false;
      confirm.onclick = () => run(async () => {
        const saved = await upload(archive, false);
        dialog.close();
        await imported(saved);
        notify("已导入 " + count + " 项，可在角色或音色预设中查看");
      }, "正在导入…");
    }, "");
    if (error.hidden) confirm.textContent = "确认导入";
    else get("hint").textContent = archive.name;
  }
}
