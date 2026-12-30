import { parseResponse } from "../shared/api.js";
import { requestWithProgress } from "../generation/progress.js";
import { parseDialogue, analysisLines, assisted, invalidate, keywords, newLine, reconcile, scene, serialize, validateScript } from "./script.js";

async function analyze(rows, actors, targets, reuse, progress) {
  validateScript(rows, actors);
  const lines = analysisLines(rows, actors, targets, reuse);
  const pending = lines.filter(line => !line.context_only && !line.locked);
  if (!pending.length) return 0;
  const response = await requestWithProgress("/api/agent/v1/analyze", {
    method: "POST", headers: { "Content-Type": "application/json", "X-Studio-Agent": "1" },
    body: JSON.stringify({ lines }),
  }, progress);
  const result = await parseResponse(response);
  if (!response.ok) {
    const detail = Array.isArray(result.detail) ? result.detail.map(item => item.msg).join("，") : result.detail;
    throw new Error(detail || "分析失败，请检查输入或模型状态。");
  }
  if (result.lines?.length !== lines.length || lines.some((line, i) =>
    line.text !== result.lines[i].text || (!line.context_only && !result.lines[i].instruction))) {
    throw new Error("分析结果与剧本不一致，请重试。");
  }
  lines.forEach((line, i) => {
    if (!line.context_only && !line.locked) rows[i].instruction = result.lines[i].instruction;
  });
  return pending.length;
}

export function bindDirector(form, roles, notify) {
  const get = id => document.getElementById("director-" + id);
  const dialog = document.getElementById("director");
  const list = get("list");
  const picker = get("role");
  const persona = get("persona");
  let saved = { plain: [], cast: [] };
  let actors, rows, filtered, dirty, busy;
  const key = () => roles.current ? "cast" : "plain";

  function cast() {
    const entries = roles.current ? roles.entries() : [{
      scriptId: "plain", name: "", engine: form.elements.mode.value, mode: form.elements.scene_dubbing_mode.value,
      options: { persona: form.elements.persona.value }, text: form.elements.texts.value,
    }];
    return new Map(entries.map(entry => {
      entry.scriptId ||= crypto.randomUUID();
      return [entry.scriptId, { ...entry, entry, id: entry.scriptId, persona: entry.options?.persona || "" }];
    }));
  }

  function status(message, error = false) {
    get("status").classList.toggle("error", error);
    get("status").textContent = message;
  }

  function changed() {
    dirty = true;
    invalidate(rows, actors);
    for (const card of list.children) {
      const input = card.querySelector('[data-field="instruction"]');
      if (input && input !== document.activeElement) input.value = rows[card.dataset.index].instruction;
    }
    status("修改尚未应用。锁定可防止 AI 改写指令。");
  }

  function selectActor(id) {
    picker.value = id;
    persona.value = actors.get(id).persona;
    persona.disabled = !scene(actors.get(id));
  }

  function options() {
    return Array.from(actors.values(), actor => new Option(actor.name || "未分角色", actor.id));
  }

  function draw(focus = null) {
    get("all").ariaPressed = String(!filtered);
    get("filter").ariaPressed = String(filtered);
    const visible = rows.filter(row => !filtered || row.id === picker.value);
    const cards = visible.map((row, position) => {
      const index = rows.indexOf(row);
      const actor = actors.get(row.id);
      const card = get("row").content.firstElementChild.cloneNode(true);
      card.dataset.index = index;
      card.onfocusin = () => {
        if (!filtered && picker.value !== row.id) selectActor(row.id);
      };
      card.querySelector("strong").textContent = String(index + 1).padStart(2, "0");
      const speaker = card.querySelector("select");
      speaker.replaceChildren(...options());
      speaker.value = row.id;
      speaker.disabled = actors.size === 1;
      speaker.onchange = () => {
        row.id = speaker.value;
        row.locked = false;
        row.instruction = "";
        selectActor(row.id);
        draw(row);
        changed();
      };
      for (const button of card.querySelectorAll("[data-move]")) {
        const other = visible[position + Number(button.dataset.move)];
        button.disabled = !other;
        button.onclick = () => {
          const to = rows.indexOf(other);
          [rows[index], rows[to]] = [other, row];
          draw(row);
          changed();
        };
      }
      card.querySelector("[data-delete]").onclick = () => {
        rows.splice(index, 1);
        draw();
        changed();
      };
      card.querySelector(".director-hints").hidden = !scene(actor);
      card.querySelector(".director-direction").hidden = !scene(actor);
      for (const input of card.querySelectorAll("[data-field]")) {
        const field = input.dataset.field;
        input.value = field === "keywords" ? row.keywords.join("，") : row[field];
        if (assisted(actor) && ["description", "keywords"].includes(field)) input.placeholder = "必填 · " + input.placeholder;
        input.oninput = () => {
          row[field] = field === "keywords" ? keywords(input.value) : input.value.trim();
          changed();
        };
      }
      const lock = card.querySelector('[type="checkbox"]');
      const instruction = card.querySelector('[data-field="instruction"]');
      lock.checked = instruction.readOnly = row.locked;
      lock.onchange = () => {
        if (lock.checked && row.instruction.length < 2) {
          lock.checked = false;
          status("请先填写至少两个字的情绪指令，再锁定。", true);
          return;
        }
        row.locked = instruction.readOnly = lock.checked;
        changed();
      };
      return card;
    });
    list.replaceChildren(...cards);
    if (!cards.length) list.textContent = "这里还没有台词。选择角色后，点击「添加台词」。";
    if (focus) cards[visible.indexOf(focus)]?.querySelector('[data-field="text"]').focus();
    status("共 " + rows.length + " 句 · 分析时参考前 3 句对白。非情景配音台词仅提供上下文。");
  }

  get("open").onclick = () => {
    try {
      actors = cast();
      rows = reconcile(saved[key()], actors);
      picker.replaceChildren(...options());
      selectActor(Array.from(actors.values()).find(actor => actor.name === roles.current).id);
      filtered = dirty = busy = false;
      togglePaste(false);
      paste.value = "";
      get("filter").disabled = actors.size < 2;
      if (!rows.length) rows.push(newLine(picker.value));
      draw();
      list.scrollTop = 0;
      dialog.showModal();
    } catch (error) { notify(error.message); }
  };
  picker.onchange = () => {
    selectActor(picker.value);
    if (filtered) draw();
  };
  persona.oninput = () => {
    actors.get(picker.value).persona = persona.value.trim();
    changed();
  };
  get("all").onclick = () => { filtered = false; draw(); };
  get("filter").onclick = () => { filtered = true; draw(); };
  get("add").onclick = () => {
    const row = newLine(picker.value);
    rows.push(row);
    draw(row);
    changed();
  };
  const mayClose = () => !busy && ((!dirty && !paste.value.trim()) || confirm("放弃未应用的剧本修改？"));
  dialog.oncancel = event => { if (!mayClose()) event.preventDefault(); };
  get("close").onclick = () => { if (mayClose()) dialog.close(); };
  get("analyze").onclick = async () => {
    busy = dialog.inert = true;
    status("AI 正在结合上下文分析…");
    try {
      const targets = filtered ? new Set([picker.value]) : actors;
      const count = await analyze(rows, actors, targets, false, text => status(text));
      if (count) { dirty = true; draw(); }
      status(count ? "已分析 " + count + " 句。可编辑、锁定后应用到工作台。" : "当前视图没有待分析的情景配音台词。");
    } catch (error) { status(error.message, true); }
    finally { busy = dialog.inert = false; }
  };
  const paste = get("paste").querySelector("textarea");
  function togglePaste(show) {
    list.hidden = show;
    get("paste").hidden = !show;
    get("import").textContent = show ? "返回剧本" : "粘贴对白";
    for (const id of ["add", "export", "analyze", "save"]) get(id).hidden = show;
    if (show) {
      paste.focus();
      status("先把角色加入工作台，再按出场顺序粘贴台词。");
    }
  }
  get("import").onclick = () => togglePaste(get("paste").hidden);
  get("append").onclick = () => {
    try {
      const extra = parseDialogue(paste.value, actors);
      const existing = rows.length === 1 && !rows[0].text && !rows[0].instruction &&
        !rows[0].description && !rows[0].keywords.length ? [] : rows;
      const next = [...existing, ...extra];
      validateScript(next, actors);
      rows = next;
      filtered = false;
      paste.value = "";
      togglePaste(false);
      draw(extra[0]);
      changed();
    } catch (error) { status(error.message, true); }
  };
  get("export").onclick = () => {
    try {
      validateScript(rows, actors);
      const lines = analysisLines(rows, actors, actors, false);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([JSON.stringify({ lines }, null, 2)], { type: "application/json" }));
      link.download = "剧本.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch (error) { status(error.message, true); }
  };
  get("save").onclick = () => {
    if (paste.value.trim() && !confirm("粘贴区还有未追加的内容，仍然应用当前剧本？")) return;
    try { validateScript(rows, actors, true); }
    catch (error) { status(error.message, true); return; }
    saved[key()] = rows;
    for (const actor of actors.values()) {
      const entry = actor.entry;
      entry.text = serialize(rows, actor);
      entry.options = { ...entry.options, persona: actor.persona };
      if (actor.name === roles.current) {
        form.elements.texts.value = entry.text;
        form.elements.persona.value = actor.persona;
      }
    }
    form.elements.texts.dispatchEvent(new Event("input", { bubbles: true }));
    dialog.close();
    notify("已应用 " + rows.length + " 句台词与导演指令");
  };

  // Analyze in script order before splitting synthesis by voice. Retakes reuse their own snapshots.
  async function direct(jobs) {
    const workspace = key();
    if (workspace === "plain") {
      if (jobs[0].data.get("mode") !== "scene_dubbing") return;
      if (!saved.plain.length && !form.elements.persona.value) return;
    }
    if (!saved[workspace].length && jobs.every(job => job.data.get("mode") !== "scene_dubbing")) return;
    const castMap = cast();
    const script = reconcile(saved[workspace], castMap);
    const targets = new Set(jobs.map(job => job.role?.scriptId || "plain"));
    if (script.some(row => targets.has(row.id) && scene(castMap.get(row.id)))) {
      await analyze(script, castMap, targets, true);
    }
    for (const job of jobs) {
      const id = job.role?.scriptId || "plain";
      const indices = script.flatMap((row, i) => row.id === id ? [i] : []);
      job.scriptIndices = indices.map(i => i + 1);
      if (scene(castMap.get(id))) {
        job.data.set("scene_analyses", JSON.stringify(indices.map(i => {
          const { text, instruction } = script[i];
          return { text, instruction };
        })));
      }
    }
    saved[workspace] = script;
    form.dispatchEvent(new Event("change", { bubbles: true }));
  }

  return { direct, capture: () => saved, restore(value) { if (value) saved = value; } };
}
