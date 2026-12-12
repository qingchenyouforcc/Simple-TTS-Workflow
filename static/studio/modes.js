export const cloneModes = ["vox_controllable_clone", "scene_dubbing", "vox_hifi_clone", "clone"];
export const modeNotes = {
  gpt_sovits_v2: "指定参考音频和逐字稿即可生成。使用自己的 V2 模型时，填写 GPT 和 SoVITS 权重的本机路径。",
  vox_controllable_clone: "用参考音频保留音色，用文字控制情绪、语速和节奏。",
  scene_dubbing: "Qwen3.5 会理解文本情景并设计情绪与表达，再由 VoxCPM2 使用指定音色完成配音。",
  vox_design: "不需要参考音频。描述你想要的声音与语气，VoxCPM2 会直接生成一个新的表达。",
  vox_hifi_clone: "适合更看重音色相似度的场景。需要参考音频及逐字文本，此模式不使用语气描述。",
  clone: "使用 Qwen3-TTS Base 忠实克隆参考音频。表达方式主要来自参考音频本身。",
  voice_design: "使用 Qwen3-TTS VoiceDesign，根据自然语言指令直接设计音色、情绪与说话方式。",
  voice_design_then_clone: "先生成一段符合描述的风格参考音频，再把它复用到多行文本，保持批量输出一致。",
};

export const modeMeta = {
  gpt_sovits_v2: { title: "跨语言克隆", category: "GPT-SoVITS V2" },
  vox_controllable_clone: { title: "可控克隆", category: "VoxCPM2" },
  scene_dubbing: { title: "情景配音", category: "Qwen3.5 + VoxCPM2" },
  vox_design: { title: "语音设计", category: "VoxCPM2" },
  vox_hifi_clone: { title: "Hi-Fi 克隆", category: "VoxCPM2" },
  clone: { title: "参考音频克隆", category: "Qwen3-TTS" },
  voice_design: { title: "语气设计", category: "Qwen3-TTS" },
  voice_design_then_clone: { title: "设计后复用", category: "Qwen3-TTS" },
};

export const visibility = {
  reference_audio: [...cloneModes, "gpt_sovits_v2"],
  general_language: ["clone", "voice_design", "voice_design_then_clone"],
  voice_preset: cloneModes,
  reference_text: ["vox_hifi_clone", "clone", "gpt_sovits_v2"],
  style: ["vox_controllable_clone", "vox_design", "voice_design", "voice_design_then_clone"],
  voice_design_then_clone: ["voice_design_then_clone"],
  vox_params: ["vox_controllable_clone", "scene_dubbing", "vox_design", "vox_hifi_clone"],
};
