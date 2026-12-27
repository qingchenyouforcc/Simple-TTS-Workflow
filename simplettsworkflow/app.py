from __future__ import annotations

import hashlib
import logging
import os
import shutil
import time
from datetime import datetime
from threading import Lock
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from .agent.routes import agent_router
from .outputs.paths import RoleOutput
from .outputs.routes import output_router
from .generation.progress import lookup, report, tracking
from .generation.candidates import CandidateStore
from .presets import sovits as sovits_presets
from .desktop.runtime import prepare_engines
from .desktop.folder_picker import ASSET_TYPES, choose_asset, choose_folder, folder_files
from .engines.gpt_sovits import LANGUAGES as GPT_SOVITS_LANGUAGES, local_file

from .generation.dispatch import GenerationJob, REFERENCE_MODES, TRANSCRIPT_MODES
from .generation.inputs import parse_reused_analyses, parse_targets, resolve_batch
from .logging_config import configure_application_logging
from .settings import BASE_DIR, OUTPUT_DIR, ROLE_DIR, UPLOAD_DIR
from .engines.tts import (
    MODE_GPT_SOVITS_V2,
    MODE_SCENE_DUBBING,
    MODE_VOX_CONTROLLABLE_CLONE,
    QwenTTSService,
    SCENE_DUBBING_MODE_AUTO,
)
from .presets.routes import profile_router
from .presets.voice import VoicePreset, find_voice_preset, load_voice_presets


configure_application_logging()
logger = logging.getLogger(__name__)
app = FastAPI(title="Simple TTS Workflow", version="1.1.0")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
service = QwenTTSService()
SOVITS_PRESET_DIR = BASE_DIR / ".local-state" / "gpt-sovits-v2-presets"
CHARACTER_DB = BASE_DIR / ".local-state" / "characters.sqlite3"
candidate_store = CandidateStore(OUTPUT_DIR, BASE_DIR / ".local-state" / "candidate-key")


class CandidateSelection(BaseModel):
    selected: str
    discard: list[str] = Field(default_factory=list, max_length=1000)


class RetainCandidatesRequest(BaseModel):
    groups: list[CandidateSelection] = Field(min_length=1, max_length=1000)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ROLE_DIR.mkdir(parents=True, exist_ok=True)


def _studio_asset_base() -> str:
    # A shared URL prefix also versions relative ES module imports.
    digest = hashlib.sha256()
    for folder, pattern in (("templates", "*.html"), ("static", "*.css"), ("static", "*.js")):
        for path in sorted((BASE_DIR / folder).rglob(pattern)):
            digest.update(path.relative_to(BASE_DIR).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return "/static/v-" + digest.hexdigest()[:16]


ASSET_BASE = _studio_asset_base()
assets = StaticFiles(directory=str(BASE_DIR / "static"))
app.mount(ASSET_BASE, assets, name="studio_assets")
app.mount("/static", assets, name="static")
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
    polling = request.method == "GET" and request.url.path.startswith("/api/agent/v1/jobs")
    log = logger.debug if polling or request.url.path.startswith(("/static/", "/outputs/", "/api/progress/")) else logger.info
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
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {
        "asset_base": ASSET_BASE,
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


app.include_router(profile_router(CHARACTER_DB, ROLE_DIR, _check_local_picker))
app.include_router(output_router(OUTPUT_DIR, _check_local_picker))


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


@app.get("/api/progress/{key}")
async def generation_progress(key: str):
    return JSONResponse(lookup(key), headers={"Cache-Control": "no-store"})


# The model cache and GPU are shared. Keep inference serialized off the event loop.
_inference_lock = Lock()


def _run_job(job, batch):
    with _inference_lock:
        prepare_engines()
        report("准备模型")
        result = job.run(service)
        if batch is not None:
            result = candidate_store.collect_generation(result, *batch)
        return result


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
    role_name: str = Form(""),
    output_batch: str = Form(""),
    batch_candidate: str = Form(""),
    batch_lines: str = Form(""),
    progress_id: str = Header("", alias="X-Progress-ID", max_length=64),
):
    request_started_at = time.perf_counter()
    try:
        lines, assisted_inputs = parse_targets(mode, scene_dubbing_mode, texts)
        batch = resolve_batch(candidate_store, batch_candidate, batch_lines, len(lines))
        reused_analyses = parse_reused_analyses(mode, scene_analyses, lines, assisted_inputs)
    except ValueError as exc:
        logger.warning("Invalid generation request: mode=%s error=%s", mode, exc)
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
        reference_path = gpt = sovits = None
        if mode in REFERENCE_MODES:
            preset = _get_requested_preset(voice_preset)
            reference_path, ref_text = _resolve_reference_material(
                ref_audio, ref_text, preset, require_text=mode in TRANSCRIPT_MODES,
            )
        elif mode == MODE_GPT_SOVITS_V2:
            if voice_preset.strip():
                raise ValueError("GPT-SoVITS V2 请单独指定参考音频和逐字稿。")
            gpt = local_file(gpt_weights, (".ckpt",))
            sovits = local_file(sovits_weights, (".pth",))
            reference_path = local_file(ref_audio_path_input, (".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aac"))
            if reference_path is None:
                reference_path, ref_text = _resolve_reference_material(ref_audio, ref_text, None)
            elif ref_audio and ref_audio.filename:
                raise ValueError("参考音频请选择本地路径或上传文件其中一种。")

        role_output = None
        if role_name and batch is None:
            role_output = RoleOutput(role_name.strip(), output_batch)
        job = GenerationJob(
            role_output=role_output,
            mode=mode, texts=lines, style=emotion_instruction, language=language,
            ref_audio_path=reference_path, ref_text=ref_text, design_ref_text=design_ref_text,
            cfg_value=cfg_value, inference_timesteps=inference_timesteps,
            normalize=normalize, denoise=denoise, scene_mode=scene_dubbing_mode,
            assisted_inputs=assisted_inputs, reused_analyses=reused_analyses,
            text_lang=text_lang, prompt_lang=prompt_lang, gpt=gpt, sovits=sovits,
        )
        analyze = mode == MODE_SCENE_DUBBING and reused_analyses is None
        with tracking(progress_id, len(lines), analyze):
            result = await run_in_threadpool(_run_job, job, batch)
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
            **({"output_batch": Path(result.output_dir).parent.name} if role_output else {}),
            "items": [_serialize_audio(item) for item in result.items],
            "emotion_analyses": [
                _serialize_emotion_analysis(analysis)
                for analysis in getattr(result, "emotion_analyses", [])
            ],
        }
    )


@app.post("/api/voice-presets/match")
def match_presets(request: Request, audio: UploadFile = File(...)):
    _check_local_picker(request)
    if not audio.size or audio.size > 64 * 1024 * 1024:
        raise HTTPException(400, "请选择 64 MB 内的录音。")
    prepare_engines()
    from .generation.speaker import embedding
    try:
        query = embedding(audio.file)
    except Exception as exc:
        raise HTTPException(400, "无法匹配，请检查音频格式和 CAM++ 模型。") from exc
    if query is None:
        raise HTTPException(400, "有效语音不足，请选择更长的单人录音。")
    matches = []
    for voice in load_voice_presets(ROLE_DIR):
        try:
            vector = embedding(voice.audio_path)
            if vector is not None:
                matches.append(dict(name=voice.name, similarity=round(float(query @ vector), 3)))
        except Exception:
            logger.warning("Skipped unreadable preset %s", voice.name)
    return sorted(matches, key=lambda m: -m["similarity"])


class ReviewRequest(BaseModel):
    candidate_id: str = Field(min_length=1, max_length=2048)
    text: str = Field(min_length=1, max_length=4000)


@app.post("/api/results/review")
def review_candidate(request: ReviewRequest):
    try:
        path = candidate_store.resolve(request.candidate_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="无效的音频版本") from exc
    prepare_engines()
    from .generation.review import review

    return review(path, request.text)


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


app.include_router(agent_router(
    CHARACTER_DB, ROLE_DIR, SOVITS_PRESET_DIR, lambda job: _run_job(job, None), _serialize_audio,
))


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
