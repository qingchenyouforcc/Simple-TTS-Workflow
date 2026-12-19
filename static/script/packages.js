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
  link.download = "角色包-" + name + (choices.length > 1 ? "等" + choices.length + "项" : "") + ".zip";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

function upload(file, preview) {
  const body = new FormData();
  body.set("file", file);
  return localRequest("packages/import?preview=" + preview, { method: "POST", headers, body });
}

export function bindPackages({ available, imported, notify }) {
  const dialog = get("dialog");
  const list = get("list");
  const confirm = get("confirm");
  const cancel = get("cancel");
  const all = get("all").querySelector("input");
  const error = get("error");
  const file = get("file");
  let working = false;
  const choices = () => [...list.querySelectorAll("input")];
  const checked = () => choices().filter(input => input.checked);

  function update() {
    const count = checked().length;
    all.checked = count > 0 && count === choices().length;
    all.indeterminate = count > 0 && !all.checked;
    confirm.disabled = !count;
    confirm.textContent = count ? "导出所选 " + count + " 项" : "请选择内容";
  }

  function open(title, hint, importing) {
    get("title").textContent = title;
    get("hint").textContent = hint;
    get("all").hidden = importing;
    get("note").textContent = "";
    list.replaceChildren();
    error.hidden = true;
    confirm.hidden = importing;
    cancel.textContent = "取消";
    dialog.showModal();
  }

  function section(key) {
    const heading = document.createElement("h3");
    heading.textContent = labels[key];
    list.append(heading);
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
  all.onchange = () => {
    for (const input of choices()) input.checked = all.checked;
    update();
  };
  list.onchange = update;
  get("export").onclick = () => {
    const { profiles, presets, selected, busy, dirty } = available();
    if (busy) return;
    open("导出角色包", "勾选要分享的内容。角色引用的预设会自动带上，无需重复选择。", false);
    const v2 = [...document.getElementById("role-v2").options].filter(option => option.value);
    for (const [key, entries] of Object.entries({characters: profiles, voices: presets, v2})) {
      if (!entries.length) continue;
      section(key);
      for (const entry of entries) {
        const row = document.createElement("label");
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = key;
        input.dataset.title = key === "v2" ? entry.value : entry.name;
        input.value = entry.id || input.dataset.title;
        input.checked = entry === selected;
        row.append(input, input.dataset.title);
        list.append(row);
      }
    }
    if (!list.childElementCount) get("hint").textContent = "还没有可导出的内容。请先保存角色或音色预设。";
    get("note").textContent = (dirty ? "有尚未保存的更改。" : "") +
      "仅打包已保存的设置、参考音频和逐字稿。请确认可以分享这些声音。工作台台词和自定义模型权重不随包导出。";
    update();
    confirm.onclick = () => run(async () => {
      await download(checked());
      dialog.close();
      notify("角色包已生成，可将 ZIP 文件直接分享给对方");
    }, "正在打包…");
  };

  get("import").onclick = () => {
    if (!available().busy) file.click();
  };
  file.onchange = async () => {
    const archive = file.files[0];
    file.value = "";
    if (!archive) return;
    open("导入角色包", "正在读取 " + archive.name + "…", true);
    cancel.textContent = "关闭";
    await run(async () => {
      if (archive.size > 256 * 1024 * 1024) throw new Error("请选择 256 MB 以内的角色包。");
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
        : "参考音频和设置将保存到本机。只导入来自可信来源的角色包。";
      confirm.hidden = false;
      confirm.onclick = () => run(async () => {
        const saved = await upload(archive, false);
        dialog.close();
        await imported(saved);
        notify("角色包已导入");
      }, "正在导入…");
    }, "");
    if (error.hidden) confirm.textContent = "确认导入";
    else get("hint").textContent = archive.name;
  };
}
