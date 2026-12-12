import { modeMeta } from "../studio/modes.js";

const key = "tts-preferences-v1";
export const defaults = Object.freeze({
  startMode: "vox_controllable_clone", count: 3, fontSize: 16, rate: 1, volume: 100, playNext: false,
});
export const rates = [0.75, 1, 1.25, 1.5, 2];
const sizes = [16, 18, 21];

export function normalizePreferences(raw = {}) {
  const inRange = (n, low, high) => Number.isInteger(n) && n >= low && n <= high;
  return {
    startMode: Object.hasOwn(modeMeta, raw.startMode) ? raw.startMode : defaults.startMode,
    count: inRange(raw.count, 1, 20) ? raw.count : defaults.count,
    fontSize: sizes.includes(raw.fontSize) ? raw.fontSize : defaults.fontSize,
    rate: rates.includes(raw.rate) ? raw.rate : defaults.rate,
    volume: inRange(raw.volume, 0, 100) ? raw.volume : defaults.volume,
    playNext: raw.playNext === true,
  };
}

export function loadPreferences(storage) {
  try {
    storage ??= localStorage;
    const saved = storage.getItem(key);
    if (saved) return normalizePreferences(JSON.parse(saved));
    return normalizePreferences({ count: Number(storage.getItem("tts-regeneration-count")) });
  } catch {
    return { ...defaults };
  }
}

export function bindPreferences(initial, apply, notify) {
  let current = initial;
  const form = document.querySelector("#settings-form");
  const fields = form.elements;
  const volume = document.querySelector("#volume-value");
  for (const [mode, meta] of Object.entries(modeMeta)) {
    fields.startMode.add(new Option(meta.title + " · " + meta.category, mode));
  }
  for (const size of sizes) fields.fontSize.add(new Option(size + " px", size));
  for (const rate of rates) fields.rate.add(new Option(rate + "×", rate));
  fields.volume.oninput = () => { volume.textContent = fields.volume.value + "%"; };

  function populate(values) {
    for (const [name, value] of Object.entries(values)) {
      if (typeof value === "boolean") fields[name].checked = value;
      else fields[name].value = value;
    }
    fields.volume.oninput();
    form.querySelector("[type=submit]").disabled = false;
  }
  form.querySelector("#defaults").onclick = () => {
    populate(defaults);
    notify("已填入默认值，保存后生效");
  };
  form.onsubmit = event => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const next = normalizePreferences({
      startMode: fields.startMode.value,
      count: fields.count.valueAsNumber,
      fontSize: Number(fields.fontSize.value),
      rate: Number(fields.rate.value),
      volume: fields.volume.valueAsNumber,
      playNext: fields.playNext.checked,
    });
    apply(next, current);
    current = next;
    try {
      localStorage.setItem(key, JSON.stringify(next));
      notify("设置已保存");
    } catch {
      notify("设置已应用，浏览器未允许永久保存");
    }
  };
  return () => populate(current);
}
