"""Portable profile archives. Only copy explicitly referenced audio, never extract paths."""
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile, ZipFile, ZIP_STORED, ZIP_DEFLATED
from zlib import error as ZlibError

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import sovits
from .characters import Character, character_root, delete_character, list_characters, read_character, write_character
from .records import write_record
from .voice import SUPPORTED_AUDIO_EXTENSIONS, load_voice_presets, voice_id
from ..desktop.folder_picker import ASSET_TYPES
from ..engines.gpt_sovits import LANGUAGES, local_file

MB = 1024 * 1024
LIMIT = 256 * MB
OPTIONS = {"ref_text", "emotion_instruction", "design_ref_text", "language", "prompt_lang", "text_lang", "v2Preset"}


class Selection(BaseModel):
    characters: list[str] = Field(default_factory=list, max_length=200)
    voices: list[str] = Field(default_factory=list, max_length=200)
    v2: list[str] = Field(default_factory=list, max_length=200)


class Voice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=48)
    ref_text: str = Field(min_length=1)
    audio: str


class V2(Voice):
    name: str = Field(min_length=1, max_length=80)
    text_lang: str
    prompt_lang: str


class Profile(Character):
    model_config = ConfigDict(extra="forbid")
    audio: str = ""


class Package(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: str
    characters: list[Profile]
    voices: list[Voice]
    v2: list[V2]
    custom_weights_omitted: bool = False


def require(condition, detail="文件内容不完整，请重新导出整合包。"):
    if not condition:
        raise HTTPException(400, detail)


def validate(package):
    require(package.format == "SimpleTTSWorkflow/1", "无法识别此版本的整合包，请更新工作台。")
    groups = (package.characters, package.voices, package.v2)
    require(0 < sum(map(len, groups)) <= 200, "每个包需包含 1 至 200 个角色和预设（含关联预设）。")
    for entries in groups:
        require(len({item.name for item in entries}) == len(entries))
        for item in entries:
            require(item.name.strip() == item.name and item.name)
    for voice in package.v2:
        require(voice.prompt_lang in LANGUAGES and voice.text_lang in LANGUAGES)
    for role in package.characters:
        require(role.options.keys() <= OPTIONS)
        require(not role.preset or role.preset in {v.name for v in package.voices}, "缺少角色引用的音色预设。")
        v2 = role.options.get("v2Preset")
        require(not v2 or (role.engine == "gpt_sovits_v2" and v2 in {v.name for v in package.v2}),
                "缺少角色引用的 V2 预设。")
        require(sum(map(bool, [role.preset, role.audio, v2])) <= 1)
    files = {"manifest.json"}
    for item in [*package.characters, *package.voices, *package.v2]:
        if isinstance(item, Profile) and not item.audio:
            continue
        require(re.fullmatch(r"audio/[0-9]{1,3}\.[a-z0-9]+", item.audio) and item.audio not in files)
        suffix = Path(item.audio).suffix
        require(suffix in SUPPORTED_AUDIO_EXTENSIONS or (suffix == ".aac" and isinstance(item, (Profile, V2))))
        files.add(item.audio)
    return files


def linked_voice(role, by_id):
    return by_id.get(role["options"].get("voiceId"), role["preset"])


def package_entries(database, voices, v2_root):
    presets = load_voice_presets(voices)
    by_id = {voice_id(v.config_path): v.name for v in presets}
    return dict(
        characters=[dict(id=r["id"], name=r["name"], voices=linked_voice(r, by_id),
                         v2=r["options"].get("v2Preset", "") if r["engine"] == "gpt_sovits_v2" else "")
                    for r in list_characters(database)],
        voices=[dict(name=v.name) for v in presets],
        v2=[dict(name=v["name"]) for v in sovits.list_presets(v2_root)],
    )


def export_package(database, voices, v2_root, selection, output):
    package = Package(format="SimpleTTSWorkflow/1", characters=[], voices=[], v2=[])
    names = dict.fromkeys(selection.voices)
    cross = dict.fromkeys(selection.v2)
    voice_map = {v.name: v for v in load_voice_presets(voices)}
    by_id = {voice_id(v.config_path): v.name for v in voice_map.values()}
    v2_map = {v["name"]: v for v in sovits.list_presets(v2_root)}
    root = character_root(database)
    with ZipFile(output, "w") as archive:
        def audio(path: Path):
            size = path.stat().st_size
            require(0 < size <= 64 * MB, "单条参考音频必须在 64 MB 以内。")
            require(output.tell() + size <= LIMIT, "包超过 256 MB，请分批导出。")
            name = f"audio/{len(archive.filelist)}{path.suffix.lower()}"
            archive.write(path, name)
            return name

        def local_audio(value):
            path = local_file(value, ASSET_TYPES["ref_audio_path"][1])
            require(path, "缺少 V2 参考音频，请重新选择。")
            return audio(path)

        for key in dict.fromkeys(selection.characters):
            row = read_character(root, key)
            require(row, "角色已不存在，请重新打开角色页。")
            saved, reference = row
            role = Profile.model_validate(Character.model_validate(saved).model_dump())
            role.preset = linked_voice(saved, by_id)
            opts = role.options
            role.options = {k: v for k, v in opts.items() if k in OPTIONS and k != "v2Preset"}
            if role.engine == "gpt_sovits_v2":
                package.custom_weights_omitted |= bool(opts.get("gpt_weights") or opts.get("sovits_weights"))
                if opts.get("v2Preset"):
                    name = opts["v2Preset"]
                    cross[name] = None
                    role.options["v2Preset"] = name
                elif opts.get("ref_audio_path") and not reference:
                    role.audio = local_audio(opts["ref_audio_path"])
            if role.preset:
                names[role.preset] = None
            elif reference and not role.options.get("v2Preset"):
                role.audio = audio(reference)
            package.characters.append(role)
        for name in names:
            voice = voice_map.get(name)
            require(voice, f"音色预设「{name}」不存在，请重新选择。")
            package.voices.append(Voice(name=name, ref_text=voice.ref_text, audio=audio(voice.audio_path)))
        for name in cross:
            entry = v2_map.get(name)
            require(entry, f"V2 预设「{name}」不存在，请重新选择。")
            package.custom_weights_omitted |= bool(entry["gpt_weights"] or entry["sovits_weights"])
            package.v2.append(V2(name=name, audio=local_audio(entry["ref_audio_path"]), ref_text=entry["ref_text"],
                                 text_lang=entry["text_lang"], prompt_lang=entry["prompt_lang"]))
        validate(package)
        manifest = (package.model_dump_json(indent=2) + "\n").encode()
        require(len(manifest) <= MB, "配置过大，请分批导出。")
        archive.writestr("manifest.json", manifest)
    require(output.tell() <= LIMIT, "包超过 256 MB，请分批导出。")
    output.seek(0)


def rename(entries, existing, limit):
    used = {n.casefold() for n in existing}
    names = {}
    for entry in entries:
        name = entry.name
        number = 1
        while name.casefold() in used:
            number += 1
            tail = f" ({number})"
            name = entry.name[:limit-len(tail)].rstrip() + tail
        used.add(name.casefold())
        names[entry.name] = name
    return names


def import_package(database, voices, v2_root, upload: UploadFile, preview):
    require(upload.size and upload.size <= LIMIT, "请选择 256 MB 以内的整合包。")
    try:
        with ZipFile(upload.file) as archive:
            infos = archive.infolist()
            require(len(infos) <= 201 and len(set(archive.namelist())) == len(infos))
            require(sum(i.file_size for i in infos) <= LIMIT)
            for i in infos:
                require(i.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not i.flag_bits & 1)
                require(0 < i.file_size <= (MB if i.filename == "manifest.json" else 64 * MB))
            require("manifest.json" in archive.namelist(), "请选择从工作台导出的整合包，无需解压。")
            package = Package.model_validate_json(archive.read("manifest.json"))
            require(validate(package) == set(archive.namelist()))
            roles = rename(package.characters, [r["name"] for r in list_characters(database)], 48)
            sounds = rename(package.voices, [v.name for v in load_voice_presets(voices)], 48)
            cross = rename(package.v2, [v["name"] for v in sovits.list_presets(v2_root)], 80)
            if preview:
                return dict(characters=roles, voices=sounds, v2=cross, custom_weights_omitted=package.custom_weights_omitted)
            return install(character_root(database), voices, v2_root, archive, package, roles, sounds, cross)
    except (BadZipFile, ZlibError, EOFError, ValueError, KeyError, NotImplementedError) as exc:
        raise HTTPException(400, "整合包损坏或格式不兼容，请重新导出。") from exc
    except OSError as exc:
        raise HTTPException(409, "无法保存整合包，请检查磁盘空间和文件权限后重试。") from exc


def install(root, voices, v2_root, archive, package, roles, sounds, cross):
    created = []
    result = dict(characters=[], voices=[], v2=[])
    configs = {}
    try:
        for voice in package.voices:
            name = sounds[voice.name]
            filename = "reference" + Path(voice.audio).suffix
            voices.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=voices) as temp:
                stage = Path(temp) / "voice"
                stage.mkdir()
                (stage / filename).write_bytes(archive.read(voice.audio))
                config = dict(name=name, reference=filename, reference_text=voice.ref_text)
                write_record(stage / "voice.json", "voice", config)
                folder = voices / ("voice-" + uuid4().hex)
                stage.rename(folder)
                created.append(folder)
            result["voices"].append(dict(name=name, ref_text=voice.ref_text, audio_filename=filename,
                                         voice_id=voice_id(folder / "voice.json")))
        for entry in package.v2:
            with archive.open(entry.audio) as stream:
                audio = UploadFile(stream, filename=entry.audio)
                config = sovits.save_preset(v2_root, cross[entry.name], "", "", "", audio, entry.ref_text,
                                            entry.prompt_lang, entry.text_lang)
            created.append(Path(config["ref_audio_path"]).parent)
            configs[entry.name] = config
            result["v2"].append(config)
        voice_ids = {v["name"]: v["voice_id"] for v in result["voices"]}
        for role in package.characters:
            profile = Character.model_validate(role.model_dump())
            profile.name = roles[role.name]
            profile.preset = sounds.get(role.preset, "")
            if profile.preset:
                profile.options["voiceId"] = voice_ids[profile.preset]
            if v2 := profile.options.get("v2Preset"):
                profile.options.update(v2Preset=cross[v2], ref_audio_path=configs[v2]["ref_audio_path"])
                for option in ("ref_text", "text_lang", "prompt_lang"):
                    profile.options.setdefault(option, configs[v2][option])
            key = uuid4().hex
            filename = "reference" + Path(role.audio).suffix if role.audio else None
            data = archive.read(role.audio) if role.audio else None
            result["characters"].append(write_character(root, key, profile, filename, data))
    except Exception:
        for entry in result["characters"]:
            delete_character(root, entry["id"])
        for path in created:
            shutil.rmtree(path, ignore_errors=True)
        raise
    return result
