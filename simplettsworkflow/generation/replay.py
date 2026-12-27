"""Rebuild a single take from its signed recording, independently of queue lifetime."""
import json

from .dispatch import GenerationJob, REFERENCE_MODES
from ..engines.emotion import EmotionAnalysis
from ..engines.gpt_sovits import GPT_WEIGHT, SOVITS_WEIGHT, local_file
from ..outputs.paths import direct


def replay_take(store, candidate_id, assets):
    path = store.resolve(candidate_id)
    meta = path.parent / "metadata.json"
    if not path.is_file() or not direct(meta) or not meta.is_file():
        raise ValueError("原录音或生成记录已不存在。")
    data = json.loads(meta.read_text(encoding="utf-8"))
    entry = next((row for row in data["items"] if row["filename"] == path.name), None)
    if not entry:
        raise ValueError("生成记录中找不到选中的版本。")
    # A script index, a section's line number and a metadata item ID are distinct.
    line = entry.get("line_index", entry["index"])
    if type(line) is not int or line < 1:
        raise ValueError("原台词编号无效。")
    mode, text = data["mode"], entry["text"]
    ref = gpt = sovits = analyses = None
    if mode in REFERENCE_MODES or mode == "gpt_sovits_v2":
        allowed = assets()

        def asset(value, suffixes):
            file = local_file(value, suffixes)
            if not file or file not in allowed:
                raise ValueError("原参考音频或模型未在本地角色和预设中登记，请核对素材。")
            return file

        ref = asset(entry.get("reference_audio") or data["reference_audio"],
                    (".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac"))
        if mode == "gpt_sovits_v2":
            if data["gpt_weights"] != GPT_WEIGHT:
                gpt = asset(data["gpt_weights"], (".ckpt",))
            if data["sovits_weights"] != SOVITS_WEIGHT:
                sovits = asset(data["sovits_weights"], (".pth",))
    if mode == "scene_dubbing":
        analysis = next((a for a in data.get("emotion_analyses", []) if a["index"] == entry["index"]), None)
        if not analysis or analysis["text"] != text or not analysis["instruction"].strip():
            raise ValueError("该版本缺少对应的配音指令。")
        analyses = [EmotionAnalysis(1, text, analysis["instruction"], description=analysis.get("description"),
                                    keywords=tuple(analysis.get("keywords") or ()))]
    language = data.get("language") or "Auto"
    job = GenerationJob(
        mode=mode, texts=[text], ref_audio_path=ref, ref_text=data.get("reference_text", ""),
        style=data.get("style_instruction", ""), language=language,
        design_ref_text=data.get("reference_text", ""), reused_analyses=analyses,
        cfg_value=data.get("cfg_value", 2), inference_timesteps=data.get("inference_timesteps", 10),
        normalize=data.get("normalize", False), denoise=data.get("denoise", False),
        gpt=gpt, sovits=sovits, text_lang=language, prompt_lang=data.get("prompt_lang", "auto"),
    )
    return job, (path.parent, [line])
