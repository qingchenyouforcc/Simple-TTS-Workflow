"""User-created V2 configurations, kept outside the ordinary role library."""

import hashlib
import logging
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import UploadFile

from .records import read_record, write_record
from ..desktop.folder_picker import ASSET_TYPES
from ..engines.gpt_sovits import LANGUAGES, local_file


def list_presets(root: Path) -> list[dict]:
    presets = []
    for file in root.glob("*/preset.json"):
        try:
            preset = read_record(file, "gpt_sovits_v2", legacy=True)
            if "reference" in preset:
                reference = preset.pop("reference")
                if not isinstance(reference, str) or not reference:
                    raise ValueError("Missing V2 audio reference")
                path = Path(reference)
                if not path.is_absolute():
                    path = (file.parent / path).resolve()
                    if not path.is_relative_to(file.parent.resolve()):
                        raise ValueError("Invalid relative V2 reference")
                preset["ref_audio_path"] = str(path)
                preset["ref_text"] = preset.pop("reference_text", None)
            fields = ("name", "ref_text", "prompt_lang", "text_lang", *ASSET_TYPES)
            if not isinstance(preset, dict) or not all(isinstance(preset.get(key), str) for key in fields):
                raise ValueError("Invalid V2 preset fields")
            presets.append(preset)
        except (OSError, ValueError) as exc:
            logging.getLogger(__name__).warning("Skipping unreadable V2 preset %s: %s", file, exc)
    return sorted(presets, key=lambda item: item["name"].casefold())


def save_preset(root: Path, name: str, gpt_weights: str, sovits_weights: str,
                ref_audio_path: str, ref_audio: UploadFile | None, ref_text: str,
                prompt_lang: str, text_lang: str) -> dict:
    name = name.strip()
    if not name or len(name) > 80:
        raise ValueError("预设名称需要 1–80 个字符。")
    if not ref_text.strip() or prompt_lang not in LANGUAGES or text_lang not in LANGUAGES:
        raise ValueError("请填写参考逐字稿，并选择参考语言和目标语言。")
    config = {"name": name, "ref_text": ref_text, "prompt_lang": prompt_lang, "text_lang": text_lang}
    for field, value in (("gpt_weights", gpt_weights), ("sovits_weights", sovits_weights),
                         ("ref_audio_path", ref_audio_path)):
        path = local_file(value, ASSET_TYPES[field][1])
        config[field] = str(path) if path else ""
    upload = ref_audio if ref_audio and ref_audio.filename else None
    if bool(config["ref_audio_path"]) == bool(upload):
        raise ValueError("请选择一个本机参考音频，或上传一份音频。")

    destination = root / hashlib.sha256(name.casefold().encode("utf-8")).hexdigest()
    root.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(name)
    with TemporaryDirectory(prefix=".saving-", dir=root) as temp:
        staged = Path(temp) / "preset"
        staged.mkdir()
        if upload:
            suffix = Path(upload.filename).suffix.lower()
            if suffix not in ASSET_TYPES["ref_audio_path"][1]:
                raise ValueError("参考音频格式不受支持。")
            filename = "reference" + suffix
            with (staged / filename).open("wb") as stream:
                shutil.copyfileobj(upload.file, stream)
            config["ref_audio_path"] = str(destination / filename)
        record = config.copy()
        reference = record.pop("ref_audio_path")
        record["reference"] = filename if upload else reference
        record["reference_text"] = record.pop("ref_text")
        write_record(staged / "preset.json", "gpt_sovits_v2", record)
        try:
            staged.rename(destination)
        except OSError:
            if destination.exists():
                raise FileExistsError(name) from None
            raise
    return config
