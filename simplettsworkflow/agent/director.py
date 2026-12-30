"""Standalone scene analysis. No voice assets or synthesis model required."""
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..engines.emotion import AssistedSceneInput


class Direction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)
    persona: str = Field("", max_length=200)
    description: str = Field("", max_length=500)
    keywords: list[str] = Field(default_factory=list, max_length=32)
    instruction: str = Field("", max_length=160)
    locked: bool = False

    @model_validator(mode="after")
    def validate_direction(self):
        if len(self.text.splitlines()) != 1:
            raise ValueError("每个 text 只能填写一句台词。")
        if any(not k or len(k) > 60 for k in self.keywords):
            raise ValueError("每个关键词需为 1 至 60 字。")
        if (self.locked or self.instruction) and len(self.instruction) < 2:
            raise ValueError("情绪指令需为 2 至 160 字，锁定前请先填写。")
        return self

    def cue(self, index, speaker, previous, persona=""):
        return AssistedSceneInput(index, self.text, self.description, tuple(self.keywords),
                                  speaker, self.persona or persona, tuple(previous[-3:]))


class SceneLine(Direction):
    speaker: str = Field("", max_length=48, description="临时说话人，无需建角色")
    character: str = Field("", max_length=48, description="已保存角色的名称或 ID")
    context_only: bool = Field(False, description="仅供后续台词参考，不分析本句")


class Scene(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[SceneLine] = Field(min_length=1, max_length=200)

    def prepare(self, characters):
        previous, pending = [], []
        if sum(len(line.text) for line in self.lines) > 40000:
            raise ValueError("单个剧本最多 40000 字。")
        for index, line in enumerate(self.lines, 1):
            name, persona = line.speaker, ""
            if line.character:
                if name:
                    raise ValueError("speaker 和 character 不能同时填写。")
                role = next((r for r in characters if r["id"] == line.character), None)
                role = role or next((r for r in characters if r["name"] == line.character), None)
                if not role:
                    raise ValueError(f"第 {index} 句找不到角色「{line.character}」。")
                name, persona = role["name"], role["options"].get("persona", "")
            if not line.context_only and not line.locked:
                pending.append(line.cue(index, name, previous, persona))
            previous.append((name, line.text))
        return pending


@dataclass(frozen=True)
class AnalysisJob:
    cues: list[AssistedSceneInput]

    def run(self, service):
        return service.emotion_analyzer.analyze_directed(self.cues)
