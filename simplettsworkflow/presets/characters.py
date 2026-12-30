"""Character records live next to their private reference audio."""
import logging
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError, field_validator

from .records import read_record, write_record
from .voice import SUPPORTED_AUDIO_EXTENSIONS
from ..outputs.paths import direct


class Character(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    engine: Literal["scene_dubbing", "vox_controllable_clone", "vox_hifi_clone", "clone",
                    "gpt_sovits_v2", "vox_design", "voice_design", "voice_design_then_clone"]
    mode: Literal["auto", "assisted"] = "assisted"
    preset: str = ""
    options: dict[str, str] = Field(default_factory=dict)

    @field_validator("options")
    @classmethod
    def validate_persona(cls, options):
        if len(options.get("persona", "")) > 200:
            raise ValueError("角色人设最多 200 字。")
        return options


AUDIO_TYPES = SUPPORTED_AUDIO_EXTENSIONS | {".aac"}
KEY = re.compile("[0-9a-f]{32}")


def character_root(database: Path) -> Path:
    """Publish the entire legacy snapshot once, even for an empty library."""
    root = database.with_suffix("")
    if root.is_dir() and direct(root):
        return root
    database.parent.mkdir(parents=True, exist_ok=True)
    try:
        with TemporaryDirectory(dir=database.parent) as temp:
            stage = Path(temp) / "characters"
            stage.mkdir()
            if database.is_file():
                with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                    for key, raw, filename, audio in db.execute("SELECT id,config,filename,audio FROM characters"):
                        write_character(stage, key, Character.model_validate_json(raw), filename, audio)
            stage.rename(root)
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise HTTPException(500, "无法初始化角色目录。旧角色库已保留，请检查数据库和目录权限。") from exc
    return root


def read_character(root: Path, key: str) -> tuple[dict, Path | None] | None:
    if not KEY.fullmatch(key):
        return None
    path = root / (key + ".json")
    if not path.is_file() or not direct(path):
        return None
    record = read_record(path, "character")
    if record.get("id") != key:
        raise ValueError("Character ID does not match filename")
    profile = Character.model_validate(record)
    filename = record.get("filename")
    ref = record.get("reference")
    audio = None
    if ref is not None or filename is not None:
        if not isinstance(ref, str) or not isinstance(filename, str):
            raise ValueError("Invalid character reference")
        suffix = Path(filename).suffix.lower()
        if suffix not in AUDIO_TYPES or not re.fullmatch(key + r"-[0-9a-f]{32}" + re.escape(suffix), ref):
            raise ValueError("Invalid character reference")
        audio = root / ref
        if not direct(audio):
            raise ValueError("Linked character reference")
    return dict(profile.model_dump(), id=key, filename=filename), audio


def write_character(root: Path, key: str, profile: Character, filename: str | None,
                    audio: bytes | None, old_audio: Path | None = None) -> dict:
    if not KEY.fullmatch(key) or (filename is None) != (audio is None):
        raise ValueError("Invalid character record")
    record = dict(profile.model_dump(), id=key, filename=filename)
    reference = None
    with TemporaryDirectory(dir=root) as temp:
        config = Path(temp) / "character.json"
        if audio is not None:
            suffix = Path(filename).suffix.lower()
            if suffix not in AUDIO_TYPES:
                raise ValueError("Invalid character audio extension")
            reference = f"{key}-{uuid4().hex}{suffix}"
            (Path(temp) / reference).write_bytes(audio)
        write_record(config, "character", dict(record, reference=reference))
        if reference:
            (Path(temp) / reference).rename(root / reference)
        try:
            config.replace(root / (key + ".json"))
        except OSError:
            if reference:
                (root / reference).unlink(missing_ok=True)
            raise
    if old_audio:
        _remove_audio(old_audio)
    return record


def _remove_audio(path: Path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).warning("Unable to remove unused reference %s", path)


def delete_character(root: Path, key: str):
    entry = read_character(root, key)
    if entry:
        (root / (key + ".json")).unlink()
        if entry[1]:
            _remove_audio(entry[1])


def list_characters(database: Path) -> list[dict]:
    root = character_root(database)
    records = []
    for path in root.glob("*.json"):
        try:
            entry = read_character(root, path.stem)
            if entry:
                records.append(entry[0])
        except (ValueError, OSError) as exc:
            logging.getLogger(__name__).warning("Skipping unreadable character %s: %s", path, exc)
    return sorted(records, key=lambda item: item["name"].casefold())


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
        if Path(filename).suffix.lower() not in AUDIO_TYPES:
            raise HTTPException(400, "参考音频格式不支持。")
        audio = upload.file.read(64 * 1024 * 1024 + 1)
        if not audio or len(audio) > 64 * 1024 * 1024:
            raise HTTPException(400, "参考音频不能为空，最大支持 64 MB。")
    root = character_root(path)
    previous = read_character(root, key) if key else None
    if key and not previous:
        raise HTTPException(404, "角色已不存在，请重新打开角色页。")
    if any(p["name"].casefold() == profile.name.casefold() and p["id"] != key for p in list_characters(path)):
        raise HTTPException(409, "已有同名角色，请选择已有角色或修改名称。")
    return write_character(root, key or uuid4().hex, profile, filename, audio, previous[1] if previous else None)
