import os
import shutil
import mimetypes
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from .characters import character_root, delete_character, list_characters, read_character, save_character
from .records import read_record, write_record
from .packages import Selection, export_package, import_package, package_entries
from .voice import SUPPORTED_AUDIO_EXTENSIONS, find_voice_preset, load_voice_presets, voice_id


def _validate_audio(audio: UploadFile) -> str:
    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in SUPPORTED_AUDIO_EXTENSIONS or not audio.size or audio.size > 64 * 1024 * 1024:
        raise HTTPException(400, "请上传 64 MB 以内的 WAV、MP3、FLAC、M4A 或 OGG 音频。")
    return suffix


def profile_router(database: Path, voices: Path, check_local=None):
    router = APIRouter(prefix="/api")
    lock = Lock()
    v2_root = database.parent / "gpt-sovits-v2-presets"

    @router.get("/packages/catalog")
    def package_catalog(request: Request):
        if check_local:
            check_local(request)
        with lock:
            return package_entries(database, voices, v2_root)

    @router.post("/packages/export")
    def package_download(request: Request, selection: Selection):
        if check_local:
            check_local(request)
        output = TemporaryFile()
        try:
            with lock:
                export_package(database, voices, v2_root, selection, output)
        except (OSError, ValueError) as exc:
            output.close()
            raise HTTPException(400, "无法打包，请检查参考音频是否存在、预设配置是否完整。") from exc
        except Exception:
            output.close()
            raise
        return StreamingResponse(iter(lambda: output.read(1024 * 1024), b""), media_type="application/zip",
                                 background=BackgroundTask(output.close),
                                 headers={"Content-Disposition": "attachment; filename=SimpleTTS.zip",
                                          "Content-Length": str(os.fstat(output.fileno()).st_size)})

    @router.post("/packages/import")
    def package_upload(request: Request, file: UploadFile = File(...), preview: bool = True):
        if check_local:
            check_local(request)
        with lock:
            return import_package(database, voices, v2_root, file, preview)

    @router.get("/characters")
    def characters():
        with lock:
            return list_characters(database)

    @router.post("/characters")
    def save(config: str = Form(...), key: str = Form(""), audio: UploadFile | None = File(None)):
        with lock:
            return save_character(database, key, config, audio)

    @router.get("/characters/{key}/audio")
    def character_audio(key: str):
        with lock:
            item = read_character(character_root(database), key)
            data = item[1].read_bytes() if item and item[1] and item[1].is_file() else None
        if not data:
            raise HTTPException(404, "找不到角色参考音频。")
        return Response(data, media_type=mimetypes.guess_type(item[0]['filename'])[0] or "application/octet-stream",
                        headers={"Cache-Control": "no-store"})

    @router.delete("/characters/{key}")
    def remove(key: str):
        with lock:
            delete_character(character_root(database), key)
        return {"ok": True}

    @router.get("/voice-presets/audio")
    def sample(name: str):
        preset = find_voice_preset(voices, name)
        if not preset:
            raise HTTPException(404, "找不到音色预设。")
        return FileResponse(preset.audio_path, headers={"Cache-Control": "no-store"})

    @router.post("/voice-presets", status_code=201)
    def create_voice(name: str = Form(...), ref_text: str = Form(...), audio: UploadFile = File(...)):
        name = name.strip()
        suffix = _validate_audio(audio)
        if not name or len(name) > 48 or not ref_text.strip():
            raise HTTPException(400, "请填写音色名称和参考逐字稿。")
        voices.mkdir(parents=True, exist_ok=True)
        with lock, TemporaryDirectory(dir=voices) as temp:
            if any(item.name.casefold() == name.casefold() for item in load_voice_presets(voices)):
                raise HTTPException(409, "已有同名音色预设，请更换名称。")
            folder = Path(temp) / "voice"
            folder.mkdir()
            filename = "reference" + suffix
            with (folder / filename).open("wb") as stream:
                shutil.copyfileobj(audio.file, stream)
            config = {"name": name, "reference": filename, "reference_text": ref_text.strip()}
            write_record(folder / "voice.json", "voice", config)
            destination = voices / ("voice-" + uuid4().hex)
            folder.rename(destination)
        return {"name": name, "voice_id": voice_id(destination / "voice.json"),
                "audio_filename": filename, "ref_text": ref_text.strip()}

    @router.put("/voice-presets")
    def update_voice(name: str = Form(...), ref_text: str = Form(...), audio: UploadFile | None = File(None)):
        transcript = ref_text.strip()
        if not transcript:
            raise HTTPException(400, "请填写参考逐字稿。")
        suffix = _validate_audio(audio) if audio else None
        with lock:
            preset = find_voice_preset(voices, name)
            if not preset:
                raise HTTPException(404, "音色预设已不存在，请刷新列表。")
            path = preset.config_path
            if path.is_symlink() or path.parent.resolve().parent != voices.resolve():
                raise HTTPException(400, "请在音色预设目录中编辑原始配置。")
            config = read_record(path, "voice", legacy=True)
            config["reference_text"] = transcript
            filename = preset.audio_filename
            # Publish the JSON last. Other presets can reference the original audio.
            with TemporaryDirectory(dir=path.parent) as temp:
                if audio:
                    filename = f"reference-{uuid4().hex}{suffix}"
                    with (Path(temp) / filename).open("wb") as stream:
                        shutil.copyfileobj(audio.file, stream)
                    config["reference"] = filename
                staged = Path(temp) / "voice.json"
                write_record(staged, "voice", config)
                if audio:
                    (Path(temp) / filename).rename(path.parent / filename)
                staged.replace(path)
            return {"name": preset.name, "voice_id": voice_id(path),
                    "audio_filename": filename, "ref_text": transcript}

    return router
