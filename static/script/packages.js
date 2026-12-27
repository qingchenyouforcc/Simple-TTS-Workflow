import { describeEntry, fileSize, resolveSelection } from "./pack-selection.js";
import { localRequest } from "./local.js";
import { parseResponse } from "../shared/api.js";

const get = id => document.getElementById("package-" + id);
const labels = { characters: "本地角色", voices: "音色预设", v2: "GPT-SoVITS V2 预设" };
const headers = { "X-Folder-Picker": "1" };

function weightSummary(files) {
  if (!files.length) return "";
  const count = files.length;
  const size = files.reduce((sum, file) => sum + file.size, 0);
  const types = [...new Set(files.map(file => file.type))].join("、");
  return count + " 个文件 · " + types + " · " + fileSize(size);
}

async function download(choices, includeWeights, signal, onProgress) {
  const selected = { characters: [], voices: [], v2: [], include_weights: includeWeights };
  for (const input of choices) selected[input.name].push(input.value);
  const response = await fetch("/api/packages/export", {
    method: "POST", headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(selected), signal,
  });
  if (!response.ok) {
    const {detail} = await parseResponse(response);
    throw new Error(typeof detail === "string" ? detail : "无法导出，请尝试分批打包。");
  }
  const total = Number(response.headers.get("content-length"));
  let received = 0;
  const stream = total && response.body && typeof TransformStream !== "undefined"
    ? new Response(response.body.pipeThrough(new TransformStream({
        transform(chunk, controller) {
          received += chunk.byteLength;
          onProgress(received, total);
          controller.enqueue(chunk);
        },
      })), {headers:response.headers})
    : response;
  const blob = await stream.blob();
  signal.throwIfAborted();
  if (total && blob.size !== total) throw new Error("文件传输不完整，请重新导出。");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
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
  const weights = get("weights");
  const includeWeights = weights.querySelector("input");
  const error = get("error");
  const file = get("file");
  let working = false;
  const rows = [];
  const groups = new Map();
  const tools = get("tools");
  const search = get("search");
  const only = get("only");
  const summary = get("summary");
  const progress = get("progress");
  let transfer = null;

  function mark(box, items) {
    const count = items.filter(row => row.selected).length;
    box.checked = count > 0 && count === items.length;
    box.indeterminate = count > 0 && !box.checked;
    box.disabled = !items.some(row => !row.required);
  }

  function update() {
    const {selected, files, size, error: problem} = resolveSelection(rows, includeWeights.checked);
    const query = search.value.trim().toLowerCase();
    const filtered = Boolean(query) || only.ariaPressed === "true";
    for (const row of rows) {
      const {input, item, entry, owners, detail, description} = row;
      input.disabled = row.required;
      input.checked = row.selected;
      const reason = owners.length ? (row.manual ? "已手选，也被" : "随") + "「" + owners[0] + "」" +
        (owners.length > 1 ? "等 " + owners.length + " 个角色" : "") + (row.manual ? "引用" : "带入") : "";
      detail.textContent = [description, reason].filter(Boolean).join(" · ");
      item.hidden = (only.ariaPressed === "true" && !row.selected) ||
        ![entry.name, description, ...owners].join(" ").toLowerCase().includes(query);
    }
    const visible = rows.filter(row => !row.item.hidden);
    mark(all, visible);
    get("all").querySelector("span").textContent = filtered ? "全选当前" : "全选";
    for (const [key, {box, heading, title}] of groups) {
      const matches = visible.filter(row => row.key === key);
      heading.hidden = !matches.length;
      mark(box, matches);
      title.textContent = labels[key] + " · " + matches.filter(row => row.selected).length + "/" + matches.length;
    }
    get("empty").hidden = visible.length > 0;
    get("empty").textContent = !selected.length && only.ariaPressed === "true" ? "还没有选中内容" : "没有匹配的内容";
    get("clear").disabled = !selected.length;
    only.disabled = !selected.length && only.ariaPressed !== "true";
    const automatic = selected.filter(row => !row.manual).length;
    summary.textContent = selected.length ? "已选 " + selected.length + " 项" +
      (automatic ? "（自动带入 " + automatic + " 项）" : "") + (size ? " · 约 " + fileSize(size) : "") : "尚未选择";
    weights.hidden = !files.length;
    weights.querySelector("small").textContent = weightSummary(files);
    const voiceOnly = selected.find(row => row.key === "voices" &&
      rows.some(other => other.key === "v2" && other.entry.name === row.entry.name &&
        !other.selected && other.entry.weights?.length));
    get("hint").textContent = voiceOnly
      ? "「" + voiceOnly.entry.name + "」目前只选了普通音色。要迁移模型，请勾选同名角色或 V2 预设。"
      : "选角色会自动带上关联预设。也可单独选择音色或 V2 预设。";
    get("note").textContent = files.length && !includeWeights.checked
      ? "未携带自定义权重。导入后使用默认模型，原音色可能无法复现。"
      : "仅导出已保存的内容，不含台词、成品和通用基础模型。分享前请确认授权。";
    error.textContent = problem;
    error.hidden = !problem;
    confirm.disabled = !selected.length || Boolean(problem);
    confirm.textContent = "导出所选";
  }

  function select(checked, key) {
    for (const row of rows) {
      if (!row.item.hidden && (!checked || !row.required) && (!key || row.key === key)) row.manual = checked;
    }
    update();
  }

  function open(title, hint) {
    get("title").textContent = title;
    get("hint").textContent = hint;
    tools.hidden = get("empty").hidden = progress.hidden = true;
    search.value = summary.textContent = "";
    only.ariaPressed = "false";
    weights.hidden = true;
    includeWeights.checked = true;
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
    cancel.disabled = !transfer;
    confirm.disabled = list.inert = tools.inert = includeWeights.disabled = true;
    error.hidden = true;
    const previous = confirm.textContent;
    confirm.textContent = label;
    try {
      await task();
    } catch (exc) {
      if (transfer?.signal.aborted) return;
      error.textContent = exc.message || "操作失败，请重试。";
      error.hidden = false;
    } finally {
      working = false;
      cancel.disabled = confirm.disabled = list.inert = tools.inert = includeWeights.disabled = false;
      confirm.textContent = previous;
    }
  }

  cancel.onclick = () => transfer ? transfer.abort() : dialog.close();
  dialog.oncancel = event => {
    if (working) event.preventDefault();
    transfer?.abort();
  };
  search.oninput = () => { list.scrollTop = 0; update(); };
  only.onclick = () => {
    only.ariaPressed = String(only.ariaPressed !== "true");
    if (only.ariaPressed === "true") search.value = "";
    list.scrollTop = 0;
    update();
  };
  get("clear").onclick = () => {
    for (const row of rows) row.manual = false;
    only.ariaPressed = "false";
    update();
  };
  all.onchange = () => select(all.checked);
  includeWeights.onchange = update;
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
        const title = document.createElement("span");
        groups.set(key, {box, heading, title});
        group.append(box, title);
        heading.replaceChildren(group);
        for (const entry of entries) {
          const item = document.createElement("label");
          const input = document.createElement("input");
          const label = document.createElement("span");
          input.type = "checkbox";
          input.name = key;
          input.dataset.title = entry.name;
          input.value = entry.id || entry.name;
          label.textContent = entry.name;
          const detail = document.createElement("small");
          const description = describeEntry(key, entry);
          const row = {key, entry, input, item, detail, description, manual: false};
          rows.push(row);
          input.onchange = () => { row.manual = input.checked; update(); };
          item.append(input, label, detail);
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
    tools.hidden = confirm.hidden = false;
    update();
    if (rows.length > 12) search.focus();
    confirm.onclick = async () => {
      if (working || confirm.disabled) return;
      const choices = rows.filter(row => row.selected).map(row => row.input);
      const original = summary.textContent;
      transfer = new AbortController();
      cancel.textContent = "停止导出";
      progress.removeAttribute("value");
      progress.hidden = false;
      summary.textContent = "正在整理文件…";
      await run(async () => {
        await download(choices, !weights.hidden && includeWeights.checked, transfer.signal, (done, total) => {
          const percentage = Math.floor(done * 100 / total);
          if (progress.value !== percentage || !progress.hasAttribute("value")) {
            progress.max = 100;
            progress.value = percentage;
            summary.textContent = "正在接收 " + percentage + "% · " + fileSize(total);
          }
        });
        dialog.close();
        notify("整合包已生成，请查看浏览器下载列表");
      }, "正在打包…");
      transfer = null;
      cancel.textContent = "取消";
      progress.hidden = true;
      summary.textContent = original;
    };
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
      if (archive.size > 2 * 1024 ** 3) throw new Error("请选择 2 GiB 以内的整合包。");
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
        ? "此包未携带原作者使用的自定义权重。导入后将使用默认 V2 模型，声音可能不同。"
        : "参考音频和设置将保存到本机。只导入来自可信来源的整合包。";
      if (result.weights?.length) {
        get("note").textContent = "将保存并关联自定义权重（" + weightSummary(result.weights) +
          "）。仅导入来自可信来源的模型文件。";
      }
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
