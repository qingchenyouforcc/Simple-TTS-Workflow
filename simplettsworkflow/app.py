from __future__ import annotations

import logging
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from .candidates import CandidateStore
from . import sovits_presets
from .folder_picker import ASSET_TYPES, choose_asset, choose_folder, folder_files
from .gpt_sovits import LANGUAGES as GPT_SOVITS_LANGUAGES, local_file

from .emotion import AssistedSceneInput, EmotionAnalysis, parse_assisted_scene_blocks
from .logging_config import configure_application_logging
from .settings import BASE_DIR, OUTPUT_DIR, ROLE_DIR, UPLOAD_DIR
from .tts import (
    MODE_CLONE,
    MODE_GPT_SOVITS_V2,
    MODE_SCENE_DUBBING,
    MODE_VOX_CONTROLLABLE_CLONE,
    MODE_VOX_DESIGN,
    MODE_VOX_HIFI_CLONE,
    MODE_VOICE_DESIGN,
    MODE_VOICE_DESIGN_THEN_CLONE,
    QwenTTSService,
    SCENE_DUBBING_MODE_ASSISTED,
    SCENE_DUBBING_MODE_AUTO,
    split_text_lines,
)
from .voice_presets import VoicePreset, find_voice_preset, load_voice_presets


configure_application_logging()
logger = logging.getLogger(__name__)
app = FastAPI(title="Simple Qwen3-TTS Workflow")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
service = QwenTTSService()
SOVITS_PRESET_DIR = BASE_DIR / ".local-state" / "gpt-sovits-v2-presets"
candidate_store = CandidateStore(OUTPUT_DIR, BASE_DIR / ".local-state" / "candidate-key")


class CandidateSelection(BaseModel):
    selected: str
    discard: list[str] = Field(default_factory=list, max_length=1000)


class RetainCandidatesRequest(BaseModel):
    groups: list[CandidateSelection] = Field(min_length=1, max_length=1000)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ROLE_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.mount("/outputs", StaticFiles(directory=str(OUTPUT_DIR)), name="outputs")
logger.info(
    "Application initialized: base_dir=%s output_dir=%s role_dir=%s upload_dir=%s",
    BASE_DIR,
    OUTPUT_DIR,
    ROLE_DIR,
    UPLOAD_DIR,
)


@app.middleware("http")
async def log_http_request(request: Request, call_next):
    started_at = time.perf_counter()
    log = logger.debug if request.url.path.startswith(("/static/", "/outputs/")) else logger.info
    log("HTTP request started: method=%s path=%s", request.method, request.url.path)
    try:
        response = await call_next(request)
    except Exception:
        logger.exception(
            "HTTP request failed: method=%s path=%s elapsed=%.2fs",
            request.method,
            request.url.path,
            time.perf_counter() - started_at,
        )
        raise
    log(
        "HTTP request completed: method=%s path=%s status=%s elapsed=%.2fs",
        request.method,
        request.url.path,
        response.status_code,
        time.perf_counter() - started_at,
    )
    return response


@app.get("/")
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {
        "gpt_sovits_languages": GPT_SOVITS_LANGUAGES,
        "sovits_presets": sovits_presets.list_presets(SOVITS_PRESET_DIR),
    })


@app.get("/api/voice-presets")
async def voice_presets():
    presets = load_voice_presets(ROLE_DIR)
    logger.info(
        "Voice presets loaded: count=%s names=%s",
        len(presets),
        [preset.name for preset in presets],
    )
    return JSONResponse({"presets": [preset.to_response() for preset in presets]})


@app.post("/api/gpt-sovits/presets", status_code=201)
def save_sovits_preset(name: str = Form(...), ref_text: str = Form(...),
                       gpt_weights: str = Form(""), sovits_weights: str = Form(""),
                       ref_audio_path: str = Form(""), ref_audio: UploadFile | None = File(None),
                       prompt_lang: str = Form("auto"), text_lang: str = Form("auto")):
    try:
        return sovits_presets.save_preset(SOVITS_PRESET_DIR, name, gpt_weights, sovits_weights,
                                         ref_audio_path, ref_audio, ref_text, prompt_lang, text_lang)
    except FileExistsError as exc:
        raise HTTPException(409, "已有同名 V2 预设，请使用其他名称。") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _check_local_picker(request: Request):
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or request.headers.get("X-Folder-Picker") != "1"):
        raise HTTPException(403, "请在运行工作台的本机打开文件夹选择器。")


@app.post("/api/gpt-sovits/file/{asset}")
def select_sovits_file(request: Request, asset: str):
    _check_local_picker(request)
    if asset not in ASSET_TYPES:
        raise HTTPException(400, "未知的文件类型。")
    try:
        path = choose_asset(asset)
        return {"path": str(path) if path else None}
    except Exception as exc:
        logger.exception("Failed to open local file picker")
        raise HTTPException(500, "无法打开本机文件选择器，请检查桌面会话或手动填写路径。") from exc


@app.post("/api/gpt-sovits/folder")
def select_sovits_folder(request: Request):
    _check_local_picker(request)
    try:
        folder = choose_folder()
        if folder is None:
            return {"folder": None}
        return {"folder": str(folder), "separator": os.sep, "files": folder_files(folder)}
    except Exception as exc:
        logger.exception("Failed to open local folder picker")
        raise HTTPException(500, "无法打开或读取本机文件夹，请检查桌面会话或手动填写路径。") from exc


@app.post("/api/generate")
async def generate(
    ref_audio: UploadFile | None = File(None),
    mode: str = Form(MODE_VOX_CONTROLLABLE_CLONE),
    scene_dubbing_mode: str = Form(SCENE_DUBBING_MODE_AUTO),
    voice_preset: str = Form(""),
    ref_text: str = Form(""),
    texts: str = Form(""),
    language: str = Form("Auto"),
    text_lang: str = Form("auto"),
    prompt_lang: str = Form("auto"),
    gpt_weights: str = Form(""),
    sovits_weights: str = Form(""),
    ref_audio_path_input: str = Form("", alias="ref_audio_path"),
    emotion_instruction: str = Form(""),
    design_ref_text: str = Form(""),
    cfg_value: float = Form(2.0),
    inference_timesteps: int = Form(10),
    normalize: bool = Form(False),
    denoise: bool = Form(False),
    scene_analyses: str = Form(""),
    batch_candidate: str = Form(""),
    batch_lines: str = Form(""),
):
    request_started_at = time.perf_counter()
    assisted_inputs: list[AssistedSceneInput] | None = None
    if mode == MODE_SCENE_DUBBING:
        if scene_dubbing_mode not in {
            SCENE_DUBBING_MODE_AUTO,
            SCENE_DUBBING_MODE_ASSISTED,
        }:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported scene dubbing mode: {scene_dubbing_mode}",
            )
        if scene_dubbing_mode == SCENE_DUBBING_MODE_ASSISTED:
            try:
                assisted_inputs = parse_assisted_scene_blocks(texts)
            except ValueError as exc:
                logger.warning(
                    "Assisted scene input rejected before model or output setup: error=%s",
                    exc,
                )
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            lines = [item.text for item in assisted_inputs]
        else:
            lines = split_text_lines(texts)
    else:
        lines = split_text_lines(texts)
    if not lines:
        raise HTTPException(status_code=400, detail="At least one target text line is required.")

    batch_dir = None
    if batch_candidate:
        try:
            batch_dir = candidate_store.resolve(batch_candidate).parent
            line_numbers = json.loads(batch_lines)
            if (not isinstance(line_numbers, list) or len(line_numbers) != len(lines)
                    or any(type(n) is not int or n < 1 for n in line_numbers)
                    or not (batch_dir / "metadata.json").is_file()):
                raise ValueError("无效的批次或台词编号。")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    reused_analyses = None
    if scene_analyses:
        try:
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
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    logger.info(
        "TTS request received: mode=%s scene_dubbing_mode=%s items=%s language=%s cfg=%s "
        "steps=%s normalize=%s denoise=%s has_ref_audio=%s has_style=%s",
        mode,
        scene_dubbing_mode if mode == MODE_SCENE_DUBBING else "",
        len(lines),
        language,
        cfg_value,
        inference_timesteps,
        normalize,
        denoise,
        ref_audio is not None and bool(ref_audio.filename),
        bool(emotion_instruction.strip()),
    )

    try:
        preset = None
        if mode in {MODE_VOX_CONTROLLABLE_CLONE, MODE_SCENE_DUBBING, MODE_VOX_HIFI_CLONE, MODE_CLONE}:
            preset = _get_requested_preset(voice_preset)
        if mode == MODE_VOX_CONTROLLABLE_CLONE:
            ref_audio_path, _ = _resolve_reference_material(ref_audio, ref_text, preset, require_text=False)
            result = service.generate_vox_controllable_clone(
                ref_audio_path=ref_audio_path,
                texts=lines,
                style_instruction=emotion_instruction,
                cfg_value=cfg_value,
                inference_timesteps=inference_timesteps,
                normalize=normalize,
                denoise=denoise,
            )
        elif mode == MODE_SCENE_DUBBING:
            ref_audio_path, _ = _resolve_reference_material(ref_audio, ref_text, preset, require_text=False)
            result = service.generate_scene_dubbing(
                ref_audio_path=ref_audio_path,
                texts=lines,
                scene_dubbing_mode=scene_dubbing_mode,
                assisted_inputs=assisted_inputs,
                **({"reused_analyses": reused_analyses} if reused_analyses is not None else {}),
                cfg_value=cfg_value,
                inference_timesteps=inference_timesteps,
                normalize=normalize,
                denoise=denoise,
            )
        elif mode == MODE_VOX_DESIGN:
            result = service.generate_vox_design(
                texts=lines,
                style_instruction=emotion_instruction,
                cfg_value=cfg_value,
                inference_timesteps=inference_timesteps,
                normalize=normalize,
                denoise=denoise,
            )
        elif mode == MODE_VOX_HIFI_CLONE:
            ref_audio_path, resolved_ref_text = _resolve_reference_material(ref_audio, ref_text, preset)
            result = service.generate_vox_hifi_clone(
                ref_audio_path=ref_audio_path,
                ref_text=resolved_ref_text,
                texts=lines,
                style_instruction=emotion_instruction,
                cfg_value=cfg_value,
                inference_timesteps=inference_timesteps,
                normalize=normalize,
                denoise=denoise,
            )
        elif mode == MODE_GPT_SOVITS_V2:
            if voice_preset.strip():
                raise ValueError("GPT-SoVITS V2 请单独指定参考音频和逐字稿。")
            gpt = local_file(gpt_weights, (".ckpt",))
            sovits = local_file(sovits_weights, (".pth",))
            ref_audio_path = local_file(ref_audio_path_input, (".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aac"))
            if ref_audio_path is None:
                ref_audio_path, ref_text = _resolve_reference_material(ref_audio, ref_text, None)
            elif ref_audio and ref_audio.filename:
                raise ValueError("参考音频请选择本地路径或上传文件其中一种。")
            result = await run_in_threadpool(
                service.generate_gpt_sovits_v2, ref_audio_path=ref_audio_path, ref_text=ref_text,
                texts=lines, text_lang=text_lang, prompt_lang=prompt_lang, gpt=gpt, sovits=sovits,
            )
        elif mode == MODE_CLONE:
            ref_audio_path, resolved_ref_text = _resolve_reference_material(ref_audio, ref_text, preset)
            result = service.generate_voice_clone(
                ref_audio_path=ref_audio_path,
                ref_text=resolved_ref_text,
                texts=lines,
                language=language,
                emotion_instruction=emotion_instruction,
            )
        elif mode == MODE_VOICE_DESIGN:
            result = service.generate_voice_design(
                texts=lines,
                language=language,
                emotion_instruction=emotion_instruction,
            )
        elif mode == MODE_VOICE_DESIGN_THEN_CLONE:
            result = service.generate_voice_design_then_clone(
                texts=lines,
                language=language,
                emotion_instruction=emotion_instruction,
                design_ref_text=design_ref_text,
            )
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported generation mode: {mode}")
        if batch_dir is not None:
            result = candidate_store.collect_generation(result, batch_dir, line_numbers)
    except HTTPException:
        raise
    except ValueError as exc:
        logger.warning(
            "TTS request rejected: mode=%s elapsed=%.2fs error=%s",
            mode,
            time.perf_counter() - request_started_at,
            exc,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "TTS generation failed: mode=%s elapsed=%.2fs",
            mode,
            time.perf_counter() - request_started_at,
        )
        raise HTTPException(status_code=500, detail=f"TTS generation failed: {exc}") from exc

    logger.info(
        "TTS request completed: mode=%s outputs=%s output_dir=%s elapsed=%.2fs",
        mode,
        len(result.items),
        result.output_dir,
        time.perf_counter() - request_started_at,
    )
    return JSONResponse(
        {
            "output_dir": result.output_dir,
            "items": [_serialize_audio(item) for item in result.items],
            "emotion_analyses": [
                _serialize_emotion_analysis(analysis)
                for analysis in getattr(result, "emotion_analyses", [])
            ],
        }
    )


@app.post("/api/results/retain")
def retain_candidates(request: RetainCandidatesRequest):
    try:
        removed = candidate_store.retain([group.model_dump() for group in request.groups])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="清理文件失败，请检查文件权限后重试。") from exc
    return {"removed": removed}


def _serialize_audio(item) -> dict:
    data = dict(item.__dict__)
    # Services used by integrations may return paths outside the output root.
    if Path(item.path).resolve().is_relative_to(candidate_store.root):
        data["candidate_id"] = candidate_store.token(item.path)
    return data


def _get_requested_preset(voice_preset: str) -> VoicePreset | None:
    preset_name = voice_preset.strip()
    if not preset_name:
        return None
    preset = find_voice_preset(ROLE_DIR, preset_name)
    if preset is None:
        raise HTTPException(status_code=400, detail=f"Unknown voice preset: {preset_name}")
    return preset


def _resolve_reference_material(
    ref_audio: UploadFile | None,
    ref_text: str,
    preset: VoicePreset | None,
    *,
    require_text: bool = True,
) -> tuple[Path, str]:
    if preset is not None:
        return preset.audio_path, preset.ref_text

    if ref_audio is None or not ref_audio.filename:
        raise HTTPException(status_code=400, detail="Reference audio is required.")
    resolved_ref_text = ref_text.strip()
    if require_text and not resolved_ref_text:
        raise HTTPException(status_code=400, detail="Reference text is required.")
    return _save_upload(ref_audio), resolved_ref_text


def _save_upload(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "reference.wav").suffix or ".wav"
    run_dir = UPLOAD_DIR / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir.mkdir(parents=True, exist_ok=False)
    destination = run_dir / f"reference{suffix}"
    with destination.open("wb") as file_obj:
        shutil.copyfileobj(upload.file, file_obj)
    logger.info("Saved reference upload: filename=%s path=%s", upload.filename, destination)
    return destination


def _serialize_emotion_analysis(analysis) -> dict:
    return {
        "index": analysis.index,
        "text": analysis.text,
        "instruction": analysis.instruction,
        "description": getattr(analysis, "description", None),
        "keywords": list(getattr(analysis, "keywords", ()) or ()),
    }
