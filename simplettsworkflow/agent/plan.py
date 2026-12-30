"""Resolve saved speakers without accepting filesystem paths from clients."""
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .director import Direction
from ..desktop.folder_picker import ASSET_TYPES
from ..engines.emotion import EmotionAnalysis
from ..engines.gpt_sovits import LANGUAGES, local_file
from ..generation.dispatch import GenerationJob, REFERENCE_MODES, TRANSCRIPT_MODES
from ..outputs.paths import RoleOutput
from ..presets import sovits
from ..presets.characters import character_root, list_characters, read_character
from ..presets.voice import load_voice_presets, voice_id


class Line(Direction):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    character: str = Field("", max_length=48, description="本地角色名或角色 ID")
    voice: str = Field("", max_length=48, description="普通音色名，使用 VoxCPM2 可控克隆")
    v2: str = Field("", max_length=80, description="GPT-SoVITS V2 预设名")
    style: str = Field("", max_length=500, description="语气或情景配音的直接表演指令")

    @model_validator(mode="after")
    def validate_line(self):
        if sum(map(bool, (self.character, self.voice, self.v2))) != 1:
            raise ValueError("每句请选择且仅选择 character、voice、v2 中的一项。")
        if self.style and self.instruction:
            raise ValueError("style 和 instruction 只能填一项。")
        return self


class Script(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field("", max_length=100)
    lines: list[Line] = Field(min_length=1, max_length=200)
    cfg_value: float = Field(2, ge=1, le=3)
    inference_timesteps: int = Field(10, ge=4, le=30)
    normalize: bool = False
    denoise: bool = False

    @model_validator(mode="after")
    def check_length(self):
        if sum(len(line.text) for line in self.lines) > 40000:
            raise ValueError("单个任务最多 40000 字。")
        return self


class Submission(Script):
    start: bool = Field(True, description="false 表示仅同步草稿，等待确认")
    request_id: str = Field("", max_length=100, description="重试时沿用，避免重复生成")


@dataclass(frozen=True)
class Plan:
    lines: list[dict]
    parts: list[GenerationJob]


class Speakers:
    def __init__(self, database: Path, voices: Path, v2_root: Path):
        self.root = character_root(database)
        self.characters = list_characters(database)
        self.voices = {v.name: v for v in load_voice_presets(voices)}
        self.by_id = {voice_id(v.config_path): v for v in self.voices.values()}
        self.v2 = {v["name"]: v for v in sovits.list_presets(v2_root)}

    def catalog(self):
        return {
            "characters": [{k: r[k] for k in ("id", "name", "engine")} | {"persona": r["options"].get("persona", "")} for r in self.characters],
            "voices": list(self.voices),
            "v2": list(self.v2),
        }

    def resolve(self, line: Line) -> GenerationJob:
        reference = gpt = sovits_path = None
        opts = {}
        preset = line.voice
        if line.character:
            role = next((r for r in self.characters if r["id"] == line.character), None)
            role = role or next((r for r in self.characters if r["name"] == line.character), None)
            if not role or not (record := read_character(self.root, role["id"])):
                raise ValueError(f"本地角色「{line.character}」不存在。")
            saved, reference = record
            name, mode, opts, preset = (saved[k] for k in ("name", "engine", "options", "preset"))
        elif line.v2:
            name, mode = line.v2, "gpt_sovits_v2"
        else:
            name, mode = line.voice, "vox_controllable_clone"

        ref_text = opts.get("ref_text", "")
        if mode in REFERENCE_MODES and (preset or opts.get("voiceId")):
            voice = self.by_id.get(opts.get("voiceId")) or self.voices.get(preset)
            if not voice:
                raise ValueError(f"找不到关联音色「{preset}」。")
            reference, ref_text = voice.audio_path, voice.ref_text
        if mode == "gpt_sovits_v2":
            key = line.v2 or opts.get("v2Preset")
            if key:
                if key not in self.v2:
                    raise ValueError(f"V2 预设「{key}」不存在。")
                opts = {**self.v2[key], **{k: v for k, v in opts.items() if v}}
                ref_text = opts["ref_text"]
            reference = reference or local_file(opts.get("ref_audio_path", ""), ASSET_TYPES["ref_audio_path"][1])
            gpt = local_file(opts.get("gpt_weights", ""), (".ckpt",))
            sovits_path = local_file(opts.get("sovits_weights", ""), (".pth",))
            if any((opts.get(k) or "auto") not in LANGUAGES for k in ("text_lang", "prompt_lang")):
                raise ValueError("V2 预设语言无效。")
        if mode in REFERENCE_MODES or mode == "gpt_sovits_v2":
            if not reference or not reference.is_file():
                raise ValueError(f"「{name}」缺少参考音频。")
            if (mode in TRANSCRIPT_MODES or mode == "gpt_sovits_v2") and not ref_text.strip():
                raise ValueError(f"「{name}」缺少参考逐字稿。")
        if line.style and mode in {"gpt_sovits_v2", "vox_hifi_clone", "clone"}:
            raise ValueError(f"{mode} 不支持 style。")
        style = line.style or opts.get("emotion_instruction", "")
        if mode in {"voice_design", "voice_design_then_clone"} and not style.strip():
            raise ValueError("请填写 style 或在角色中保存语气描述。")
        if mode == "voice_design_then_clone" and not opts.get("design_ref_text", "").strip():
            raise ValueError("角色缺少设计参考文本。")
        if mode == "scene_dubbing":
            style = line.instruction or line.style
            if style and not 2 <= len(style) <= 160:
                raise ValueError("情景配音的直接指令需为 2 至 160 字。")
        return GenerationJob(
            role_output=RoleOutput(name), mode=mode, texts=[], style=style, persona=opts.get("persona", ""),
            ref_audio_path=reference, ref_text=ref_text, language=opts.get("language") or "Auto",
            design_ref_text=opts.get("design_ref_text", ""), gpt=gpt, sovits=sovits_path,
            prompt_lang=opts.get("prompt_lang") or "auto", text_lang=opts.get("text_lang") or "auto",
        )

    def plan(self, script: Script) -> Plan:
        lines, parts = [], []
        resolved = {}
        history = []
        previous = None
        for index, line in enumerate(script.lines, 1):
            key = (line.character, line.voice, line.v2, line.style, line.instruction)
            if key not in resolved:
                try:
                    resolved[key] = self.resolve(line)
                except ValueError as exc:
                    raise ValueError(f"第 {index} 句：{exc}") from exc
            job = resolved[key]
            if job.mode != "scene_dubbing" and (line.instruction or line.persona or line.description or line.keywords):
                raise ValueError(f"第 {index} 句：导演字段仅用于情景配音角色。")
            lines.append(dict(index=index, role=job.role_output.name, mode=job.mode,
                              text=line.text, style=job.style, instruction=line.instruction, locked=line.locked,
                              description=line.description, keywords=line.keywords, persona=line.persona or job.persona))
            # Publish short sections in script order and allow cancellation between them.
            if previous != key or len(parts[-1].texts) >= 8:
                parts.append(replace(job, texts=[], director_inputs=[], cfg_value=script.cfg_value,
                                     inference_timesteps=script.inference_timesteps,
                                     normalize=script.normalize, denoise=script.denoise,
                                     reused_analyses=[] if job.mode == "scene_dubbing" and job.style else None))
            part = parts[-1]
            part.texts.append(line.text)
            if part.reused_analyses is not None:
                part.reused_analyses.append(EmotionAnalysis(len(part.texts), line.text, part.style,
                                                            line.description or None, tuple(line.keywords)))
            elif part.mode == "scene_dubbing":
                part.director_inputs.append(line.cue(len(part.texts), part.role_output.name, history, part.persona))
            history.append((part.role_output.name, line.text))
            previous = key
        return Plan(lines, parts)
