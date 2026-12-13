import json
import shutil
import mimetypes
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from .characters import connect, list_characters, save_character
from .voice import SUPPORTED_AUDIO_EXTENSIONS, find_voice_preset, load_voice_presets


def _validate_audio(audio: UploadFile) -> str:
    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in SUPPORTED_AUDIO_EXTENSIONS or not audio.size or audio.size > 64 * 1024 * 1024:
        raise HTTPException(400, "请上传 64 MB 以内的 WAV、MP3、FLAC、M4A 或 OGG 音频。")
    return suffix


def profile_router(database: Path, voices: Path):
    router = APIRouter(prefix="/api")
    lock = Lock()

    @router.get("/characters")
    def characters():
        return list_characters(database)

    @router.post("/characters")
    def save(config: str = Form(...), key: str = Form(""), audio: UploadFile | None = File(None)):
        return save_character(database, key, config, audio)

    @router.get("/characters/{key}/audio")
    def character_audio(key: str):
        with closing(connect(database)) as db:
            item = db.execute("SELECT filename,audio FROM characters WHERE id=?", (key,)).fetchone()
        if not item or not item[1]:
            raise HTTPException(404, "找不到角色参考音频。")
        return Response(item[1], media_type=mimetypes.guess_type(item[0])[0] or "application/octet-stream",
                        headers={"Cache-Control": "no-store"})

    @router.delete("/characters/{key}")
    def remove(key: str):
        with closing(connect(database)) as db, db:
            db.execute("DELETE FROM characters WHERE id=?", (key,))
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
            (folder / "voice.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
            folder.rename(voices / ("voice-" + uuid4().hex))
        return {"name": name, "audio_filename": filename, "ref_text": ref_text.strip()}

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
            config = json.loads(path.read_text(encoding="utf-8"))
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
                staged.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
                if audio:
                    (Path(temp) / filename).rename(path.parent / filename)
                staged.replace(path)
            return {"name": preset.name, "audio_filename": filename, "ref_text": transcript}

    return router
