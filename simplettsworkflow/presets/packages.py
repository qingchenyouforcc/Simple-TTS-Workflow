"""Portable profiles. Only copy declared assets, never extract arbitrary archive paths."""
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
LIMIT = 2048 * MB
AUDIO_LIMIT = 256 * MB
WEIGHT_LIMIT = 1024 * MB
WEIGHTS = {"gpt_weights": ".ckpt", "sovits_weights": ".pth"}
LEGACY = "SimpleTTSWorkflow/1"
WITH_MODELS = "SimpleTTSWorkflow/2"
OPTIONS = {"persona", "ref_text", "emotion_instruction", "design_ref_text", "language", "prompt_lang", "text_lang", "v2Preset"}


class Selection(BaseModel):
    characters: list[str] = Field(default_factory=list, max_length=200)
    voices: list[str] = Field(default_factory=list, max_length=200)
    v2: list[str] = Field(default_factory=list, max_length=200)
    # Older clients promise audio-only exports. The settings UI explicitly opts in.
    include_weights: bool = False


class Voice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=48)
    ref_text: str = Field(min_length=1)
    audio: str


class V2(Voice):
    name: str = Field(min_length=1, max_length=80)
    text_lang: str
    prompt_lang: str
    weights: dict[str, str] | None = None


class Profile(Character):
    model_config = ConfigDict(extra="forbid")
    audio: str = ""
    weights: dict[str, str] | None = None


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
    require(package.format in {LEGACY, WITH_MODELS}, "无法识别此版本的整合包，请更新工作台。")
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
    models = set()
    for item in [*package.characters, *package.v2]:
        if not item.weights:
            continue
        require(isinstance(item, V2) or item.engine == "gpt_sovits_v2")
        for key, path in item.weights.items():
            require(key in WEIGHTS and re.fullmatch(r"weights/[0-9]{1,3}" + re.escape(WEIGHTS[key]), path),
                    "模型权重的类型或路径无效。")
            models.add(path)
    require(bool(models) == (package.format == WITH_MODELS))
    require(not (models and package.custom_weights_omitted))
    files.update(models)
    for item in [*package.characters, *package.voices, *package.v2]:
        if isinstance(item, Profile) and not item.audio:
            continue
        require(re.fullmatch(r"audio/[0-9]{1,3}\.[a-z0-9]+", item.audio) and item.audio not in files)
        suffix = Path(item.audio).suffix
        require(suffix in SUPPORTED_AUDIO_EXTENSIONS or (suffix == ".aac" and isinstance(item, (Profile, V2))))
        files.add(item.audio)
    return files


def linked_voice(role, by_id):
    if role["engine"] == "gpt_sovits_v2":
        return ""
    return by_id.get(role["options"].get("voiceId"), role["preset"])


def weight_file(value, suffix):
    try:
        path = local_file(value, (suffix,))
        if path and path.suffix.lower() == suffix:
            return path, path.stat().st_size
    except (OSError, ValueError):
        pass
    return None, 0


def package_entries(database, voices, v2_root):
    presets = load_voice_presets(voices)
    by_id = {voice_id(v.config_path): v.name for v in presets}
    models = {}

    def describe(opts):
        entries = []
        for key, suffix in WEIGHTS.items():
            value = opts.get(key)
            if not value:
                continue
            path, size = weight_file(value, suffix)
            identifier = models.setdefault(path or (key, value), len(models))
            entries.append(dict(id=identifier, type=suffix, size=size))
        return {"weights": entries} if entries else {}

    def audio_size(value):
        try:
            path = value if isinstance(value, Path) else local_file(value, ASSET_TYPES["ref_audio_path"][1])
            return path.stat().st_size if path else 0
        except (OSError, ValueError):
            return 0

    characters = []
    for role in list_characters(database):
        opts = role["options"]
        is_v2 = role["engine"] == "gpt_sovits_v2"
        item = dict(id=role["id"], name=role["name"], engine=role["engine"],
                    voices=linked_voice(role, by_id), v2=opts.get("v2Preset", "") if is_v2 else "")
        if is_v2:
            item.update(describe(opts))
        if not item["voices"] and not item["v2"]:
            if role.get("filename"):
                record = read_character(character_root(database), role["id"])
                item["audio_size"] = audio_size(record[1]) if record else 0
            elif is_v2 and opts.get("ref_audio_path"):
                item["audio_size"] = audio_size(opts["ref_audio_path"])
        characters.append(item)
    return dict(
        characters=characters,
        voices=[dict(name=v.name, audio_size=audio_size(v.audio_path)) for v in presets],
        v2=[dict(name=v["name"], audio_size=audio_size(v["ref_audio_path"]), **describe(v))
            for v in sovits.list_presets(v2_root)],
    )


def export_package(database, voices, v2_root, selection, output):
    package = Package(format=LEGACY, characters=[], voices=[], v2=[])
    names = dict.fromkeys(selection.voices)
    cross = dict.fromkeys(selection.v2)
    voice_map = {v.name: v for v in load_voice_presets(voices)}
    by_id = {voice_id(v.config_path): v.name for v in voice_map.values()}
    v2_map = {v["name"]: v for v in sovits.list_presets(v2_root)}
    root = character_root(database)
    models = {}
    audio_size = 0
    with ZipFile(output, "w") as archive:
        def weights(opts, name):
            refs = {}
            for key, suffix in WEIGHTS.items():
                value = opts.get(key)
                if not value:
                    continue
                if not selection.include_weights:
                    package.custom_weights_omitted = True
                    continue
                path, size = weight_file(value, suffix)
                require(size, f"「{name}」的 {suffix} 权重缺失或不可读，请重新选择模型或取消携带权重。")
                require(size <= WEIGHT_LIMIT, f"「{name}」的 {suffix} 权重超过 1 GiB。")
                if path not in models:
                    require(output.tell() + size <= LIMIT, "整合包超过 2 GiB，请分批导出。")
                    models[path] = f"weights/{len(models)}{suffix}"
                    archive.write(path, models[path])
                refs[key] = models[path]
            return refs or None

        def audio(path: Path):
            nonlocal audio_size
            size = path.stat().st_size
            require(0 < size <= 64 * MB, "单条参考音频必须在 64 MB 以内。")
            audio_size += size
            require(audio_size <= AUDIO_LIMIT, "参考音频总量超过 256 MiB，请分批导出。")
            require(output.tell() + size <= LIMIT, "整合包超过 2 GiB，请分批导出。")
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
                role.weights = weights(opts, role.name)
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
            package.v2.append(V2(name=name, audio=local_audio(entry["ref_audio_path"]), ref_text=entry["ref_text"],
                                 weights=weights(entry, name),
                                 text_lang=entry["text_lang"], prompt_lang=entry["prompt_lang"]))
        if models:
            package.format = WITH_MODELS
        validate(package)
        manifest = (package.model_dump_json(indent=2, exclude_none=True) + "\n").encode()
        require(len(manifest) <= MB, "配置过大，请分批导出。")
        archive.writestr("manifest.json", manifest)
    require(output.tell() <= LIMIT, "整合包超过 2 GiB，请分批导出。")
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
    require(upload.size and upload.size <= LIMIT, "请选择 2 GiB 以内的整合包。")
    try:
        with ZipFile(upload.file) as archive:
            infos = archive.infolist()
            require(len(infos) <= 601 and len(set(archive.namelist())) == len(infos))
            require(sum(i.file_size for i in infos) <= LIMIT)
            require(sum(i.file_size for i in infos if i.filename.startswith("audio/")) <= AUDIO_LIMIT)
            models = [i for i in infos if i.filename.startswith("weights/")]
            for i in infos:
                require(i.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not i.flag_bits & 1)
                limit = WEIGHT_LIMIT if i.filename.startswith("weights/") else 64 * MB
                require(0 < i.file_size <= (MB if i.filename == "manifest.json" else limit))
            require("manifest.json" in archive.namelist(), "请选择从工作台导出的整合包，无需解压。")
            package = Package.model_validate_json(archive.read("manifest.json"))
            require(validate(package) == set(archive.namelist()))
            roles = rename(package.characters, [r["name"] for r in list_characters(database)], 48)
            sounds = rename(package.voices, [v.name for v in load_voice_presets(voices)], 48)
            cross = rename(package.v2, [v["name"] for v in sovits.list_presets(v2_root)], 80)
            if preview:
                return dict(characters=roles, voices=sounds, v2=cross,
                            weights=[dict(type=Path(i.filename).suffix, size=i.file_size) for i in models],
                            custom_weights_omitted=package.custom_weights_omitted)
            return install(character_root(database), voices, v2_root, archive, package, roles, sounds, cross, models)
    except (BadZipFile, ZlibError, EOFError, ValueError, KeyError, NotImplementedError) as exc:
        raise HTTPException(400, "整合包损坏或格式不兼容，请重新导出。") from exc
    except OSError as exc:
        raise HTTPException(409, "无法保存整合包，请检查磁盘空间和文件权限后重试。") from exc


def install(root, voices, v2_root, archive, package, roles, sounds, cross, models):
    created = []
    result = dict(characters=[], voices=[], v2=[])
    configs = {}
    paths = {}
    try:
        if models:
            folder = v2_root.parent / "pack-weights" / uuid4().hex
            folder.mkdir(parents=True)
            created.append(folder)
            for index, info in enumerate(models):
                destination = folder / f"model-{index}{Path(info.filename).suffix}"
                with archive.open(info) as source, destination.open("xb") as target:
                    shutil.copyfileobj(source, target, length=MB)
                require(destination.stat().st_size == info.file_size, "模型权重不完整。")
                paths[info.filename] = str(destination.resolve())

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
            weights = {k: paths[v] for k, v in (entry.weights or {}).items()}
            with archive.open(entry.audio) as stream:
                audio = UploadFile(stream, filename=entry.audio)
                config = sovits.save_preset(v2_root, cross[entry.name], weights.get("gpt_weights", ""),
                                            weights.get("sovits_weights", ""), "", audio, entry.ref_text,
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
                for option in WEIGHTS:
                    if configs[v2][option]:
                        profile.options[option] = configs[v2][option]
            profile.options.update({k: paths[v] for k, v in (role.weights or {}).items()})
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
