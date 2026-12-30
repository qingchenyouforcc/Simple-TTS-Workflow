"""Dispatch validated text and resolved local files without depending on FastAPI."""

from dataclasses import dataclass
from pathlib import Path

from ..outputs.paths import RoleOutput
from ..engines.emotion import AssistedSceneInput, EmotionAnalysis
from ..engines.tts import (
    MODE_CLONE,
    MODE_GPT_SOVITS_V2,
    MODE_SCENE_DUBBING,
    MODE_VOX_CONTROLLABLE_CLONE,
    MODE_VOX_DESIGN,
    MODE_VOX_HIFI_CLONE,
    MODE_VOICE_DESIGN,
    MODE_VOICE_DESIGN_THEN_CLONE,
    GenerationResult,
    QwenTTSService,
    SCENE_DUBBING_MODE_AUTO,
)

TRANSCRIPT_MODES = frozenset({MODE_CLONE, MODE_VOX_HIFI_CLONE})
REFERENCE_MODES = TRANSCRIPT_MODES | {MODE_VOX_CONTROLLABLE_CLONE, MODE_SCENE_DUBBING}


@dataclass(frozen=True, kw_only=True)
class GenerationJob:
    mode: str
    texts: list[str]
    style: str = ""
    persona: str = ""
    director_inputs: list[AssistedSceneInput] | None = None
    language: str = "Auto"
    ref_audio_path: Path | None = None
    ref_text: str = ""
    design_ref_text: str = ""
    cfg_value: float = 2.0
    inference_timesteps: int = 10
    normalize: bool = False
    denoise: bool = False
    role_output: RoleOutput | None = None
    scene_mode: str = SCENE_DUBBING_MODE_AUTO
    assisted_inputs: list[AssistedSceneInput] | None = None
    reused_analyses: list[EmotionAnalysis] | None = None
    text_lang: str = "auto"
    prompt_lang: str = "auto"
    gpt: Path | None = None
    sovits: Path | None = None

    def _output_options(self):
        return {"role_output": self.role_output} if self.role_output else {}

    def run(self, service: QwenTTSService) -> GenerationResult:
        if self.mode == MODE_GPT_SOVITS_V2:
            return service.generate_gpt_sovits_v2(
                texts=self.texts, ref_audio_path=self.ref_audio_path, ref_text=self.ref_text,
                text_lang=self.text_lang, prompt_lang=self.prompt_lang, gpt=self.gpt, sovits=self.sovits,
                **self._output_options(),
            )
        if self.mode in {MODE_CLONE, MODE_VOICE_DESIGN, MODE_VOICE_DESIGN_THEN_CLONE}:
            return self._run_qwen(service)
        return self._run_vox(service)

    def _run_qwen(self, service: QwenTTSService) -> GenerationResult:
        options = dict(texts=self.texts, language=self.language, emotion_instruction=self.style, **self._output_options())
        if self.mode == MODE_CLONE:
            return service.generate_voice_clone(
                ref_audio_path=self.ref_audio_path, ref_text=self.ref_text, **options,
            )
        if self.mode == MODE_VOICE_DESIGN:
            return service.generate_voice_design(**options)
        return service.generate_voice_design_then_clone(design_ref_text=self.design_ref_text, **options)

    def _run_vox(self, service: QwenTTSService) -> GenerationResult:
        options = dict(
            texts=self.texts, cfg_value=self.cfg_value, inference_timesteps=self.inference_timesteps,
            normalize=self.normalize, denoise=self.denoise, **self._output_options(),
        )
        if self.mode == MODE_SCENE_DUBBING:
            if self.reused_analyses is not None:
                options["reused_analyses"] = self.reused_analyses
            elif self.director_inputs:
                options["reused_analyses"] = service.emotion_analyzer.analyze_directed(self.director_inputs)
            return service.generate_scene_dubbing(
                ref_audio_path=self.ref_audio_path, scene_dubbing_mode=self.scene_mode,
                assisted_inputs=self.assisted_inputs, **options,
            )
        options["style_instruction"] = self.style
        if self.mode == MODE_VOX_DESIGN:
            return service.generate_vox_design(**options)
        if self.mode == MODE_VOX_CONTROLLABLE_CLONE:
            return service.generate_vox_controllable_clone(ref_audio_path=self.ref_audio_path, **options)
        if self.mode == MODE_VOX_HIFI_CLONE:
            return service.generate_vox_hifi_clone(
                ref_audio_path=self.ref_audio_path, ref_text=self.ref_text, **options,
            )
        raise ValueError(f"Unsupported generation mode: {self.mode}")
