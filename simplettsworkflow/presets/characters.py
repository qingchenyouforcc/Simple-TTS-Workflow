"""Local character profiles. Voice presets remain portable folders under role/."""
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError

from .voice import SUPPORTED_AUDIO_EXTENSIONS


class Character(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    engine: Literal["scene_dubbing", "vox_controllable_clone", "vox_hifi_clone", "clone",
                    "gpt_sovits_v2", "vox_design", "voice_design", "voice_design_then_clone"]
    mode: Literal["auto", "assisted"] = "assisted"
    preset: str = ""
    options: dict[str, str] = Field(default_factory=dict)


def connect(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS characters (
        id TEXT PRIMARY KEY, name_key TEXT UNIQUE, config TEXT NOT NULL,
        filename TEXT, audio BLOB)""")
    return db


def unpack(row):
    key, config, filename = row
    return dict(Character.model_validate_json(config).model_dump(), id=key, filename=filename)


def list_characters(path):
    with closing(connect(path)) as db:
        return [unpack(row) for row in db.execute(
            "SELECT id,config,filename FROM characters ORDER BY name_key")]


def save_character(path: Path, key: str, config: str, upload: UploadFile | None):
    try:
        profile = Character.model_validate_json(config)
    except ValidationError as exc:
        raise HTTPException(400, "角色配置格式不正确。") from exc
    profile.name = profile.name.strip()
    if not profile.name:
        raise HTTPException(400, "请填写角色名。")
    audio = filename = None
    if upload and upload.filename:
        filename = Path(upload.filename).name
        if Path(filename).suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS | {".aac"}:
            raise HTTPException(400, "参考音频格式不支持。")
        audio = upload.file.read(64 * 1024 * 1024 + 1)
        if not audio or len(audio) > 64 * 1024 * 1024:
            raise HTTPException(400, "参考音频不能为空，最大支持 64 MB。")
    values = (profile.name.casefold(), profile.model_dump_json(), filename, audio)
    with closing(connect(path)) as db, db:
        try:
            if key:
                changed = db.execute("UPDATE characters SET name_key=?,config=?,filename=?,audio=? WHERE id=?",
                                     (*values, key))
                if not changed.rowcount:
                    raise HTTPException(404, "角色已不存在，请重新打开角色页。")
            else:
                key = uuid4().hex
                db.execute("INSERT INTO characters VALUES (?,?,?,?,?)", (key, *values))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "已有同名角色，请选择已有角色或修改名称。") from exc
    return unpack((key, profile.model_dump_json(), filename))
