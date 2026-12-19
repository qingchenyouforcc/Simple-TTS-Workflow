// Legacy profiles and portable packs refer to voices by explicit preset name.
export function resolveVoice(presets, entry) {
  const id = entry.options?.voiceId;
  return (id && presets.find(item => item.voice_id === id)) ||
    presets.find(item => item.name === entry.preset);
}

// Keep unresolved references through autosaves until the user chooses a replacement.
export function selectReference(select, name, id = "") {
  select.querySelector("[data-missing]")?.remove();
  select.value = name || "";
  if (name && select.selectedIndex < 0) {
    const option = new Option(name + "（暂不可用）", name);
    option.dataset.missing = id;
    option.disabled = true;
    select.add(option);
    select.value = name;
  }
}

export function selectedVoiceId(presets, select) {
  return presets.find(item => item.name === select.value)?.voice_id ||
    select.selectedOptions[0]?.dataset.missing || "";
}
