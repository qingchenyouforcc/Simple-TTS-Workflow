import { resolveVoice } from "./lookup.js";
import { bindVoiceEditor } from "./editor.js";
import { localRequest } from "../script/local.js";
import { guardEditor } from "../shared/editor-guard.js";
import { showView } from "../shared/navigation.js";

const get = id => document.getElementById(id);

export function bindVoiceLibrary({form, presets, registerVoice, notify}) {
  const panel = get("voices-view");
  const editor = get("preset-form");
  const list = get("voice-list");
  const search = get("voice-search");
  const match = get("voice-match");
  const queryFile = get("voice-query");
  const hint = get("voice-match-status");
  let scores = null;
  function resetMatch() {
    scores = null;
    hint.textContent = "本机 CPU 比对 · 首次下载约 27 MB";
    match.textContent = "用录音匹配音色";
  }
  match.onclick = () => {
    if (!scores) return queryFile.click();
    resetMatch();
    render();
  };
  queryFile.onchange = async () => {
    const file = queryFile.files[0];
    if (!file) return;
    queryFile.value = "";
    const body = new FormData();
    body.set("audio", file);
    match.disabled = true;
    hint.textContent = "正在本机匹配，请稍候…";
    try {
      const rows = await localRequest("voice-presets/match", {
        method:"POST", body, headers:{"X-Folder-Picker":"1"},
      });
      if (!rows.length) throw new Error("没有可比对的预设，请检查参考音频长度。");
      scores = new Map(rows.map(row => [row.name, row.similarity]));
      match.textContent = "退出音色匹配";
      hint.textContent = file.name + " · 按相似度排序，点击预设试听";
      search.value = "";
      render();
    } catch (error) { hint.textContent = error.message; }
    finally { match.disabled = false; }
  };
  const links = get("voice-links");
  let selected, characters, dirty = false;
  const open = bindVoiceEditor(registerVoice, editor);
  const mayLeave = guardEditor(panel, editor, editor.querySelector("[type=submit]"),
    () => dirty, () => editor.inert);
  const status = get("voice-state");
  editor.oninput = () => { dirty = true; status.textContent = "未保存"; };

  function render() {
    const query = search.value.trim().toLowerCase();
    list.replaceChildren();
    const entries = [...presets()];
    if (scores) entries.sort((a,b) => (scores.get(b.name) ?? -2) - (scores.get(a.name) ?? -2));
    for (const item of entries) {
      if (![item.name, item.audio_filename].some(value => value.toLowerCase().includes(query))) continue;
      const button = document.createElement("button");
      button.setAttribute("aria-pressed", String(item === selected));
      const badge = document.createElement("b");
      badge.textContent = item.audio_filename.split(".").pop().toUpperCase();
      const text = document.createElement("span");
      text.textContent = item.name;
      const detail = document.createElement("small");
      detail.textContent = scores ? (scores.has(item.name) ? "音色相似度 " + scores.get(item.name).toFixed(3) : "无法比对") : item.audio_filename;
      text.append(detail);
      button.append(badge, text);
      button.onclick = () => { if (item !== selected && mayLeave()) choose(item); };
      list.append(button);
    }
    if (!list.childElementCount) list.textContent = query ? "没有匹配的音色" : "尚未添加音色";
    links.hidden = !selected;
    const names = characters?.filter(role => resolveVoice(presets(), role) === selected).map(role => role.name);
    links.textContent = !names ? "暂时无法读取关联角色" : names.length ?
      "使用此音色的本地角色 · " + names.join("、") : "暂时没有本地角色使用此音色";
  }

  function choose(item) {
    selected = item;
    dirty = false;
    status.textContent = item ? "已保存到本机" : "";
    open({preset: item}, voice => {
      resetMatch();
      search.value = "";
      choose(presets().find(preset => preset.name === voice.name));
      notify("已保存音色预设「" + voice.name + "」");
    });
    render();
  }
  get("voices-nav").onclick = () => {
    if (!panel.hidden) return;
    if (form.inert || get("submit-button").disabled) return notify("请等待工作台准备完成");
    search.value = "";
    characters = null;
    showView("voices");
    choose(presets().includes(selected) ? selected : presets()[0]);
    localRequest("characters").then(items => { characters = items; render(); }).catch(() => {});
  };
  get("voice-new").onclick = () => { if (mayLeave()) { choose(); editor.elements.name.focus(); } };
  search.oninput = render;
  get("voices-back").onclick = () => get("studio-nav").click();
  return function imported(result) {
    characters?.push(...result.characters);
    render();
  };
}
