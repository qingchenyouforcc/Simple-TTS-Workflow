import { parseResponse } from "../shared/api.js";

export function applyAssetPath(select, path) {
  select.querySelector("[data-pending]")?.remove();
  if (!Array.from(select.options).some(option => option.value === path)) {
    select.add(new Option(path.split(/[\\/]/).pop(), path));
  }
  select.value = path;
  select.dispatchEvent(new Event("change"));
}

export function bindAssetPickers(form, showToast, onChange) {
  const dialog = document.querySelector("#asset-path-dialog");
  const pathInput = document.querySelector("#asset-path-value");
  let editing;
  document.querySelector("#asset-path-cancel").addEventListener("click", () => dialog.close("cancel"));
  dialog.addEventListener("close", () => {
    if (dialog.returnValue !== "apply") return;
    const path = pathInput.value.trim().replace(/^"|"$/g, "");
    if (!path) return;
    const select = editing.querySelector("select");
    applyAssetPath(select, path);
  });

  for (const row of form.querySelectorAll("[data-asset]")) {
    const select = row.querySelector("select");
    const defaultText = select.options[0].text;
    const note = row.querySelector(".asset-note");
    const browse = row.querySelector("[data-folder]");
    const file = row.querySelector("[data-file]");
    const paste = row.querySelector("[data-paste]");
    select.addEventListener("change", () => {
      select.required = select.selectedOptions[0]?.dataset.pending === "true";
      select.title = select.value;
      if (!select.required) {
        select.querySelector("[data-pending]")?.remove();
        const slash = Math.max(select.value.lastIndexOf("/"), select.value.lastIndexOf("\\"));
        note.textContent = select.value.slice(0, slash + 1);
        note.title = select.value;
      }
      onChange(select);
    });
    paste.addEventListener("click", () => {
      editing = row;
      dialog.returnValue = "";
      document.querySelector("#asset-path-label").textContent = row.querySelector("label").textContent + " · 完整文件路径";
      pathInput.value = select.value;
      dialog.showModal();
      pathInput.focus();
      pathInput.select();
    });
    async function openPicker(event) {
      const pickingFile = event.currentTarget === file;
      browse.disabled = paste.disabled = file.disabled = true;
      try {
        const endpoint = pickingFile ? "file/" + select.name : "folder";
        const response = await fetch("/api/gpt-sovits/" + endpoint, {
          method: "POST", headers: { "X-Folder-Picker": "1" },
        });
        const result = await parseResponse(response);
        if (!response.ok) throw new Error(result.detail || "无法打开选择器");
        if (pickingFile) {
          if (result.path) applyAssetPath(select, result.path);
          return;
        }
        if (!result.folder) return;
        const paths = result.files[select.name];
        if (!paths.length) {
          showToast("所选文件夹中没有" + note.dataset.hint + "文件，已保留当前选择");
          return;
        }
        const prefix = result.folder.endsWith(result.separator) ? result.folder : result.folder + result.separator;
        const previous = select.value;
        select.replaceChildren(new Option(defaultText, ""));
        for (const relative of paths) select.add(new Option(relative, prefix + relative));
        if (paths.length === 1) {
          select.selectedIndex = 1;
        } else if (previous && Array.from(select.options).some(option => option.value === previous)) {
          select.value = previous;
        } else {
          const pending = new Option("请选择文件（" + paths.length + " 个可选）", "");
          pending.disabled = true;
          pending.dataset.pending = "true";
          select.add(pending, 0);
          select.selectedIndex = 0;
        }
        note.textContent = result.folder;
        note.title = result.folder;
        select.dispatchEvent(new Event("change"));
        select.focus();
      } catch (error) {
        showToast(error.message || "无法打开文件夹选择器");
      } finally {
        browse.disabled = paste.disabled = file.disabled = false;
      }
    }
    browse.addEventListener("click", openPicker);
    file.addEventListener("click", openPicker);
  }
}

export function bindSovitsPresets(form, showToast, updateReadiness) {
  const picker = document.querySelector("#v2-preset");
  const dialog = document.querySelector("#v2-preset-dialog");
  const name = document.querySelector("#v2-preset-name");
  const error = document.querySelector("#v2-preset-error");
  const cancel = document.querySelector("#v2-preset-cancel");
  const assets = ["gpt_weights", "sovits_weights", "ref_audio_path"];
  const fields = [...assets, "ref_text", "prompt_lang", "text_lang"];
  const current = () => Object.fromEntries(fields.map(key => [key, form.elements[key].value]));
  let manual;
  let applying = false;

  function apply(config) {
    applying = true;
    try {
      for (const key of assets) applyAssetPath(form.elements[key], config[key]);
      for (const key of ["ref_text", "prompt_lang", "text_lang"]) form.elements[key].value = config[key];
      updateReadiness();
    } finally {
      applying = false;
    }
  }

  picker.addEventListener("change", () => {
    if (picker.value) {
      manual ??= current();
      apply(JSON.parse(picker.selectedOptions[0].dataset.config));
    } else if (manual) {
      apply(manual);
      manual = null;
    }
  });
  for (const key of [...fields, "ref_audio"]) {
    const control = form.elements[key];
    control.addEventListener(key === "ref_text" ? "input" : "change", () => {
      if (!applying && form.elements.mode.value === "gpt_sovits_v2") {
        picker.value = "";
        manual = null;
      }
    });
  }
  document.querySelector("#v2-preset-save").addEventListener("click", () => {
    if (assets.some(key => form.elements[key].selectedOptions[0]?.dataset.pending)) {
      return showToast("请先选定权重和参考音频。");
    }
    if (!form.elements.ref_audio_path.value && !form.elements.ref_audio.files.length) return showToast("请先选择参考音频。");
    if (!form.elements.ref_text.value.trim()) return showToast("请先填写参考逐字稿。");
    name.value = "";
    error.textContent = "";
    dialog.showModal();
    name.focus();
  });
  cancel.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", event => { if (cancel.disabled) event.preventDefault(); });
  dialog.querySelector("form").addEventListener("submit", async event => {
    event.preventDefault();
    const submit = dialog.querySelector("button[type=submit]");
    if (submit.disabled) return;
    const config = current();
    const data = new FormData();
    data.set("name", name.value.trim());
    for (const [key, value] of Object.entries(config)) data.set(key, value);
    if (!config.ref_audio_path) data.set("ref_audio", form.elements.ref_audio.files[0]);
    submit.disabled = cancel.disabled = true;
    try {
      const response = await fetch("/api/gpt-sovits/presets", {method: "POST", body: data});
      const saved = await parseResponse(response);
      if (!response.ok) throw new Error(typeof saved.detail === "string" ? saved.detail : "请检查预设名称和配置。");
      const option = new Option(saved.name, saved.name);
      option.dataset.config = JSON.stringify(saved);
      picker.add(option);
      document.getElementById("role-v2").add(option.cloneNode(true));
      manual ??= config;
      picker.value = saved.name;
      apply(saved);
      dialog.close();
      showToast("已保存 V2 预设「" + saved.name + "」");
    } catch (exc) {
      error.textContent = exc.message || "保存失败，请重试。";
    } finally {
      submit.disabled = cancel.disabled = false;
    }
  });
}
