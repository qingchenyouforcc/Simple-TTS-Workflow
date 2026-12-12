"""Validate generation inputs before touching uploads or loading models."""

import json
from pathlib import Path

from .candidates import CandidateStore
from ..engines.emotion import AssistedSceneInput, EmotionAnalysis, parse_assisted_scene_blocks
from ..engines.tts import (
    MODE_SCENE_DUBBING,
    SCENE_DUBBING_MODE_ASSISTED,
    SCENE_DUBBING_MODE_AUTO,
    split_text_lines,
)


def parse_targets(
    mode: str, scene_mode: str, texts: str,
) -> tuple[list[str], list[AssistedSceneInput] | None]:
    assisted = None
    if mode == MODE_SCENE_DUBBING and scene_mode != SCENE_DUBBING_MODE_AUTO:
        if scene_mode != SCENE_DUBBING_MODE_ASSISTED:
            raise ValueError(f"Unsupported scene dubbing mode: {scene_mode}")
        assisted = parse_assisted_scene_blocks(texts)
        lines = [item.text for item in assisted]
    else:
        lines = split_text_lines(texts)
    if not lines:
        raise ValueError("At least one target text line is required.")
    return lines, assisted


def resolve_batch(
    store: CandidateStore, candidate: str, batch_lines: str, count: int,
) -> tuple[Path, list[int]] | None:
    if not candidate:
        return None
    directory = store.resolve(candidate).parent
    numbers = json.loads(batch_lines)
    if (
        not isinstance(numbers, list)
        or len(numbers) != count
        or any(type(n) is not int or n < 1 for n in numbers)
        or not (directory / "metadata.json").is_file()
    ):
        raise ValueError("无效的批次或台词编号。")
    return directory, numbers


def parse_reused_analyses(
    mode: str,
    scene_analyses: str,
    lines: list[str],
    assisted_inputs: list[AssistedSceneInput] | None,
) -> list[EmotionAnalysis] | None:
    if not scene_analyses:
        return None
    if mode != MODE_SCENE_DUBBING:
        raise ValueError("只有情景配音支持复用情绪指令。")
    values = json.loads(scene_analyses)
    if not isinstance(values, list) or len(values) != len(lines):
        raise ValueError("复用指令条数与文本不一致。")
    reused_analyses = []
    for index, (value, text) in enumerate(zip(values, lines), start=1):
        if not isinstance(value, dict) or value.get("text") != text:
            raise ValueError("复用指令的原句与目标文本不一致。")
        instruction = value.get("instruction")
        if not isinstance(instruction, str) or not 2 <= len(instruction.strip()) <= 160:
            raise ValueError("复用情绪指令无效。")
        guidance = assisted_inputs[index - 1] if assisted_inputs else None
        reused_analyses.append(EmotionAnalysis(
            index=index, text=text, instruction=instruction,
            description=guidance.description if guidance else None,
            keywords=guidance.keywords if guidance else (),
        ))
    return reused_analyses
