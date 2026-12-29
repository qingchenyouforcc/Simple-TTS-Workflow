const headers = { "X-Studio-Settings": "1", "Content-Type": "application/json" };

async function request(path, options = {}) {
  const response = await fetch("/api/settings" + path, { headers, cache: "no-store", ...options });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "读取本机设置失败");
  return result;
}

export function bindEngines() {
  const panel = document.getElementById("engine-panel");
  const form = document.getElementById("engine-form");
  const status = document.getElementById("engine-status");
  const note = document.getElementById("device-note");
  const fields = form.elements;
  const save = form.querySelector("button");
  let loaded = false;
  for (const key of ["VOXCPM_CUDA_GRAPH", "VOXCPM_REFERENCE_CACHE", "HF_HUB_OFFLINE"]) {
    fields[key].add(new Option("默认", ""));
    fields[key].add(new Option("开启", "1"));
    fields[key].add(new Option("关闭", "0"));
  }

  panel.ontoggle = async () => {
    if (!panel.open || loaded) return;
    loaded = true;
    status.textContent = "读取本机设置…";
    try {
      const {values, overrides} = await request("");
      for (const [key, value] of Object.entries(values)) {
        const field = fields[key];
        if (field.options && !Array.from(field.options).some(o => o.value === value)) {
          field.add(new Option("已保存设备 " + value, value));
        }
        field.value = value;
      }
      form.querySelector("fieldset").disabled = save.disabled = false;
      status.textContent = overrides.length ? "环境配置优先生效 · " + overrides.join("、") : "";
    } catch (error) {
      status.textContent = error.message;
      loaded = false;
      return;
    }

    note.textContent = "正在检测 CUDA 与 Vulkan 设备…";
    try {
      const {cuda, vulkan, preferred} = await request("/devices");
      for (const [select, devices, type] of [
        [fields.CUDA_VISIBLE_DEVICES, cuda, "CUDA"],
        [fields.QWEN_EMOTION_MAIN_GPU, vulkan, "Vulkan"],
      ]) {
        for (const [id, name] of Object.entries(devices)) {
          const label = type + " " + id + " · " + name;
          const option = Array.from(select.options).find(o => o.value === id);
          if (option) option.text = label;
          else select.add(new Option(label, id));
        }
      }
      note.textContent = (Object.keys(cuda).length ? "CUDA · " + Object.values(cuda).join("、") : "未检测到 CUDA")
        + (preferred == null ? "。未识别 Vulkan，自动模式由引擎选择。" : "。自动分析设备 · " + vulkan[preferred])
        + " 便携版请在首次准备依赖后刷新。";
    } catch {
      note.textContent = "设备检测失败，仍可使用自动模式。";
    }
  };

  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    try {
      const values = Object.fromEntries(new FormData(form));
      await request("", {method: "PUT", body: JSON.stringify(values)});
      status.textContent = "本机设置已保存，重启服务后生效。";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  };
}
